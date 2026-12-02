"""Local Instagram HTTP integration, without Meta requests or Keychain writes."""
import hashlib
import http.client
import json
import stat
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

from clip_pipeline.instagram_callback import LocalInstagramCallback, callback_certificate
from clip_pipeline.instagram_client import InstagramClient, SCOPES
from clip_pipeline.instagram_service import InstagramService
from clip_pipeline.library import LibraryError
from clip_pipeline.library_server import create_server


class FakeSecrets:
    def __init__(self):
        self.values = {}

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        self.values[name] = value

    def delete(self, name):
        self.values.pop(name, None)


class InstagramHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.secrets = FakeSecrets()
        self.client = Mock(spec=InstagramClient)
        self.client.exchange_code.return_value = {"access_token": "user-token-never-return-to-browser", "expires_in": 5184000}
        self.client.permissions.return_value = list(SCOPES)
        self.client.find_account.return_value = {
            "account_id": "123456789", "username": "indianrightwing_geopolitics", "account_type": "BUSINESS",
            "page_id": "987654321", "page_name": "Example page", "page_access_token": "page-token-never-return-to-browser"}
        self.clock = lambda: datetime(2026, 11, 26, 2, 30, tzinfo=timezone.utc)  # 08:00 IST
        self.service = InstagramService(self.root / "library.sqlite3", secrets=self.secrets,
                                        client_factory=lambda version: self.client, clock=self.clock)
        self.addCleanup(self.service.close)
        self.server = create_server(self.service.store.library, port=0, instagram=self.service)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.port = self.server.server_port
        self.origin = "http://127.0.0.1:" + str(self.port)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, route, body=None, headers=None, raw=False):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)
        payload = json.dumps(body).encode() if body is not None else None
        options = {"Content-Type": "application/json", "Origin": self.origin} if body is not None else {}
        options.update(headers or {})
        connection.request(method, route, body=payload, headers=options)
        response = connection.getresponse()
        data, status, response_headers = response.read(), response.status, dict(response.getheaders())
        connection.close()
        return status, response_headers, data if raw else json.loads(data)

    def configure(self):
        status, _, result = self.request("POST", "/api/instagram/config", {
            "app_id": "1234567890", "app_secret": "test-app-secret-0123456789",
            "config_id": "7788990011", "redirect_uri": "https://localhost:8879/instagram/callback",
            "graph_version": "v27.0", "expected_username": "indianrightwing_geopolitics"})
        self.assertEqual(status, 200, result)
        return result

    def start_authorization(self):
        self.configure()
        status, _, result = self.request("POST", "/api/instagram/connect", {})
        self.assertEqual(status, 200, result)
        fields = parse_qs(urlsplit(result["authorization_url"]).query)
        return fields["state"][0], result

    def authorize(self):
        nonce, _ = self.start_authorization()
        redirect = "https://localhost:8879/instagram/callback?" + urlencode({"state": nonce, "code": "one-use-private-code"})
        status, _, result = self.request("POST", "/api/instagram/complete", {"redirect_url": redirect})
        self.assertEqual(status, 200, result)
        return result

    def register_reel(self, name="fixture"):
        folder = self.root / name
        folder.mkdir()
        video = folder / "reel.mp4"
        video.write_bytes(("fixture-mp4-" + name).encode())
        recipe = {"source_url": "https://youtu.be/jgQH_kplVsc", "start": 10, "end": 35,
                  "question": "Could this change everything?", "speaker_name": "Guest",
                  "credit": "Example show · Published 26 Nov 2026", "rights": {"status": "unverified"},
                  "output_video_path": str(video), "output_sha256": hashlib.sha256(video.read_bytes()).hexdigest()}
        path = folder / "recipe.json"
        path.write_text(json.dumps(recipe))
        return self.service.store.library.import_recipe(path)

    def test_series_api_preview_apply_cancel_guards_no_network_or_approval(self):
        self.service.store.upsert_account("123456789","indianrightwing_geopolitics")
        reel=self.register_reel("series-http")
        version=self.service.store.library.get_reel(reel["reel_id"])["versions"][0]
        payload={"schema_version":1,"series_key":"http-fixture","account_id":"123456789","time_zone":"Asia/Kolkata",
                 "not_before":"2050-01-04T00:00:00+05:30","actor":"assistant","authorization_note":"Fixture instruction",
                 "entries":[{"sequence":1,"reel_id":reel["reel_id"],"version_id":version["id"],"sha256":version["sha256"],"local_date":"2050-01-04","slot_time":"09:00"}]}
        before=self.service.store.dbpath.read_bytes()
        status,_,preview=self.request("POST","/api/instagram/series",{"payload":payload})
        self.assertEqual(status,200,preview)
        self.assertFalse(preview["applied"])
        self.assertEqual(before,self.service.store.dbpath.read_bytes())
        status,_,result=self.request("POST","/api/instagram/series",{"payload":payload,"apply":True})
        self.assertEqual(status,200,result)
        self.assertTrue(result["applied"])
        status,_,state=self.request("GET","/api/instagram/series")
        self.assertEqual(status,200)
        self.assertEqual(state["entries"][0]["effective_state"],"blocked")
        self.assertEqual(self.service.store.list_jobs(),[])
        self.assertEqual(self.service.store.library.get_reel(reel["reel_id"])["status"],"draft")
        self.assertEqual(self.request("POST","/api/instagram/series",{"payload":payload,"now":"2050-01-04"})[0],400)
        self.assertEqual(self.request("GET","/api/instagram/series?now=2050-01-04")[0],400)
        self.assertEqual(self.request("POST","/api/instagram/series?now=2050-01-04",{"payload":payload})[0],400)
        self.assertEqual(self.request("POST","/api/instagram/series",{"payload":payload},headers={"Origin":"https://evil.example"})[0],403)
        status,_,cancel=self.request("POST","/api/instagram/series/http-fixture/cancel",{"expected_digest":result["digest"],"reason":"Fixture cancellation"})
        self.assertEqual(status,200,cancel)
        self.assertFalse(cancel["applied"])
        self.assertEqual(self.client.mock_calls,[])
        self.assertEqual(self.secrets.values,{})

    def test_unconfigured_status_has_stable_shape_and_does_not_connect_or_start_worker(self):
        status, headers, result = self.request("GET", "/api/instagram/status")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertTrue({"configured", "connected", "account", "oauth", "schedule", "summary", "queue", "ranked_reels", "worker"} <= result.keys())
        self.assertFalse(result["configured"])
        self.assertFalse(result["connected"])
        self.assertFalse(result["schedule"]["enabled"])
        self.assertEqual(result["schedule"]["time_zone"], "Asia/Kolkata")
        self.assertEqual(len(result["schedule"]["slots"]), 5)
        self.assertFalse(result["worker"]["running"])
        self.assertEqual(self.client.mock_calls, [])
        self.assertEqual(self.secrets.values, {})

    def test_oauth_configuration_completion_and_status_never_return_secrets_or_activate_posting(self):
        result = self.authorize()
        self.assertTrue(result["connected"])
        self.assertEqual(result["account"]["username"], "indianrightwing_geopolitics")
        self.assertFalse(result["schedule_enabled"])
        status, _, state = self.request("GET", "/api/instagram/status")
        self.assertEqual(status, 200)
        self.assertTrue(state["configured"])
        self.assertTrue(state["connected"])
        self.assertEqual(state["oauth"]["config_id"], "7788990011")
        self.assertFalse(state["schedule"]["enabled"])
        self.client.exchange_code.assert_called_once()
        self.client.permissions.assert_called_once_with("user-token-never-return-to-browser")
        self.client.create_reel.assert_not_called()
        with self.service.store._db() as db:
            database = "\n".join(db.iterdump())
        browser = json.dumps([result, state])
        for secret in ["test-app-secret-0123456789", "user-token-never-return-to-browser",
                       "page-token-never-return-to-browser", "one-use-private-code"]:
            self.assertNotIn(secret, browser)
            self.assertNotIn(secret, database)
        self.assertIn("account:123456789", self.secrets.values)

    def test_http_callback_cannot_exchange_code_and_correct_completion_is_single_use(self):
        nonce, result = self.start_authorization()
        parsed = urlsplit(result["authorization_url"])
        self.assertEqual(parsed.hostname, "www.facebook.com")
        self.assertNotIn("scope", parse_qs(parsed.query))
        query = urlencode({"state": nonce, "code": "one-use-private-code"})
        status, _, result = self.request("GET", "/instagram/callback?" + query)
        self.assertEqual(status, 400)
        self.assertIn("HTTPS", result["error"])
        self.client.exchange_code.assert_not_called()
        redirect = "https://localhost:8879/instagram/callback?" + query
        self.assertEqual(self.request("POST", "/api/instagram/complete", {"redirect_url": redirect})[0], 200)
        status, _, result = self.request("POST", "/api/instagram/complete", {"redirect_url": redirect})
        self.assertEqual(status, 400)
        self.assertIn("already used", result["error"])
        self.client.exchange_code.assert_called_once()

    def test_cross_origin_mutations_and_spoofed_hosts_are_rejected_before_side_effects(self):
        for route in ["config", "connect", "complete", "disconnect", "schedule", "queue/plan", "metrics/refresh", "sources/1/rights"]:
            with self.subTest(route=route):
                status, _, _ = self.request("POST", "/api/instagram/" + route, {}, {"Origin": "https://attacker.example"})
                self.assertEqual(status, 403)
        for headers in [{"Sec-Fetch-Site": "cross-site"}, {"Referer": "https://attacker.example/"}]:
            with self.subTest(headers=headers):
                self.assertEqual(self.request("POST", "/api/instagram/connect", {}, headers)[0], 403)
        self.assertEqual(self.request("GET", "/api/instagram/status", headers={"Host": "attacker.example:" + str(self.port)})[0], 403)
        self.assertEqual(self.secrets.values, {})
        self.assertEqual(self.client.mock_calls, [])
        self.assertFalse(self.service.store.get_settings()["enabled"])

    def test_rights_approval_and_editorial_score_control_version_bound_queue(self):
        self.authorize()
        imported = self.register_reel()
        reel_id, video_id = imported["reel_id"], imported["video_id"]
        state = self.request("GET", "/api/instagram/status")[2]
        self.assertEqual(state["summary"]["eligible_reels"], 0)
        self.assertFalse(state["ranked_reels"][0]["eligible"])
        self.assertEqual(self.request("POST", "/api/instagram/queue/plan", {})[2]["created"], 0)
        self.assertEqual(self.request("POST", f"/api/instagram/sources/{video_id}/rights", {
            "status": "permission_granted", "evidence": "Temporary test fixture owned by test"})[0], 200)
        self.assertEqual(self.request("PATCH", f"/api/reels/{reel_id}", {"status": "approved"})[0], 200)
        self.assertEqual(self.request("POST", f"/api/instagram/reels/{reel_id}/score", {"score": 96, "note": "Strong opening"})[0], 200)
        state = self.request("GET", "/api/instagram/status")[2]
        self.assertEqual(state["summary"]["eligible_reels"], 1)
        self.assertEqual(state["ranked_reels"][0]["editorial_score"], 96)
        status, _, result = self.request("POST", "/api/instagram/schedule", {"enabled": True})
        self.assertEqual(status, 200, result)
        self.assertTrue(result["schedule"]["enabled"])
        self.assertEqual(len(result["schedule"]["slots"]), 5)
        jobs = self.request("GET", "/api/instagram/status")[2]["queue"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["version_id"], imported["version_id"])
        self.assertEqual(jobs[0]["reel_id"], reel_id)
        self.assertEqual(jobs[0]["status"], "scheduled")
        self.assertEqual(jobs[0]["account_id"], "123456789")
        self.assertEqual(self.request("POST", "/api/instagram/queue/plan", {})[2]["created"], 0)
        self.client.create_reel.assert_not_called()
        self.client.publish.assert_not_called()

    def test_invalid_setup_and_unknown_routes_return_errors_without_token_side_effects(self):
        for route, body in [("config", {"app_id": "bad", "app_secret": "bad"}),
                            ("schedule", {"enabled": True}), ("complete", {"redirect_url": "https://attacker.example/instagram/callback"}),
                            ("sources/999/rights", {"status": "permission_granted", "evidence": "Fixture"}),
                            ("reels/999/score", {"score": 999})]:
            with self.subTest(route=route):
                status, _, result = self.request("POST", "/api/instagram/" + route, body)
                self.assertEqual(status, 400)
                self.assertIn("error", result)
        for method, route, body in [("POST", "/api/instagram/unknown", {}),
                                    ("GET", "/api/instagram/connect", None),
                                    ("PUT", "/api/instagram/config", {})]:
            with self.subTest(method=method, route=route):
                self.assertEqual(self.request(method, route, body)[0], 404)
        status, headers, _ = self.request("OPTIONS", "/api/instagram/config")
        self.assertEqual(status, 405)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(self.secrets.values, {})
        self.assertEqual(self.client.mock_calls, [])

    def test_disconnect_pauses_publishing_and_removes_saved_account_authorization(self):
        self.authorize()
        self.assertEqual(self.request("POST", "/api/instagram/schedule", {"enabled": True})[0], 200)
        status, _, result = self.request("POST", "/api/instagram/disconnect", {})
        self.assertEqual(status, 200)
        self.assertFalse(result["connected"])
        self.assertFalse(result["schedule_enabled"])
        self.assertNotIn("account:123456789", self.secrets.values)
        self.assertIn("app-secret", self.secrets.values)
        state = self.request("GET", "/api/instagram/status")[2]
        self.assertFalse(state["connected"])
        self.assertFalse(state["schedule"]["enabled"])
        self.client.publish.assert_not_called()

    def test_missing_required_meta_grants_do_not_save_account_authorization(self):
        nonce, _ = self.start_authorization()
        self.client.permissions.return_value = ["instagram_basic"]
        redirect = "https://localhost:8879/instagram/callback?" + urlencode({"state": nonce, "code": "private-code"})
        status, _, result = self.request("POST", "/api/instagram/complete", {"redirect_url": redirect})
        self.assertEqual(status, 400)
        self.assertIn("missing permissions", result["error"])
        self.assertFalse(self.request("GET", "/api/instagram/status")[2]["connected"])
        self.assertEqual(set(self.secrets.values), {"app-secret"})
        self.client.find_account.assert_not_called()


class InstagramCallbackCertificateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_certificate_generation_is_local_and_key_private_before_openssl_runs(self):
        def generate(arguments, **options):
            key = Path(arguments[arguments.index("-keyout") + 1])
            certificate = Path(arguments[arguments.index("-out") + 1])
            self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(key.parent.stat().st_mode), 0o700)
            config = Path(arguments[arguments.index("-config") + 1]).read_text()
            self.assertIn("subjectAltName=DNS:localhost,IP:127.0.0.1", config)
            self.assertIn("basicConstraints=CA:FALSE", config)
            key.write_text("temporary-test-private-key")
            certificate.write_text("temporary-test-certificate")
            return SimpleNamespace(returncode=0)
        with patch("clip_pipeline.instagram_callback.subprocess.run", side_effect=generate) as run:
            certificate, key = callback_certificate(self.root / "tls")
        self.assertTrue(certificate.is_file())
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
        self.assertEqual(run.call_count, 1)
        command = run.call_args.args[0]
        self.assertEqual(command[0], "/usr/bin/openssl")
        self.assertNotIn("add-trusted-cert", command)
        self.assertNotIn("security", command)

    def test_existing_certificate_is_reused_and_loose_private_key_permissions_repaired(self):
        directory = self.root / "tls"
        directory.mkdir()
        certificate, key = directory / "localhost-cert.pem", directory / "localhost-key.pem"
        certificate.write_text("certificate")
        key.write_text("key")
        key.chmod(0o644)
        with patch("clip_pipeline.instagram_callback.subprocess.run") as run:
            self.assertEqual(callback_certificate(directory), (certificate, key))
        run.assert_not_called()
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)

    def test_generation_error_is_controlled_without_disclosing_openssl_output(self):
        with patch("clip_pipeline.instagram_callback.subprocess.run", return_value=SimpleNamespace(returncode=1, stderr=b"private-key-content")):
            with self.assertRaisesRegex(LibraryError, "Could not create") as raised:
                callback_certificate(self.root / "failed-tls")
        self.assertNotIn("private-key-content", str(raised.exception))
        self.assertEqual(stat.S_IMODE((self.root / "failed-tls" / "localhost-key.pem").stat().st_mode), 0o600)

    def test_callback_refuses_remote_or_http_binding_before_certificate_or_socket(self):
        service = SimpleNamespace(store=SimpleNamespace(dbpath=self.root / "library.sqlite3"))
        for uri in ["http://localhost:8879/instagram/callback", "https://remote.example:8879/instagram/callback", "https://localhost/instagram/callback"]:
            with self.subTest(uri=uri), patch("clip_pipeline.instagram_callback.callback_certificate") as certificate:
                with self.assertRaises(LibraryError):
                    LocalInstagramCallback(service, uri)
                certificate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
