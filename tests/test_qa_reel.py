import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

from clip_pipeline.captions import FONT_PATHS, write_clip_captions
from clip_pipeline.pipeline import PipelineError
from clip_pipeline.qa_reel import _correct_transcript, _crop_filter, _crop_pixels, _decorate_captions, _text_layout, render_qa_reel


class QAReelTests(unittest.TestCase):
    def test_normalized_crop_stays_even_and_inside_source(self):
        result = _crop_pixels({"x": .45, "y": .1, "width": .5, "height": .8}, 1920, 1080)
        self.assertEqual(result, {"x": 864, "y": 108, "width": 960, "height": 864})
        for crop in ({"x": 0, "y": 0, "width": 1.1, "height": 1}, {"x": float("nan"), "y": 0, "width": 1, "height": 1}, {"x": 0, "y": 0, "width": .0001, "height": 1}):
            with self.subTest(crop=crop), self.assertRaises(PipelineError):
                _crop_pixels(crop, 1920, 1080)

    def test_long_unicode_question_fits_without_truncation(self):
        draw = ImageDraw.Draw(Image.new("RGBA", (1080, 1920)))
        text = "क्या यह बदलाव पूरी दुनिया को बदल सकता है?"
        wrapped, _, bounds = _text_layout(draw, text, next(p for p in FONT_PATHS if p.is_file()), (920, 250), max_size=80, min_size=42)
        self.assertEqual(" ".join(wrapped.split()), text)
        self.assertLessEqual(bounds[2] - bounds[0], 924)
        self.assertLessEqual(bounds[3] - bounds[1], 250)

    def test_question_and_credit_persist_on_blank_and_caption_frames(self):
        with tempfile.TemporaryDirectory() as temp:
            captions = write_clip_captions({"segments": [{"start": 1, "end": 2, "text": "The complete answer."}]}, 0, 3, Path(temp) / "caption.ass")
            layouts = _decorate_captions(captions, "Can this really happen?", "Show / Publisher · 20 Nov 2026")
            assets = Path(captions["overlay_path"]).parent
            with Image.open(assets / "blank.png") as blank, Image.open(assets / "cue-0000.png") as cue:
                for box in ((0, 0, 1080, 366), (0, 1670, 1080, 1920)):
                    self.assertIsNone(ImageChops.difference(blank.crop(box), cue.crop(box)).getbbox())
                    self.assertIsNotNone(blank.crop(box).getchannel("A").getbbox())
            self.assertLessEqual(layouts["question"]["bounds"][3], 325)
            self.assertGreaterEqual(layouts["credit"]["bounds"][1], 1688)

    def test_correction_preserves_source_timing_and_input(self):
        original = {"segments": [{"start": 3, "end": 4, "words": [{"start": 3, "end": 4, "word": "wrong"}]}]}
        corrected = _correct_transcript(original, {"wrong": "correct"})
        self.assertEqual(corrected["segments"][0]["words"][0], {"start": 3, "end": 4, "word": "correct"})
        self.assertEqual(original["segments"][0]["words"][0]["word"], "wrong")

    def test_existing_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source.mp4"
            source.touch()
            output = Path(temp) / "finished"
            output.mkdir()
            sentinel = output / "reel.mp4"
            sentinel.write_bytes(b"keep this")
            with patch("clip_pipeline.qa_reel.probe", return_value={"duration": 10, "width": 1920, "height": 1080}), self.assertRaisesRegex(PipelineError, "already exists"):
                render_qa_reel(source, {}, output, start=1, end=3, question="Why?", credit="A show")
            self.assertEqual(sentinel.read_bytes(), b"keep this")

    def test_crop_schedule_uses_absolute_source_clock_and_fixed_size(self):
        crop = {"x": .2, "y": 0, "width": .4, "height": .8}
        schedule = [{"start": 5, "x": .1, "y": .1}, {"start": 12, "x": .5, "y": .2}, {"start": 30, "x": .2, "y": 0}]
        graph, pixels, timeline = _crop_filter(crop, 1000, 1000, 10, 20, schedule, 40)
        self.assertEqual(pixels, {"x": 100, "y": 100, "width": 400, "height": 800})
        self.assertIn("gte(t+10.000000000,12.000000000)", graph)
        self.assertIn(",500,100)", graph)
        self.assertEqual(len(timeline["transitions_inside_cut"]), 1)
        self.assertEqual(timeline["clock"], "absolute_source_seconds")
        self.assertEqual(schedule[0]["x"], .1)
        static, _, meta = _crop_filter(crop, 1000, 1000, 10, 20)
        self.assertEqual(static, "crop=400:800:200:0")
        self.assertIsNone(meta)

    def test_invalid_crop_schedules_reject_times_positions_and_expressions(self):
        crop = {"x": 0, "y": 0, "width": .5, "height": .8}
        for schedule in ({}, [{"start": 2, "x": .1, "y": 0}, {"start": 1, "x": .1, "y": 0}],
            [{"start": 1, "x": .1, "y": 0}, {"start": 1, "x": .2, "y": 0}],
            [{"start": -1, "x": .1, "y": 0}], [{"start": 101, "x": .1, "y": 0}],
            [{"start": 1, "x": .6, "y": 0}], [{"start": 1, "x": .1, "y": .3}],
            [{"start": 1, "x": "if(t,0,1)", "y": 0}], [{"start": 1, "x": float("nan"), "y": 0}],
            [{"start": 1, "x": .1, "y": 0, "width": .2}]):
            with self.subTest(schedule=schedule), self.assertRaises(PipelineError):
                _crop_filter(crop, 1000, 1000, 10, 20, schedule, 100)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is needed for dynamic crop graph verification")
    def test_ffmpeg_crop_schedule_switches_panels_at_the_actual_source_time(self):
        graph, _, _ = _crop_filter({"x": 0, "y": 0, "width": .5, "height": 1}, 128, 64, 10, 11,
            [{"start": 0, "x": 0, "y": 0}, {"start": 10.5, "x": .5, "y": 0}], 20)
        data = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin",
            "-f", "lavfi", "-i", "color=red:s=64x64:d=1:r=4", "-f", "lavfi", "-i", "color=blue:s=64x64:d=1:r=4",
            "-filter_complex", f"[0:v][1:v]hstack[src];[src]{graph}[out]", "-map", "[out]", "-frames:v", "4",
            "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], timeout=15)
        size = 64 * 64 * 3
        self.assertEqual(len(data), 4 * size)
        self.assertGreater(data[0], 200)
        self.assertLess(data[2], 20)
        self.assertLess(data[2 * size], 20)
        self.assertGreater(data[2 * size + 2], 200)

    def test_camera_only_revision_preserves_schedule_in_recipe_without_models(self):
        from clip_pipeline.qa_workflow import revise_qa_reel
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.mp4"
            source.write_bytes(b"source")
            transcript = root / "transcript.json"
            transcript.write_text(json.dumps({"duration": 10, "language": "en", "segments": [
                {"start": 1, "end": 3, "text": "A complete answer.", "words": []}]}))
            recipe = root / "recipe.json"
            recipe.write_text(json.dumps({"template_version": "qa-v2-reference", "video_path": str(source),
                "transcript_path": str(transcript), "start": 1, "end": 3, "question": "Why?", "credit": "A show",
                "crop": {"x": 0, "y": 0, "width": .5, "height": 1}}))
            schedule = [{"start": 0, "x": 0, "y": 0}, {"start": 2, "x": .5, "y": 0}]
            with patch("clip_pipeline.qa_workflow.probe", return_value={"duration": 10, "width": 128, "height": 64}), \
                 patch("clip_pipeline.qa_workflow._render_one", return_value={"video_path": "new.mp4"}) as render, \
                 patch("clip_pipeline.qa_workflow._speech", side_effect=AssertionError("No recognition for camera revision")), \
                 patch("clip_pipeline.qa_workflow.select_qa_moments", side_effect=AssertionError("No selection for camera revision")):
                revise_qa_reel(recipe, root / "revision", crop_schedule=schedule)
                saved = render.call_args.args[3]
                self.assertEqual(saved["crop_schedule"], schedule)
                self.assertEqual(saved["profile"]["crop_schedule"], schedule)
                self.assertEqual((saved["start"], saved["end"]), (1, 3))


if __name__ == "__main__":
    unittest.main()
