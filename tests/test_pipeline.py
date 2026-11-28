import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.pipeline import PipelineError, load_job, plan, render


class JobValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "source.mp4").touch()
        self.path = self.root / "job.json"
        self.job = {
            "version": 1,
            "source": {"id": "source-1", "path": "source.mp4", "rights": {"status": "owned", "evidence": "Original recording"}},
            "clips": [{"id": "clip-1", "start": 0, "end": 5, "title": "A clip", "targets": ["youtube"]}],
        }
        self.probe = patch("clip_pipeline.pipeline.probe", return_value={"duration": 10, "width": 640, "height": 360, "has_audio": True})
        self.probe.start()
        self.addCleanup(self.probe.stop)

    def write(self, job=None):
        self.path.write_text(json.dumps(job if job is not None else self.job))
        return self.path

    def test_valid_job_resolves_source_relative_to_job(self):
        _, source, _ = load_job(self.write())
        self.assertEqual(source, (self.root / "source.mp4").resolve())

    def test_invalid_ranges_and_nonfinite_values(self):
        for start, end in [(-1, 2), (2, 2), (3, 2), (0, 11), (float("nan"), 2), (0, float("inf")), (True, 2)]:
            with self.subTest(start=start, end=end):
                job = copy.deepcopy(self.job)
                job["clips"][0].update(start=start, end=end)
                with self.assertRaises(PipelineError):
                    load_job(self.write(job))

    def test_unknown_targets_rejected(self):
        self.job["clips"][0]["targets"] = ["unknown"]
        with self.assertRaises(PipelineError):
            load_job(self.write())

    def test_rights_and_evidence_required(self):
        for rights in [None, {}, {"status": "unknown", "evidence": "url"}, {"status": "owned", "evidence": ""}]:
            with self.subTest(rights=rights):
                job = copy.deepcopy(self.job)
                job["source"]["rights"] = rights
                with self.assertRaises(PipelineError):
                    load_job(self.write(job))

    def test_path_traversal_rejected(self):
        for bad_id in ["../escape", "a/b", "/tmp/escape", "..", "a\\b"]:
            with self.subTest(id=bad_id):
                job = copy.deepcopy(self.job)
                job["clips"][0]["id"] = bad_id
                with self.assertRaises(PipelineError):
                    load_job(self.write(job))
        self.job["source"]["path"] = "../source.mp4"
        with self.assertRaises(PipelineError):
            load_job(self.write())

    def test_existing_output_directory_is_not_modified(self):
        output = self.root / "output"
        output.mkdir()
        sentinel = output / "clip-1.mp4"
        sentinel.write_bytes(b"keep me")
        with patch("clip_pipeline.pipeline._run") as run:
            with self.assertRaises(PipelineError):
                render(self.write(), output)
            run.assert_not_called()
        self.assertEqual(sentinel.read_bytes(), b"keep me")

    def test_duplicate_clip_ids_rejected(self):
        self.job["clips"].append(copy.deepcopy(self.job["clips"][0]))
        with self.assertRaises(PipelineError):
            load_job(self.write())

    def test_render_options_validate_and_preserve_defaults(self):
        self.assertEqual(plan(self.write())["render"]["layout"], "fit")
        for render_options in [{"layout": "unknown"}, {"burn_captions": "yes"}, {"normalize_audio": 1}, {"extra": True}]:
            with self.subTest(options=render_options):
                job = copy.deepcopy(self.job)
                job["render"] = render_options
                with self.assertRaises(PipelineError):
                    load_job(self.write(job))

    def test_burn_captions_requires_a_real_caption_asset(self):
        self.job["render"] = {"burn_captions": True}
        with self.assertRaisesRegex(PipelineError, "requires generated"):
            load_job(self.write())

    def test_arbitrary_concat_paths_are_rejected(self):
        timeline = self.root / "unsafe.ffconcat"
        timeline.write_text("ffconcat version 1.0\nfile 'https://example.com/image.png'\nduration 1\n")
        self.job["clips"][0]["caption_overlay"] = str(timeline)
        self.job["render"] = {"burn_captions": True}
        with self.assertRaisesRegex(PipelineError, "unsupported directives"):
            load_job(self.write())


if __name__ == "__main__":
    unittest.main()
