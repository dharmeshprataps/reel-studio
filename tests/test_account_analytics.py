"""Isolated account observations; no production DB, Keychain or network."""
import contextlib
import fcntl
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.account_analytics import AccountAnalyticsService, AccountAnalyticsStore, DEFINITIONS, metric
from clip_pipeline.analytics_service import AnalyticsService
from clip_pipeline.instagram_client import InstagramAPIError
from clip_pipeline.instagram_queue import InstagramStore
from clip_pipeline.library import LibraryError
from scripts.reel_analytics import main


class FakeAccountMeta:
    version = "v27.0"

    def __init__(self):
        self.calls = []
        self.followers = 1
        self.values = {"profile_links_taps": 0, "follows_and_unfollows": 7}
        self.error = None
        self.account_id = "123456"

    def request(self, method, path, *, token, fields):
        self.calls.append((method, path, fields))
        if not path.endswith("/insights"):
            if self.error:
                raise self.error
            return {"id": self.account_id, "followers_count": self.followers,
                    "access_token": "secret-do-not-store", "biography": "secret-do-not-store"}
        value = self.values[fields["metric"]]
        if isinstance(value, Exception):
            raise value
        return {"data": [] if value is None else [{"name": fields["metric"], "period": "day",
                "total_value": {"value": value}, "description": "secret-do-not-store"}],
                "paging": {"next": "https://provider/?access_token=secret-do-not-store"}}


class AccountAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "catalogue.sqlite3"
        InstagramStore(self.path).upsert_account("123456", "indianrightwing_geopolitics", "PROFESSIONAL")
        self.store = AccountAnalyticsStore(self.path)
        self.now = datetime(2026, 11, 28, 6, tzinfo=timezone.utc)
        self.meta = FakeAccountMeta()
        self.service = AccountAnalyticsService(store=self.store, clock=lambda: self.now)

    def fetch(self, **kwargs):
        return self.service.sync(client=self.meta, token="not-a-real-token", **kwargs)

    def test_records_real_zero_and_explicit_missing_without_deprecated_request(self):
        result = self.fetch()
        self.assertEqual(result["metrics"]["followers_count"]["value"], 1)
        saved = self.store.history()[0]
        self.assertEqual(saved["metrics"]["profile_links_taps"]["value"], 0)
        self.assertEqual(saved["metrics"]["follows_and_unfollows"]["reason"], "requires_100_followers")
        self.assertIsNone(saved["metrics"]["profile_visits"]["value"])
        self.assertEqual(saved["metrics"]["net_follower_change"]["reason"], "no_prior_capture")
        self.assertEqual(len(self.meta.calls), 2)
        self.assertTrue(all(x[0] == "GET" for x in self.meta.calls))
        self.assertEqual(self.meta.calls[0][2], {"fields": "id,followers_count"})
        self.assertNotIn("profile_views", json.dumps(self.meta.calls))
        self.assertNotIn("secret-do-not-store", json.dumps([saved, result]))

    def test_empty_insights_are_not_zero(self):
        self.meta.values["profile_links_taps"] = None
        self.fetch()
        item = self.store.history()[0]["metrics"]["profile_links_taps"]
        self.assertIsNone(item["value"])
        self.assertEqual(item["availability"], "unavailable")

    def test_follow_activity_requires_100_and_is_not_net_follows(self):
        self.meta.followers = 100
        self.fetch()
        saved = self.store.history()[0]
        self.assertEqual(len(self.meta.calls), 3)
        self.assertEqual(saved["metrics"]["follows_and_unfollows"]["value"], 7)
        self.assertIn("Combined", saved["metrics"]["follows_and_unfollows"]["definition"])
        self.assertIsNone(saved["metrics"]["net_follower_change"]["value"])
        self.assertEqual(self.meta.calls[-1][2]["since"], int(datetime(2026, 11, 27, tzinfo=timezone.utc).timestamp()))
        self.assertEqual(self.meta.calls[-1][2]["until"], int(datetime(2026, 11, 28, tzinfo=timezone.utc).timestamp()))

    def test_signed_follower_difference_retains_actual_capture_window(self):
        self.meta.followers = 4
        self.fetch()
        self.now += timedelta(hours=7)
        self.meta.followers = 1
        self.fetch()
        history = self.store.history()
        change = history[-1]["metrics"]["net_follower_change"]
        self.assertEqual(change["value"], -3)
        self.assertEqual(change["window_start"], history[0]["fetched_at"])
        self.assertEqual(change["window_end"], history[-1]["fetched_at"])
        self.assertEqual(change["period"], "between_captures")

    def test_ttl_and_offline_status_do_not_resolve_credentials(self):
        self.fetch()
        with patch("clip_pipeline.analytics_service.AnalyticsService._client_and_token", side_effect=AssertionError("No credentials")):
            self.assertEqual(self.service.sync()["reason"], "recent_attempt")
            self.assertEqual(self.store.status(now=self.now)["latest"]["metrics"]["followers_count"]["value"], 1)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--db", str(self.path), "profile-status", "--json"]), 0)

    def test_forced_capture_appends_and_immutability_enforced(self):
        self.fetch()
        self.now += timedelta(seconds=1)
        self.fetch(force=True)
        self.assertEqual(len(self.store.history()), 2)
        with sqlite3.connect(self.path) as db:
            for query in ("UPDATE reel_analytics_account_metrics SET value=12", "DELETE FROM reel_analytics_account_snapshots"):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                    db.execute(query)

    def test_auth_error_stops_without_fanout_and_redacts_provider_text(self):
        self.meta.error = InstagramAPIError("secret-do-not-store", code=190)
        result = self.fetch()
        self.assertEqual(len(self.meta.calls), 1)
        self.assertEqual(result["stopped_reason"], "authorization")
        self.assertEqual(result["metrics"]["profile_links_taps"]["availability"], "not_requested")
        self.assertNotIn("secret-do-not-store", json.dumps([result, self.store.history()]))

    def test_provider_unavailable_stops_second_insight_request(self):
        self.meta.followers = 100
        self.meta.values["profile_links_taps"] = InstagramAPIError("secret-do-not-store", http_status=503)
        result = self.fetch()
        self.assertEqual(len(self.meta.calls), 2)
        self.assertEqual(result["stopped_reason"], "provider_unavailable")

    def test_mismatched_identity_is_rejected_before_insight_requests(self):
        self.meta.account_id = "99999"
        result = self.fetch()
        self.assertEqual(result["stopped_reason"], "account_identity_mismatch")
        self.assertEqual(len(self.meta.calls), 1)
        self.assertEqual(result["metrics"]["followers_count"]["reason"], "invalid_response")

    def test_media_sync_stop_does_not_fan_out_into_account_requests(self):
        with patch.object(AnalyticsService, "_sync_unlocked", return_value={"status":"error", "stopped_reason":"authorization"}), patch.object(AccountAnalyticsService, "sync", side_effect=AssertionError("Must stop")):
            result = AnalyticsService(self.path).sync(include_account=True)
        self.assertEqual(result["account_profile"]["reason"], "media_sync_stopped")

    def test_busy_lease_never_resolves_credentials(self):
        with open(str(self.path) + ".account-analytics.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.service.sync()["status"], "busy")
        self.assertEqual(self.meta.calls, [])

    def test_rejects_invalid_counts_and_unsafe_persisted_reasons(self):
        values = {name: metric(reason="not_collected") for name in DEFINITIONS}
        for value in (True, -1, float("inf"), "secret-do-not-store"):
            values["followers_count"] = metric(value, availability="available")
            with self.assertRaises(LibraryError):
                self.store.record("123456", values, fetched_at=self.now)
        values["followers_count"] = metric(reason="https://bad/?token=secret-do-not-store")
        with self.assertRaises(LibraryError):
            self.store.record("123456", values, fetched_at=self.now)


if __name__ == "__main__":
    unittest.main()
