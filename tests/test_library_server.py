import http.client
import json
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path

from clip_pipeline.library import LibraryError, LibraryStore
from clip_pipeline.library_server import MAX_BODY, LibraryHandler, create_server


class LibraryHTTPTests(unittest.TestCase):
    def test_cancelled_video_request_does_not_send_an_error_after_media_headers(self):
        handler = SimpleNamespace(_guard=Mock(return_value=True), path='/api/reels/1/media',
                                  server=SimpleNamespace(store=object()),
                                  _media=Mock(side_effect=BrokenPipeError()), _json=Mock())
        LibraryHandler.do_GET(handler)
        handler._media.assert_called_once_with(1, False)
        handler._json.assert_not_called()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.store = LibraryStore(self.root / "library.sqlite3")
        self.server = create_server(self.store, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, route, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        payload = json.dumps(body).encode() if body is not None else None
        options = {"Content-Type": "application/json"} if body is not None else {}
        options.update(headers or {})
        connection.request(method, route, body=payload, headers=options)
        response = connection.getresponse()
        data, response_headers, status = response.read(), dict(response.getheaders()), response.status
        connection.close()
        return status, response_headers, data

    def registered_reel(self):
        folder = self.root / "finished"
        folder.mkdir()
        (folder / "reel.mp4").write_bytes(b"0123456789abcdef")
        (folder / "recipe.json").write_text(json.dumps({"source_url": "https://youtu.be/jgQH_kplVsc", "start": 10, "end": 30, "question": "Why does this matter?"}))
        status, _, body = self.request("POST", "/api/runs/import", {"path": str(folder / "recipe.json")})
        self.assertEqual(status, 200, body)
        return json.loads(body)["reel_ids"][0]

    def test_health_dashboard_and_video_upsert(self):
        status, _, body = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["local_only"])
        status, headers, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn(b"admin.js", body)
        status, _, body = self.request("POST", "/api/videos", {"url": "https://youtu.be/jgQH_kplVsc", "title": "Interview"}, {"Origin": self.origin})
        self.assertEqual(status, 200, body)
        identifier = json.loads(body)["id"]
        status, _, body = self.request("GET", f"/api/videos/{identifier}")
        self.assertEqual(json.loads(body)["status"], "queued")
        self.assertEqual(self.request("GET", "/api/videos/999")[0], 404)
        self.assertEqual(len(json.loads(self.request("GET", "/api/videos")[2])["videos"]), 1)

    def test_import_link_edit_and_review_status(self):
        identifier = self.registered_reel()
        status, _, body = self.request("POST", f"/api/reels/{identifier}/links", {"url": "https://drive.google.com/file/d/review", "provider": "drive", "label": "Review"})
        self.assertEqual(status, 201, body)
        link_id = json.loads(body)["id"]
        status, _, body = self.request("PUT", f"/api/links/{link_id}", {"url": "https://example.com/shared", "label": "Shared copy"})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["label"], "Shared copy")
        self.assertEqual(self.request("PATCH", f"/api/reels/{identifier}", {"status": "reviewed"})[0], 200)
        status, _, body = self.request("GET", f"/api/reels/{identifier}")
        reel = json.loads(body)
        self.assertEqual(reel["status"], "reviewed")
        self.assertEqual(reel["version_count"], 1)
        self.assertEqual(reel["shared_links"][0]["url"], "https://example.com/shared")
        self.assertEqual(len(json.loads(self.request("GET", "/api/reels?video_id=1")[2])["reels"]), 1)

    def test_review_events_attribute_portal_user_and_explicit_assistant(self):
        identifier = self.registered_reel()
        status, _, body = self.request("PATCH", f"/api/reels/{identifier}", {"status": "reviewed"})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["id"], identifier)  # Preserve plain Reel response.
        tracker = self.server.instagram.store
        self.assertEqual(tracker.daily_review_status()["by_actor"]["user"], 1)
        status, _, body = self.request("PATCH", f"/api/reels/{identifier}", {
            "status": "blocked", "review_actor": "assistant", "review_note": "Inspected current render; needs caption repair."})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["status"], "blocked")
        progress = tracker.daily_review_status()
        self.assertEqual(progress["by_actor"]["assistant"], 1)
        self.assertEqual(progress["total_reviewed"], 1)
        self.assertEqual(self.request("PATCH", f"/api/reels/{identifier}", {
            "status": "reviewed", "review_actor": "legacy"})[0], 400)
        self.assertEqual(len(tracker.daily_review_status()["events"]), 2)

    def test_failed_or_stale_approval_records_no_review_event(self):
        identifier = self.registered_reel()
        current = self.store.get_reel(identifier)
        route = f"/api/reels/{identifier}"
        self.assertEqual(self.request("PATCH", route, {
            "status": "approved", "version_id": current["version_id"] + 1})[0], 400)
        (self.root / "finished" / "reel.mp4").write_bytes(b"changed after review")
        self.assertEqual(self.request("PATCH", route, {
            "status": "approved", "version_id": current["version_id"]})[0], 400)
        self.assertEqual(self.store.get_reel(identifier)["status"], "draft")
        self.assertEqual(self.server.instagram.store.daily_review_status()["total_reviewed"], 0)

    def test_post_review_binds_user_approval_to_current_version(self):
        identifier = self.registered_reel()
        current = self.store.get_reel(identifier)
        status, headers, body = self.request("POST", f"/api/reels/{identifier}/review", {
            "status": "approved", "version_id": current["version_id"],
        }, {"Origin": self.origin})
        self.assertEqual(status, 200, body)
        self.assertIn("application/json", headers["Content-Type"])
        reel = json.loads(body)
        self.assertEqual(reel["id"], identifier)
        self.assertEqual(reel["status"], "approved")
        self.assertEqual(reel["version_id"], current["version_id"])
        tracker = self.server.instagram.store
        events = tracker.daily_review_status()["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["actor"], "user")
        self.assertEqual(events[0]["decision"], "approved")
        self.assertEqual(events[0]["version_id"], current["version_id"])
        self.assertEqual(events[0]["sha256"], current["sha256"])
        with tracker._db() as db:
            approval = db.execute("SELECT * FROM instagram_version_approvals WHERE reel_id=?",
                                  (identifier,)).fetchone()
        self.assertEqual(approval["version_id"], current["version_id"])
        self.assertEqual(approval["sha256"], current["sha256"])
        # Legacy PATCH remains available and uses the same decision path.
        self.assertEqual(self.request("PATCH", f"/api/reels/{identifier}", {
            "status": "reviewed", "version_id": current["version_id"],
        })[0], 200)

    def test_post_review_rejects_stale_or_changed_approval_without_review_event(self):
        identifier = self.registered_reel()
        current = self.store.get_reel(identifier)
        route = f"/api/reels/{identifier}/review"
        status, _, body = self.request("POST", route, {
            "status": "approved", "version_id": current["version_id"] + 1,
        })
        self.assertEqual(status, 400, body)
        self.assertIn("changed", json.loads(body)["error"])
        (self.root / "finished" / "reel.mp4").write_bytes(b"changed after review")
        status, _, body = self.request("POST", route, {
            "status": "approved", "version_id": current["version_id"],
        })
        self.assertEqual(status, 400, body)
        self.assertIn("changed", json.loads(body)["error"])
        self.assertEqual(self.store.get_reel(identifier)["status"], "draft")
        self.assertEqual(self.server.instagram.store.daily_review_status()["events"], [])

    def test_post_review_preserves_origin_guard_and_route_methods(self):
        identifier = self.registered_reel()
        route = f"/api/reels/{identifier}/review"
        self.assertEqual(self.request("POST", route, {"status": "approved"}, {
            "Origin": "https://foreign.example",
        })[0], 403)
        self.assertEqual(self.request("PATCH", route, {"status": "reviewed"})[0], 404)
        self.assertEqual(self.request("POST", f"/api/reels/{identifier}", {
            "status": "reviewed",
        })[0], 404)
        self.assertEqual(self.store.get_reel(identifier)["status"], "draft")

    def test_admin_aliases_and_fixed_assets_do_not_expose_files(self):
        pages = [self.request("GET", route) for route in ("/", "/admin", "/admin/")]
        for status, headers, body in pages:
            self.assertEqual(status, 200)
            self.assertIn("text/html", headers["Content-Type"])
            self.assertIn(b"admin.css", body)
            self.assertIn(b"admin.js", body)
            policy = dict(part.strip().split(None, 1) for part in headers["Content-Security-Policy"].split(";") if part.strip())
            self.assertIn("'self'", policy.get("script-src", policy.get("default-src", "")))
            self.assertIn("'self'", policy.get("style-src", policy.get("default-src", "")))
        self.assertEqual(pages[0][2], pages[1][2])
        self.assertEqual(pages[1][2], pages[2][2])
        for route, mime in (("/admin.css", "text/css"), ("/admin.js", "text/javascript"), ("/account-profile.js", "text/javascript")):
            with self.subTest(asset=route):
                status, headers, body = self.request("GET", route)
                self.assertEqual(status, 200)
                self.assertIn(mime, headers["Content-Type"])
                self.assertGreater(len(body), 100)
                self.assertEqual(self.request("GET", route + "?path=/etc/passwd")[2], body)
        for route in ("/admin/../../etc/passwd", "/admin/%2e%2e/private", "/admin/secret.css"):
            self.assertEqual(self.request("GET", route)[0], 404)
        self.assertEqual(self.request("GET", "/admin.js", headers={"Host": "foreign.example"})[0], 403)

    def test_overview_matches_saved_records_and_preserves_draft_status(self):
        identifier = self.registered_reel()
        self.request("POST", "/api/videos", {"url": "https://youtu.be/pH1uKVhq3yM", "status": "queued"})
        self.request("POST", f"/api/reels/{identifier}/links", {"url": "https://example.com/review", "label": "Review"})
        before = self.request("GET", "/api/videos")[2]
        status, _, body = self.request("GET", "/api/overview")
        self.assertEqual(status, 200, body)
        overview = json.loads(body)
        self.assertEqual((overview["sources"], overview["distinct_reels"], overview["versions"], overview["shared_links"]), (2, 1, 1, 1))
        self.assertEqual(overview["source_statuses"]["queued"], 1)
        self.assertEqual(overview["source_statuses"]["completed"], 1)
        self.assertEqual(overview["reel_statuses"]["draft"], 1)
        self.assertEqual(overview["full_audio_auditioned"], 0)
        self.assertEqual(self.request("GET", "/api/videos")[2], before)

    def test_thumbnail_requires_registered_recipe_and_ignores_arbitrary_paths(self):
        identifier = self.registered_reel()
        route = f"/api/reels/{identifier}/thumbnail"
        self.assertEqual(self.request("GET", route)[0], 404)
        jpeg = b"\xff\xd8registered middle frame\xff\xd9"
        (self.root / "finished" / "qa-frame-2.jpg").write_bytes(jpeg)
        (self.root / "private.jpg").write_bytes(b"private bytes")
        status, headers, body = self.request("GET", route + "?path=" + str(self.root / "private.jpg"))
        self.assertEqual(status, 200)
        self.assertIn("image/jpeg", headers["Content-Type"])
        self.assertEqual(body, jpeg)
        self.assertEqual(int(headers["Content-Length"]), len(jpeg))
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(self.request("GET", "/api/reels/999/thumbnail")[0], 404)
        self.assertEqual(self.request("GET", route + "/../../private.jpg")[0], 404)

    def test_thumbnail_uses_latest_revision_without_falling_back_to_old_image(self):
        identifier = self.registered_reel()
        (self.root / "finished" / "qa-frame-2.jpg").write_bytes(b"\xff\xd8first\xff\xd9")
        folder = self.root / "new-camera"
        folder.mkdir()
        (folder / "reel.mp4").write_bytes(b"new rendered version")
        (folder / "recipe.json").write_text(json.dumps({"source_url": "https://youtu.be/jgQH_kplVsc", "start": 10, "end": 31,
            "question": "A revised camera?", "revision_of": str(self.root / "finished" / "recipe.json")}))
        status, _, body = self.request("POST", "/api/runs/import", {"path": str(folder / "recipe.json")})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["reel_ids"], [identifier])
        route = f"/api/reels/{identifier}/thumbnail"
        self.assertEqual(self.request("GET", route)[0], 404)
        current = b"\xff\xd8current revision\xff\xd9"
        (folder / "qa-frame-2.jpg").write_bytes(current)
        self.assertEqual(self.request("GET", route)[2], current)

    def test_media_ranges_download_and_integrity(self):
        identifier = self.registered_reel()
        route = f"/api/reels/{identifier}/media"
        status, headers, body = self.request("GET", route + "?download=1")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"0123456789abcdef")
        self.assertIn("attachment", headers["Content-Disposition"])
        status, headers, body = self.request("GET", route, headers={"Range": "bytes=2-5"})
        self.assertEqual((status, body), (206, b"2345"))
        self.assertEqual(headers["Content-Range"], "bytes 2-5/16")
        self.assertEqual(self.request("GET", route, headers={"Range": "bytes=-3"})[2], b"def")
        for value in ("bytes=99-", "bytes=3-1", "bytes=0-1,3-4", "bytes=-0"):
            with self.subTest(range=value):
                status, headers, _ = self.request("GET", route, headers={"Range": value})
                self.assertEqual(status, 416)
                self.assertEqual(headers["Content-Range"], "bytes */16")
        (self.root / "finished" / "reel.mp4").write_bytes(b"changed")
        self.assertEqual(self.request("GET", route)[0], 400)

    def test_host_and_cross_origin_mutations_are_blocked(self):
        body = {"url": "https://youtu.be/jgQH_kplVsc"}
        for headers in ({"Host": "evil.example"}, {"Origin": "https://evil.example"}, {"Origin": "null"},
                        {"Referer": "https://evil.example/page"}, {"Sec-Fetch-Site": "cross-site"}, {"Origin": "http://[broken"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("POST", "/api/videos", body, headers)[0], 403)
        self.assertEqual(self.request("GET", "/api/videos", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.store.list_videos(), [])
        self.assertEqual(self.request("POST", "/api/videos", body, {"Origin": self.origin})[0], 200)

    def test_no_arbitrary_path_routes_and_import_is_local_only(self):
        identifier = self.registered_reel()
        for route in ("/etc/passwd", "/api/files/etc/passwd", "/api/reels/1/media/../../secret", "/api/reels/%2e%2e/media"):
            self.assertEqual(self.request("GET", route)[0], 404)
        self.assertEqual(self.request("GET", f"/api/reels/{identifier}/media?path=/etc/passwd")[2], b"0123456789abcdef")
        status, _, body = self.request("POST", "/api/runs/import", {"path": "https://example.com/run.json"})
        self.assertEqual(status, 400)
        self.assertIn("local filesystem", json.loads(body)["error"])

    def test_json_body_limit_and_invalid_links(self):
        identifier = self.registered_reel()
        self.assertEqual(self.request("POST", f"/api/reels/{identifier}/links", {"url": "javascript:alert(1)"})[0], 400)
        self.assertEqual(self.request("POST", "/api/videos", [], {"Content-Type": "application/json"})[0], 400)
        self.assertEqual(self.request("POST", "/api/videos", {}, {"Content-Length": str(MAX_BODY + 1)})[0], 400)
        self.assertEqual(self.request("POST", "/api/videos", {}, {"Content-Type": "text/plain"})[0], 400)
        with self.assertRaises(LibraryError):
            create_server(self.store, host="0.0.0.0", port=0)


if __name__ == "__main__":
    unittest.main()
