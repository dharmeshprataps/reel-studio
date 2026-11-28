import unittest

from clip_pipeline.editorial_presentation import build_instagram_presentation, youtube_source_url
from clip_pipeline.library import LibraryError


class EditorialPresentationTests(unittest.TestCase):
    def setUp(self):
        self.digest = "a" * 64
        self.recipe = {"question": "Can speeches replace hard power?", "speaker_name": "Example speaker",
                       "credit": "Example Network · Interview Show · Published 23 Oct 2026",
                       "source_url": "https://youtu.be/cInmJFv1aG0?si=tracking", "publication_date": "20261023"}
        self.record = {"id": "source-moment", "reviewed_context": True, "render_sha256": self.digest,
                       "question": self.recipe["question"], "source_url": "https://www.youtube.com/watch?v=cInmJFv1aG0",
                       "context": "The speaker argues that economic interdependence matters.", "topic": "economic_power",
                       "discussion_prompt": "What evidence would help assess this argument?",
                       "source_evidence": {"source_range": [1235.36, 1261.97], "quote": "deep interdependence"}}
        self.config = {"schema_version": 1, "enabled": True, "account_id": "123456",
                       "series": {"economic_power": "IRG • Economic power explained"}, "clips": [self.record]}

    def build(self, **kwargs):
        return build_instagram_presentation(self.recipe, self.digest, account_id="123456", config=self.config, **kwargs)

    def test_curated_context_keeps_attribution_source_and_discussion_separate(self):
        result = self.build()
        caption = result["caption"]
        self.assertEqual(result["basis"], "curated_source_context")
        self.assertEqual(result["record_id"], "source-moment")
        self.assertIn(self.record["context"], caption)
        self.assertIn("IRG • Economic power explained", caption)
        self.assertIn("Example speaker\nSource: " + self.recipe["credit"], caption)
        self.assertEqual(caption.count("Published 23 Oct 2026"), 1)
        self.assertIn("Full interview: https://www.youtube.com/watch?v=cInmJFv1aG0", caption)
        self.assertNotIn("tracking", caption)
        self.assertTrue(caption.endswith(self.record["discussion_prompt"]))

    def test_changed_render_question_source_or_account_cannot_reuse_context(self):
        for field, value in [("render_sha256", "b" * 64), ("question", "Different question?"),
                             ("source_url", "https://youtu.be/jgQH_kplVsc"), ("reviewed_context", False)]:
            old = self.record[field]
            with self.subTest(field=field):
                self.record[field] = value
                result = self.build()
                self.assertEqual(result["basis"], "question_only")
                self.assertNotIn(self.record["context"], result["caption"])
                self.assertIsNone(result["topic"])
            self.record[field] = old
        result = build_instagram_presentation(self.recipe, self.digest, account_id="other", config=self.config)
        self.assertEqual(result["basis"], "question_only")

    def test_no_context_is_inferred_from_question_or_incomplete_evidence(self):
        for evidence in [None, {}, {"quote": "quote", "source_range": [5, 4]},
                         {"quote": "quote", "source_range": [0, float("nan")]}]:
            self.record["source_evidence"] = evidence
            result = self.build()
            self.assertEqual(result["basis"], "question_only")
            self.assertIsNone(result["context"])
            self.assertIn(self.recipe["question"], result["caption"])
            self.assertIn("Which part of this answer needs more context or evidence?", result["caption"])

    def test_known_publication_and_interview_dates_have_distinct_labels(self):
        self.recipe.update(credit="", publisher="Example Network", show="Interview Show",
                           publication_date="2026-10-23", interview_date="20261020")
        caption = self.build()["caption"]
        self.assertIn("Source: Example Network · Interview Show · Published 23 Oct 2026 · Interview 20 Oct 2026", caption)
        self.recipe.update(publication_date="20260230", interview_date=None)
        self.assertNotIn("Published", self.build()["caption"])
        self.recipe["publication_date"] = "2026103"
        self.assertNotIn("Published", self.build()["caption"])

    def test_long_caption_omits_optional_context_whole_preserving_complete_credit(self):
        self.recipe["credit"] = "Credited publisher " + "c" * 1890
        self.recipe["publication_date"] = None
        self.record["context"] = "A" * 600
        result = self.build()
        self.assertLessEqual(len(result["caption"]), 2200)
        self.assertIn(self.recipe["credit"], result["caption"])
        self.assertNotIn("A" * 10, result["caption"])
        self.assertEqual(result["basis"], "question_only")

    def test_mandatory_credit_is_not_silently_truncated(self):
        self.recipe.update(question="q" * 500, credit="c" * 1900)
        with self.assertRaisesRegex(LibraryError, "complete source attribution"):
            self.build()

    def test_only_public_youtube_identity_is_used_as_full_interview_reference(self):
        for url in ["https://www.youtube.com/live/cInmJFv1aG0?si=tracking", "https://youtu.be/cInmJFv1aG0"]:
            self.assertEqual(youtube_source_url(url), "https://www.youtube.com/watch?v=cInmJFv1aG0")
        for url in ["https://youtube.com.evil.example/watch?v=cInmJFv1aG0", "https://token@youtube.com/watch?v=cInmJFv1aG0",
                    "file:///private/video.mp4", "https://www.youtube.com/watch?v=cInmJFv1aG0&v=jgQH_kplVsc"]:
            self.assertEqual(youtube_source_url(url), "")


if __name__ == "__main__":
    unittest.main()
