"""Account connection and a persistent, five-per-day Instagram publisher.

The library HTTP process owns the worker. An unconfigured or paused worker
makes no Meta requests. Its queue and each external-operation checkpoint are
durable; an ambiguous publication is held instead of sent twice.
"""
from __future__ import annotations

import hashlib
import fcntl
import json
import sqlite3
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from .instagram_client import (DEFAULT_GRAPH_VERSION, SCOPES, InstagramAPIError,
                               InstagramClient, authorization_url, safe_upload_diagnostics,
                               validate_redirect, validate_version)
from .instagram_queue import ACTIVE_STATUSES, InstagramStore
from .instagram_secrets import MacKeychain
from .library import LibraryError

PROCESSING_TIMEOUT_ERROR = "Meta processing exceeded the polling window; inspect the saved container"


def _now():
    return datetime.now(timezone.utc)


def _date(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class InstagramService:
    def __init__(self, dbpath, *, secrets=None, client_factory=None, clock=None, power_guard_factory=None):
        self.store = InstagramStore(dbpath)
        self.secrets = secrets or MacKeychain(self.store.dbpath)
        self.client_factory = client_factory or (lambda version: InstagramClient(version))
        self.clock = clock or _now
        self._stop = threading.Event()
        self._tick_lock = threading.Lock()
        self._connection_lock = threading.RLock()
        self._thread = None
        self.last_tick = None
        self.worker_error = None
        self.connection_error = None
        self.callback = None
        self.callback_factory = None
        self._last_metrics = None
        self.power_guard = None
        self._power_guard_factory = power_guard_factory

    def _config(self):
        config = self.store.get_settings()
        config["graph_version"] = config.get("graph_version") or DEFAULT_GRAPH_VERSION
        return config

    def _credentials(self, account=None):
        account = account or self.store.get_account()
        if not account or not account["connected"]:
            raise LibraryError("Connect the target Instagram account first")
        value = self.secrets.get("account:" + account["id"])
        if not value:
            raise LibraryError("Instagram authorization is missing from Keychain; connect again")
        try:
            data = json.loads(value)
            token = data["user_access_token"]
            if not isinstance(token, str) or not token:
                raise ValueError
            if data.get("app_id") != self._config()["app_id"]:
                raise LibraryError("Saved authorization belongs to another Meta app; connect again")
            if data.get("expires_at") and _date(data["expires_at"]) <= self.clock() + timedelta(minutes=1):
                raise LibraryError("Instagram authorization has expired; connect again")
            return data
        except LibraryError:
            raise
        except (ValueError, KeyError, TypeError):
            raise LibraryError("Saved authorization is unreadable; connect again") from None

    def configure(self, body):
        allowed = {"app_id", "app_secret", "config_id", "expected_page_id", "redirect_uri", "graph_version", "expected_username"}
        if set(body) - allowed:
            raise LibraryError("Unknown Instagram connection setting")
        old = self._config()
        app_id = body.get("app_id", old["app_id"])
        if not isinstance(app_id, str) or not re.fullmatch(r"\d{5,30}", app_id):
            raise LibraryError("Enter the numeric Meta app ID")
        config_id = body.get("config_id", old.get("config_id", ""))
        if not isinstance(config_id, str) or (config_id and not re.fullmatch(r"\d{5,40}", config_id)):
            raise LibraryError("Business Login configuration ID must be numeric or empty")
        expected_page_id = body.get("expected_page_id", old.get("expected_page_id", ""))
        if not isinstance(expected_page_id, str) or (expected_page_id and not re.fullmatch(r"\d{5,40}", expected_page_id)):
            raise LibraryError("Facebook Page ID must contain 5–40 digits or be empty")
        app_secret = body.get("app_secret")
        if app_secret is not None and not isinstance(app_secret, str):
            raise LibraryError("App secret must be text")
        if app_secret and not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", app_secret):
            raise LibraryError("Enter the app secret from the Meta developer dashboard")
        if not app_secret and (app_id != old["app_id"] or not self.secrets.get("app-secret")):
            raise LibraryError("Enter the Meta app secret; it will be kept in macOS Keychain")
        values = {"app_id": app_id, "config_id": config_id, "expected_page_id": expected_page_id,
                  "redirect_uri": validate_redirect(body.get("redirect_uri", old["redirect_uri"])),
                  "graph_version": validate_version(body.get("graph_version", old["graph_version"])),
                  "expected_username": body.get("expected_username", old["expected_username"])}
        if not values["redirect_uri"].startswith("https://"):
            raise LibraryError("Meta requires a registered HTTPS redirect URL; use the local HTTPS callback")
        with self._connection_lock:
            # Pause before changing an application's identity. A blank secret
            # only preserves a credential for the exact same Meta app.
            self.store.save_settings(enabled=False)
            if old["app_id"] and app_id != old["app_id"]:
                previous = self.store.get_account()
                if previous:
                    self.secrets.delete("account:" + previous["id"])
                    self.store.disconnect_account(previous["id"])
            self.store.save_settings(**values, enabled=False)
            if app_secret:
                self.secrets.set("app-secret", app_secret)
            self.connection_error = None
            self._ensure_callback()
        return {"configured": True, "secret_storage": "macOS Keychain", "schedule_enabled": False}

    def _ensure_callback(self):
        config = self._config()
        parsed = urlsplit(config["redirect_uri"])
        if self.callback_factory and parsed.hostname in {"localhost", "127.0.0.1"}:
            if self.callback:
                self.callback.close()
                self.callback = None
            self.callback = self.callback_factory(self, config["redirect_uri"])

    def connect(self):
        with self._connection_lock:
            config = self._config()
            if not config.get("app_id") or not self.secrets.get("app-secret"):
                raise LibraryError("Save the Meta app configuration before connecting Instagram")
            context = {key: config.get(key) for key in ("app_id", "config_id", "expected_page_id", "redirect_uri", "graph_version", "expected_username")}
            nonce = self.store.create_oauth_state(context, now=self.clock())
            self.connection_error = None
            return {"authorization_url": authorization_url(config, nonce)}

    def complete_redirect(self, redirect_url):
        if not isinstance(redirect_url, str) or len(redirect_url) > 16384:
            raise LibraryError("Provide the complete Meta redirect URL")
        parsed, expected = urlsplit(redirect_url), urlsplit(self._config()["redirect_uri"])
        if (parsed.scheme, parsed.netloc, parsed.path) != (expected.scheme, expected.netloc, expected.path) or parsed.fragment not in {"", "_", "_=_"}:
            raise LibraryError("The pasted redirect does not match this connection's registered callback")
        return self.complete_oauth(parse_qs(parsed.query, keep_blank_values=True))

    def complete_oauth(self, query):
        def one(name):
            values = query.get(name, [])
            if len(values) != 1 or not isinstance(values[0], str):
                raise LibraryError("Missing or repeated OAuth " + name)
            return values[0]
        with self._connection_lock:
            try:
                context = self.store.consume_oauth_state(one("state"), now=self.clock())
                config = self._config()
                if (any(config.get(key) != value for key, value in context.items())
                        or context.get("expected_page_id", "") != config.get("expected_page_id", "")):
                    raise LibraryError("Connection settings changed; start Instagram authorization again")
                if query.get("error"):
                    raise LibraryError("Meta authorization was declined or cancelled; connect again when ready")
                code = one("code")
                if not code or len(code) > 8192:
                    raise LibraryError("Meta returned an invalid authorization code")
                secret = self.secrets.get("app-secret")
                if not secret:
                    raise LibraryError("The Meta app secret is missing from Keychain")
                client = self.client_factory(config["graph_version"])
                token_data = client.exchange_code(config, secret, code)
                grants = client.permissions(token_data["access_token"])
                missing = set(SCOPES) - set(grants)
                if missing:
                    raise LibraryError("Meta authorization is missing permissions: " + ", ".join(sorted(missing)))
                if config.get("expected_page_id"):
                    match = client.find_account(token_data["access_token"], config["expected_username"],
                                                expected_page_id=config["expected_page_id"])
                else:
                    match = client.find_account(token_data["access_token"], config["expected_username"])
                if str(match.get("username", "")).lstrip("@").lower() != config["expected_username"]:
                    raise LibraryError("Meta returned a different Instagram account; authorization was not saved")
                expires = token_data.get("expires_in", 60 * 24 * 3600)
                if type(expires) not in (int, float) or not 0 < expires <= 366 * 24 * 3600:
                    raise LibraryError("Meta returned an invalid authorization expiry")
                expires_at = (self.clock() + timedelta(seconds=expires)).isoformat()
                credentials = {"app_id": config["app_id"], "user_access_token": token_data["access_token"],
                               "page_access_token": match["page_access_token"], "expires_at": expires_at}
                self.secrets.set("account:" + match["account_id"], json.dumps(credentials))
                account = self.store.upsert_account(match["account_id"], match["username"],
                    account_type=match.get("account_type"), page_id=match["page_id"], page_name=match.get("page_name"),
                    token_expires_at=expires_at, login_method="facebook_login_for_business", permissions=grants,
                    discovery_method=match.get("discovery_method", "page_enumeration"),
                    page_access_basis=match.get("page_access_basis", "content_tasks"))
                self.connection_error = None
                return {"connected": True, "account": account, "schedule_enabled": self.store.get_settings()["enabled"]}
            except LibraryError as exc:
                self.connection_error = str(exc)
                raise

    def disconnect(self):
        with self._connection_lock:
            self.store.save_settings(enabled=False)
            account = self.store.get_account()
            if account:
                self.secrets.delete("account:" + account["id"])
                self.store.disconnect_account(account["id"])
            self.connection_error = None
        return {"connected": False, "schedule_enabled": False}

    def save_schedule(self, body):
        if set(body) - {"enabled", "time_zone", "slots", "ranking_mode"}:
            raise LibraryError("Unknown Instagram schedule setting")
        if body.get("enabled") is True:
            self._credentials()
        settings = self.store.save_settings(**body)
        self._sync_power_guard()
        plan = self.store.plan(days=2, now=self.clock()) if settings["enabled"] else None
        return {"schedule": {key: settings[key] for key in ("enabled", "time_zone", "slots", "ranking_mode")}, "plan": plan}

    def status(self):
        config = self._config()
        account = self.store.get_account()
        configured = False
        connected = False
        error = self.connection_error
        if config.get("app_id"):
            try:
                configured = bool(self.secrets.get("app-secret"))
                if account and account["connected"]:
                    self._credentials(account)
                    connected = True
            except LibraryError as exc:
                error = str(exc)
        ranked = self.store.ranked_reels(limit=10000)
        jobs = self.store.list_jobs(limit=200)
        with self.store._db() as db:
            counts = {row["status"]: row["n"] for row in db.execute(
                "SELECT status,count(*) n FROM instagram_jobs WHERE account_id=? GROUP BY status", (config.get("active_account_id"),))}
        compact = [{key: row.get(key) for key in ("reel_id", "video_id", "version_id", "question", "score", "editorial_score",
                   "performance_adjustment", "reasons", "blockers", "eligible", "rights_status", "queue_policy")} for row in ranked[:30]]
        return {"configured": configured, "connected": connected, "expected_username": config["expected_username"],
            "account": account, "oauth": {**{key: config.get(key, "") for key in ("app_id", "config_id", "expected_page_id", "redirect_uri", "graph_version")},
                "callback_ready": bool(self.callback), "callback_url": config["redirect_uri"],
                "callback_note": "Local HTTPS uses a self-signed certificate. Open the callback once and allow this localhost certificate before Meta sign-in. No system trust setting is changed."},
            "schedule": {key: config[key] for key in ("enabled", "time_zone", "slots", "ranking_mode")},
            "summary": {"eligible_reels": sum(row["eligible"] for row in ranked),
                "blocked_reels": sum(not row["eligible"] for row in ranked), "queued": counts.get("scheduled", 0),
                "published": counts.get("published", 0), "failed": counts.get("failed", 0), "uncertain": counts.get("uncertain", 0)},
            "ranked_reels": compact, "queue": jobs, "metrics": self.store.list_metrics(),
            "account_profile": self._account_profile_status(),
            "automatic_stock": self._automatic_stock_status(),
            "worker": {"running": bool(self._thread and self._thread.is_alive()), "last_tick": self.last_tick, "error": self.worker_error},
            "power_guard": self.power_guard.status() if self.power_guard else None,
            "connection_error": error}

    def _automatic_stock_status(self):
        from .queue_policy import QueuePolicyStore
        try:
            result = QueuePolicyStore(self.store.dbpath).status(now=self.clock())
            result["refresh_error"] = getattr(self, "ranking_error", None) or getattr(self.store, "policy_plan_error", None)
            return result
        except (LibraryError, ValueError, sqlite3.Error):
            return {"available": False, "error": "Automatic stock status unavailable"}

    def _account_profile_status(self):
        """Read only cached account observations; status never contacts Meta."""
        from .account_analytics import AccountAnalyticsStore
        result = AccountAnalyticsStore(self.store.dbpath).status(now=self.clock())
        result.pop("history", None)  # Full history remains in the offline CLI.
        return result

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        if self.power_guard is None:
            if self._power_guard_factory is None:
                from .publisher_power import MacIdleSleepGuard
                self.power_guard = MacIdleSleepGuard()
            else:
                self.power_guard = self._power_guard_factory()
        self._sync_power_guard()
        if self._config().get("app_id"):
            try:
                self._ensure_callback()
            except (OSError, LibraryError) as exc:
                self.connection_error = str(exc)
        self._thread = threading.Thread(target=self._run, name="instagram-publisher", daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        if self.callback:
            self.callback.close()
            self.callback = None
        if self.power_guard:
            self.power_guard.close()
            self.power_guard = None

    def _sync_power_guard(self):
        if self.power_guard:
            self.power_guard.sync(self._config()["enabled"])

    def _run(self):
        while not self._stop.is_set():
            try:
                self._sync_power_guard()
                self.tick()
            except Exception:
                # Avoid tracebacks containing provider URLs or OAuth payloads.
                self.worker_error = "The publishing worker encountered an unexpected error; inspect the saved job before resuming"
            self._stop.wait(30)

    def tick(self):
        if not self._tick_lock.acquire(blocking=False):
            return
        lease = None
        try:
            # Coordinate the portal worker with an explicit CLI tick. SQLite
            # claims protect new jobs; this lease also protects resumed phases.
            lease = self.store.dbpath.with_suffix(".instagram-worker.lock").open("a")
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            current = self.clock()
            self.last_tick = current.isoformat()
            settings = self._config()
            # Offline cached evaluation must survive unavailable Meta credentials.
            from .queue_policy import QueuePolicyStore
            try:
                QueuePolicyStore(self.store.dbpath).rank(due_only=True, dry_run=False, now=current)
                self.ranking_error = None
            except (LibraryError, sqlite3.Error, ValueError, OSError):
                self.ranking_error = "Cached queue evaluation failed; prior model retained. Existing jobs retain recovery guards."
            if not settings["enabled"]:
                return
            credentials = self._credentials()
            client = self.client_factory(settings["graph_version"])
            token = credentials["user_access_token"]
            self.worker_error = None
            jobs = self.store.list_jobs(limit=10000)
            active = next((job for job in jobs if job["status"] in ACTIVE_STATUSES | {"uncertain"}), None)
            if not active:
                self.store.plan(days=2, now=current)
                active = self.store.claim_due(now=current)
            if active:
                self._advance(active, client, token, current)
            if not self._last_metrics or current - self._last_metrics >= timedelta(hours=6):
                self.refresh_metrics(client=client, token=token, force=False)
                self._last_metrics = current
        except LibraryError as exc:
            self.worker_error = str(exc)
        finally:
            if lease:
                lease.close()
            self._tick_lock.release()

    def test_post(self, reel_id, version_id=None):
        """Advance exactly one durable manual test while the daily schedule is paused.

        Repeating this operation resumes the same container or returns its
        terminal result. It never plans other Reels or enables the scheduler.
        """
        if not self._tick_lock.acquire(blocking=False):
            raise LibraryError("The publishing worker is busy; retry the same test")
        lease = None
        try:
            lease = self.store.dbpath.with_suffix(".instagram-worker.lock").open("a")
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise LibraryError("The publishing worker is busy; retry the same test") from None
            current = self.clock()
            job = self.store.test_job(reel_id, version_id=version_id, now=current)
            terminal = {"published", "failed", "skipped", "cancelled", "uncertain"}
            if job["status"] in terminal and not (job["status"] == "uncertain" and job.get("media_id")):
                return {"job": job, "schedule_enabled": self._config()["enabled"]}
            if job["status"] == "publishing":
                job = self.store.update_job(job["id"], status="uncertain",
                    error="Publication may already have succeeded. Reconcile this container; it will not be posted again automatically.")
                return {"job": job, "schedule_enabled": self._config()["enabled"]}
            self._verify_manual_test(job, job["id"])
            if not job.get("media_id"):
                try:
                    self._verify_publication_snapshot(job)
                except LibraryError as exc:
                    job = self.store.update_job(job["id"], status="failed", error=str(exc))
                    return {"job": job, "schedule_enabled": self._config()["enabled"]}
            credentials = self._credentials()
            client = self.client_factory(self._config()["graph_version"])
            self.worker_error = None
            self._advance(job, client, credentials["user_access_token"], current, test_job_id=job["id"])
            return {"job": self.store.get_job(job["id"]), "schedule_enabled": self._config()["enabled"]}
        finally:
            if lease:
                lease.close()
            self._tick_lock.release()

    def _verify_manual_test(self, job, test_job_id):
        """A paused-schedule exception applies only to this persisted test job."""
        saved = self.store.get_job(test_job_id) if type(test_job_id) is int else None
        if (not saved or saved["id"] != job["id"] or saved["metadata"].get("manual_test") is not True
                or any(saved[key] != job[key] for key in ("account_id", "reel_id", "version_id", "sha256"))):
            raise LibraryError("Only the explicitly requested manual test can run while publishing is paused")
        settings, account = self._config(), self.store.get_account()
        if settings["enabled"]:
            raise LibraryError("Pause automatic publishing before advancing the manual test")
        if (not account or not account["connected"] or account["username"] != settings["expected_username"]
                or str(settings["active_account_id"]) != saved["account_id"]):
            raise LibraryError("The connected Instagram account changed during the manual test")

    def resume(self, job_id):
        """Inspect and resume the same container after a pre-publication timeout.

        This never creates a container or uploads another file. Ambiguous
        publications must use reconciliation instead of this recovery path.
        """
        if type(job_id) is not int or job_id < 1:
            raise LibraryError("Require a numeric Instagram job ID")
        if not self._tick_lock.acquire(blocking=False):
            raise LibraryError("The publishing worker is busy; retry the same job")
        lease = None
        try:
            lease = self.store.dbpath.with_suffix(".instagram-worker.lock").open("a")
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise LibraryError("The publishing worker is busy; retry the same job") from None
            job = self.store.get_job(job_id)
            if not job:
                raise LibraryError("Unknown Instagram job")
            if job["status"] == "published":
                return {"job": job, "schedule_enabled": self._config()["enabled"]}
            if (job["status"] != "failed" or job.get("media_id")
                    or job.get("error") != PROCESSING_TIMEOUT_ERROR
                    or not str(job.get("container_id") or "").isdigit()):
                raise LibraryError("Only a failed pre-publication processing timeout can resume its existing container; reconcile ambiguous publications")
            settings, account = self._config(), self.store.get_account()
            if not settings["enabled"]:
                raise LibraryError("Enable the saved publishing schedule before resuming this job")
            if (not account or not account["connected"] or account["username"] != settings["expected_username"]
                    or str(settings["active_account_id"]) != job["account_id"]):
                raise LibraryError("The connected Instagram account changed; this job cannot resume")
            with self.store._db() as db:
                if db.execute("SELECT 1 FROM instagram_jobs WHERE account_id=? AND id!=? AND status IN ('claimed','uploading','processing','publishing','uncertain')", (job["account_id"], job_id)).fetchone():
                    raise LibraryError("Another active or uncertain Instagram job must finish or be reconciled first")
            self._verify_publication_snapshot(job)
            path = Path(job["local_video_path"])
            try:
                if path.suffix.lower() != ".mp4" or not 0 < path.stat().st_size <= 300 * 1024 * 1024:
                    raise LibraryError("Approved MP4 is missing, empty, invalid, or too large")
                digest = hashlib.sha256()
                with path.open("rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() != job["sha256"]:
                    raise LibraryError("The MP4 changed after approval; this job cannot resume")
            except OSError:
                raise LibraryError("Approved MP4 is missing or unreadable") from None
            credentials = self._credentials()
            client = self.client_factory(settings["graph_version"])
            current = self.clock()
            if current.astimezone(ZoneInfo(job["time_zone"])).date().isoformat() != job["local_date"]:
                raise LibraryError("A missed job can resume only on its original local calendar day")
            previous = job.get("metadata") or {}
            observed = client.container_status(job["container_id"], credentials["user_access_token"])
            state = observed.get("status_code")
            recovery = {"recovery_checked_at": self.clock().isoformat(),
                        "recovery_count": int(previous.get("recovery_count", 0)) + 1,
                        "last_remote_status": str(state)[:80]}
            if state == "IN_PROGRESS":
                job = self.store.update_job(job_id, metadata=recovery)
                return {"job": job, "resume_pending": True, "schedule_enabled": True}
            if state == "PUBLISHED":
                job = self.store.update_job(job_id, status="uncertain", metadata=recovery,
                    error="Meta reports this container was published; its post ID needs reconciliation")
                return {"job": job, "schedule_enabled": True}
            if state != "FINISHED":
                job = self.store.update_job(job_id, metadata=recovery,
                    error="Existing Meta container is not publishable (" + str(state)[:80] + "); inspect it without creating another upload")
                return {"job": job, "schedule_enabled": True}
            job = self.store.update_job(job_id, status="processing", error="", metadata={
                **recovery, "last_poll_at": None, "recovered_at": self.clock().isoformat(),
                "previous_processing_error": PROCESSING_TIMEOUT_ERROR})
            self.worker_error = None
            self._advance(job, client, credentials["user_access_token"], current)
            return {"job": self.store.get_job(job_id), "schedule_enabled": self._config()["enabled"]}
        finally:
            if lease:
                lease.close()
            self._tick_lock.release()

    def _verify_publication_snapshot(self, job):
        """Use the same current approval and source-rights check for every publish."""
        with self.store._db() as db:
            row = db.execute("SELECT r.status,r.video_id,MAX(x.id) version_id FROM reels r JOIN versions x ON x.reel_id=r.id WHERE r.id=? GROUP BY r.id", (job["reel_id"],)).fetchone()
            rights = db.execute("SELECT status FROM instagram_source_rights WHERE video_id=?", (row["video_id"],)).fetchone() if row else None
            version = db.execute("SELECT recipe_json FROM versions WHERE id=?", (job["version_id"],)).fetchone()
            approval = db.execute("SELECT version_id,sha256 FROM instagram_version_approvals WHERE reel_id=?", (job["reel_id"],)).fetchone()
            from .queue_policy import approval_account_matches, holds as policy_holds
            unresolved_hold = bool(policy_holds(db,job["reel_id"]))
            origin_matches = approval_account_matches(db, job["reel_id"], job["account_id"])
            recipe_rights = json.loads(version[0]).get("rights", {}) if version else {}
            right_status = rights[0] if rights else recipe_rights.get("status", "unverified") if isinstance(recipe_rights, dict) else "unverified"
        from .instagram_queue import CONFIRMED_RIGHTS
        if unresolved_hold:
            raise LibraryError("Explicit quality hold requires authorized resolution; publication was stopped")
        if (not origin_matches or not row or row["status"] != "approved" or row["version_id"] != job["version_id"]
                or not approval or approval["version_id"] != job["version_id"] or approval["sha256"] != job["sha256"]
                or right_status not in CONFIRMED_RIGHTS):
            raise LibraryError("Approval, source permission, or render version changed during upload; publication was stopped")

    def _advance(self, job, client, token, current, *, test_job_id=None):
        if test_job_id is not None:
            # Validate outside the mutation handler: an invalid exception
            # must not mark an unrelated scheduled job failed.
            self._verify_manual_test(job, test_job_id)
        try:
            metadata = job.get("metadata") or {}
            if job.get("media_id"):
                details = client.media_details(job["media_id"], token)
                self.store.complete_job(job["id"], job["media_id"], details.get("permalink"), now=current)
                return
            if job["status"] in {"publishing", "uncertain"}:
                self.store.update_job(job["id"], status="uncertain",
                    error="Publication may already have succeeded. Reconcile this container; it will not be posted again automatically.")
                return
            if job["status"] == "claimed":
                self._verify_publication_snapshot(job)
                path = Path(job["local_video_path"])
                if path.suffix.lower() != ".mp4" or not path.is_file() or not 0 < path.stat().st_size <= 300 * 1024 * 1024:
                    raise LibraryError("Scheduled MP4 is missing, empty, or above Meta's 300 MB limit")
                digest = hashlib.sha256()
                with path.open("rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() != job["sha256"]:
                    raise LibraryError("Scheduled MP4 changed after approval; publication was stopped")
                version = next((item for item in self.store.library.get_reel(job["reel_id"])["versions"] if item["id"] == job["version_id"]), None)
                if not version or not 3 <= version["end"] - version["start"] <= 900:
                    raise LibraryError("Scheduled Reel is outside Meta's 3-second to 15-minute range")
                quota = client.publishing_limit(job["account_id"], token)
                for entry in quota.get("data", []):
                    limit = (entry.get("config") or {}).get("quota_total")
                    if limit is not None and entry.get("quota_usage", 0) >= limit:
                        raise LibraryError("Meta's account publishing quota is exhausted")
                container = client.create_reel(job["account_id"], token, job["caption"])
                identifier, uri = str(container.get("id", "")), container.get("uri")
                if not identifier.isdigit() or not uri:
                    raise InstagramAPIError("Meta did not return a resumable video container")
                # Persist before the large upload. URI has no credentials and
                # the client validates its exact Meta origin before using it.
                job = self.store.update_job(job["id"], status="uploading", container_id=identifier,
                                            metadata={"upload_uri": uri, "upload_started_at": current.isoformat()})
                client.upload_file(uri, token, path)
                completed = self.clock().isoformat()
                self.store.update_job(job["id"], status="processing", metadata={
                    "processing_started_at": completed, "upload_completed_at": completed})
                return
            if job["status"] == "uploading":
                # A process restart during streaming is recoverable only by
                # checking the saved container, never by starting another post.
                result = client.container_status(job["container_id"], token)
                state = result.get("status_code")
                if state == "PUBLISHED":
                    self.store.update_job(job["id"], status="uncertain", error="Meta reports this container was published; its post ID needs reconciliation")
                    return
                if state not in {"FINISHED", "IN_PROGRESS"}:
                    raise LibraryError("Interrupted upload requires inspection of its saved Meta container")
                observed = self.clock().isoformat()
                job = self.store.update_job(job["id"], status="processing",
                                            metadata={"processing_started_at": observed,
                                                      "upload_recovery_observed_at": observed})
                metadata = job["metadata"]
            if job["status"] == "processing":
                last_poll = metadata.get("last_poll_at")
                if last_poll and current - _date(last_poll) < timedelta(seconds=60):
                    return
                started = _date(metadata.get("processing_started_at", job["updated_at"]))
                # A sleeping/restarted worker or slow upload must first ask
                # Meta whether this existing container already finished.
                result = client.container_status(job["container_id"], token)
                observed = self.clock()
                self.store.update_job(job["id"], metadata={"last_poll_at": observed.isoformat()})
                state = result.get("status_code")
                if state == "IN_PROGRESS":
                    if observed - started > timedelta(minutes=5):
                        raise LibraryError(PROCESSING_TIMEOUT_ERROR)
                    return
                if state == "PUBLISHED":
                    self.store.update_job(job["id"], status="uncertain", error="Meta reports this container was published; its post ID needs reconciliation")
                    return
                if state != "FINISHED":
                    raise LibraryError("Meta's video container is not publishable (" + str(state)[:80] + ")")
                settings = self._config()
                if test_job_id is not None:
                    self._verify_manual_test(job, test_job_id)
                elif not settings["enabled"]:
                    return
                if str(settings["active_account_id"]) != str(job["account_id"]):
                    raise LibraryError("The connected Instagram account changed while this Reel was uploading")
                # Approval and rights can be revoked during the upload. Check
                # them again immediately before the irreversible API call.
                self._verify_publication_snapshot(job)
                self.store.update_job(job["id"], status="publishing")
                result = client.publish(job["account_id"], job["container_id"], token)
                media_id = str(result.get("id", ""))
                if not media_id.isdigit():
                    raise InstagramAPIError("Meta returned no post ID; reconcile this publication", uncertain=True)
                # Save the post ID before fetching a permalink. A failed link
                # lookup must never cause a second publication.
                self.store.update_job(job["id"], media_id=media_id,
                                      metadata={"publish_config_issue": result.get("config_issue")})
                details = client.media_details(media_id, token)
                self.store.complete_job(job["id"], media_id, details.get("permalink"), now=current)
        except LibraryError as exc:
            latest = self.store.get_job(job["id"])
            uncertain = bool(latest.get("media_id") or latest["status"] == "publishing")
            diagnostic = safe_upload_diagnostics(getattr(exc, "diagnostics", None))
            self.store.update_job(job["id"], status="uncertain" if uncertain else "failed", error=str(exc),
                                  metadata={"upload_diagnostics": diagnostic} if diagnostic else None)
            self.worker_error = str(exc)

    def refresh_metrics(self, *, client=None, token=None, force=True):
        """Use the shared collector for history and the legacy ranking cache.

        A manual refresh fetches new observations. The existing six-hour
        worker calls this with force=False so a restart reuses recent data.
        Import locally to keep analytics' lazy credential path acyclic.
        """
        from .analytics_service import AnalyticsService

        return AnalyticsService(self.store.dbpath, instagram_service=self,
                                clock=self.clock).sync(client=client, token=token,
                                                       force=force, include_account=True)

    def reconcile(self, job_id, media_id):
        """Bind a known existing post to an uncertain job without another publish."""
        job = self.store.get_job(job_id)
        config = self._config()
        if (not job or job["status"] not in {"uncertain", "publishing"}
                or job["account_id"] != str(config["active_account_id"])):
            raise LibraryError("Select an uncertain job on the connected account")
        if not isinstance(media_id, str) or not media_id.isdigit():
            raise LibraryError("Provide the numeric Instagram media ID of the existing post")
        if job.get("media_id") and media_id != job["media_id"]:
            raise LibraryError("This job already has a different published media ID")
        token = self._credentials()["user_access_token"]
        client = self.client_factory(config["graph_version"])
        found, after = None, None
        for _ in range(10):
            result = client.request("GET", "/" + job["account_id"] + "/media", token=token,
                fields={"fields": "id,permalink,caption", "limit": 100, "after": after})
            found = next((row for row in result.get("data", []) if str(row.get("id")) == media_id), None)
            if found:
                break
            after = ((result.get("paging") or {}).get("cursors") or {}).get("after")
            if not (result.get("paging") or {}).get("next") or not after:
                break
        if not found:
            raise LibraryError("That media ID was not found on the connected Instagram account")
        if found.get("caption") and job["question"] not in found["caption"]:
            raise LibraryError("The existing post's caption does not match this Reel question")
        return self.store.complete_job(job_id, media_id, found.get("permalink"), now=self.clock())
