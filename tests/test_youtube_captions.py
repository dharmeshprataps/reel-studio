import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.youtube_captions import choose_caption_track, fetch_youtube_captions, normalize_json3


class YoutubeCaptionTests(unittest.TestCase):
    def test_manual_cues_do_not_invent_word_alignment(self):
        transcript = normalize_json3({"events": [{"tStartMs": 1000, "dDurationMs": 2000,
            "segs": [{"utf8": "A complete sentence."}]}]}, duration=10, language="en", kind="manual")
        self.assertEqual(transcript["segments"][0]["words"], [])
        self.assertEqual(transcript["segments"][0]["start"], 1)
        self.assertEqual(transcript["provenance"]["segment_timing"], "provider_cues")
        self.assertEqual(transcript["provenance"]["segment_only_cues"], 1)

    def test_rolling_append_duplicates_and_blank_events_are_removed(self):
        transcript = normalize_json3({"events": [
            {"tStartMs": 0, "dDurationMs": 3000, "segs": [{"utf8": "Hello world"}]},
            {"tStartMs": 0, "dDurationMs": 3000, "aAppend": 1, "segs": [{"utf8": "Hello world"}]},
            {"tStartMs": 900, "dDurationMs": 100, "aAppend": 1, "segs": [{"utf8": "\n"}]},
            {"tStartMs": 0, "dDurationMs": 3000, "segs": [{"utf8": "Hello world again"}]},
        ]}, duration=10, language="en", kind="automatic")
        self.assertEqual(transcript["text"], "Hello world again")

    def test_genuine_repetition_is_kept_despite_overlapping_display_windows(self):
        transcript = normalize_json3({"events": [
            {"tStartMs": 0, "dDurationMs": 3000, "segs": [{"utf8": "they are not"}]},
            {"tStartMs": 1000, "dDurationMs": 3000, "segs": [{"utf8": "they are not"}]},
        ]}, duration=10, language="en", kind="automatic")
        self.assertEqual(transcript["text"], "they are not they are not")

    def test_word_redraw_deduplicates_equal_absolute_offsets(self):
        transcript = normalize_json3({"events": [
            {"tStartMs": 0, "dDurationMs": 2000, "segs": [{"utf8": "Hello"}, {"utf8": " world", "tOffsetMs": 500}]},
            {"tStartMs": 0, "dDurationMs": 3000, "aAppend": 1,
             "segs": [{"utf8": "Hello"}, {"utf8": " world", "tOffsetMs": 500}, {"utf8": " again", "tOffsetMs": 1000}]},
        ]}, duration=10, language="en", kind="automatic")
        self.assertEqual(transcript["text"], "Hello world again")

    def test_provider_word_starts_have_estimated_ends(self):
        transcript = normalize_json3({"events": [{"tStartMs": 1000, "dDurationMs": 2000,
            "segs": [{"utf8": "Yes"}, {"utf8": " indeed", "tOffsetMs": 500}]}]},
            duration=10, language="en", kind="automatic")
        words = transcript["segments"][0]["words"]
        self.assertEqual([word["start"] for word in words], [1, 1.5])
        self.assertEqual(words[0]["end"], 1.5)
        self.assertEqual(transcript["provenance"]["word_end_timing"], "estimated_from_next_start")

    def test_manual_match_precedes_original_auto_and_translated_auto_is_rejected(self):
        track = {"ext": "json3", "url": "https://www.youtube.com/api/timedtext?lang=en"}
        info = {"language": "en", "subtitles": {"en": [track]}, "automatic_captions": {"en-orig": [track]}}
        self.assertEqual(choose_caption_track(info)["kind"], "manual")
        del info["subtitles"]
        self.assertEqual(choose_caption_track(info)["track_language"], "en-orig")
        info["automatic_captions"] = {"en": [{**track, "url": track["url"] + "&tlang=en"}]}
        self.assertIsNone(choose_caption_track(info))

    def test_absent_captions_return_explicit_fallback_without_downloading(self):
        with tempfile.TemporaryDirectory() as directory, patch(
            "clip_pipeline.youtube_captions._inspect_info", return_value=("https://www.youtube.com/watch?v=jgQH_kplVsc",
                {"id": "jgQH_kplVsc", "language": "en", "duration": 60, "upload_date": "20261124"})), patch("clip_pipeline.youtube_captions._run_downloader") as run:
            result = fetch_youtube_captions("https://youtu.be/jgQH_kplVsc", Path(directory) / "captions")
        self.assertFalse(result["available"])
        self.assertIn("No matching", result["reason"])
        self.assertEqual(result["source"]["upload_date"], "20261124")
        run.assert_not_called()

    def test_metadata_locale_uses_the_original_language_track(self):
        original = {"ext": "json3", "url": "https://www.youtube.com/api/timedtext?lang=en&kind=asr"}
        translated = {"ext": "json3", "url": original["url"] + "&tlang=hi"}
        result = choose_caption_track({"language": "en-US", "automatic_captions": {
            "en-orig": [original], "hi": [translated]}}, "en-US")
        self.assertEqual(result["track_language"], "en-orig")

    def test_locale_does_not_hide_source_captions_among_dubbed_original_tracks(self):
        track = {"ext": "json3", "url": "https://www.youtube.com/api/timedtext?lang=en&kind=asr"}
        result = choose_caption_track({"language": "en-US", "automatic_captions": {
            "hi-orig": [{**track, "url": track["url"].replace("lang=en", "lang=hi")}],
            "fr-orig": [{**track, "url": track["url"].replace("lang=en", "lang=fr")}],
            "en-orig": [track]}}, "en-US")
        self.assertEqual(result["track_language"], "en-orig")
        self.assertEqual(result["language"], "en")
        self.assertEqual(result["language"], "en")


if __name__ == "__main__":
    unittest.main()
