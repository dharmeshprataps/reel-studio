"""Publishing orchestration tests: fake Meta, fake Keychain, temporary SQLite."""
import hashlib
import json
import tempfile
import unittest
from unittest.mock import Mock
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from clip_pipeline.instagram_client import SCOPES, InstagramAPIError
from clip_pipeline.instagram_service import InstagramService, PROCESSING_TIMEOUT_ERROR
from clip_pipeline.library import LibraryError


class FakeSecrets:
    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value

    def delete(self, key):
        self.values.pop(key, None)


class FakeMeta:
    def __init__(self):
        self.calls = []
        self.failures = {}
        self.username = "indianrightwing_geopolitics"
        self.state = "FINISHED"
        self.quota_used = 0
        self.token_data = {"access_token": "secret-user-token-never-in-database", "expires_in": 86400 * 60}
        self.insights = {"data": []}
        self.grants = list(SCOPES)

    def _call(self, name, *args):
        self.calls.append((name, args))
        error = self.failures.get(name)
        if error:
            raise error

    def exchange_code(self, config, secret, code):
        self._call("exchange_code", config["app_id"], secret, code)
        return self.token_data

    def find_account(self, token, expected_username, *, expected_page_id=""):
        self._call("find_account", token, expected_username, expected_page_id)
        return {"account_id": "123456", "username": self.username, "account_type": "BUSINESS",
                "page_id": expected_page_id or "456789", "page_name": "Example Page",
                "page_access_token": "secret-page-token-never-in-database",
                "discovery_method": "configured_page" if expected_page_id else "page_enumeration",
                "page_access_basis": "can_post" if expected_page_id else "content_tasks"}

    def permissions(self, token):
        self._call("permissions", token)
        return self.grants

    def publishing_limit(self, account_id, token):
        self._call("publishing_limit", account_id, token)
        return {"data": [{"config": {"quota_total": 100}, "quota_usage": self.quota_used}]}

    def create_reel(self, account_id, token, caption):
        self._call("create_reel", account_id, token, caption)
        return {"id": "900001", "uri": "https://rupload.facebook.com/ig-api-upload/v27.0/900001"}

    def upload_file(self, uri, token, path):
        self._call("upload_file", uri, token, str(path))
        return {"success": True}

    def container_status(self, container_id, token):
        self._call("container_status", container_id, token)
        return {"status_code": self.state}

    def publish(self, account_id, container_id, token):
        self._call("publish", account_id, container_id, token)
        return {"id": "800001"}

    def media_details(self, media_id, token):
        self._call("media_details", media_id, token)
        return {"id": media_id, "permalink": "https://www.instagram.com/reel/test-post-1/"}

    def media_insights(self, media_id, token):
        self._call("media_insights", media_id, token)
        return self.insights

    def request(self, method, path, *, token=None, fields=None):
        self._call("analytics_request", method, path, fields)
        if method == "GET" and path.endswith("/insights"):
            metric = fields["metric"]
            return {"data": [row for row in self.insights.get("data", [])
                             if row.get("name") == metric]}
        if method == "GET":
            return {"id": path.lstrip("/")}
        raise AssertionError("Analytics must make only read-only requests")

    def count(self, name):
        return sum(method == name for method, _ in self.calls)


class InstagramServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "library.sqlite3"
        self.secrets = FakeSecrets()
        self.meta = FakeMeta()
        self.now = datetime(2026, 11, 26, 2, 30, tzinfo=timezone.utc)  # 08:00 IST
        self.factory_calls = []

        def factory(version):
            self.factory_calls.append(version)
            return self.meta

        self.service = InstagramService(self.path, secrets=self.secrets, client_factory=factory,
                                        clock=lambda: self.now)
        self.addCleanup(self.service.close)

    def configure(self, **extra):
        return self.service.configure({"app_id": "1234567890", "app_secret": "test-secret-0123456789",
                                       "redirect_uri": "https://localhost:8879/instagram/callback", **extra})

    def authorize(self):
        self.configure()
        authorization = self.service.connect()
        state = parse_qs(urlsplit(authorization["authorization_url"]).query)["state"][0]
        return self.service.complete_oauth({"state": [state], "code": ["one-use-authorization-code"]})

    def reel(self, name, start=10, **extra):
        folder = self.root / name
        folder.mkdir()
        payload = ("rendered " + name).encode()
        path = folder / "reel.mp4"
        path.write_bytes(payload)
        recipe = {"source_url": "https://www.youtube.com/watch?v=jgQH_kplVsc", "start": start,
                  "end": start + 30, "question": "Could this change the result?",
                  "output_video_path": str(path), "output_sha256": hashlib.sha256(payload).hexdigest(),
                  "speaker_name": "Guest", "credit": "Example Show · Published 26 Nov 2026",
                  "rights": {"status": "owned"}, **extra}
        recipe_path = folder / "recipe.json"
        recipe_path.write_text(json.dumps(recipe))
        result = self.service.store.library.import_recipe(recipe_path)
        self.service.store.library.update_reel_status(result["reel_id"], "approved")
        self.service.store.approve_version(result["reel_id"])
        return result

    def ready(self, number=1):
        self.authorize()
        rows = [self.reel("reel-" + str(i), start=i * 40) for i in range(number)]
        result = self.service.save_schedule({"enabled": True})
        self.meta.calls.clear()
        return rows, result

    def first_upload(self):
        rows, _ = self.ready()
        self.now += timedelta(hours=1, minutes=1)  # 09:01 IST
        self.service.tick()
        job = self.service.store.list_jobs()[0]
        self.assertEqual(job["status"], "processing")
        return rows[0], job

    def test_disabled_worker_makes_no_meta_requests_or_secret_reads(self):
        self.service.tick()
        self.assertEqual(self.factory_calls, [])
        self.assertEqual(self.meta.calls, [])
        self.assertEqual(self.secrets.values, {})

    def test_oauth_saves_only_keychain_tokens_and_never_auto_enables(self):
        result = self.authorize()
        self.assertTrue(result["connected"])
        self.assertFalse(result["schedule_enabled"])
        self.assertIn("account:123456", self.secrets.values)
        credentials = json.loads(self.secrets.get("account:123456"))
        self.assertEqual(credentials["page_access_token"], "secret-page-token-never-in-database")
        state = self.service.status()
        text = json.dumps(state)
        with self.service.store._db() as db:
            database = "\n".join(db.iterdump())
        for secret in ["test-secret-0123456789", "secret-user-token-never-in-database",
                       "secret-page-token-never-in-database", "one-use-authorization-code"]:
            self.assertNotIn(secret, text)
            self.assertNotIn(secret, database)
        self.assertTrue(state["configured"])
        self.assertTrue(state["connected"])

    def test_app_id_change_requires_new_secret_and_preserves_original_on_rejection(self):
        self.configure()
        with self.assertRaisesRegex(LibraryError, "app secret"):
            self.service.configure({"app_id": "9999999999", "app_secret": ""})
        self.assertEqual(self.service.store.get_settings()["app_id"], "1234567890")
        self.assertEqual(self.secrets.get("app-secret"), "test-secret-0123456789")
        self.service.configure({"app_id": "1234567890", "app_secret": ""})
        self.assertEqual(self.secrets.get("app-secret"), "test-secret-0123456789")

    def test_callback_state_is_one_use_and_repeated_parameters_are_rejected(self):
        self.configure()
        url = self.service.connect()["authorization_url"]
        nonce = parse_qs(urlsplit(url).query)["state"][0]
        with self.assertRaisesRegex(LibraryError, "repeated OAuth"):
            self.service.complete_oauth({"state": [nonce, nonce], "code": ["code"]})
        self.service.complete_oauth({"state": [nonce], "code": ["code"]})
        with self.assertRaisesRegex(LibraryError, "already used"):
            self.service.complete_oauth({"state": [nonce], "code": ["code"]})
        self.assertEqual(self.meta.count("exchange_code"), 1)

    def test_state_is_bound_to_app_configuration(self):
        self.configure()
        nonce = parse_qs(urlsplit(self.service.connect()["authorization_url"]).query)["state"][0]
        self.service.configure({"app_id": "1234567890", "graph_version": "v26.0"})
        with self.assertRaisesRegex(LibraryError, "settings changed"):
            self.service.complete_oauth({"state": [nonce], "code": ["code"]})

    def test_optional_page_id_is_public_configuration_and_passed_after_permission_checks(self):
        self.configure(expected_page_id="123456789")
        nonce = parse_qs(urlsplit(self.service.connect()["authorization_url"]).query)["state"][0]
        self.service.complete_oauth({"state": [nonce], "code": ["code"]})
        self.assertEqual(self.service.status()["oauth"]["expected_page_id"], "123456789")
        discovery = next(args for name, args in self.meta.calls if name == "find_account")
        self.assertEqual(discovery[-1], "123456789")
        self.assertLess(next(i for i, (name, _) in enumerate(self.meta.calls) if name == "permissions"),
                        next(i for i, (name, _) in enumerate(self.meta.calls) if name == "find_account"))
        account = self.service.store.get_account()
        self.assertEqual(account["metadata"]["page_id"], "123456789")
        self.assertEqual(account["metadata"]["page_access_basis"], "can_post")
        self.assertEqual(account["metadata"]["discovery_method"], "configured_page")

    def test_optional_page_id_change_invalidates_inflight_oauth_before_exchange(self):
        self.configure(expected_page_id="123456789")
        nonce = parse_qs(urlsplit(self.service.connect()["authorization_url"]).query)["state"][0]
        self.service.configure({"expected_page_id": "987654321"})
        with self.assertRaisesRegex(LibraryError, "settings changed"):
            self.service.complete_oauth({"state": [nonce], "code": ["code"]})
        self.assertEqual(self.meta.count("exchange_code"), 0)

    def test_legacy_oauth_context_cannot_gain_a_new_page_hint(self):
        self.configure()
        config = self.service.store.get_settings()
        context = {key: config[key] for key in ["app_id", "config_id", "redirect_uri", "graph_version", "expected_username"]}
        nonce = self.service.store.create_oauth_state(context, now=self.now)
        self.service.store.save_settings(expected_page_id="123456789")
        with self.assertRaisesRegex(LibraryError, "settings changed"):
            self.service.complete_oauth({"state": [nonce], "code": ["code"]})
        self.assertEqual(self.meta.count("exchange_code"), 0)

    def test_page_hint_does_not_bypass_missing_global_permissions(self):
        self.configure(expected_page_id="123456789")
        self.meta.grants = [scope for scope in SCOPES if scope != "instagram_content_publish"]
        nonce = parse_qs(urlsplit(self.service.connect()["authorization_url"]).query)["state"][0]
        with self.assertRaisesRegex(LibraryError, "missing permissions"):
            self.service.complete_oauth({"state": [nonce], "code": ["code"]})
        self.assertEqual(self.meta.count("find_account"), 0)
        self.assertIsNone(self.service.store.get_account())

    def test_invalid_page_configuration_is_rejected_without_changing_settings(self):
        self.configure()
        for value in ["../12345", "1234", "1" * 41, 123456, None]:
            with self.subTest(value=value), self.assertRaisesRegex(LibraryError, "Page ID"):
                self.service.configure({"expected_page_id": value})
            self.assertEqual(self.service.store.get_settings()["expected_page_id"], "")
        self.assertEqual(self.meta.count("exchange_code"), 0)

    def test_new_app_configuration_invalidates_previous_apps_account_grant(self):
        self.ready()
        result = self.service.configure({"app_id": "9999999999", "app_secret": "new-app-secret-0123456789"})
        self.assertFalse(result["schedule_enabled"])
        self.assertFalse(self.service.store.get_account()["connected"])
        self.assertNotIn("account:123456", self.secrets.values)
        self.assertFalse(self.service.status()["connected"])

    def test_expired_callback_state_never_exchanges_code(self):
        self.configure()
        nonce = parse_qs(urlsplit(self.service.connect()["authorization_url"]).query)["state"][0]
        self.now += timedelta(minutes=11)
        with self.assertRaisesRegex(LibraryError, "expired"):
            self.service.complete_oauth({"state": [nonce], "code": ["code"]})
        self.assertEqual(self.meta.calls, [])

    def test_missing_publishing_permission_does_not_save_authorization(self):
        self.meta.grants = [permission for permission in SCOPES if permission != "instagram_content_publish"]
        self.configure()
        nonce = parse_qs(urlsplit(self.service.connect()["authorization_url"]).query)["state"][0]
        with self.assertRaisesRegex(LibraryError, "missing permissions"):
            self.service.complete_oauth({"state": [nonce], "code": ["code"]})
        self.assertEqual(self.meta.count("find_account"), 0)
        self.assertNotIn("account:123456", self.secrets.values)

    def test_manual_redirect_accepts_exact_callback_only(self):
        self.configure()
        nonce = parse_qs(urlsplit(self.service.connect()["authorization_url"]).query)["state"][0]
        query = urlencode({"state": nonce, "code": "code"})
        for invalid in ["https://example.com/instagram/callback?", "https://localhost:8880/instagram/callback?",
                        "https://127.0.0.1:8879/instagram/callback?", "https://localhost:8879/other?"]:
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(LibraryError, "does not match"):
                    self.service.complete_redirect(invalid + query)
        result = self.service.complete_redirect("https://localhost:8879/instagram/callback?" + query)
        self.assertTrue(result["connected"])

    def test_declined_oauth_does_not_exchange_or_save_account(self):
        self.configure()
        nonce = parse_qs(urlsplit(self.service.connect()["authorization_url"]).query)["state"][0]
        with self.assertRaisesRegex(LibraryError, "declined"):
            self.service.complete_oauth({"state": [nonce], "error": ["access_denied"]})
        self.assertEqual(self.meta.calls, [])
        self.assertIsNone(self.service.store.get_account())
        self.assertNotIn("account:123456", self.secrets.values)

    def test_wrong_authorized_username_does_not_save_a_grant(self):
        self.meta.username = "other_account"
        self.configure()
        nonce = parse_qs(urlsplit(self.service.connect()["authorization_url"]).query)["state"][0]
        with self.assertRaisesRegex(LibraryError, "different Instagram account|target"):
            self.service.complete_oauth({"state": [nonce], "code": ["code"]})
        self.assertIsNone(self.service.store.get_account())
        self.assertNotIn("account:123456", self.secrets.values)

    def test_enable_requires_unexpired_authorization(self):
        self.authorize()
        self.now += timedelta(days=61)
        with self.assertRaisesRegex(LibraryError, "expired"):
            self.service.save_schedule({"enabled": True})
        self.assertFalse(self.service.store.get_settings()["enabled"])

    def test_schedule_plans_five_per_day_without_publishing_immediately(self):
        _, result = self.ready(12)
        self.assertEqual(result["plan"]["created"], 10)
        jobs = self.service.store.list_jobs()
        counts = {}
        for job in jobs:
            counts[job["local_date"]] = counts.get(job["local_date"], 0) + 1
        self.assertEqual(sorted(counts.values()), [5, 5])
        self.assertEqual(self.meta.calls, [])

    def test_upload_processing_and_confirmed_publish_are_separate_durable_phases(self):
        row, job = self.first_upload()
        self.assertEqual(job["container_id"], "900001")
        self.assertEqual(self.meta.count("create_reel"), 1)
        self.assertEqual(self.meta.count("upload_file"), 1)
        self.assertEqual(self.meta.count("publish"), 0)
        self.now += timedelta(minutes=1)
        self.service.tick()
        saved = self.service.store.get_job(job["id"])
        self.assertEqual(saved["status"], "published")
        self.assertEqual(saved["media_id"], "800001")
        self.assertEqual(self.meta.count("publish"), 1)
        reel = self.service.store.library.get_reel(row["reel_id"])
        self.assertEqual(reel["status"], "published")
        self.assertEqual(reel["shared_links"][0]["url"], "https://www.instagram.com/reel/test-post-1/")
        self.now += timedelta(seconds=30)
        self.service.tick()
        self.assertEqual(self.meta.count("publish"), 1)

    def test_failed_upload_records_only_allowlisted_diagnostics_without_retrying(self):
        self.ready()
        self.meta.failures["upload_file"] = InstagramAPIError("Upload failed", diagnostics={
            "stage": "sending_body", "elapsed_seconds": 1.5, "body_bytes_sent": 10,
            "file_size": 30, "exception_type": "ConnectionResetError", "errno": 54,
            "access_token": "provider-private-secret", "provider_url": "provider-private-secret",
            "debug_type": "provider-private-secret", "retriable": "provider-private-secret"})
        self.now += timedelta(hours=1, minutes=1)
        self.service.tick()
        job = self.service.store.list_jobs()[0]
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["metadata"]["upload_diagnostics"], {
            "stage": "sending_body", "elapsed_seconds": 1.5, "body_bytes_sent": 10,
            "file_size": 30, "exception_type": "ConnectionResetError", "errno": 54})
        self.assertNotIn("private", json.dumps(job["metadata"]))
        self.assertEqual(self.meta.count("publish"), 0)
        self.now += timedelta(minutes=2)
        self.service.tick()
        self.assertEqual(self.meta.count("upload_file"), 1)
        self.assertEqual(self.meta.count("publish"), 0)

    def test_publish_timeout_is_held_and_never_reposted(self):
        _, job = self.first_upload()
        self.meta.failures["publish"] = InstagramAPIError("Connection lost during publication", uncertain=True)
        self.now += timedelta(minutes=1)
        self.service.tick()
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "uncertain")
        self.meta.failures.clear()
        for _ in range(3):
            self.now += timedelta(minutes=1)
            self.service.tick()
        self.assertEqual(self.meta.count("publish"), 1)
        self.assertEqual(self.service.store.library.get_overview()["shared_links"], 0)

    def test_failed_permalink_lookup_retries_only_lookup_not_publication(self):
        row, job = self.first_upload()
        self.meta.failures["media_details"] = InstagramAPIError("Temporary lookup failure")
        self.now += timedelta(minutes=1)
        self.service.tick()
        saved = self.service.store.get_job(job["id"])
        self.assertEqual(saved["status"], "uncertain")
        self.assertEqual(saved["media_id"], "800001")
        self.meta.failures.clear()
        self.now += timedelta(minutes=1)
        self.service.tick()
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "published")
        self.assertEqual(self.meta.count("publish"), 1)
        self.assertEqual(self.service.store.library.get_reel(row["reel_id"])["status"], "published")

    def test_restart_after_upload_reuses_container_without_new_upload(self):
        _, job = self.first_upload()
        self.service.store.update_job(job["id"], status="uploading")
        restarted = InstagramService(self.path, secrets=self.secrets, client_factory=lambda _: self.meta,
                                     clock=lambda: self.now)
        self.addCleanup(restarted.close)
        self.now += timedelta(minutes=1)
        restarted.tick()
        self.assertEqual(restarted.store.get_job(job["id"])["status"], "published")
        self.assertEqual(self.meta.count("create_reel"), 1)
        self.assertEqual(self.meta.count("upload_file"), 1)
        self.assertEqual(self.meta.count("publish"), 1)

    def test_processing_polls_are_spaced_and_processing_timeout_never_publishes(self):
        _, job = self.first_upload()
        self.meta.state = "IN_PROGRESS"
        self.now += timedelta(seconds=30)
        self.service.tick()
        first_polls = self.meta.count("container_status")
        self.now += timedelta(seconds=10)
        self.service.tick()
        self.assertEqual(self.meta.count("container_status"), first_polls)
        self.now += timedelta(minutes=7)
        self.service.tick()
        self.assertEqual(self.meta.count("container_status"), first_polls + 1)
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "failed")
        self.assertEqual(self.meta.count("publish"), 0)

    def test_finished_container_is_published_after_a_long_worker_gap(self):
        _, job = self.first_upload()
        self.now += timedelta(minutes=30)
        self.service.tick()
        saved = self.service.store.get_job(job["id"])
        self.assertEqual(saved["status"], "published")
        self.assertEqual(saved["container_id"], job["container_id"])
        self.assertEqual(self.meta.count("create_reel"), 1)
        self.assertEqual(self.meta.count("upload_file"), 1)
        self.assertEqual(self.meta.count("publish"), 1)

    def test_slow_upload_does_not_consume_the_processing_budget(self):
        self.ready()
        original = self.meta.upload_file
        def slow_upload(*args):
            original(*args)
            self.now += timedelta(minutes=20)
        self.meta.upload_file = slow_upload
        self.now += timedelta(hours=1, minutes=1)
        self.service.tick()
        job = self.service.store.list_jobs()[0]
        self.assertEqual(job["metadata"]["processing_started_at"], self.now.isoformat())
        self.assertEqual(job["metadata"]["upload_completed_at"], self.now.isoformat())
        self.meta.state = "IN_PROGRESS"
        self.now += timedelta(minutes=1)
        self.service.tick()
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "processing")

    def test_interrupted_upload_observation_starts_a_fresh_processing_budget(self):
        _, job = self.first_upload()
        self.service.store.update_job(job["id"], status="uploading")
        self.meta.state = "IN_PROGRESS"
        self.now += timedelta(hours=2)
        self.service.tick()
        saved = self.service.store.get_job(job["id"])
        self.assertEqual(saved["status"], "processing")
        self.assertEqual(saved["metadata"]["processing_started_at"], self.now.isoformat())
        self.assertEqual(self.meta.count("create_reel"), 1)
        self.assertEqual(self.meta.count("upload_file"), 1)

    def timed_out_processing_job(self):
        row, job = self.first_upload()
        self.meta.state = "IN_PROGRESS"
        self.now += timedelta(minutes=6)
        self.service.tick()
        failed = self.service.store.get_job(job["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error"], PROCESSING_TIMEOUT_ERROR)
        return row, failed

    def test_resume_reuses_finished_container_and_preserves_original_schedule_and_budget(self):
        _, job = self.timed_out_processing_job()
        self.meta.state = "FINISHED"
        self.now += timedelta(minutes=20)
        result = self.service.resume(job["id"])["job"]
        self.assertEqual(result["status"], "published")
        for key in ("id", "reel_id", "version_id", "sha256", "container_id", "scheduled_at", "local_date"):
            self.assertEqual(result[key], job[key])
        self.assertEqual(result["metadata"]["processing_started_at"], job["metadata"]["processing_started_at"])
        self.assertEqual(result["metadata"]["previous_processing_error"], PROCESSING_TIMEOUT_ERROR)
        self.assertEqual(result["metadata"]["recovery_count"], 1)
        self.assertEqual(self.meta.count("create_reel"), 1)
        self.assertEqual(self.meta.count("upload_file"), 1)
        self.assertEqual(self.meta.count("publish"), 1)
        self.meta.calls.clear()
        self.service.save_schedule({"enabled": False})
        self.assertEqual(self.service.resume(job["id"])["job"]["status"], "published")
        self.assertEqual(self.meta.calls, [])

    def test_resume_in_progress_stays_failed_and_waits_for_the_same_container(self):
        _, job = self.timed_out_processing_job()
        result = self.service.resume(job["id"])
        self.assertTrue(result["resume_pending"])
        self.assertEqual(result["job"]["status"], "failed")
        self.assertEqual(result["job"]["error"], PROCESSING_TIMEOUT_ERROR)
        self.assertEqual(self.meta.count("create_reel"), 1)
        self.assertEqual(self.meta.count("upload_file"), 1)
        self.assertEqual(self.meta.count("publish"), 0)
        self.meta.state = "FINISHED"
        self.assertEqual(self.service.resume(job["id"])["job"]["status"], "published")
        self.assertEqual(self.meta.count("create_reel"), 1)
        self.assertEqual(self.meta.count("publish"), 1)

    def test_resume_remote_published_is_held_for_reconciliation_without_reposting(self):
        _, job = self.timed_out_processing_job()
        self.meta.state = "PUBLISHED"
        result = self.service.resume(job["id"])["job"]
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(self.meta.count("publish"), 0)
        with self.assertRaisesRegex(LibraryError, "reconcile ambiguous"):
            self.service.resume(job["id"])
        self.assertEqual(self.meta.count("publish"), 0)

    def test_resume_is_limited_to_processing_timeout_and_the_original_local_day(self):
        _, job = self.timed_out_processing_job()
        self.meta.calls.clear()
        self.service.store.update_job(job["id"], error="Another failure")
        with self.assertRaisesRegex(LibraryError, "Only a failed pre-publication"):
            self.service.resume(job["id"])
        self.service.store.update_job(job["id"], error=PROCESSING_TIMEOUT_ERROR)
        self.now += timedelta(days=1)
        with self.assertRaisesRegex(LibraryError, "original local calendar day"):
            self.service.resume(job["id"])
        self.assertEqual(self.meta.calls, [])

    def test_resume_rechecks_rights_before_any_remote_operation(self):
        row, job = self.timed_out_processing_job()
        self.service.store.declare_rights(row["video_id"], "denied", "Permission withdrawn")
        self.meta.calls.clear()
        with self.assertRaisesRegex(LibraryError, "source permission"):
            self.service.resume(job["id"])
        self.assertEqual(self.meta.calls, [])
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "failed")

    def test_resume_rejects_a_changed_file_before_any_remote_operation(self):
        _, job = self.timed_out_processing_job()
        Path(job["local_video_path"]).write_bytes(b"not the approved render")
        self.meta.calls.clear()
        with self.assertRaisesRegex(LibraryError, "MP4 changed"):
            self.service.resume(job["id"])
        self.assertEqual(self.meta.calls, [])

    def test_resume_rejects_a_changed_account(self):
        _, job = self.timed_out_processing_job()
        self.service.store.upsert_account("654321", "indianrightwing_geopolitics", "BUSINESS")
        self.meta.calls.clear()
        with self.assertRaisesRegex(LibraryError, "account changed"):
            self.service.resume(job["id"])
        self.assertEqual(self.meta.calls, [])

    def test_resume_rejects_a_newly_approved_render_version(self):
        row, job = self.timed_out_processing_job()
        revised = self.reel("new-recovery-version", revision_of=str(self.root / "reel-0" / "recipe.json"))
        self.assertEqual(revised["reel_id"], row["reel_id"])
        self.meta.calls.clear()
        with self.assertRaisesRegex(LibraryError, "render version changed"):
            self.service.resume(job["id"])
        self.assertEqual(self.meta.calls, [])

    def test_power_guard_is_created_only_for_background_start_and_tracks_schedule(self):
        guard = Mock()
        guard.status.return_value = {"active": False}
        factory = Mock(return_value=guard)
        self.service._power_guard_factory = factory
        self.authorize()
        factory.assert_not_called()
        self.assertIsNone(self.service.power_guard)
        self.service.start()
        factory.assert_called_once_with()
        guard.sync.assert_any_call(False)
        self.service.save_schedule({"enabled": True})
        guard.sync.assert_any_call(True)
        self.service.save_schedule({"enabled": False})
        self.assertFalse(guard.sync.call_args.args[0])
        self.service.close()
        guard.close.assert_called_once_with()
        self.assertIsNone(self.service.power_guard)

    def test_paused_schedule_does_not_advance_an_uploaded_container(self):
        _, job = self.first_upload()
        self.service.save_schedule({"enabled": False})
        previous_calls = len(self.meta.calls)
        self.now += timedelta(minutes=1)
        self.service.tick()
        self.assertEqual(len(self.meta.calls), previous_calls)
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "processing")

    def test_missing_or_changed_mp4_is_not_uploaded(self):
        self.ready()
        job = self.service.store.list_jobs()[0]
        Path(job["local_video_path"]).write_bytes(b"changed unreviewed file")
        self.now += timedelta(hours=1)
        self.service.tick()
        self.assertEqual(self.meta.count("create_reel"), 0)
        self.assertEqual(self.meta.count("upload_file"), 0)
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "skipped")

    def test_revoked_approval_during_processing_stops_before_publication(self):
        row, job = self.first_upload()
        self.service.store.library.update_reel_status(row["reel_id"], "draft")
        self.now += timedelta(minutes=1)
        self.service.tick()
        self.assertEqual(self.meta.count("publish"), 0)
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "failed")

    def test_rights_revoked_during_processing_stops_before_publication(self):
        row, job = self.first_upload()
        self.service.store.declare_rights(row["video_id"], "denied", "Permission revoked")
        self.now += timedelta(minutes=1)
        self.service.tick()
        self.assertEqual(self.meta.count("publish"), 0)
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "failed")

    def test_render_approval_withdrawn_during_processing_stops_publication(self):
        row, job = self.first_upload()
        self.service.store.clear_approval(row["reel_id"])
        self.now += timedelta(minutes=1)
        self.service.tick()
        self.assertEqual(self.meta.count("publish"), 0)
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "failed")

    def test_new_version_during_processing_stops_old_render_publication(self):
        row, job = self.first_upload()
        self.reel("revision", start=0, revision_of=str(self.root / "reel-0" / "recipe.json"))
        self.now += timedelta(minutes=1)
        self.service.tick()
        self.assertEqual(self.meta.count("publish"), 0)
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "failed")
        self.assertNotEqual(self.service.store.library.get_reel(row["reel_id"])["version_id"], job["version_id"])

    def test_quota_failure_prevents_container_creation(self):
        self.ready()
        self.meta.quota_used = 100
        self.now += timedelta(hours=1)
        self.service.tick()
        self.assertEqual(self.meta.count("create_reel"), 0)
        self.assertEqual(self.service.store.list_jobs()[0]["status"], "failed")

    def test_metrics_store_observations_and_leave_missing_values_unknown(self):
        _, job = self.first_upload()
        self.now += timedelta(minutes=1)
        self.service.tick()
        result = self.service.refresh_metrics()
        self.assertEqual(result["unavailable"], 1)
        self.assertEqual(self.service.store.list_metrics(), [])
        self.meta.insights = {"data": [{"name": "views", "values": [{"value": 1000}]},
                                         {"name": "likes", "total_value": {"value": 50}},
                                         {"name": "shares", "values": [{"value": None}]}]}
        result = self.service.refresh_metrics()
        self.assertEqual(result["saved"], 1)
        saved = self.service.store.list_metrics()[0]["metrics"]
        self.assertEqual(saved, {"views": 1000, "likes": 50})

    def test_manual_test_posts_exactly_one_while_schedule_stays_paused(self):
        self.authorize()
        row = self.reel("manual-test")
        other = self.reel("later-reel", start=60)
        self.meta.calls.clear()
        first = self.service.test_post(row["reel_id"], version_id=row["version_id"])
        self.assertEqual(first["job"]["status"], "processing")
        self.assertFalse(first["schedule_enabled"])
        self.assertTrue(first["job"]["metadata"]["manual_test"])
        self.assertEqual(first["job"]["local_date"], "2026-11-26")
        self.assertEqual(first["job"]["slot_time"], "08:00")
        self.now += timedelta(seconds=30)
        result = self.service.test_post(row["reel_id"])
        self.assertEqual(result["job"]["status"], "published")
        self.assertEqual(result["job"]["permalink"], "https://www.instagram.com/reel/test-post-1/")
        self.assertFalse(self.service.store.get_settings()["enabled"])
        self.assertEqual(self.meta.count("create_reel"), 1)
        self.assertEqual(self.meta.count("upload_file"), 1)
        self.assertEqual(self.meta.count("publish"), 1)
        self.service.tick()
        again = self.service.test_post(row["reel_id"])
        self.assertEqual(again["job"]["id"], first["job"]["id"])
        self.assertEqual(self.meta.count("publish"), 1)
        self.assertEqual(len(self.service.store.list_jobs()), 1)
        self.assertEqual(self.service.store.library.get_reel(other["reel_id"])["status"], "approved")

    def test_manual_test_rejects_unapproved_rights_and_stale_fingerprints_before_upload(self):
        self.authorize()
        row = self.reel("manual-readiness")
        self.meta.calls.clear()
        self.service.store.library.update_reel_status(row["reel_id"], "draft")
        with self.assertRaisesRegex(LibraryError, "not ready"):
            self.service.test_post(row["reel_id"])
        self.service.store.library.update_reel_status(row["reel_id"], "approved")
        self.service.store.approve_version(row["reel_id"])
        self.service.store.declare_rights(row["video_id"], "denied", "Not permitted")
        with self.assertRaisesRegex(LibraryError, "permission is denied"):
            self.service.test_post(row["reel_id"])
        self.service.store.declare_rights(row["video_id"], "confirmed", "Owner permission")
        self.service.store.clear_approval(row["reel_id"])
        with self.assertRaisesRegex(LibraryError, "Current render needs approval"):
            self.service.test_post(row["reel_id"])
        self.service.store.approve_version(row["reel_id"])
        Path(self.service.store.library.get_reel(row["reel_id"])["local_video_path"]).write_bytes(b"unreviewed replacement")
        with self.assertRaisesRegex(LibraryError, "changed after approval"):
            self.service.test_post(row["reel_id"])
        self.assertEqual(self.meta.calls, [])
        self.assertEqual(self.service.store.list_jobs(), [])

    def test_manual_test_rights_revocation_stops_resume_and_failed_job_is_not_replaced(self):
        self.authorize()
        row = self.reel("manual-revoked")
        job = self.service.test_post(row["reel_id"])["job"]
        self.service.store.declare_rights(row["video_id"], "denied", "Permission withdrawn")
        self.meta.calls.clear()
        result = self.service.test_post(row["reel_id"])["job"]
        self.assertEqual(result["status"], "failed")
        self.assertIn("source permission", result["error"])
        self.assertEqual(self.meta.calls, [])
        self.service.store.declare_rights(row["video_id"], "confirmed", "Permission restored")
        self.assertEqual(self.service.test_post(row["reel_id"])["job"]["id"], job["id"])
        self.assertEqual(self.meta.calls, [])

    def test_manual_test_new_render_during_processing_does_not_publish_old_version(self):
        self.authorize()
        row = self.reel("manual-revised")
        self.service.test_post(row["reel_id"])
        new = self.reel("new-manual-version", revision_of=str(self.root / "manual-revised" / "recipe.json"))
        self.assertEqual(new["reel_id"], row["reel_id"])
        self.meta.calls.clear()
        result = self.service.test_post(row["reel_id"])["job"]
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.meta.calls, [])

    def test_manual_test_account_change_cannot_redirect_the_old_test(self):
        self.authorize()
        row = self.reel("manual-account")
        self.service.test_post(row["reel_id"])
        self.service.store.upsert_account("654321", "indianrightwing_geopolitics", "BUSINESS")
        self.meta.calls.clear()
        with self.assertRaisesRegex(LibraryError, "account changed"):
            self.service.test_post(row["reel_id"])
        self.assertEqual(self.meta.calls, [])
        self.assertEqual(len(self.service.store.list_jobs(account_id="123456")), 1)
        self.assertEqual(self.service.store.list_jobs(account_id="654321"), [])

    def test_manual_exception_cannot_advance_an_ordinary_paused_job(self):
        _, job = self.first_upload()
        self.service.save_schedule({"enabled": False})
        self.meta.calls.clear()
        with self.assertRaisesRegex(LibraryError, "explicitly requested manual"):
            self.service._advance(job, self.meta, "fake-token", self.now, test_job_id=job["id"])
        self.assertEqual(self.meta.calls, [])
        self.assertEqual(self.service.store.get_job(job["id"])["status"], "processing")

    def test_manual_uncertain_publication_is_never_replayed_and_blocks_another_test(self):
        self.authorize()
        row = self.reel("manual-uncertain")
        other = self.reel("other-manual", start=70)
        first = self.service.test_post(row["reel_id"])["job"]
        self.meta.failures["publish"] = InstagramAPIError("Publication response lost", uncertain=True)
        result = self.service.test_post(row["reel_id"])["job"]
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(self.meta.count("publish"), 1)
        self.assertEqual(self.meta.count("create_reel"), 1)
        self.assertEqual(self.service.test_post(row["reel_id"])["job"]["id"], first["id"])
        self.assertEqual(self.meta.count("publish"), 1)
        with self.assertRaisesRegex(LibraryError, "active or uncertain"):
            self.service.test_post(other["reel_id"])
        self.assertFalse(self.service.store.get_settings()["enabled"])

    def test_manual_test_uses_worker_lock_before_creating_any_job(self):
        self.authorize()
        row = self.reel("manual-busy")
        self.meta.calls.clear()
        self.service._tick_lock.acquire()
        try:
            with self.assertRaisesRegex(LibraryError, "worker is busy"):
                self.service.test_post(row["reel_id"])
        finally:
            self.service._tick_lock.release()
        self.assertEqual(self.service.store.list_jobs(), [])
        self.assertEqual(self.meta.calls, [])

    def test_disconnect_pauses_and_removes_account_token(self):
        self.ready()
        result = self.service.disconnect()
        self.assertFalse(result["connected"])
        self.assertFalse(self.service.store.get_settings()["enabled"])
        self.assertFalse(self.service.store.get_account()["connected"])
        self.assertNotIn("account:123456", self.secrets.values)
        self.service.tick()
        self.assertEqual(self.meta.calls, [])


if __name__ == "__main__":
    unittest.main()
