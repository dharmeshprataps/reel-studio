import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.optimized import run_pipeline
from clip_pipeline.pipeline import PipelineError, load_job, sha256_file
from clip_pipeline.transcription import transcript_srt


class OptimizedWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.cache_root = self.root / "shared-cache"
        self.font_path = self.root / "font.ttf"
        self.font_path.write_bytes(b"test font identity")
        self.url = "https://youtu.be/-_HK2XpmW9A?si=tracking"
        self.events = []
        self.media = {"duration": 120.0, "has_audio": True, "width": 1280, "height": 720, "video_codec": "h264", "audio_codecs": ["aac"]}
        self.transcript = {"schema_version": 1, "duration": 120.0, "language": "en", "model": "small", "segments": [
            {"id": i, "start": i * 10.0, "end": (i + 1) * 10.0, "text": text, "words": []}
            for i, text in enumerate(["An introduction.", "The question.", "Here is the specific lesson.", "The answer has a useful payoff.", "The next topic."])
        ]}
        self.clip = {"id": "clip-00002-00003", "start": 20.0, "end": 40.0, "title": "The lesson.",
                     "text": "Here is the specific lesson. The answer has a useful payoff.", "score": 85, "reason": "A useful answer."}
        self.audio = self.start_patch("download_youtube_audio", side_effect=self.fake_audio)
        self.youtube_captions = self.start_patch("fetch_youtube_captions", return_value={
            "available": False, "reason": "No public caption track in this fixture"})
        self.video = self.start_patch("download_youtube", side_effect=self.fake_video)
        self.probe = self.start_patch("probe", return_value=self.media)
        self.audio_probe = self.start_patch("probe_audio", return_value={"duration": 120.0})
        self.asr = self.start_patch("transcribe_audio", side_effect=self.fake_asr)
        self.asr_video = self.start_patch("transcribe_video", side_effect=self.fake_asr)
        self.select = self.start_patch("select_clips", side_effect=self.fake_selection)
        self.captions = self.start_render_patch("write_clip_captions", side_effect=self.fake_captions)
        self.render = self.start_render_patch("render", side_effect=self.fake_render)
        self.encoder = self.start_render_patch("_encoder_identity", return_value={"path": "mock-ffmpeg", "sha256": "test-encoder"})

    def start_patch(self, name, **kwargs):
        patcher = patch("clip_pipeline.optimized." + name, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def start_render_patch(self, name, **kwargs):
        patcher = patch("clip_pipeline.render_stage." + name, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def fake_audio(self, url, directory, **kwargs):
        self.events.append("audio")
        directory = Path(directory)
        directory.mkdir()
        path = directory / "source.opus"
        path.write_bytes(b"compressed audio")
        return {"canonical_url": url, "video_id": "-_HK2XpmW9A", "title": "Source title", "path": str(path), "duration": 120.0}

    def fake_video(self, url, directory, **kwargs):
        self.events.append("video")
        directory = Path(directory)
        directory.mkdir()
        path = directory / "source.mkv"
        path.write_bytes(b"original video")
        return {"canonical_url": url, "video_id": "-_HK2XpmW9A", "title": "Source title", "path": str(path)}

    def fake_asr(self, path, directory, **kwargs):
        self.events.append("transcription")
        directory = Path(directory)
        directory.mkdir()
        transcript = copy.deepcopy(self.transcript)
        (directory / "transcript.json").write_text(json.dumps(transcript))
        (directory / "transcript.srt").write_text(transcript_srt(transcript))
        return transcript

    def fake_selection(self, transcript, **kwargs):
        self.events.append("selection")
        if kwargs.get("progress"):
            kwargs["progress"]({"event": "window_completed", "window_index": 1, "window_count": 1,
                                "accepted_count": 1, "cache_hit": False})
        return {"method": "ollama_editorial_ranking", "selection_version": 5, "selected": [copy.deepcopy(self.clip)],
                "metrics": {"request_count": self.select.call_count, "cache_hits": 0}, "candidates": [copy.deepcopy(self.clip)]}

    def fake_captions(self, transcript, start, end, ass_path):
        self.events.append("captions")
        ass_path = Path(ass_path)
        if ass_path.exists():
            raise PipelineError("Caption output already exists")
        ass_path.parent.mkdir(parents=True, exist_ok=True)
        ass_path.write_text("Stable caption style and text independent of output directory")
        srt = ass_path.with_suffix(".srt")
        srt.write_text("1\n00:00:00,000 --> 00:00:20,000\nThe useful answer.\n")
        assets = ass_path.with_name(ass_path.stem + "-assets")
        assets.mkdir()
        (assets / "blank.png").write_bytes(b"mock PNG")
        overlay = assets / "overlay.ffconcat"
        overlay.write_text("ffconcat version 1.0\nfile 'blank.png'\nduration 20\n")
        return {"overlay_path": str(overlay), "ass_path": str(ass_path), "srt_path": str(srt), "cue_count": 1,
                "font_path": str(self.font_path), "timing_basis": "source_word_timestamps"}

    def fake_render(self, job_path, directory):
        self.events.append("render")
        # Exercise the actual producer/renderer contract without running FFmpeg.
        with patch("clip_pipeline.pipeline.probe", return_value=self.media):
            job, source_path, media = load_job(job_path)
        directory = Path(directory)
        directory.mkdir()
        clips = []
        for clip in job["clips"]:
            path = directory / f"{clip['id']}.mp4"
            path.write_bytes(b"rendered clip")
            clips.append({**clip, "path": str(path), "sha256": sha256_file(path), "status": "rendered", "publication_status": "not_published"})
        result = {"status": "rendered", "source_id": job["source"]["id"], "source_path": str(source_path),
                  "original_url": job["source"]["original_url"], "rights": job["source"]["rights"],
                  "reuse_permission_recorded": job["source"]["rights"]["status"] != "unverified",
                  "clips": clips, "manifest_path": str(directory / "manifest.json")}
        Path(result["manifest_path"]).write_text(json.dumps(result))
        return result

    def run_workflow(self, name="run-one", **kwargs):
        options = {"cache_dir": self.cache_root, "transcribe_device": "cpu", "compute_type": "int8",
                   "refine": False, "review_model": None, "burn_captions": False, "normalize_audio": False,
                   "min_seconds": 20, "max_seconds": 60, "max_clips": 1}
        options.update(kwargs)
        return run_pipeline(self.url, self.root / name, **options)

    def test_audio_analysis_precedes_full_video_and_job_contract_handles_hyphen_id(self):
        result = self.run_workflow()
        self.assertEqual(result["status"], "completed")
        self.assertLess(self.events.index("audio"), self.events.index("transcription"))
        self.assertLess(self.events.index("transcription"), self.events.index("selection"))
        self.assertLess(self.events.index("selection"), self.events.index("video"))
        job = json.loads((self.root / "run-one" / "job.json").read_text())
        self.assertEqual(job["source"]["id"], "youtube--_HK2XpmW9A")
        self.assertEqual(job["source"]["video_id"], "-_HK2XpmW9A")
        self.assertEqual(sorted(job["clips"][0]["targets"]), ["instagram", "tiktok", "youtube"])
        self.assertEqual(result["publication_status"], "not_published")
        for entries in result["timings"].values():
            for entry in entries:
                self.assertEqual(entry["status"], "completed")
                self.assertGreaterEqual(entry["elapsed_seconds"], 0)

    def test_new_output_and_changed_clip_count_reuse_audio_asr_and_identical_renders(self):
        self.run_workflow()
        result = self.run_workflow("run-two", max_clips=2)
        self.assertEqual(self.audio.call_count, 1)
        self.assertEqual(self.asr.call_count, 1)
        self.assertEqual(self.video.call_count, 1)
        self.assertEqual(self.select.call_count, 2)
        self.assertEqual(self.render.call_count, 1)
        self.assertTrue(result["timings"]["render"][-1]["cache_hit"])
        self.assertTrue((self.root / "run-two" / "job.json").exists())

    def test_changed_layout_reuses_analysis_but_renders_new_asset(self):
        self.run_workflow(layout="fit")
        self.run_workflow("run-two", layout="blur")
        self.assertEqual(self.audio.call_count, 1)
        self.assertEqual(self.asr.call_count, 1)
        self.assertEqual(self.select.call_count, 1)
        self.assertEqual(self.render.call_count, 2)

    def test_completed_resume_reuses_render_without_caption_collisions(self):
        original = self.run_workflow()
        result = self.run_workflow(resume=True)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.asr.call_count, 1)
        self.assertEqual(self.select.call_count, 1)
        self.assertEqual(self.render.call_count, 1)
        self.assertEqual(result["completed"]["render"]["clips"][0]["sha256"], original["completed"]["render"]["clips"][0]["sha256"])

    def test_selection_failure_does_not_download_video_and_can_resume_cached_asr(self):
        self.select.side_effect = PipelineError("Local model unavailable")
        with self.assertRaisesRegex(PipelineError, "Local model unavailable"):
            self.run_workflow()
        self.video.assert_not_called()
        self.render.assert_not_called()
        report = json.loads((self.root / "run-one" / "run.json").read_text())
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["timings"]["selection"][-1]["status"], "failed")
        self.select.side_effect = self.fake_selection
        result = self.run_workflow(resume=True)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.audio.call_count, 1)
        self.assertEqual(self.asr.call_count, 1)

    def test_corrupt_shared_transcript_is_recomputed_with_audio_still_cached(self):
        report = self.run_workflow()
        Path(report["completed"]["transcription"]["path"]).write_text("corrupt")
        result = self.run_workflow("run-two")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.audio.call_count, 1)
        self.assertEqual(self.asr.call_count, 2)
        self.assertGreaterEqual(result["cache"]["invalid"], 1)

    def test_cached_render_rebinds_current_rights_metadata(self):
        self.run_workflow()
        result = self.run_workflow("run-two", rights_status="permission", rights_evidence="A recorded source agreement")
        self.assertEqual(self.render.call_count, 1)
        rendered = result["completed"]["render"]
        self.assertEqual(rendered["rights"]["status"], "permission")
        self.assertEqual(rendered["rights"]["evidence"], "A recorded source agreement")
        self.assertTrue(rendered["reuse_permission_recorded"])

    def test_public_captions_skip_full_asr_and_preserve_origin(self):
        def captions(url, directory, **kwargs):
            directory = Path(directory)
            directory.mkdir()
            transcript = copy.deepcopy(self.transcript)
            provenance = {"provider": "youtube", "caption_kind": "automatic", "translated": False}
            transcript["provenance"] = provenance
            (directory / "transcript.json").write_text(json.dumps(transcript))
            (directory / "transcript.srt").write_text(transcript_srt(transcript))
            (directory / "raw.json3").write_text("{}")
            return {"available": True, "kind": "automatic", "language": "en", "provenance": provenance,
                "path": str(directory / "transcript.json"), "subtitles_path": str(directory / "transcript.srt"),
                "raw_path": str(directory / "raw.json3")}
        self.youtube_captions.side_effect = captions
        result = self.run_workflow()
        self.asr.assert_not_called()
        self.assertEqual(result["transcript_origin"], "youtube_captions")
        saved = json.loads((self.root / "run-one/transcription/transcript.json").read_text())
        self.assertEqual(saved["provenance"]["caption_kind"], "automatic")
        self.run_workflow("run-two")
        self.assertEqual(self.youtube_captions.call_count, 1)

    def test_explicit_transcript_wins_over_caption_preference(self):
        imported = self.root / "import.json"
        imported.write_text(json.dumps(self.transcript))
        result = self.run_workflow(transcript_path=imported)
        self.youtube_captions.assert_not_called()
        self.asr.assert_not_called()
        self.assertEqual(result["transcript_origin"], "provided_transcript")

    def test_caption_unavailability_records_explicit_asr_fallback(self):
        result = self.run_workflow()
        self.assertEqual(result["transcript_origin"], "local_asr")
        self.assertEqual(result["caption_fallback_reason"], "No public caption track in this fixture")


if __name__ == "__main__":
    unittest.main()
