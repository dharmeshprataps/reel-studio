"""CLI routing checks for the focused Q&A workflow; no network or ASR calls."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.cli import main
from clip_pipeline.pipeline import PipelineError


class QACommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.url = "https://www.youtube.com/watch?v=jgQH_kplVsc"
        self.output = self.root / "new-reel"
        self.profile = {
            "schema_version": 1,
            "name": "sushant-faultline",
            "speaker_name": "Sushant Sareen",
            "template_version": "qa-v2-reference",
            "crop": {"x": .32, "y": .02, "width": .484, "height": .98},
            "show": "Faultline",
            "publisher": "Times Axis",
            "publication_date": "2026-11-24",
            "rights": {"status": "unverified", "evidence": "Permission not recorded"},
        }
        self.profile_path = self.root / "profile.json"
        self.profile_path.write_text(json.dumps(self.profile), encoding="utf-8")
        self.recipe = self.root / "recipe.json"
        # Revision delegates recipe loading to the workflow implementation.
        self.recipe.write_text("{}", encoding="utf-8")

    def invoke(self, arguments, *, failure=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("clip_pipeline.qa_workflow.run_qa_pipeline", return_value={"status": "completed", "clips": []}) as run, \
             patch("clip_pipeline.qa_workflow.revise_qa_reel", return_value={"status": "rendered"}) as revise, \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            if failure is not None:
                run.side_effect = failure
            try:
                code = main(arguments)
            except SystemExit as exc:
                # argparse may reject malformed option values before dispatch.
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue(), run, revise

    def run_arguments(self, *extra):
        return ["qa", "run", self.url, "--profile", str(self.profile_path),
                "--output-dir", str(self.output), *extra]

    def test_discovery_defaults_to_one_reel_and_passes_loaded_profile(self):
        code, out, err, run, revise = self.invoke(self.run_arguments())
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["status"], "completed")
        run.assert_called_once()
        positional, options = run.call_args
        self.assertEqual(positional[:2], (self.url, str(self.output)))
        self.assertEqual(options["profile"], self.profile)
        self.assertEqual(options["max_clips"], 1)
        self.assertEqual(options["max_seconds"], 60)
        self.assertEqual(options["model"], "qwen3:8b")
        self.assertTrue(options["refine"])
        self.assertIsNone(options["start"])
        self.assertIsNone(options["end"])
        self.assertIsNone(options["question"])
        self.assertIsNone(options["question_layout"])
        self.assertTrue(callable(options["progress"]))
        revise.assert_not_called()

    def test_known_moment_passes_parsed_source_times_and_reuses_inputs(self):
        source = self.root / "source.mp4"
        transcript = self.root / "transcript.json"
        code, _, err, run, _ = self.invoke(self.run_arguments(
            "--source-file", str(source), "--transcript", str(transcript),
            "--start", "00:18:51.73", "--end", "1175.85",
            "--question", "Is Iran China’s new Pakistan?", "--highlight-phrase", "new Pakistan",
            "--question-layout", "legacy-single-v1",
            "--language", "en", "--cache-dir", str(self.root / "cache"), "--no-refine"))
        self.assertEqual(code, 0, err)
        options = run.call_args.kwargs
        self.assertAlmostEqual(options["start"], 1131.73)
        self.assertAlmostEqual(options["end"], 1175.85)
        self.assertEqual(options["question"], "Is Iran China’s new Pakistan?")
        self.assertEqual(options["question_layout"], "legacy-single-v1")
        self.assertEqual(options["highlight_phrase"], "new Pakistan")
        self.assertEqual(options["source_file"], str(source))
        self.assertEqual(options["transcript_path"], str(transcript))
        self.assertEqual(options["language"], "en")
        self.assertEqual(options["cache_dir"], str(self.root / "cache"))
        self.assertFalse(options["refine"])

    def test_speaker_and_crop_options_override_profile(self):
        code, _, err, run, _ = self.invoke(self.run_arguments(
            "--speaker", "Another guest", "--crop", "0.1,0.05,0.7,0.9",
            "--max-clips", "2", "--max-seconds", "75",
            "--llm-model", "chosen-local-model", "--ollama-url", "http://127.0.0.1:11435"))
        self.assertEqual(code, 0, err)
        options = run.call_args.kwargs
        self.assertEqual(options["profile"]["speaker_name"], "Another guest")
        self.assertEqual(options["profile"]["crop"], {"x": .1, "y": .05, "width": .7, "height": .9})
        self.assertEqual(options["max_clips"], 2)
        self.assertEqual(options["max_seconds"], 75)
        self.assertEqual(options["model"], "chosen-local-model")
        self.assertEqual(options["ollama_url"], "http://127.0.0.1:11435")
        self.assertEqual(json.loads(self.profile_path.read_text()), self.profile)

    def test_speaker_can_supply_a_profile_without_a_profile_file(self):
        code, _, err, run, _ = self.invoke([
            "qa", "run", self.url, "--speaker", "Guest", "--output-dir", str(self.output)])
        self.assertEqual(code, 0, err)
        self.assertEqual(run.call_args.kwargs["profile"]["speaker_name"], "Guest")

    def test_revision_routes_only_to_revision_and_passes_requested_changes(self):
        transcript = self.root / "corrected-transcript.json"
        code, out, err, run, revise = self.invoke([
            "qa", "revise", str(self.recipe), "--output-dir", str(self.output),
            "--question", "A revised question?", "--highlight-phrase", "revised",
            "--question-layout", "dominant-v1",
            "--speaker", "Guest", "--credit", "Show · Published 24 Nov 2026",
            "--crop", "0.2,0,0.5,1", "--transcript", str(transcript),
            "--start", "18:51.73", "--end", "19:35.85"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["status"], "rendered")
        run.assert_not_called()
        revise.assert_called_once()
        positional, options = revise.call_args
        self.assertEqual(positional[:2], (str(self.recipe), str(self.output)))
        self.assertEqual(options["question"], "A revised question?")
        self.assertEqual(options["question_layout"], "dominant-v1")
        self.assertEqual(options["highlight_phrase"], "revised")
        self.assertEqual(options["speaker_name"], "Guest")
        self.assertEqual(options["credit"], "Show · Published 24 Nov 2026")
        self.assertEqual(options["crop"], {"x": .2, "y": 0., "width": .5, "height": 1.})
        self.assertEqual(options["transcript_path"], str(transcript))
        self.assertAlmostEqual(options["start"], 1131.73)
        self.assertAlmostEqual(options["end"], 1175.85)

    def test_revision_omitted_layout_preserves_saved_choice_and_unknown_cli_choice_rejects(self):
        code, _, err, _, revise = self.invoke(["qa", "revise", str(self.recipe),
            "--output-dir", str(self.output)])
        self.assertEqual(code, 0, err)
        self.assertIsNone(revise.call_args.kwargs["question_layout"])
        for arguments in (self.run_arguments("--question-layout", "unknown-v1"),
                ["qa", "revise", str(self.recipe), "--output-dir", str(self.output),
                 "--question-layout", "unknown-v1"]):
            code, _, err, run, revise = self.invoke(arguments)
            self.assertNotEqual(code, 0)
            self.assertIn("invalid choice", err)
            run.assert_not_called()
            revise.assert_not_called()

    def test_partial_exact_moment_flags_reject_before_workflow(self):
        for flags in (["--start", "20"], ["--end", "40"], ["--question", "Why?"],
                      ["--start", "20", "--end", "40"],
                      ["--start", "20", "--question", "Why?"]):
            with self.subTest(flags=flags):
                code, _, err, run, revise = self.invoke(self.run_arguments(*flags))
                self.assertNotEqual(code, 0)
                self.assertTrue(err.strip())
                run.assert_not_called()
                revise.assert_not_called()

    def test_reviewed_batch_routes_without_discovery_or_revision(self):
        stdout = io.StringIO()
        with patch("clip_pipeline.qa_batch.render_reviewed_batch", return_value={"status": "completed"}) as batch, \
             patch("clip_pipeline.qa_workflow.run_qa_pipeline") as run, \
             patch("clip_pipeline.qa_workflow.revise_qa_reel") as revise, \
             contextlib.redirect_stdout(stdout):
            code = main(["qa", "batch", "reviewed.json", "--output-dir", str(self.output),
                         "--resume", "--no-library"])
        self.assertEqual(code, 0)
        batch.assert_called_once()
        self.assertEqual(batch.call_args.args, ("reviewed.json", str(self.output)))
        self.assertTrue(batch.call_args.kwargs["resume"])
        self.assertIsNone(batch.call_args.kwargs["library_db"])
        run.assert_not_called()
        revise.assert_not_called()

    def test_malformed_crop_rejects_before_workflow(self):
        for value in ("0,0,1", "left,0,1,1", "nan,0,.5,1", "0,0,1.1,1", "-0.1,0,.5,1"):
            with self.subTest(crop=value):
                code, _, err, run, revise = self.invoke(self.run_arguments("--crop=" + value))
                self.assertNotEqual(code, 0)
                self.assertTrue(err.strip())
                run.assert_not_called()
                revise.assert_not_called()

    def test_invalid_profile_json_reports_error_without_workflow(self):
        self.profile_path.write_text("{broken", encoding="utf-8")
        code, _, err, run, revise = self.invoke(self.run_arguments())
        self.assertNotEqual(code, 0)
        self.assertEqual(json.loads(err)["status"], "error")
        run.assert_not_called()
        revise.assert_not_called()

    def test_non_object_profile_rejects_without_workflow(self):
        self.profile_path.write_text("[]", encoding="utf-8")
        code, _, err, run, revise = self.invoke(self.run_arguments())
        self.assertNotEqual(code, 0)
        self.assertTrue(err.strip())
        run.assert_not_called()
        revise.assert_not_called()

    def test_workflow_error_is_machine_readable(self):
        code, out, err, run, revise = self.invoke(
            self.run_arguments(), failure=PipelineError("No source-aligned question/answer pair found"))
        self.assertNotEqual(code, 0)
        self.assertEqual(out, "")
        result = json.loads(err)
        self.assertEqual(result["status"], "error")
        self.assertIn("source-aligned", result["error"])
        run.assert_called_once()
        revise.assert_not_called()

    def test_interruption_returns_clear_status_without_traceback(self):
        code, out, err, _, _ = self.invoke(self.run_arguments(), failure=KeyboardInterrupt())
        self.assertEqual(code, 130)
        self.assertEqual(out, "")
        self.assertEqual(json.loads(err)["status"], "interrupted")
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
