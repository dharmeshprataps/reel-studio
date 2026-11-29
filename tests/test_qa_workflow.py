import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.pipeline import PipelineError, sha256_file
from clip_pipeline.qa_workflow import _qa_check, revise_qa_reel, run_qa_pipeline
from clip_pipeline.transcription import transcript_srt


class QaWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cache = self.root / "cache"
        self.events = []
        self.url = "https://youtu.be/jgQH_kplVsc"
        self.media = {"duration": 120.0, "width": 1920, "height": 1080, "has_audio": True,
                      "video_codec": "h264", "audio_codecs": ["aac"]}
        self.source = {"canonical_url": "https://www.youtube.com/watch?v=jgQH_kplVsc", "video_id": "jgQH_kplVsc",
                       "duration": 120.0, "title": "Interview", "uploader": "Publisher", "upload_date": "20261124"}
        self.profile = {"schema_version": 1, "name": "test", "speaker_name": "Guest", "show": "Interview",
            "rights": {"status": "unverified", "evidence": "Permission has not been recorded"}, "crop": None,
            "language": "en"}
        self.transcript = {"schema_version": 1, "duration": 120.0, "language": "en", "model": "youtube-captions",
            "provenance": {"provider": "youtube", "caption_kind": "automatic", "word_end_timing": "estimated"},
            "segments": [{"start": 20.0, "end": 40.0, "text": "A complete answer with a qualification.",
                          "words": [{"start": 20.0, "end": 21.0, "word": "A"},
                                    {"start": 21.0, "end": 25.0, "word": "complete"},
                                    {"start": 25.0, "end": 30.0, "word": "answer"},
                                    {"start": 30.0, "end": 33.0, "word": "with"},
                                    {"start": 33.0, "end": 35.0, "word": "a"},
                                    {"start": 35.0, "end": 40.0, "word": "qualification."}]}]}
        self.caption = self.mock("fetch_youtube_captions", side_effect=self.fake_captions)
        self.audio = self.mock("download_youtube_audio", side_effect=self.fake_audio)
        self.video = self.mock("download_youtube", side_effect=self.fake_video)
        self.asr = self.mock("transcribe_audio", side_effect=self.fake_asr)
        self.refine = self.mock("refine_audio_range", side_effect=self.fake_refine)
        self.select = self.mock("select_qa_moments", side_effect=self.fake_selection)
        self.render = self.mock("render_qa_reel", side_effect=self.fake_render)
        self.inspect = self.mock("inspect_youtube", return_value=self.source)
        self.probe = self.mock("probe", return_value=self.media)
        self.check = self.mock("_qa_check", return_value={"full_decode_passed": True, "needs_visual_review": True})
        self.mock("resolve_profile", return_value=("mps", "float16"))

    def mock(self, name, **kwargs):
        patcher = patch("clip_pipeline.qa_workflow." + name, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def write_transcript(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True)
        (directory / "transcript.json").write_text(json.dumps(self.transcript))
        (directory / "transcript.srt").write_text(transcript_srt(self.transcript))
        return self.transcript

    def fake_captions(self, url, directory, **kwargs):
        self.events.append("captions")
        directory = Path(directory)
        self.write_transcript(directory)
        (directory / "raw.json3").write_text("{}")
        return {"available": True, "source": self.source, "kind": "automatic", "language": "en",
            "path": str(directory / "transcript.json"), "subtitles_path": str(directory / "transcript.srt"),
            "raw_path": str(directory / "raw.json3"), "provenance": self.transcript["provenance"]}

    def fake_audio(self, url, directory, **kwargs):
        self.events.append("audio")
        directory = Path(directory)
        directory.mkdir(parents=True)
        path = directory / "audio.opus"
        path.write_bytes(b"compressed audio")
        return {**self.source, "path": str(path)}

    def fake_video(self, url, directory, **kwargs):
        self.events.append("video")
        directory = Path(directory)
        directory.mkdir(parents=True)
        path = directory / "source.mkv"
        path.write_bytes(b"original video")
        return {**self.source, "path": str(path)}

    def fake_asr(self, path, directory, **kwargs):
        self.events.append("whole_asr")
        return self.write_transcript(directory)

    def fake_refine(self, path, directory, **kwargs):
        self.events.append("neighborhood_asr")
        return self.write_transcript(directory)

    def fake_selection(self, transcript, **kwargs):
        self.events.append("selection")
        if kwargs.get("progress"):
            kwargs["progress"]({"event": "window_completed"})
        clip = {"start": 20.0, "end": 40.0, "question": "Can this answer work?", "highlight_phrase": "work",
                "text": "A complete answer with a qualification.", "answer_speaker": "Guest",
                "qualifications": [{"quote": "with a qualification", "retained": True}]}
        return {"selected": [clip], "candidates": [clip], "metrics": {"request_count": 1}}

    def fake_render(self, source, transcript, directory, **kwargs):
        self.events.append("render")
        directory = Path(directory)
        directory.mkdir(parents=True)
        path = directory / "reel.mp4"
        path.write_bytes(b"rendered MP4")
        return {"video_path": str(path), "video_sha256": sha256_file(path),
            "text_layout": {"question": {"layout_version": kwargs["question_layout"], "font_size": 88, "lines": []}}}

    def run_qa(self, name="run-one", **kwargs):
        options = {"profile": self.profile, "cache_dir": self.cache, "refine": False}
        options.update(kwargs)
        return run_qa_pipeline(self.url, self.root / name, **options)

    def test_captions_first_avoids_audio_and_full_asr_and_reuses_cache(self):
        result = self.run_qa()
        self.audio.assert_not_called()
        self.asr.assert_not_called()
        self.refine.assert_not_called()
        self.assertLess(self.events.index("captions"), self.events.index("selection"))
        self.assertLess(self.events.index("selection"), self.events.index("video"))
        self.assertEqual(result["transcript_origin"], "youtube_captions")
        self.assertTrue(result["needs_visual_review"])
        recipe = json.loads(Path(result["clips"][0]["recipe_path"]).read_text())
        self.assertEqual(recipe["question_layout"], "dominant-v1")
        self.assertEqual(recipe["question_layout_resolved"]["layout_version"], "dominant-v1")
        self.assertEqual(result["question_layout"], "dominant-v1")
        self.assertEqual(recipe["credit"], "Publisher · Interview · Published 24 Nov 2026")
        self.assertEqual(recipe["timing_provenance"]["word_end_timing"], "estimated")
        self.run_qa("run-two")
        self.assertEqual(self.caption.call_count, 1)
        self.assertEqual(self.video.call_count, 1)

    def test_discovery_only_saves_candidates_without_acquiring_video(self):
        result = self.run_qa(discover_only=True)
        self.assertEqual(result["status"], "discovered")
        self.assertEqual(result["candidate_count"], 1)
        self.assertEqual(result["clips"], [])
        self.assertTrue((self.root / "run-one/shortlist.json").is_file())
        self.video.assert_not_called()
        self.audio.assert_not_called()
        self.asr.assert_not_called()
        self.render.assert_not_called()

    def test_completed_run_registers_in_configured_library(self):
        from clip_pipeline.library import LibraryStore
        db = self.root / "library.sqlite3"
        result = self.run_qa(library_db=db)
        self.assertNotIn("library_sync_error", result)
        videos = LibraryStore(db).list_videos()
        self.assertEqual(len(videos), 1)
        self.assertEqual(videos[0]["rendered_reel_count"], 1)
        self.assertEqual(videos[0]["candidate_count"], 1)

    def test_missing_captions_falls_back_once_then_reuses_audio_and_asr(self):
        self.caption.side_effect = None
        self.caption.return_value = {"available": False, "reason": "Captions unavailable", "source": self.source}
        first = self.run_qa()
        self.assertEqual(self.events[:3], ["audio", "whole_asr", "selection"])
        self.assertEqual(first["caption_fallback_reason"], "Captions unavailable")
        self.assertEqual(first["transcript_origin"], "local_asr")
        self.run_qa("run-two")
        self.assertEqual(self.audio.call_count, 1)
        self.assertEqual(self.asr.call_count, 1)
        self.assertEqual(self.asr.call_args.kwargs["beam_size"], 1)
        self.assertFalse(self.asr.call_args.kwargs["condition_on_previous_text"])

    def test_exact_mode_skips_discovery_and_preserves_user_boundaries(self):
        result = self.run_qa(start=20.125, end=39.875, question="Does it work?", refine=True)
        self.select.assert_not_called()
        self.asr.assert_not_called()
        self.audio.assert_not_called()
        self.refine.assert_not_called()
        recipe = json.loads(Path(result["clips"][0]["recipe_path"]).read_text())
        self.assertEqual((recipe["start"], recipe["end"]), (20.125, 39.875))

    def test_interrupted_discovery_records_status_and_keeps_completed_captions(self):
        self.select.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_qa()
        report = json.loads((self.root / "run-one/run.json").read_text())
        self.assertEqual(report["status"], "interrupted")
        self.assertTrue((self.root / "run-one/transcription/transcript.json").is_file())
        self.video.assert_not_called()
        self.render.assert_not_called()

    def test_exact_missing_captions_recognizes_only_neighborhood_after_video(self):
        self.caption.side_effect = None
        self.caption.return_value = {"available": False, "reason": "No captions", "source": self.source}
        self.run_qa(start=20, end=40, question="Does it work?")
        self.asr.assert_not_called()
        self.audio.assert_not_called()
        self.select.assert_not_called()
        self.assertLess(self.events.index("video"), self.events.index("neighborhood_asr"))
        self.assertEqual(self.refine.call_args.kwargs["start"], 12)
        self.assertEqual(self.refine.call_args.kwargs["end"], 48)

    def test_explicit_transcript_and_local_source_work_offline(self):
        imported = self.root / "imported"
        self.write_transcript(imported)
        source = self.root / "source.mkv"
        source.write_bytes(b"local video")
        self.run_qa(source_file=source, transcript_path=imported / "transcript.json", start=20, end=40,
                    question="Does it work?")
        self.caption.assert_not_called()
        self.inspect.assert_not_called()
        self.video.assert_not_called()
        self.asr.assert_not_called()

    def test_local_source_keeps_caption_episode_metadata_with_dateless_profile(self):
        source = self.root / "source.mkv"
        source.write_bytes(b"local video")
        result = self.run_qa(source_file=source, start=20, end=40, question="Does it work?")
        recipe = json.loads(Path(result["clips"][0]["recipe_path"]).read_text())
        self.assertIn("Published 24 Nov 2026", recipe["credit"])
        self.assertEqual(result["source"]["title"], "Interview")
        self.assertEqual(result["credit_date_status"], "publication_date")
        self.inspect.assert_not_called()

    def test_unusable_caption_artifact_has_explicit_asr_fallback(self):
        def broken(url, directory, **kwargs):
            result = self.fake_captions(url, directory, **kwargs)
            Path(result["path"]).write_text("[]")
            return result
        self.caption.side_effect = broken
        result = self.run_qa()
        self.assertEqual(result["transcript_origin"], "local_asr")
        self.assertIn("unusable", result["caption_fallback_reason"])
        self.asr.assert_called_once()

    def test_discovery_refines_only_selected_neighborhood_and_records_anchors(self):
        result = self.run_qa(refine=True)
        self.asr.assert_not_called()
        self.refine.assert_called_once()
        self.assertEqual(self.refine.call_args.kwargs["model"], "medium")
        self.assertEqual((self.refine.call_args.kwargs["start"], self.refine.call_args.kwargs["end"]), (12, 48))
        recipe = json.loads(Path(result["clips"][0]["recipe_path"]).read_text())
        self.assertEqual(recipe["boundary_adjustment"]["method"], "proposal_token_anchors_on_refined_source_words")
        self.assertFalse(recipe["endpoint_verified_against_audio"])

    def test_legacy_recipe_revision_performs_zero_ingestion_and_clears_stale_highlight(self):
        source = self.root / "source.mkv"
        source.write_bytes(b"local video")
        self.write_transcript(self.root / "original-transcript")
        recipe = {"schema_version": 1, "template_version": "qa-v2-reference", "video_path": str(source),
            "transcript_path": str(self.root / "original-transcript/transcript.json"), "start": 20, "end": 40,
            "question": "Does this work?", "highlight_phrase": "work", "credit": "Publisher", "speaker_name": "Guest",
            "crop": None, "rights": self.profile["rights"]}
        original = self.root / "recipe.json"
        original.write_text(json.dumps(recipe))
        result = revise_qa_reel(original, self.root / "revision", question="Is this useful?", end=39)
        for call in (self.caption, self.audio, self.video, self.asr, self.refine, self.select, self.inspect):
            call.assert_not_called()
        revised = json.loads(Path(result["clips"][0]["recipe_path"]).read_text())
        self.assertEqual(revised["question_layout"], "legacy-single-v1")
        self.assertEqual(self.render.call_args.kwargs["question_layout"], "legacy-single-v1")
        self.assertIsNone(revised["highlight_phrase"])
        self.assertEqual(revised["end"], 39)
        self.assertEqual(revised["transcript_sha256"], sha256_file(revised["transcript_path"]))

    def test_new_run_profile_and_override_layout_precedence(self):
        self.run_qa("profile-choice", profile={**self.profile, "template_version": "qa-v2-reference",
            "question_layout": "legacy-single-v1"})
        self.assertEqual(self.render.call_args.kwargs["question_layout"], "legacy-single-v1")
        self.run_qa("explicit-choice", profile={**self.profile, "question_layout": "legacy-single-v1"},
            question_layout="dominant-v1")
        self.assertEqual(self.render.call_args.kwargs["question_layout"], "dominant-v1")
        with self.assertRaisesRegex(PipelineError, "Unknown question_layout"):
            self.run_qa("bad-layout", question_layout="future-v99")

    def test_revision_saved_layout_wins_and_explicit_override_migrates_without_ingestion(self):
        source = self.root / "source.mkv"
        source.write_bytes(b"local video")
        self.write_transcript(self.root / "saved-transcript")
        recipe = {"template_version": "qa-v2-reference", "video_path": str(source),
            "transcript_path": str(self.root / "saved-transcript/transcript.json"), "start": 20, "end": 40,
            "question": "Can India cut\nChina out?", "highlight_phrase": "cut China", "credit": "Publisher",
            "profile": {"question_layout": "dominant-v1"}}
        path = self.root / "recipe.json"
        path.write_text(json.dumps(recipe))
        revise_qa_reel(path, self.root / "old-no-field")
        self.assertEqual(self.render.call_args.kwargs["question_layout"], "legacy-single-v1")
        migrated = revise_qa_reel(path, self.root / "migrated", question_layout="dominant-v1")
        saved = json.loads(Path(migrated["clips"][0]["recipe_path"]).read_text())
        self.assertEqual(saved["question_layout"], "dominant-v1")
        self.assertEqual(saved["highlight_phrase"], "cut China")
        self.assertEqual(saved["question_layout_resolved"]["layout_version"], "dominant-v1")
        recipe["question_layout"] = "dominant-v1"
        path.write_text(json.dumps(recipe))
        revise_qa_reel(path, self.root / "saved-choice")
        self.assertEqual(self.render.call_args.kwargs["question_layout"], "dominant-v1")
        recipe["question_layout"] = "unknown-v1"
        path.write_text(json.dumps(recipe))
        with self.assertRaisesRegex(PipelineError, "Unknown question_layout"):
            revise_qa_reel(path, self.root / "bad-choice")
        for call in (self.caption, self.audio, self.video, self.asr, self.refine, self.select, self.inspect):
            call.assert_not_called()

    def test_validation_and_nonoverwrite_are_enforced(self):
        with self.assertRaisesRegex(PipelineError, "together"):
            self.run_qa(start=20, end=40)
        with self.assertRaisesRegex(PipelineError, "outside|after"):
            self.run_qa(start=20, end=200, question="Does it work?")
        self.run_qa("fresh")
        with self.assertRaisesRegex(PipelineError, "fresh"):
            self.run_qa("fresh")
        with self.assertRaisesRegex(PipelineError, "speaker_name"):
            self.run_qa(profile={**self.profile, "speaker_name": ""})


class QaMachineChecksTests(unittest.TestCase):
    def test_full_decode_and_three_real_frame_exports_are_required(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def run(command, **kwargs):
                if "-frames:v" in command:
                    Image.new("RGB", (1080, 1920)).save(command[-1])
                return ""
            media = {"duration": 20.0, "width": 1080, "height": 1920, "has_audio": True,
                     "video_codec": "h264", "audio_codecs": ["aac"]}
            with patch("clip_pipeline.qa_workflow.probe", return_value=media), patch(
                "clip_pipeline.qa_workflow.ffmpeg_executable", return_value="ffmpeg"), patch(
                "clip_pipeline.qa_workflow._run", side_effect=run) as execute:
                result = _qa_check(root / "reel.mp4", root)
            self.assertIn("-xerror", execute.call_args_list[0].args[0])
            self.assertEqual(len(result["sample_frames"]), 3)
            self.assertTrue(Path(result["contact_sheet_path"]).is_file())
            self.assertFalse(result["visual_inspected_by_human"])


if __name__ == "__main__":
    unittest.main()
