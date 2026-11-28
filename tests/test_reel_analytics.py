"""Isolated SQLite/fake Meta tests; no production DB, Keychain or network."""
import contextlib
import csv
import fcntl
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.analytics_report import build_report, write_report
from clip_pipeline.analytics_service import AnalyticsService
from clip_pipeline.analytics_store import AnalyticsStore, METRICS, stamp
from clip_pipeline.instagram_client import InstagramAPIError
from clip_pipeline.instagram_queue import InstagramStore
from clip_pipeline.library import LibraryError
from scripts.reel_analytics import main


class FakeMeta:
    version = "v27.0"

    def __init__(self, published_at, values=None):
        self.published_at = stamp(published_at)
        self.values = {"views": 100, "reach": 50, "likes": 3, "comments": 1, "saved": 1,
                       "shares": 2, "total_interactions": 7, "ig_reels_avg_watch_time": 2000,
                       "ig_reels_video_view_total_time": 30000}
        if values is not None:
            self.values = values
        self.calls = []
        self.detail_error = None

    def request(self, method, path, *, token=None, fields=None):
        self.calls.append((method, path, fields))
        if not path.endswith("/insights"):
            if self.detail_error:
                raise self.detail_error
            return {"timestamp": self.published_at, "access_token": "secret-do-not-store"}
        name = fields["metric"]
        value = self.values.get(name)
        if isinstance(value, Exception):
            raise value
        if value is None:
            return {"data": [], "paging": {"next": "https://provider/?access_token=secret-do-not-store"}}
        return {"data": [{"name": name, "period": "lifetime", "values": [{"value": value}],
                          "description": "secret-do-not-store"}],
                "paging": {"next": "https://provider/?access_token=secret-do-not-store"}}


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "catalogue.sqlite3"
        self.current = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)
        self.published = self.current - timedelta(hours=12)
        self.instagram = InstagramStore(self.path)
        self.instagram.upsert_account("123456", "indianrightwing_geopolitics", "BUSINESS")
        self.add_job(1)
        self.meta = FakeMeta(self.published)

    def add_job(self, identifier):
        with sqlite3.connect(self.path) as db:
            created = stamp(self.published)
            db.execute("INSERT INTO videos(id,youtube_id,url,title,uploader,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                       (identifier, "video" + str(identifier), "https://youtube.com/watch?v=example", "Interview", "Show", created, created))
            db.execute("INSERT INTO reels(id,video_id,start_ms,end_ms,question,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                       (identifier, identifier, 1000, 31000, "Could this change everything?", created, created))
            db.execute("INSERT INTO versions(id,reel_id,question,local_video_path,recipe_path,sha256,recipe_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                       (identifier, identifier, "Could this change everything?", "/tmp/unused.mp4", "/tmp/unused.json", "a" * 64,
                        json.dumps({"speaker_name": "Guest", "credit": "Show / Date"}), created))
            db.execute("""INSERT INTO instagram_jobs
                (id,account_id,reel_id,version_id,sha256,local_video_path,question,caption,scheduled_at,
                 local_date,slot_time,time_zone,status,rank_score,rank_reasons_json,media_id,permalink,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (identifier, "123456", identifier, identifier, "a" * 64, "/tmp/unused.mp4", "Could this change everything?", "Caption",
                 stamp(self.published + timedelta(minutes=identifier)), "2026-11-27", f"{identifier:02}:00", "Asia/Kolkata", "published",
                 70, "[]", str(800000 + identifier), f"https://www.instagram.com/reel/test-{identifier}/", created, created))

    def service(self, store=None):
        return AnalyticsService(self.path, store=store, clock=lambda: self.current)

    def fetch(self, **kwargs):
        return self.service().sync(client=self.meta, token="not-a-real-token", **kwargs)

    def test_initialization_refuses_a_competing_catalogue(self):
        new = self.root / "new.sqlite3"
        with self.assertRaisesRegex(LibraryError, "second catalogue"):
            AnalyticsStore(new)
        self.assertFalse(new.exists())

    def test_legacy_is_one_real_observation_preserving_timestamp_and_immutable(self):
        then = self.current - timedelta(days=2)
        self.instagram.record_metrics(1, {"views": 17, "likes": 0}, now=then)
        store = AnalyticsStore(self.path)
        snapshots = store.snapshots()
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0]["fetched_at"], stamp(then))
        self.assertEqual(snapshots[0]["provenance"], "legacy_latest_import")
        self.assertEqual(snapshots[0]["metrics"]["likes"]["value"], 0)
        self.assertNotIn("reach", snapshots[0]["metrics"])
        self.instagram.record_metrics(1, {"views": 99}, now=self.current)
        self.assertEqual(len(AnalyticsStore(self.path).snapshots()), 1)
        with sqlite3.connect(self.path) as db:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                db.execute("UPDATE reel_analytics_metrics SET value=18")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                db.execute("DELETE FROM reel_analytics_snapshots")

    def test_individual_metrics_preserve_zero_missing_and_safe_projection(self):
        self.meta.values = {"views": 100, "likes": 0, "comments": InstagramAPIError("https://api/?access_token=secret-do-not-store", code=100)}
        result = self.fetch()
        self.assertEqual(result["saved"], 1)
        self.assertEqual(result["partial"], 1)
        self.assertEqual(len(self.meta.calls), len(METRICS) + 1)
        snapshot = AnalyticsStore(self.path).snapshots()[0]
        self.assertEqual(snapshot["metrics"]["likes"]["value"], 0)
        self.assertIsNone(snapshot["metrics"]["reach"]["value"])
        self.assertEqual(snapshot["metrics"]["reach"]["availability"], "unavailable")
        self.assertEqual(snapshot["metrics"]["comments"]["error_code"], "meta_error:100")
        self.assertNotIn("secret-do-not-store", json.dumps([result, snapshot]))
        legacy = self.instagram.list_metrics()[0]
        self.assertEqual(legacy["metrics"], {"views": 100, "likes": 0})

    def test_recent_attempt_skips_credentials_and_force_appends(self):
        self.fetch()
        count = len(self.meta.calls)
        with patch("clip_pipeline.instagram_service.InstagramService", side_effect=AssertionError("No credentials")):
            skipped = self.service().sync()
        self.assertEqual(skipped["status"], "skipped")
        self.assertEqual(len(self.meta.calls), count)
        self.fetch(force=True)
        self.assertEqual(len(AnalyticsStore(self.path).snapshots()), 2)

    def test_future_timestamp_does_not_satisfy_ttl(self):
        store = AnalyticsStore(self.path)
        job = store.published_jobs()[0]
        store.record_snapshot(job, {"views": {"value": 8, "availability": "available"}}, fetched_at=self.current + timedelta(days=2))
        self.fetch()
        self.assertGreater(len(self.meta.calls), 0)

    def test_auth_error_stops_after_preserving_partial_first_media(self):
        self.add_job(2)
        self.meta.values["reach"] = InstagramAPIError("secret-do-not-store", code=190)
        result = self.fetch()
        self.assertEqual(result["stopped_reason"], "authorization")
        self.assertEqual(result["saved"], 1)
        self.assertEqual(len(self.meta.calls), 3)  # timestamp, views, reach; no fan-out
        self.assertEqual(len(result["skipped"]), 1)
        latest = AnalyticsStore(self.path).snapshots()[0]
        self.assertEqual(latest["metrics"]["likes"]["availability"], "not_requested")
        self.assertEqual(latest["metrics"]["views"]["value"], 100)

    def test_http_and_transient_failures_stop_without_fanout(self):
        for error, reason in ((InstagramAPIError("unsafe", http_status=429), "rate_limited"),
                              (InstagramAPIError("unsafe", http_status=503), "provider_unavailable"),
                              (InstagramAPIError("unsafe", transient=True), "transport_unavailable")):
            with self.subTest(reason=reason):
                self.meta.calls.clear()
                self.meta.detail_error = error
                result = self.fetch(force=True)
                self.assertEqual(result["stopped_reason"], reason)
                self.assertEqual(len(self.meta.calls), 1)
                self.assertEqual(result["failed"], 1)

    def test_unknown_transport_errors_have_three_failure_circuit(self):
        self.add_job(2)
        self.meta.detail_error = RuntimeError("secret-do-not-store")
        self.meta.values = {name: RuntimeError("secret-do-not-store") for name in METRICS}
        result = self.fetch()
        self.assertEqual(result["stopped_reason"], "repeated_request_failures")
        self.assertEqual(len(self.meta.calls), 3)
        self.assertNotIn("secret-do-not-store", json.dumps(result))

    def test_nonblocking_database_lease_makes_no_api_calls(self):
        lock = Path(str(self.path) + ".analytics.lock")
        with lock.open("w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.fetch()
        self.assertEqual(result["status"], "busy")
        self.assertEqual(self.meta.calls, [])

    def test_latest_failed_attempt_keeps_older_value_and_its_own_age(self):
        self.fetch()
        self.current += timedelta(hours=8)
        self.meta.values = {"likes": 10}
        self.fetch(force=True)
        report = build_report(AnalyticsStore(self.path), now=self.current)
        views = report["reels"][0]["metrics"]["views"]
        self.assertEqual(views["value"], 100)
        self.assertEqual(views["value_age_hours"], 8)
        self.assertTrue(views["stale"])
        self.assertTrue(views["cached_after_unavailable"])
        self.assertEqual(views["last_attempt_availability"], "unavailable")
        self.assertEqual(views["observation_post_age_hours"], 12)
        self.assertEqual(report["ranked_cases"][0]["current_post_age_hours"], 20)
        self.assertEqual(report["ranked_cases"][0]["views_observation_age_hours"], 12)
        self.assertEqual(report["summary"]["totals_last_known"]["views"]["value"], 100)
        # Do not mix the new likes with the older reach in the rate.
        self.assertEqual(report["reels"][0]["engagement"]["numerator"], 7)
        self.assertEqual(report["reels"][0]["engagement"]["value_percent"], 14)

    def test_age_aligned_capture_and_missing_watch_units_stay_honest(self):
        self.fetch()
        self.current = self.published + timedelta(hours=36)
        self.meta.values["views"] = 300
        self.fetch(force=True)
        report = build_report(AnalyticsStore(self.path), now=self.current)
        self.assertEqual(report["reels"][0]["age_aligned_36h"]["views"], 300)
        self.assertEqual(report["summary"]["totals_last_known"]["views"]["value"], 300)
        self.assertNotIn("ig_reels_avg_watch_time", report["summary"]["totals_last_known"])
        self.assertEqual(report["reels"][0]["metrics"]["ig_reels_avg_watch_time"]["unit"], "provider_unspecified")
        self.assertIn("fewer than 5", report["limitations"][0])

    def test_offline_status_report_export_never_read_credentials_or_network(self):
        self.fetch()
        with patch("clip_pipeline.instagram_service.InstagramService", side_effect=AssertionError("No credentials or Meta")):
            self.service().status()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--db", str(self.path), "status", "--json"]), 0)
                self.assertEqual(main(["--db", str(self.path), "analyze", "--output-dir", str(self.root / "analysis")]), 0)
                self.assertEqual(main(["--db", str(self.path), "export", "--output-dir", str(self.root / "export")]), 0)
        paths = write_report(build_report(AnalyticsStore(self.path), now=self.current), self.root / "bundle")
        self.assertTrue(all(Path(paths[name]).is_file() for name in ("report.md", "report.json", "reels.csv", "metrics.csv")))
        with Path(paths["reels.csv"]).open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(rows[0]["views"], "100")
        self.assertEqual(rows[0]["views_post_age_hours"], "12.0")
        with self.assertRaisesRegex(LibraryError, "already exists"):
            write_report(build_report(AnalyticsStore(self.path), now=self.current), self.root / "bundle")

    def test_all_empty_metrics_remain_unavailable_not_zero(self):
        self.meta.values = {}
        result = self.fetch()
        self.assertEqual(result["unavailable"], 1)
        self.assertEqual(result["saved"], 0)
        report = build_report(AnalyticsStore(self.path), now=self.current)
        self.assertIsNone(report["summary"]["totals_last_known"]["views"]["value"])
        self.assertEqual(report["summary"]["posts_without_views"], 1)
        self.assertIsNone(report["reels"][0]["engagement"]["value_percent"])


if __name__ == "__main__":
    unittest.main()
