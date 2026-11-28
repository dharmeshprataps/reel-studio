"""Generated reports register against the same account and metric evidence."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from clip_pipeline.knowledge_store import KnowledgeStore
from scripts.reel_analytics import main
from tests import test_reel_analytics as fixtures


class AnalyticsKnowledgeLinkTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AnalyticsTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.fetch()

    def test_standard_report_is_registered_with_its_exact_evidence_offline(self):
        folder = self.fixture.root / "subprojects/analytics-insights/reports"
        output = io.StringIO()
        with patch("scripts.reel_analytics.ROOT", self.fixture.root), \
             patch("clip_pipeline.analytics_report.REPORT_ROOT", folder), \
             patch("clip_pipeline.instagram_service.InstagramService", side_effect=AssertionError("No credentials or Meta")), \
             contextlib.redirect_stdout(output):
            self.assertEqual(main(["--db", str(self.fixture.path), "report"]), 0)
        result = json.loads(output.getvalue())
        self.assertTrue(result["catalogue"]["registered"])
        knowledge = KnowledgeStore(self.fixture.path, workspace_root=self.fixture.root)
        report = knowledge.get_report(result["catalogue"]["report"]["id"])
        self.assertEqual(report["account_id"], "123456")
        self.assertEqual(report["snapshot_ids"], [1])
        self.assertEqual(report["reels"][0]["version_id"], 1)
        self.assertEqual(report["reels"][0]["job_id"], 1)

    def test_external_export_explicitly_remains_unregistered(self):
        output = io.StringIO()
        with patch("scripts.reel_analytics.ROOT", self.fixture.root), contextlib.redirect_stdout(output):
            self.assertEqual(main(["--db", str(self.fixture.path), "export", "--output-dir",
                                   str(self.fixture.root / "external-export")]), 0)
        result = json.loads(output.getvalue())
        self.assertFalse(result["catalogue"]["registered"])
        self.assertIn("outside", result["catalogue"]["reason"])
        knowledge = KnowledgeStore(self.fixture.path, workspace_root=self.fixture.root)
        self.assertEqual(knowledge.summary()["counts"]["reports"], 0)


if __name__ == "__main__":
    unittest.main()
