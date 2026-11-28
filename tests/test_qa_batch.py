import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.pipeline import PipelineError
from clip_pipeline.qa_batch import _boundaries, render_reviewed_batch


def recognized(offset=0):
    words = [{"word": text, "start": start + offset, "end": end + offset} for text, start, end in (
        ("We", 10.2, 10.4), ("can't", 10.4, 10.8), ("ignore", 10.8, 11.2), ("this.", 11.2, 11.5),
        ("It's", 28.0, 28.4), ("very", 28.4, 28.7), ("important.", 28.7, 29.2))]
    return {"schema_version": 1, "language": "en", "duration": 100, "model": "medium",
            "segments": [{"start": words[0]["start"], "end": words[-1]["end"],
                          "text": "We can't ignore this. It's very important.", "words": words}]}


class ReviewedBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.video = self.root / "source.mkv"
        self.video.write_bytes(b"local source")
        self.transcript = self.root / "transcript.json"
        self.transcript.write_text(json.dumps({"schema_version": 1, "duration": 100, "language": "en",
            "model": "youtube-captions", "provenance": {"provider": "youtube"}, "segments": [{
                "start": 10, "end": 29.4, "text": "We cannot ignore this. It is very important.", "words": []}]}))
        self.profile = self.root / "profile.json"
        self.profile.write_text(json.dumps({"speaker_name": "Guest", "language": "en", "crop": None}))
        self.candidate = {"id": "first", "video_id": "jgQH_kplVsc", "question": "Can we ignore this?",
            "start": 10, "end": 29, "opening_quote": "We cannot ignore this.", "closing_quote": "It is very important.",
            "essential_qualifications": ["Keep the final explanation"], "priority": 1}
        self.manifest = {"schema_version": 1, "sources": {"jgQH_kplVsc": {
            "url": "https://youtu.be/jgQH_kplVsc", "video_path": str(self.video),
            "transcript_path": str(self.transcript), "profile_path": str(self.profile)}}, "clips": [self.candidate]}
        self.manifest_path = self.root / "batch-manifest.json"
        self.write_manifest()
        self.output = self.root / "batch-output"
        self.speech = self.start_patch("_speech", return_value=(recognized(), {"path": "cached-recognition.json"}))
        self.render = self.start_patch("run_qa_pipeline", side_effect=self.fake_render)
        self.probe = self.start_patch("probe", return_value={"duration": 100, "width": 1920, "height": 1080, "has_audio": True})
        self.registry = self.start_patch("LibraryStore")
        self.registry.return_value.import_recipe.return_value = {"video_id": 1, "reel_id": 1, "created_version": False}

    def start_patch(self, name, **kwargs):
        patcher = patch("clip_pipeline.qa_batch." + name, **kwargs)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def write_manifest(self):
        self.manifest_path.write_text(json.dumps(self.manifest))

    def fake_render(self, url, directory, **kwargs):
        clip = Path(directory) / "clips" / "qa-001"
        clip.mkdir(parents=True)
        (clip / "reel.mp4").write_bytes(b"rendered " + str(kwargs["start"]).encode())
        (clip / "recipe.json").write_text(json.dumps({"source_url": url, "start": kwargs["start"],
            "end": kwargs["end"], "question": kwargs["question"], "profile": kwargs["profile"]}))
        return {"status": "completed", "clips": [{"video_path": str(clip / "reel.mp4"),
            "recipe_path": str(clip / "recipe.json")}], "library": {"video_id": 1, "reel_ids": [1]}}

    def test_local_medium_verification_keeps_captions_and_uses_public_registry_hook(self):
        report = render_reviewed_batch(self.manifest_path, self.output)
        self.assertEqual(report["counts"], {"rendered": 1, "held": 0, "failed": 0})
        kwargs = self.speech.call_args.kwargs
        self.assertEqual((kwargs["start"], kwargs["end"], kwargs["model"]), (2, 37, "medium"))
        self.assertIsNotNone(kwargs["start"])
        render_options = self.render.call_args.kwargs
        self.assertEqual(render_options["source_file"], str(self.video))
        self.assertFalse(render_options["refine"])
        self.assertEqual(render_options["library_db"], "data/reel-library.sqlite3")
        self.assertEqual(render_options["max_clips"], 1)
        saved = json.loads(Path(render_options["transcript_path"]).read_text())
        self.assertIn("We cannot ignore this.", saved["segments"][0]["text"])
        recipe = json.loads(Path(report["clips"][0]["recipe_path"]).read_text())
        self.assertEqual(recipe["reviewed_candidate"]["essential_qualifications"], ["Keep the final explanation"])
        self.assertFalse(recipe["endpoint_verified_against_audio"])
        self.assertEqual(report["clips"][0]["library"]["reel_ids"], [1])
        self.registry.return_value.import_recipe.assert_called_once_with(Path(report["clips"][0]["recipe_path"]))

    def test_contractions_use_actual_word_positions_and_padding_avoids_neighbors(self):
        data = recognized()
        data["segments"][0]["words"] += [{"word": "previous", "start": 9.95, "end": 10.15},
                                          {"word": "following", "start": 29.25, "end": 29.7}]
        bounds, evidence = _boundaries(self.candidate, data, 75)
        self.assertEqual(evidence["start_anchor"]["value"], 10.2)
        self.assertIn("canonical", evidence["start_anchor"]["method"])
        self.assertEqual(bounds, (10.15, 29.25))
        exact = {**self.candidate, "preserve_exact_range": True}
        self.assertEqual(_boundaries(exact, data, 75)[0], (10, 29))

    def test_missing_anchor_holds_and_does_not_render(self):
        unknown = recognized()
        unknown["segments"][0]["words"] = [{"word": "unrelated", "start": 11, "end": 12}]
        self.speech.return_value = unknown, {}
        report = render_reviewed_batch(self.manifest_path, self.output)
        self.assertEqual(report["counts"]["held"], 1)
        self.assertIn("anchor", report["clips"][0]["reason"])
        self.render.assert_not_called()

    def test_reviewed_asr_variant_changes_timing_anchor_without_replacing_captions(self):
        # A recognition inflection can differ from usable source captions.
        data = recognized()
        data['segments'][0]['words'][-1]['word'] = 'essential.'
        self.speech.return_value = data, {}
        self.candidate['asr_closing_quote'] = "It's very essential."
        self.write_manifest()
        report = render_reviewed_batch(self.manifest_path, self.output, library_db=None)
        self.assertEqual(report['counts']['rendered'], 1)
        saved = json.loads(Path(report['clips'][0]['aligned_transcript_path']).read_text())
        self.assertIn('very important.', saved['segments'][0]['text'])
        self.assertNotIn('essential', saved['segments'][0]['text'])
        self.assertEqual(report['clips'][0]['boundary_verification']['end_anchor']['value'], 29.2)

    def test_coarse_asr_sources_use_medium_text_not_garbled_coarse_caption_text(self):
        coarse = json.loads(self.transcript.read_text())
        coarse.update(model="small", provenance={})
        coarse["segments"][0]["text"] = "Garbled coarse recognition."
        self.transcript.write_text(json.dumps(coarse))
        with patch("clip_pipeline.qa_batch.align_caption_text") as align:
            report = render_reviewed_batch(self.manifest_path, self.output, library_db=None)
        align.assert_not_called()
        saved = json.loads(Path(report["clips"][0]["aligned_transcript_path"]).read_text())
        self.assertIn("can't", saved["segments"][0]["text"])
        self.assertEqual(report["clips"][0]["subtitle_origin"], "selected_neighborhood_medium_asr")
        self.assertIsNone(self.render.call_args.kwargs["library_db"])
        self.registry.assert_not_called()

    def test_resume_checks_output_and_recipe_hash_then_uses_fresh_retry_directory(self):
        first = render_reviewed_batch(self.manifest_path, self.output)
        old_path = Path(first["clips"][0]["video_path"])
        render_reviewed_batch(self.manifest_path, self.output, resume=True)
        self.assertEqual(self.speech.call_count, 1)
        self.assertEqual(self.render.call_count, 1)
        old_path.write_bytes(b"changed")
        again = render_reviewed_batch(self.manifest_path, self.output, resume=True)
        self.assertEqual(self.render.call_count, 2)
        self.assertIn("first-02", again["clips"][0]["video_path"])
        self.assertEqual(old_path.read_bytes(), b"changed")

    def test_resume_allows_appended_jobs_but_rejects_changed_completed_job(self):
        render_reviewed_batch(self.manifest_path, self.output)
        self.manifest["clips"].append({**self.candidate, "id": "second", "start": 40, "end": 59})
        self.write_manifest()
        transcript = json.loads(self.transcript.read_text())
        transcript["segments"].append({"start": 40, "end": 59.4, "text": "We cannot ignore this. It is very important.", "words": []})
        self.transcript.write_text(json.dumps(transcript))
        self.speech.return_value = recognized(30), {}
        report = render_reviewed_batch(self.manifest_path, self.output, resume=True)
        self.assertEqual(report["counts"]["rendered"], 2)
        self.assertEqual(self.speech.call_count, 2)
        self.manifest["clips"][0]["question"] = "Changed question?"
        self.write_manifest()
        with self.assertRaisesRegex(PipelineError, "Completed batch job changed"):
            render_reviewed_batch(self.manifest_path, self.output, resume=True)

    def test_bad_interval_fails_one_job_held_editorial_job_skips_speech(self):
        self.manifest["clips"] = [{**self.candidate, "end": 101}, {**self.candidate, "id": "held", "editorial_status": "held"}]
        self.write_manifest()
        report = render_reviewed_batch(self.manifest_path, self.output)
        self.assertEqual(report["counts"], {"rendered": 0, "held": 1, "failed": 1})
        self.speech.assert_not_called()
        self.render.assert_not_called()
        self.assertEqual(json.loads((self.output / "batch.json").read_text())["status"], "partial")

    def test_one_word_no_requires_unique_nearby_source_word(self):
        data = recognized()
        data["segments"][0]["words"].insert(0, {"word": "No.", "start": 10.05, "end": 10.18})
        candidate = {**self.candidate, "opening_quote": "No.", "allow_short_opening": True}
        bounds, evidence = _boundaries(candidate, data, 75)
        self.assertIsNotNone(bounds)
        self.assertEqual(evidence["start_anchor"]["value"], 10.05)
        data["segments"][0]["words"].insert(0, {"word": "No", "start": 9.7, "end": 9.9})
        self.assertIsNone(_boundaries(candidate, data, 75)[0])

    def test_resume_records_running_and_current_manifest_before_recognition(self):
        render_reviewed_batch(self.manifest_path, self.output)
        self.manifest["clips"].append({**self.candidate, "id": "second"})
        new_manifest = self.root / "production-manifest.json"
        new_manifest.write_text(json.dumps(self.manifest))
        def check_checkpoint(*args, **kwargs):
            saved = json.loads((self.output / "batch.json").read_text())
            self.assertEqual(saved["status"], "running")
            self.assertEqual(saved["manifest_path"], str(new_manifest))
            return recognized(), {}
        self.speech.side_effect = check_checkpoint
        report = render_reviewed_batch(new_manifest, self.output, resume=True)
        self.assertEqual(report["counts"]["rendered"], 2)


if __name__ == "__main__":
    unittest.main()
