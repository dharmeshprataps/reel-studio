import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.cli import main
from clip_pipeline.pipeline import PipelineError, sha256_file
from clip_pipeline.transcription import transcript_srt
from clip_pipeline.workflow import _clip_subtitles, run_legacy_pipeline as run_pipeline


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / "run"
        self.url = "https://youtu.be/pH1uKVhq3yM?si=tracking"
        self.canonical = "https://www.youtube.com/watch?v=pH1uKVhq3yM"
        self.transcript = {
            "schema_version": 1, "duration": 120, "language": "en", "model": "test-asr",
            "segments": [
                {"id": index, "start": index * 10, "end": (index + 1) * 10, "text": text, "words": []}
                for index, text in enumerate(["Intro.", "Context.", "Why does this work?", "Because the details matter.", "Closing."])
            ],
        }
        self.selection = {
            "method": "ollama_editorial_ranking", "model": "test-model",
            "selected": [{"id": "clip-00002-00003", "start": 20, "end": 40,
                          "title": "The detail", "score": 85, "reason": "A question followed by its explanation."}],
        }
        self.download = self.start_patch("download_youtube", side_effect=self.fake_download)
        self.probe = self.start_patch("probe", return_value={"duration": 120, "has_audio": True, "width": 1920, "height": 1080})
        self.transcribe = self.start_patch("transcribe_video", side_effect=self.fake_transcription)
        self.select = self.start_patch("select_clips", return_value=copy.deepcopy(self.selection))
        self.render = self.start_patch("render", side_effect=self.fake_render)

    def start_patch(self, name, **kwargs):
        patcher = patch("clip_pipeline.workflow." + name, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def fake_download(self, url, directory, **kwargs):
        directory = Path(directory)
        directory.mkdir()
        path = directory / "source.mkv"
        path.write_bytes(b"source video bytes")
        return {"path": str(path), "canonical_url": url, "video_id": "pH1uKVhq3yM", "title": "Source"}

    def fake_transcription(self, video_path, directory, **kwargs):
        directory = Path(directory)
        directory.mkdir()
        transcript = copy.deepcopy(self.transcript)
        (directory / "transcript.json").write_text(json.dumps(transcript))
        (directory / "transcript.srt").write_text(transcript_srt(transcript))
        return transcript

    def fake_render(self, job_path, directory):
        job = json.loads(Path(job_path).read_text())
        directory = Path(directory)
        directory.mkdir()
        clips = []
        for clip in job["clips"]:
            path = directory / f"{clip['id']}.mp4"
            path.write_bytes(b"rendered clip")
            clips.append({**clip, "path": str(path), "sha256": sha256_file(path),
                          "status": "rendered", "publication_status": "not_published"})
        summary = {"status": "rendered", "clips": clips, "manifest_path": str(directory / "manifest.json")}
        Path(summary["manifest_path"]).write_text(json.dumps(summary))
        return summary

    def run_workflow(self, **kwargs):
        return run_pipeline(self.url, self.output, min_seconds=20, max_seconds=40, max_clips=1, **kwargs)

    def test_source_provenance_unverified_reuse_and_clip_relative_subtitles(self):
        report = self.run_workflow()
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["publication_status"], "not_published")
        self.assertFalse(report["reuse_permission_recorded"])
        self.assertEqual(report["config"]["url"], self.canonical)
        job = json.loads((self.output / "job.json").read_text())
        self.assertEqual(job["source"]["original_url"], self.canonical)
        self.assertEqual(job["source"]["rights"]["status"], "unverified")
        self.assertIn("not been recorded", job["source"]["rights"]["evidence"])
        self.assertEqual(job["source"]["path"], report["completed"]["source"]["path"])
        clip = report["completed"]["render"]["clips"][0]
        subtitles = Path(clip["subtitles_path"]).read_text()
        self.assertIn("00:00:00,000 --> 00:00:10,000", subtitles)
        self.assertIn("00:00:10,000 --> 00:00:20,000", subtitles)
        self.assertIn("Why does this work?", subtitles)
        self.assertNotIn("Intro.", subtitles)
        self.assertNotIn("Closing.", subtitles)
        self.assertEqual(clip["publication_status"], "not_published")

    def test_selection_failure_is_saved_without_fallback_and_resume_reuses_expensive_stages(self):
        self.select.side_effect = PipelineError("Local Ollama unavailable. No fallback was used.")
        with self.assertRaises(PipelineError):
            self.run_workflow()
        failed = json.loads((self.output / "run.json").read_text())
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["stage"], "selection")
        self.assertIn("No fallback", failed["error"])
        self.assertEqual(set(failed["completed"]), {"source", "transcription"})
        self.render.assert_not_called()
        self.assertFalse((self.output / "job.json").exists())
        self.assertEqual(self.select.call_count, 1)
        self.assertEqual(self.select.call_args.kwargs["provider"], "ollama")

        self.select.side_effect = None
        resumed = self.run_workflow(resume=True)
        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(self.transcribe.call_count, 1)
        self.assertEqual(self.select.call_count, 2)
        self.assertEqual(self.render.call_count, 1)

    def test_completed_resume_reuses_every_stage(self):
        first = self.run_workflow()
        second = self.run_workflow(resume=True)
        self.assertEqual(second["completed"], first["completed"])
        for stage in [self.download, self.transcribe, self.select, self.render]:
            self.assertEqual(stage.call_count, 1)

    def test_failed_transcription_preserves_partial_files_and_resumes_without_download(self):
        def interrupted(source, directory, **kwargs):
            directory = Path(directory)
            directory.mkdir()
            (directory / "audio.wav").write_bytes(b"retained audio")
            raise PipelineError("Recognition interrupted")
        self.transcribe.side_effect = interrupted
        with self.assertRaisesRegex(PipelineError, "Recognition interrupted"):
            self.run_workflow()
        saved = json.loads((self.output / "run.json").read_text())
        self.assertEqual(saved["stage"], "transcription")
        self.assertEqual(set(saved["completed"]), {"source"})
        self.select.assert_not_called()
        self.render.assert_not_called()

        self.transcribe.side_effect = self.fake_transcription
        report = self.run_workflow(resume=True)
        self.assertEqual(report["status"], "completed")
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(self.transcribe.call_count, 2)
        self.assertEqual((self.output / "transcription" / "audio.wav").read_bytes(), b"retained audio")
        self.assertEqual(Path(report["completed"]["transcription"]["path"]).parent.name, "transcription-2")

    def test_resume_rejects_changed_source_transcript_selection_and_clip(self):
        report = self.run_workflow()
        artifacts = [report["completed"][name]["path"] for name in ["source", "transcription", "selection"]]
        artifacts.append(report["completed"]["render"]["clips"][0]["path"])
        for name in artifacts:
            with self.subTest(path=name):
                path = Path(name)
                previous = path.read_bytes()
                path.write_bytes(previous + b"changed")
                try:
                    with self.assertRaisesRegex(PipelineError, "missing or changed"):
                        self.run_workflow(resume=True)
                    saved = json.loads((self.output / "run.json").read_text())
                    self.assertEqual(saved["status"], "failed")
                finally:
                    path.write_bytes(previous)
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(self.transcribe.call_count, 1)
        self.assertEqual(self.render.call_count, 1)

    def test_resume_rejects_changed_clip_subtitles(self):
        report = self.run_workflow()
        subtitles = Path(report["completed"]["render"]["clips"][0]["subtitles_path"])
        subtitles.write_text("Changed captions")
        with self.assertRaisesRegex(PipelineError, "missing or changed"):
            self.run_workflow(resume=True)

    def test_empty_selection_does_not_render(self):
        self.select.return_value = {"method": "ollama_editorial_ranking", "selected": []}
        with self.assertRaisesRegex(PipelineError, "No suitable clip candidates"):
            self.run_workflow()
        self.render.assert_not_called()
        saved = json.loads((self.output / "run.json").read_text())
        self.assertEqual(saved["stage"], "selection")
        self.assertEqual(saved["status"], "failed")

    def test_cli_propagates_requested_provider_and_resume(self):
        with patch("clip_pipeline.workflow.run_pipeline", return_value={"status": "completed"}) as run:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = main(["run", self.url, "--output-dir", str(self.output), "--selector", "heuristic", "--resume"])
        self.assertEqual(code, 0)
        self.assertEqual(run.call_args.args, (self.url, str(self.output)))
        self.assertEqual(run.call_args.kwargs["selector"], "heuristic")
        self.assertTrue(run.call_args.kwargs["resume"])
        self.assertEqual(run.call_args.kwargs["rights_status"], "unverified")

    def test_partial_segment_subtitles_use_only_words_inside_clip(self):
        transcript = {"segments": [{"start": 0, "end": 10, "text": "Before. Selected. After.", "words": [
            {"start": 0, "end": 1, "word": " Before."},
            {"start": 4, "end": 6, "word": " Selected."},
            {"start": 9, "end": 10, "word": " After."},
        ]}]}
        subtitles = _clip_subtitles(transcript, 3, 7)
        self.assertIn("Selected.", subtitles)
        self.assertNotIn("Before.", subtitles)
        self.assertNotIn("After.", subtitles)
        self.assertIn("00:00:01,000 --> 00:00:03,000", subtitles)


if __name__ == "__main__":
    unittest.main()
