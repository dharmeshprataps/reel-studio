"""Isolated relations/provenance tests; no production catalogue or network."""
import contextlib
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from clip_pipeline.analytics_store import AnalyticsStore
from clip_pipeline.instagram_queue import InstagramStore
from clip_pipeline.knowledge_store import KnowledgeStore
from clip_pipeline.library import LibraryError
from scripts.reel_knowledge import main


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dbpath = self.root / "catalogue.sqlite3"
        self.account = "123456"
        self.now = datetime(2026, 11, 28, tzinfo=timezone.utc)
        self.instagram = InstagramStore(self.dbpath)
        self.instagram.upsert_account(self.account, "indianrightwing_geopolitics", "BUSINESS")
        stamp = self.now.isoformat()
        with sqlite3.connect(self.dbpath) as db:
            db.execute("INSERT INTO videos(id,youtube_id,url,title,created_at,updated_at) VALUES(1,'example','https://youtube.com/watch?v=example','Interview',?,?)", (stamp, stamp))
            for rid in (1, 2):
                db.execute("INSERT INTO reels(id,video_id,start_ms,end_ms,question,created_at,updated_at) VALUES(?,1,?,?,'Question?',?,?)", (rid, rid * 1000, rid * 1000 + 30000, stamp, stamp))
                db.execute("INSERT INTO versions(id,reel_id,question,local_video_path,recipe_path,sha256,recipe_json,created_at) VALUES(?,?,'Question?','/unused.mp4','/unused.json',?,'{}',?)", (rid, rid, "a" * 64, stamp))
            db.execute("""INSERT INTO instagram_jobs(id,account_id,reel_id,version_id,sha256,local_video_path,question,caption,scheduled_at,local_date,slot_time,time_zone,status,rank_score,rank_reasons_json,media_id,created_at,updated_at)
                VALUES(1,?,1,1,?,'/unused.mp4','Question?','Credit',?,'2026-11-28','09:00','Asia/Kolkata','published',50,'[]','800001',?,?)""", (self.account, "a" * 64, stamp, stamp, stamp))
        self.analytics = AnalyticsStore(self.dbpath)
        self.job = self.analytics.published_jobs()[0]
        self.snapshot = self.analytics.record_snapshot(self.job, {"views": {"value": 100, "availability": "available"}}, fetched_at=self.now)["id"]
        self.ana = self.root / "subprojects/analytics-insights/reports/first"
        self.reach = self.root / "subprojects/reach-research/reports/first"
        self.sources = self.root / "subprojects/reach-research/sources"
        for p in (self.ana, self.reach, self.sources):
            p.mkdir(parents=True)
        self.catalogue = {"schema_version": 1, "checked_at": stamp, "discovery": {"status": "limited"}, "sources": [{"id": "official-guide", "url": "https://example.com/guide", "title": "Guide", "publisher": "Official", "checked_at": stamp, "evidence_type": "official", "local_note": "guide.md"}]}
        self.save_json(self.sources / "sources.json", self.catalogue)
        (self.sources / "guide.md").write_text("# Guide\nA concise source note.\n")
        report = {"account": {"id": self.account}, "as_of": stamp, "history": self.analytics.snapshots(), "reels": [self.job], "summary": {"posts": 1}}
        self.save_json(self.ana / "report.json", report)
        (self.ana / "report.md").write_text("# Computed report\n100 observed views.\n")
        (self.ana / "insights.md").write_text("# Interpretation\n[Evidence](report.json)\n")
        (self.reach / "research-digest.md").write_text("# Research digest\nA useful source.\n")
        (self.reach / "strategy-feedback.md").write_text("# Strategy feedback\nOne measured proposal.\n")
        (self.reach / "reel-audit.md").write_text("# Reel audit\n[Evidence](../../../analytics-insights/reports/first/report.json)\n")
        self.sidecar = {"schema_version": 1, "account_id": self.account, "report_path": str((self.reach / "strategy-feedback.md").relative_to(self.root)), "recommendations": [{"id": "RR-01", "title": "Improve context", "status": "needs_verification", "confidence": "Observation", "action": "Review the opening", "measurement": "Views at matched age", "evidence": "Sample frame", "priority": "P1", "source_ids": ["official-guide"], "snapshot_ids": [self.snapshot], "reel_links": [{"reel_id": 1, "version_id": 1, "job_id": 1}]}]}
        self.save_json(self.reach / "recommendations.json", self.sidecar)
        self.store = KnowledgeStore(self.dbpath, workspace_root=self.root, clock=lambda: self.now)

    @staticmethod
    def save_json(path, data):
        path.write_text(json.dumps(data))

    def test_refuses_a_competing_database_and_unsafe_artifacts(self):
        absent = self.root / "new.sqlite3"
        with self.assertRaises(LibraryError):
            KnowledgeStore(absent, workspace_root=self.root)
        self.assertFalse(absent.exists())
        private = self.root / "private.md"
        private.write_text("Do not import")
        with self.assertRaisesRegex(LibraryError, "approved"):
            self.store.register_report(private, kind="insight")
        symlink = self.ana / "escape.md"
        symlink.symlink_to(private)
        with self.assertRaises(LibraryError):
            self.store.register_report(symlink, kind="insight")

    def test_workspace_links_data_and_is_idempotent(self):
        first = self.store.sync_workspace()
        self.assertEqual(first["summary"]["counts"], {"sources": 1, "reports": 5, "recommendations": 1})
        again = self.store.sync_workspace()
        self.assertEqual(again["recommendations_imported"], 0)
        self.assertEqual(again["summary"], first["summary"])
        source = self.store.list_sources()[0]
        self.assertEqual(source["id"], "official-guide")
        self.assertIsInstance(source["version_id"], int)
        rec = self.store.get_recommendation("RR-01")
        self.assertEqual(rec["snapshot_ids"], [self.snapshot])
        self.assertEqual(rec["reels"][0]["version_id"], 1)
        graph = self.store.get_reel_knowledge(1)
        self.assertEqual(len(graph["recommendations"]), 1)
        self.assertEqual(graph["snapshots"][0]["metrics"]["views"]["value"], 100)
        with sqlite3.connect(self.dbpath) as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                db.execute("DELETE FROM knowledge_recommendation_events")

    def test_artifact_is_a_database_snapshot_not_a_dynamic_file_read(self):
        self.store.sync_workspace()
        report = next(r for r in self.store.list_reports() if r["kind"] == "insight")
        (self.ana / "insights.md").unlink()
        artifact = self.store.get_report_artifact(report["id"])
        self.assertIn("Interpretation", artifact["content"])
        self.assertEqual(artifact["content_type"], "text/plain; charset=utf-8")

    def test_same_body_new_evidence_creates_an_immutable_revision(self):
        self.store.sync_workspace()
        path = self.ana / "insights.md"
        old = next(r for r in self.store.list_reports() if r["kind"] == "insight")
        next_id = self.analytics.record_snapshot(self.job, {"views": {"value": 130, "availability": "available"}}, fetched_at=self.now)["id"]
        new = self.store.register_report(path, kind="insight", account_id=self.account, metadata={"new": True}, snapshot_ids=[next_id], reel_links=[{"reel_id": 1, "version_id": 1, "job_id": 1}])
        self.assertNotEqual(new["version_id"], old["version_id"])
        self.assertEqual(new["sha256"], old["sha256"])
        with sqlite3.connect(self.dbpath) as db:
            self.assertEqual(db.execute("SELECT snapshot_id FROM knowledge_report_snapshots WHERE report_version_id=?", (old["version_id"],)).fetchall(), [(self.snapshot,)])
            self.assertEqual(db.execute("SELECT snapshot_id FROM knowledge_report_snapshots WHERE report_version_id=?", (new["version_id"],)).fetchall(), [(next_id,)])

    def test_source_recheck_does_not_retcon_archived_report_or_recommendation(self):
        self.store.sync_workspace()
        before = self.store.summary()
        old_source = self.store.get_recommendation("RR-01")["sources"][0]["version_id"]
        digest = next(r for r in self.store.list_reports() if r["kind"] == "research_digest")
        self.catalogue["checked_at"] = "2026-12-01T00:00:00+00:00"
        self.catalogue["sources"][0]["title"] = "Rechecked guide"
        self.save_json(self.sources / "sources.json", self.catalogue)
        self.store.sync_workspace()
        self.assertNotEqual(self.store.list_sources()[0]["version_id"], old_source)
        self.assertEqual(self.store.get_recommendation("RR-01")["sources"][0]["version_id"], old_source)
        self.assertEqual(self.store.get_report(digest["id"])["sources"][0]["version_id"], old_source)
        self.assertEqual(self.store.summary()["report_versions"], before["report_versions"])

    def test_status_events_survive_unchanged_and_changed_sidecar_imports(self):
        self.store.sync_workspace()
        self.store.set_recommendation_status("RR-01", "being_evaluated", note="User selected this review")
        self.store.sync_workspace()
        self.assertEqual(self.store.get_recommendation("RR-01")["status"], "being_evaluated")
        self.sidecar["recommendations"][0]["action"] = "Review a clearer opening"
        self.save_json(self.reach / "recommendations.json", self.sidecar)
        self.store.sync_workspace()
        rec = self.store.get_recommendation("RR-01")
        self.assertEqual(rec["status"], "being_evaluated")
        self.assertEqual(rec["action"], "Review a clearer opening")
        self.assertEqual(len(rec["history"]), 3)
        self.assertEqual(self.instagram.get_job(1)["status"], "published")

    def test_cross_reel_or_account_links_reject_the_entire_import(self):
        self.sidecar["recommendations"][0]["reel_links"][0]["version_id"] = 2
        self.save_json(self.reach / "recommendations.json", self.sidecar)
        with self.assertRaisesRegex(LibraryError, "another Reel"):
            self.store.sync_workspace()
        self.assertEqual(self.store.summary()["counts"], {"sources": 0, "reports": 0, "recommendations": 0})
        self.sidecar["recommendations"][0]["reel_links"][0]["version_id"] = 1
        self.save_json(self.reach / "recommendations.json", self.sidecar)
        self.store.sync_workspace()
        report_id = self.store.list_reports()[0]["id"]
        with sqlite3.connect(self.dbpath) as db:
            db.execute("INSERT INTO instagram_accounts VALUES('999999','another_account','BUSINESS',1,'{}',?,?)", (self.now.isoformat(), self.now.isoformat()))
        self.assertEqual(self.store.summary("999999")["counts"], {"sources": 0, "reports": 0, "recommendations": 0})
        self.assertIsNone(self.store.get_report(report_id, "999999"))
        with self.assertRaisesRegex(LibraryError, "another account"):
            self.store.register_report(self.ana / "insights.md", kind="insight", account_id="999999", snapshot_ids=[self.snapshot])
        with self.assertRaisesRegex(LibraryError, "another account"):
            self.store.register_report(self.ana / "insights.md", kind="insight", account_id="999999")
        scanned = self.store.sync_workspace(account_id="999999")
        self.assertEqual(scanned["summary"]["counts"]["reports"], 0)
        self.assertEqual(scanned["summary"]["counts"]["recommendations"], 0)
        self.assertTrue(all(item["reason"] == "belongs_to_another_account" for item in scanned["skipped"]))

    def test_changed_strategy_body_versions_even_with_same_sidecar(self):
        self.store.sync_workspace()
        before = self.store.get_recommendation("RR-01")
        (self.reach / "strategy-feedback.md").write_text("# Strategy feedback\nNew explanation with the same structured proposal.\n")
        self.store.sync_workspace()
        after = self.store.get_recommendation("RR-01")
        self.assertNotEqual(before["report_version_id"], after["report_version_id"])
        self.assertEqual(len(after["history"]), 2)
        self.assertIn("New explanation", self.store.get_report(after["report_id"])["content"])

    def test_standalone_insight_requires_original_evidence_link(self):
        later = self.ana.parent / "later"
        later.mkdir()
        (later / "insights.md").write_text("# Later interpretation\n[Original](../first/report.json)\n")
        self.store.sync_workspace()
        self.assertEqual(self.store.summary()["counts"]["reports"], 6)
        (later / "insights.md").write_text("# Missing evidence\n")
        result = self.store.sync_workspace()
        self.assertEqual(result["skipped"][0]["reason"], "no_linked_analytics_evidence")

    def test_cli_operations_are_offline_and_credential_free(self):
        prefix = ["--db", str(self.dbpath), "--workspace-root", str(self.root)]
        with patch("urllib.request.urlopen", side_effect=AssertionError("No network")), patch("clip_pipeline.instagram_secrets.MacKeychain.get", side_effect=AssertionError("No secrets")):
            for args in (["sync-workspace"], ["status"], ["recommendations"], ["reel", "1"], ["set-status", "RR-01", "inconclusive", "--note", "Insufficient results"]):
                with contextlib.redirect_stdout(io.StringIO()) as stream:
                    self.assertEqual(main(prefix + args), 0)
                self.assertIsNotNone(json.loads(stream.getvalue()))


if __name__ == "__main__":
    unittest.main()
