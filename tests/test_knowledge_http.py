"""The portal reads registered knowledge snapshots without provider calls."""
import http.client
import json
import sqlite3
import threading
import unittest
from unittest.mock import patch

from clip_pipeline.knowledge_store import KnowledgeStore
from clip_pipeline.library_server import create_server
from tests import test_reel_analytics as fixtures


class KnowledgeHTTPTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AnalyticsTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.fetch()
        self.knowledge = KnowledgeStore(self.fixture.path, workspace_root=self.fixture.root)
        directory = self.fixture.root / "subprojects/analytics-insights/reports/test"
        directory.mkdir(parents=True)
        self.document = directory / "insights.md"
        self.content = "# Stored insight\n\nLiteral <script>untrusted()</script> remains text.\n"
        self.document.write_text(self.content)
        self.knowledge.register_report(self.document, kind="insight", account_id="123456",
            metadata={"as_of": self.fixture.current.isoformat()}, snapshot_ids=[1],
            reel_links=[{"reel_id": 1, "version_id": 1, "job_id": 1}])
        self.report_id = self.knowledge.list_reports()[0]["id"]
        self.addCleanup(patch.stopall)
        patch("clip_pipeline.instagram_secrets.MacKeychain.get", side_effect=AssertionError("No credentials")).start()
        patch("clip_pipeline.instagram_client.InstagramClient.request", side_effect=AssertionError("No Meta")).start()
        self.server = create_server(self.fixture.instagram.library, port=0, knowledge=self.knowledge)
        self.thread = threading.Thread(target=self.server.serve_forever,
            kwargs={"poll_interval": .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        status, headers, content = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return status, headers, content

    def test_overview_reports_and_reel_links_use_same_catalogue(self):
        status, _, content = self.request("/api/knowledge/overview")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(content)["counts"]["reports"], 1)
        status, _, content = self.request("/api/knowledge/reports")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(content)["reports"][0]["id"], self.report_id)
        status, _, content = self.request("/api/reels/1/knowledge")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(content)["reports"][0]["id"], self.report_id)

    def test_artifact_is_stored_plain_text_not_an_arbitrary_file_read(self):
        self.document.write_text("Changed on disk after registration")
        status, headers, content = self.request(f"/api/knowledge/reports/{self.report_id}/artifact?path=/etc/passwd")
        self.assertEqual(status, 200)
        self.assertEqual(content.decode(), self.content)
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", headers["Content-Security-Policy"])

    def test_empty_sources_and_recommendations_are_explicit(self):
        for name in ("sources", "recommendations"):
            status, _, content = self.request("/api/knowledge/" + name)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(content)[name], [])

    def test_unknown_documents_and_host_mismatch_do_not_serve_content(self):
        status, _, _ = self.request("/api/knowledge/reports/999999/artifact")
        self.assertEqual(status, 404)
        status, _, _ = self.request("/api/knowledge/overview", {"Host": "example.com:8878"})
        self.assertEqual(status, 403)

    def test_explicit_account_scope_does_not_return_another_accounts_report(self):
        with sqlite3.connect(self.fixture.path) as db:
            db.execute("""INSERT INTO instagram_accounts
                (id,username,account_type,connected,metadata_json,connected_at,updated_at)
                SELECT '654321','another_account',account_type,connected,'{}',connected_at,updated_at
                FROM instagram_accounts WHERE id='123456'""")
        status, _, content = self.request("/api/knowledge/reports?account_id=654321")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(content)["reports"], [])
        status, _, _ = self.request(f"/api/knowledge/reports/{self.report_id}/artifact?account_id=654321")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
