import json
import tempfile
import unittest
from pathlib import Path

from clip_pipeline.captions import build_clip_cues, write_clip_captions
from clip_pipeline.pipeline import PipelineError


class CaptionTests(unittest.TestCase):
    def test_instantaneous_final_word_is_displayed_instead_of_lost(self):
        words = [{"word":w,"start":i*.2,"end":(i+1)*.2} for i,w in enumerate("This matters much less to the".split())]
        words.append({"word":"Punjab.","start":1.2,"end":1.2})
        cues, basis = build_clip_cues({"segments":[{"start":0,"end":2,"text":"", "words":words}]},0,2)
        self.assertIn("Punjab.", " ".join(c["text"] for c in cues))
        self.assertIn("estimated_instant_tail",basis)
        self.assertTrue(all(c["end"]>c["start"] for c in cues))
        self.assertTrue(all(c["word_count"]<=6 for c in cues))

    def transcript(self):
        words = [{"start": 100 + i * 0.4, "end": 100 + (i + 1) * 0.4, "word": word}
                 for i, word in enumerate(["Before", "Here", "are", "several", "readable", "caption", "words.", "Next", "sentence.", "After"])]
        return {"segments": [{"start": 100, "end": 104, "text": " ".join(w["word"] for w in words), "words": words}]}

    def test_rebases_real_words_and_excludes_outside_clip(self):
        cues, basis = build_clip_cues(self.transcript(), 100.4, 103.6)
        text = " ".join(c["text"] for c in cues)
        self.assertNotIn("Before", text)
        self.assertNotIn("After", text)
        self.assertIn("Here", text)
        self.assertEqual(basis, "source_word_timestamps")
        self.assertEqual(cues[0]["start"], 0)
        self.assertTrue(all(0 <= c["start"] < c["end"] <= 3.2 + 1e-9 for c in cues))

    def test_caption_grouping_limits_reading_blocks(self):
        cues, _ = build_clip_cues(self.transcript(), 100, 104)
        self.assertTrue(all(c["word_count"] <= 6 for c in cues))
        self.assertTrue(all(c["text"].count("\n") <= 1 for c in cues))
        self.assertTrue(all(c["end"] - c["start"] <= 2.5 for c in cues))

    def test_segment_only_timing_is_explicitly_estimated(self):
        cues, basis = build_clip_cues({"segments": [{"start": 0, "end": 6, "text": "One two three four five six seven eight."}]}, 0, 6)
        self.assertEqual(basis, "estimated_from_segments")
        self.assertEqual(sum(c["word_count"] for c in cues), 8)

    def test_invalid_ranges_and_word_times_fail(self):
        for start, end in [(1, 1), (-1, 4), (float("nan"), 2)]:
            with self.subTest(start=start, end=end), self.assertRaises(PipelineError):
                build_clip_cues(self.transcript(), start, end)
        bad = {"segments": [{"start": 0, "end": 2, "words": [{"start": 1, "end": 0, "word": "bad"}]}]}
        with self.assertRaises(PipelineError):
            build_clip_cues(bad, 0, 2)

    def test_writes_safe_png_timeline_sidecars_and_no_overwrites(self):
        from PIL import Image
        with tempfile.TemporaryDirectory(prefix="caption test '") as temp:
            ass = Path(temp) / "caption.ass"
            result = write_clip_captions(self.transcript(), 99, 104, ass)
            self.assertTrue(Path(result["srt_path"]).is_file())
            timeline = Path(result["overlay_path"])
            self.assertTrue(timeline.read_text().startswith("ffconcat version 1.0\nfile 'blank.png'\nduration 1.000000"))
            cues = json.loads((timeline.parent / "cues.json").read_text())["cues"]
            with Image.open(timeline.parent / "blank.png") as image:
                self.assertEqual(image.size, (1080, 1920))
                self.assertIsNone(image.getchannel("A").getbbox())
            with Image.open(timeline.parent / "cue-0000.png") as image:
                self.assertIsNotNone(image.getchannel("A").getbbox())
            before = ass.read_bytes()
            with self.assertRaises(PipelineError):
                write_clip_captions(self.transcript(), 99, 104, ass)
            self.assertEqual(ass.read_bytes(), before)
            self.assertGreater(len(cues), 1)

    def test_ass_presentation_controls_are_escaped(self):
        transcript = {"segments": [{"start": 0, "end": 1, "text": r"{\an8} Hello."}]}
        with tempfile.TemporaryDirectory() as temp:
            result = write_clip_captions(transcript, 0, 1, Path(temp) / "caption.ass")
            text = Path(result["ass_path"]).read_text()
            event = next(line for line in text.splitlines() if line.startswith("Dialogue:"))
            self.assertIn(r"\{\\an8\}", event)


if __name__ == "__main__":
    unittest.main()
