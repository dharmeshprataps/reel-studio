import unittest

from clip_pipeline.qa_caption_alignment import align_caption_text


def transcript(text, *, duration=100, start=20, end=40, recognized=False):
    tokens = text.split()
    step = (end - start) / len(tokens)
    return {"schema_version": 1, "duration": duration, "language": "en",
        "provenance": {"provider": "youtube", "caption_kind": "automatic"},
        "segments": [{"start": start, "end": end, "text": text,
            "words": [{"start": start + i * step, "end": start + (i + 1) * step, "word": token}
                      for i, token in enumerate(tokens)] if recognized else []}]}


class QaCaptionAlignmentTests(unittest.TestCase):
    def test_bloody_caption_is_preserved_instead_of_ready_asr(self):
        source = transcript(">> They are not these bloody Pakistanis.")
        recognized = transcript("They are not these ready Pakistanis.", recognized=True)
        result = align_caption_text(source, recognized, start=20, end=40)
        self.assertEqual(result["text"], "They are not these bloody Pakistanis.")
        self.assertNotIn("ready", result["text"])
        words = result["segments"][0]["words"]
        self.assertEqual(words[4]["timing_basis"], "interpolated")
        self.assertEqual(words[3]["end"], recognized["segments"][0]["words"][3]["end"])
        self.assertEqual(result["provenance"]["caption_kind"], "automatic")

    def test_extent_it_caption_tokens_replace_no_recognition_words(self):
        source = transcript("They make alliances to the extent it suits them.")
        recognized = transcript("They make alliances to the extended suits them.", recognized=True)
        result = align_caption_text(source, recognized, start=20, end=40)
        self.assertIn("extent it suits", result["text"])
        self.assertNotIn("extended", result["text"])
        self.assertEqual(result["provenance"]["interpolated_words"], 2)
        self.assertEqual(result["provenance"]["discarded_asr_words"], 1)

    def test_original_qualification_punctuation_and_spelling_survive(self):
        source = transcript("[music] >> Their plan, and partly because of desperation. They are nobody’s lackeys.")
        recognized = transcript("Their plan and because of desperation They are nobodys lackeys", recognized=True)
        result = align_caption_text(source, recognized, start=20, end=40)
        self.assertEqual(result["text"], "Their plan, and partly because of desperation. They are nobody’s lackeys.")
        self.assertIn("partly", result["text"])
        self.assertNotIn("music", result["text"])

    def test_timings_are_monotonic_bounded_and_source_clock_is_preserved(self):
        source = transcript("Before missing words after.")
        recognized = transcript("Before after.", start=24, end=36, recognized=True)
        result = align_caption_text(source, recognized, start=20, end=40)
        self.assertEqual(result["duration"], 100)
        words = result["segments"][0]["words"]
        for first, second in zip(words, words[1:]):
            self.assertLessEqual(first["end"], second["start"])
        self.assertTrue(all(20 <= word["start"] <= word["end"] <= 40 for word in words))

    def test_low_match_coverage_is_flagged_and_asr_foreign_text_is_not_inserted(self):
        source = transcript("The qualification must remain in these captions.")
        recognized = transcript("Completely unrelated recognition output.", recognized=True)
        result = align_caption_text(source, recognized, start=20, end=40)
        self.assertEqual(result["text"], source["segments"][0]["text"])
        self.assertTrue(result["needs_caption_review"])
        self.assertEqual(result["provenance"]["match_coverage"], 0)
        self.assertTrue(all(word["timing_basis"] == "interpolated" for word in result["segments"][0]["words"]))


if __name__ == "__main__":
    unittest.main()
