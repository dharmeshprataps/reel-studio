import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.cache import ArtifactCache, atomic_json
from clip_pipeline.pipeline import PipelineError, sha256_file
from clip_pipeline.render_stage import render_selected


class RenderStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.video_path = self.root / "source.mkv"
        self.video_path.write_bytes(b"source video")
        self.font = self.root / "font.ttf"
        self.font.write_bytes(b"stable font")
        self.video = {"path": str(self.video_path), "sha256": sha256_file(self.video_path), "media": {"has_audio": True}}
        self.audio = {"video_id": "-_HK2XpmW9A"}
        self.selected = [{"id": "clip-1", "start": 1, "end": 3, "title": "A source sentence.", "text": "A source sentence.", "score": 80}]
        self.transcripts = {"clip-1": {"segments": []}}
        self.cache = ArtifactCache(self.root / "cache")
        caption = patch("clip_pipeline.render_stage.write_clip_captions", side_effect=self.fake_captions)
        renderer = patch("clip_pipeline.render_stage.render", side_effect=self.fake_render)
        encoder = patch("clip_pipeline.render_stage._encoder_identity", return_value={"version": "test"})
        self.caption_mock = caption.start()
        self.render_mock = renderer.start()
        encoder.start()
        self.addCleanup(caption.stop)
        self.addCleanup(renderer.stop)
        self.addCleanup(encoder.stop)

    def fake_captions(self, transcript, start, end, ass_path):
        ass_path = Path(ass_path)
        ass_path.write_text("ASS content identical between runs")
        srt = ass_path.with_suffix(".srt")
        srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nReadable caption.\n")
        overlay = ass_path.with_suffix(".ffconcat")
        overlay.write_text("generated timeline")
        return {"ass_path": str(ass_path), "srt_path": str(srt), "overlay_path": str(overlay),
                "cue_count": 1, "font_path": str(self.font), "timing_basis": "source_word_timestamps"}

    def fake_render(self, job_path, directory):
        job = json.loads(Path(job_path).read_text())
        self.assertEqual(job["source"]["id"], "youtube--_HK2XpmW9A")
        directory = Path(directory)
        directory.mkdir()
        clips = []
        for source in job["clips"]:
            self.assertTrue(source["targets"])
            path = directory / f"{source['id']}.mp4"
            path.write_bytes(b"rendered video")
            clips.append({**source, "path": str(path), "sha256": sha256_file(path), "media": {"width": 1080, "height": 1920}})
        result = {"status": "rendered", "clips": clips, "manifest_path": str(directory / "manifest.json")}
        atomic_json(result["manifest_path"], result)
        return result

    def run_stage(self, directory, **changes):
        options = {"layout": "blur", "burn_captions": True, "normalize_audio": True,
            "rights_status": "unverified", "rights_evidence": "Not recorded", "targets": ["youtube"],
            "canonical_url": "https://www.youtube.com/watch?v=-_HK2XpmW9A", "cache": self.cache}
        options.update(changes)
        return render_selected(self.video, self.audio, self.selected, self.transcripts, self.root / directory, **options)

    def test_current_provenance_and_targets_rebind_on_cache_hit(self):
        first, hit = self.run_stage("one")
        self.assertFalse(hit)
        self.selected[0]["score"] = 72
        self.selected[0]["reason"] = "Current reasoning"
        second, hit = self.run_stage("two", rights_status="permission", rights_evidence="Permission reference", targets=["instagram"])
        self.assertTrue(hit)
        self.assertEqual(self.render_mock.call_count, 1)
        self.assertEqual(second["rights"], {"status": "permission", "evidence": "Permission reference"})
        self.assertTrue(second["reuse_permission_recorded"])
        self.assertEqual(second["clips"][0]["targets"], ["instagram"])
        self.assertEqual(second["clips"][0]["score"], 72)
        self.assertEqual(second["clips"][0]["reason"], "Current reasoning")
        self.assertEqual(second["clips"][0]["duration"], 2)
        job = json.loads((self.root / "two" / "job.json").read_text())
        self.assertEqual(job["source"]["rights"]["status"], "permission")
        self.assertNotEqual(first["clips"][0]["path"], second["clips"][0]["path"])

    def test_grouped_sidecars_are_copied_hashed_and_validated_by_cache(self):
        first, _ = self.run_stage("one")
        clip = first["clips"][0]
        srt = Path(clip["subtitles_path"])
        self.assertEqual(srt, Path(clip["path"]).with_suffix(".srt"))
        self.assertIn("Readable caption.", srt.read_text())
        self.assertEqual(clip["subtitles_sha256"], sha256_file(srt))
        srt.write_text("tampered caption")
        second, hit = self.run_stage("two")
        self.assertFalse(hit)
        self.assertEqual(self.render_mock.call_count, 2)
        self.assertIn("Readable caption.", Path(second["clips"][0]["subtitles_path"]).read_text())

    def test_same_output_directory_allocates_fresh_caption_attempt(self):
        first, _ = self.run_stage("same")
        second, hit = self.run_stage("same")
        self.assertTrue(hit)
        self.assertTrue((self.root / "same" / "captions-2").is_dir())
        self.assertNotEqual(first["clips"][0]["path"], second["clips"][0]["path"])

    def test_invalid_cached_ids_are_recomputed_without_zip_truncation(self):
        first, _ = self.run_stage("one")
        key = first["render_cache_key"]
        entry_path = self.cache.root / "entries" / "render" / f"{key}.json"
        entry = json.loads(entry_path.read_text())
        entry["value"]["clips"] = []
        atomic_json(entry_path, entry)
        second, hit = self.run_stage("two")
        self.assertFalse(hit)
        self.assertEqual(len(second["clips"]), 1)
        self.assertEqual(self.render_mock.call_count, 2)
        self.assertIn("cache_rejected", second)

    def test_stale_optional_selection_metadata_does_not_leak(self):
        self.selected[0]["refined_transcript_path"] = "old refinement"
        self.selected[0]["editorial_review"] = {"status": "old acceptance"}
        self.run_stage("one")
        self.selected[0].pop("refined_transcript_path")
        self.selected[0].pop("editorial_review")
        second, hit = self.run_stage("two")
        self.assertTrue(hit)
        self.assertNotIn("refined_transcript_path", second["clips"][0])
        self.assertNotIn("editorial_review", second["clips"][0])


if __name__ == "__main__":
    unittest.main()
