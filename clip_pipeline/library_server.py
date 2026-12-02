"""Loopback-only Reel library, review portal, and optional Instagram publisher."""
from __future__ import annotations

import ipaddress
import json
import re
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .library import DEFAULT_DB, LibraryError, LibraryStore

MAX_BODY = 1024 * 1024
ADMIN_DIR = Path(__file__).parent / "admin"


class LibraryHandler(BaseHTTPRequestHandler):
    server_version = "ReelLibrary/1"

    def log_message(self, *_):
        pass

    def _json(self, status, data):
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def _guard(self, mutation=False):
        authority = self.headers.get("Host", "")
        try:
            host = urlsplit("//" + authority)
            local = host.hostname == "localhost" or ipaddress.ip_address(host.hostname).is_loopback
            if not local or host.port != self.server.server_port or host.username or host.password:
                raise ValueError
        except (ValueError, TypeError):
            self._json(403, {"error": "A matching loopback Host is required"})
            return False
        if mutation:
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self._json(403, {"error": "Cross-site mutations are not allowed"})
                return False
            for field in ("Origin", "Referer"):
                if self.headers.get(field):
                    try:
                        parsed = urlsplit(self.headers[field])
                        same = parsed.scheme == "http" and parsed.netloc.lower() == authority.lower()
                    except ValueError:
                        same = False
                    if not same:
                        self._json(403, {"error": "Mutations must come from the same origin"})
                        return False
        return True

    def _body(self):
        if self.headers.get_content_type() != "application/json":
            raise LibraryError("Content-Type must be application/json")
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError as exc:
            raise LibraryError("Invalid Content-Length") from exc
        if length < 0 or length > MAX_BODY:
            raise LibraryError("A body no larger than 1 MiB is required")
        try:
            result = json.loads(self.rfile.read(length))
            if not isinstance(result, dict):
                raise ValueError
            return result
        except (ValueError, UnicodeError) as exc:
            raise LibraryError("Body must be a JSON object") from exc

    def do_GET(self):
        if not self._guard():
            return
        parsed = urlsplit(self.path)
        route, store = parsed.path, self.server.store
        try:
            if route == "/health":
                return self._json(200, {"status": "ok", "local_only": True})
            if route in {"/", "/admin", "/admin/"}:
                return self._dashboard()
            if route in {"/admin.css", "/admin.js", "/account-profile.js", "/review-priorities.js"}:
                return self._asset(route[1:])
            if route == "/api/overview":
                return self._json(200, store.get_overview())
            if route.startswith("/api/knowledge/"):
                return self._knowledge_get(route, parse_qs(parsed.query))
            if route == "/api/review-priorities/plans":
                account = parse_qs(parsed.query).get("account_id", [None])[0]
                return self._json(200, {"plans": self.server.priorities.list_plans(account_id=account)})
            match = re.fullmatch(r"/api/review-priorities/plans/(\d+)(?:/reels/(\d+))?", route)
            if match:
                plan_id = int(match[1])
                result = (self.server.priorities.get_reel_plan_context(plan_id, int(match[2]))
                          if match[2] else self.server.priorities.get_plan(plan_id))
                return self._json(200 if result else 404, result or {"error": "Review plan not found"})
            if route == "/api/instagram/automatic/history":
                from .queue_policy import QueuePolicyStore
                return self._json(200, QueuePolicyStore(self.server.store.dbpath).history())
            if route == "/api/instagram/series":
                if parsed.query:
                    raise LibraryError("Series status accepts no query overrides")
                from .instagram_queue import InstagramStore
                return self._json(200, InstagramStore.series_reader(store.dbpath).series_status())
            if route == "/api/instagram/status":
                return self._json(200, self.server.instagram.status())
            if route == "/instagram/callback":
                return self._json(400, {"error": "Instagram authorization returns to the registered HTTPS callback, not this HTTP portal"})
            if route == "/api/videos":
                return self._json(200, {"videos": store.list_videos()})
            if route == "/api/reels":
                value = parse_qs(parsed.query).get("video_id", [None])[0]
                return self._json(200, {"reels": store.list_reels(int(value) if value else None)})
            match = re.fullmatch(r"/api/reels/(\d+)/knowledge", route)
            if match:
                result = self.server.knowledge.get_reel_knowledge(int(match[1]))
                return self._json(200 if result else 404, result or {"error": "Not found"})
            match = re.fullmatch(r"/api/(videos|reels)/(\d+)", route)
            if match:
                result = (store.get_video if match[1] == "videos" else store.get_reel)(int(match[2]))
                return self._json(200 if result else 404, result or {"error": "Not found"})
            match = re.fullmatch(r"/api/reels/(\d+)/media", route)
            if match:
                return self._media(int(match[1]), "download" in parse_qs(parsed.query, keep_blank_values=True))
            match = re.fullmatch(r"/api/reels/(\d+)/thumbnail", route)
            if match:
                return self._thumbnail(int(match[1]))
            return self._json(404, {"error": "Not found"})
        except (BrokenPipeError, ConnectionResetError):
            # Video players cancel range requests when closed or seeking.
            return
        except (LibraryError, ValueError, OSError) as exc:
            self._json(400, {"error": str(exc)})

    def _knowledge_get(self, route, query):
        """Read the shared catalogue; article/Meta fetching is never implicit."""
        knowledge = self.server.knowledge
        account_id = query.get("account_id", [None])[0]
        if route == "/api/knowledge/overview":
            return self._json(200, knowledge.summary(account_id=account_id))
        if route == "/api/knowledge/sources":
            return self._json(200, {"sources": knowledge.list_sources(account_id=account_id)})
        if route == "/api/knowledge/reports":
            return self._json(200, {"reports": knowledge.list_reports(account_id=account_id)})
        if route == "/api/knowledge/recommendations":
            return self._json(200, {"recommendations": knowledge.list_recommendations(account_id=account_id)})
        match = re.fullmatch(r"/api/knowledge/recommendations/([^/]+)", route)
        if match:
            result = knowledge.get_recommendation(unquote(match[1]), account_id=account_id)
            return self._json(200 if result else 404, result or {"error": "Not found"})
        match = re.fullmatch(r"/api/knowledge/reels/(\d+)", route)
        if match:
            result = knowledge.get_reel_knowledge(int(match[1]), account_id=account_id)
            return self._json(200 if result else 404, result or {"error": "Not found"})
        match = re.fullmatch(r"/api/knowledge/reports/(\d+)(/artifact)?", route)
        if match:
            if not match[2]:
                result = knowledge.get_report(int(match[1]), account_id=account_id)
                return self._json(200 if result else 404, result or {"error": "Not found"})
            result = knowledge.get_report_artifact(int(match[1]), account_id=account_id)
            if not result:
                return self._json(404, {"error": "Not found"})
            payload = result["content"].encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Content-Disposition", f'inline; filename="knowledge-report-{int(match[1])}.txt"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
            self.end_headers()
            self.wfile.write(payload)
            return
        return self._json(404, {"error": "Not found"})

    def _mutation(self):
        if not self._guard(mutation=True):
            return
        try:
            body, store, route = self._body(), self.server.store, urlsplit(self.path).path
            if self.command == "POST" and route.startswith("/api/instagram/"):
                instagram = self.server.instagram
                if route.startswith("/api/instagram/series") and urlsplit(self.path).query:
                    raise LibraryError("Series API accepts no query or clock overrides")
                if route == "/api/instagram/series":
                    if set(body) - {"payload", "apply"} or "payload" not in body or type(body.get("apply", False)) is not bool:
                        raise LibraryError("Require payload and optional apply boolean; clock overrides are not accepted")
                    from .instagram_queue import InstagramStore
                    apply = body.get("apply", False)
                    series = instagram.store if apply else InstagramStore.series_reader(store.dbpath)
                    return self._json(200, series.register_series(body["payload"], apply=apply))
                match = re.fullmatch(r"/api/instagram/series/([A-Za-z0-9_-]{1,80})/cancel", route)
                if match:
                    if set(body) - {"expected_digest", "reason", "actor", "apply"} or not {"expected_digest", "reason"} <= set(body) or type(body.get("apply", False)) is not bool:
                        raise LibraryError("Require expected_digest, reason and optional actor/apply; no clock overrides")
                    from .instagram_queue import InstagramStore
                    apply = body.get("apply", False)
                    series = instagram.store if apply else InstagramStore.series_reader(store.dbpath)
                    return self._json(200, series.cancel_series(match[1], **body))
                if route == "/api/instagram/config":
                    return self._json(200, instagram.configure(body))
                if route == "/api/instagram/connect":
                    return self._json(200, instagram.connect())
                if route == "/api/instagram/complete":
                    return self._json(200, instagram.complete_redirect(body.get("redirect_url")))
                if route == "/api/instagram/disconnect":
                    return self._json(200, instagram.disconnect())
                if route == "/api/instagram/schedule":
                    return self._json(200, instagram.save_schedule(body))
                if route == "/api/instagram/queue/plan":
                    instagram._credentials()
                    return self._json(200, instagram.store.plan(days=2, now=instagram.clock()))
                if route == "/api/instagram/metrics/refresh":
                    return self._json(200, instagram.refresh_metrics())
                match = re.fullmatch(r"/api/instagram/sources/(\d+)/rights", route)
                if match:
                    return self._json(200, instagram.store.declare_rights(int(match[1]), body.get("status"), body.get("evidence")))
                match = re.fullmatch(r"/api/instagram/reels/(\d+)/score", route)
                if match:
                    return self._json(200, instagram.store.set_editorial_score(int(match[1]), body.get("score"), body.get("note", "")))
                match = re.fullmatch(r"/api/instagram/reels/(\d+)/test-post", route)
                if match:
                    if set(body) - {"version_id"}:
                        raise LibraryError("Unknown manual test setting")
                    return self._json(200, instagram.test_post(int(match[1]), version_id=body.get("version_id")))
                match = re.fullmatch(r"/api/instagram/jobs/(\d+)/reconcile", route)
                if match:
                    return self._json(200, instagram.reconcile(int(match[1]), body.get("media_id")))
                match = re.fullmatch(r"/api/instagram/jobs/(\d+)/resume", route)
                if match:
                    if body:
                        raise LibraryError("Resume uses the saved container and accepts no replacements")
                    return self._json(200, instagram.resume(int(match[1])))
            if self.command == "POST" and route in {"/api/videos", "/api/videos/upsert"}:
                body = dict(body)
                url = body.pop("url", None)
                return self._json(200, store.upsert_video(url, **body))
            if self.command == "POST" and route == "/api/runs/import":
                return self._json(200, store.import_run(body.get("path")))
            match = re.fullmatch(r"/api/reels/(\d+)/links", route)
            if self.command == "POST" and match:
                return self._json(201, store.add_shared_link(int(match[1]), body.get("url"), provider=body.get("provider"), label=body.get("label")))
            match = re.fullmatch(r"/api/links/(\d+)", route)
            if self.command == "PUT" and match:
                return self._json(200, store.update_shared_link(int(match[1]), url=body.get("url"), provider=body.get("provider"), label=body.get("label")))
            match = re.fullmatch(r"/api/reels/(\d+)(/review)?", route)
            if match and ((self.command == "PATCH" and match[2] is None)
                          or (self.command == "POST" and match[2] == "/review")):
                reel_id, status = int(match[1]), body.get("status")
                result = self.server.instagram.store.review_reel(reel_id, status,
                    version_id=body.get("version_id"), actor=body.get("review_actor", "user"),
                    note=body.get("review_note", ""))
                return self._json(200, result["reel"])
            return self._json(404, {"error": "Not found"})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (LibraryError, ValueError, OSError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})

    do_POST = _mutation
    do_PUT = _mutation
    do_PATCH = _mutation

    def do_OPTIONS(self):
        self._json(405, {"error": "Cross-origin access and this method are not supported"})

    do_DELETE = do_OPTIONS

    def _media(self, reel_id, download):
        path, sha = self.server.store.media_file(reel_id)
        with path.open("rb") as handle:
            size = path.stat().st_size
            first, last, partial = 0, size - 1, False
            if self.headers.get("Range"):
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers["Range"])
                if not match or not any(match.groups()):
                    return self._range_error(size)
                if match[1]:
                    first, last = int(match[1]), min(int(match[2]), size - 1) if match[2] else size - 1
                else:
                    suffix = int(match[2])
                    first = max(0, size - suffix)
                if first > last or first >= size or size == 0:
                    return self._range_error(size)
                partial = True
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(last - first + 1))
            self.send_header("ETag", '"' + sha + '"')
            self.send_header("X-Content-Type-Options", "nosniff")
            if partial:
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="reel-{reel_id}.mp4"')
            self.end_headers()
            handle.seek(first)
            remaining = last - first + 1
            while remaining:
                chunk = handle.read(min(remaining, 65536))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def _range_error(self, size):
        self.send_response(416)
        self.send_header("Content-Range", f"bytes */{size}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _dashboard(self):
        payload = (ADMIN_DIR / "index.html").read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def _asset(self, name):
        # A fixed route allowlist keeps the admin assets separate from the file system.
        if name not in {"admin.css", "admin.js", "account-profile.js", "review-priorities.js"}:
            return self._json(404, {"error": "Not found"})
        payload = (ADMIN_DIR / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ("text/css" if name.endswith(".css") else "text/javascript") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def _thumbnail(self, reel_id):
        reel = self.server.store.get_reel(reel_id)
        if not reel or not reel.get("recipe_path"):
            return self._json(404, {"error": "Thumbnail not available"})
        path = Path(reel["recipe_path"]).parent / "qa-frame-2.jpg"
        if not path.is_file() or path.stat().st_size > 20 * 1024 * 1024:
            return self._json(404, {"error": "Thumbnail not available"})
        payload = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "private, max-age=60")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)


def create_server(store, host="127.0.0.1", port=8878, *, instagram=None, knowledge=None, priorities=None):
    if host == "localhost":
        host = "127.0.0.1"
    try:
        address = ipaddress.ip_address(host)
        if not address.is_loopback:
            raise ValueError
    except ValueError as exc:
        raise LibraryError("The library server must bind to a loopback address") from exc
    class Server(ThreadingHTTPServer):
        address_family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
        daemon_threads = True
    server = Server((host, port), LibraryHandler)
    server.store = store
    from .instagram_service import InstagramService
    server.instagram = instagram or InstagramService(store.dbpath)
    from .analytics_store import AnalyticsStore
    from .knowledge_store import KnowledgeStore
    from .review_priorities import ReviewPriorityStore
    AnalyticsStore(store.dbpath)
    server.knowledge = knowledge or KnowledgeStore(store.dbpath)
    server.priorities = priorities or ReviewPriorityStore(store.dbpath)
    return server


def serve_library(dbpath=DEFAULT_DB, host="127.0.0.1", port=8878):
    server = create_server(LibraryStore(dbpath), host, port)
    from .instagram_callback import LocalInstagramCallback
    server.instagram.callback_factory = lambda service, uri: LocalInstagramCallback(
        service, uri, portal_url=f"http://127.0.0.1:{server.server_port}/#instagram")
    server.instagram.start()
    try:
        server.serve_forever()
    finally:
        server.instagram.close()
        server.server_close()
