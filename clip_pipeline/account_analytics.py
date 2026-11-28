"""Account profile observations in the existing catalogue; no publishing actions.

Only explicit sync (or the existing publisher's metrics sync) contacts Meta.
Status reads and the history are local. Provider bodies/URLs are never persisted.
"""
from __future__ import annotations

import fcntl
import math
import os
import re
from datetime import timedelta

from .analytics_store import AnalyticsStore, stamp, utc
from .analytics_service import checked_response, safe_error
from .library import DEFAULT_DB, LibraryError


DEFINITIONS = {
    "followers_count": ("snapshot", "Instagram followers at collection time; not daily follows."),
    "net_follower_change": ("between_captures", "Difference in follower totals between the two recorded captures; may include corrections or deactivations. Not an official daily follows-minus-unfollows metric."),
    "profile_links_taps": ("day", "Meta account-level taps on profile contact components in the requested UTC window; not profile visits."),
    "follows_and_unfollows": ("day", "Combined follow/unfollow activity returned by Meta for the requested UTC window; not net follower growth or follows attributed to a Reel."),
    "profile_visits": ("unverified", "No current API metric verified. Deprecated profile_views time series is not requested."),
    "attributed_follows": ("unverified", "Follows attributable to a particular Reel are not collected by this account observer."),
    "returning_viewers": ("unverified", "Returning-viewer counts are not collected by this account observer."),
}
REASONS = {"no_verified_api_metric", "not_collected", "requires_100_followers", "field_omitted",
           "empty_response", "invalid_response", "no_prior_capture", "skipped_after_stop"}
AVAILABLE = {"available", "unavailable", "error", "not_requested"}


def _count(value, *, signed=False):
    return type(value) is int and abs(value) <= 2**53 - 1 and (signed or value >= 0)


def metric(value=None, *, availability="unavailable", reason=None, window_start=None, window_end=None):
    return {"value": value, "availability": availability, "reason": reason,
            "window_start": stamp(window_start) if window_start else None,
            "window_end": stamp(window_end) if window_end else None}


class AccountAnalyticsStore:
    def __init__(self, dbpath=DEFAULT_DB, *, analytics_store=None):
        self.base = analytics_store or AnalyticsStore(dbpath)
        self.dbpath = self.base.dbpath
        with self.base._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS reel_analytics_account_snapshots (
                  id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES instagram_accounts(id),
                  fetched_at TEXT NOT NULL, graph_version TEXT, provenance TEXT NOT NULL,
                  status TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS reel_analytics_account_time
                  ON reel_analytics_account_snapshots(account_id,fetched_at,id);
                CREATE TABLE IF NOT EXISTS reel_analytics_account_metrics (
                  snapshot_id INTEGER NOT NULL REFERENCES reel_analytics_account_snapshots(id),
                  name TEXT NOT NULL,value INTEGER,availability TEXT NOT NULL,reason TEXT,
                  period TEXT NOT NULL,unit TEXT NOT NULL,definition TEXT NOT NULL,
                  window_start TEXT,window_end TEXT,PRIMARY KEY(snapshot_id,name));
            """)
            for table in ("reel_analytics_account_snapshots", "reel_analytics_account_metrics"):
                for action in ("UPDATE", "DELETE"):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'Analytics evidence is append-only'); END")

    def history(self, account_id=None, limit=100):
        if type(limit) is not int or not 1 <= limit <= 10000:
            raise LibraryError("Account history limit must be 1–10000")
        account = self.base.account(account_id)
        if not account:
            return []
        with self.base._db() as db:
            rows = db.execute("SELECT * FROM reel_analytics_account_snapshots WHERE account_id=? ORDER BY fetched_at DESC,id DESC LIMIT ?", (account["id"], limit)).fetchall()
            result = [dict(row) for row in reversed(rows)]
            for row in result:
                row["metrics"] = {m["name"]: dict(m) for m in db.execute("SELECT name,value,availability,reason,period,unit,definition,window_start,window_end FROM reel_analytics_account_metrics WHERE snapshot_id=? ORDER BY name", (row["id"],))}
        return result

    def record(self, account_id, metrics, *, fetched_at, graph_version=None):
        if set(metrics) != set(DEFINITIONS):
            raise LibraryError("Account observations require the known complete metric set")
        if graph_version is not None and (not isinstance(graph_version, str) or not re.fullmatch(r"v\d+\.\d+", graph_version)):
            graph_version = None
        account = self.base.account(account_id)
        if not account:
            raise LibraryError("Account observation must belong to the existing catalogue account")
        clean = {}
        for name, item in metrics.items():
            availability = item.get("availability")
            reason = item.get("reason")
            if availability not in AVAILABLE:
                raise LibraryError("Unknown account metric availability")
            if reason is not None and (not isinstance(reason, str) or reason not in REASONS and not re.fullmatch(r"(?:meta_error|http_error):\d+|request_failed|authorization_unavailable", reason)):
                raise LibraryError("Account metric reasons must be safe structured codes")
            value = item.get("value") if availability == "available" else None
            if availability == "available" and not _count(value, signed=name == "net_follower_change"):
                raise LibraryError("Account counts require bounded integers; only net change can be negative")
            start = stamp(item["window_start"]) if item.get("window_start") else None
            end = stamp(item["window_end"]) if item.get("window_end") else None
            if bool(start) != bool(end) or start and utc(start) > utc(end):
                raise LibraryError("Account metric windows require ordered start and end timestamps")
            clean[name] = (value, availability, reason, start, end)
        available = sum(item[1] == "available" for item in clean.values())
        status = "partial" if available else "error" if any(item[1] in {"error", "not_requested"} for item in clean.values()) else "unavailable"
        with self.base._db() as db:
            ident = db.execute("INSERT INTO reel_analytics_account_snapshots(account_id,fetched_at,graph_version,provenance,status) VALUES(?,?,?,?,?)", (account["id"], stamp(fetched_at), graph_version, "meta_account_profile_and_insights", status)).lastrowid
            for name, (value, availability, reason, start, end) in clean.items():
                period, definition = DEFINITIONS[name]
                db.execute("INSERT INTO reel_analytics_account_metrics VALUES(?,?,?,?,?,?,?,?,?,?)", (ident, name, value, availability, reason, period, "count", definition, start, end))
        return ident

    def status(self, *, now=None, ttl_hours=6):
        current = utc(now)
        history = self.history()
        latest = history[-1] if history else None
        account = self.base.account()
        with self.base._db() as db:
            total = db.execute("SELECT COUNT(*) FROM reel_analytics_account_snapshots WHERE account_id=?", (account["id"] if account else "",)).fetchone()[0]
        return {"account": account, "as_of": stamp(current), "snapshot_count": total,
            "history_limit": 100, "latest": latest,
            "stale": not latest or current - utc(latest["fetched_at"]) >= timedelta(hours=ttl_hours) or current < utc(latest["fetched_at"]),
            "history": history,
            "limitations": ["Profile visits, Reel-attributed follows and returning viewers are unavailable in this collector; no conversion rate is computed.",
                "Follower-total changes are differences between captures, not official daily metrics or causal effects of the profile.",
                "Requested account-insights windows can overlap across captures; do not sum repeated observations.",
                "Insight data can lag up to 48 hours. Missing values are not zero."]}


class AccountAnalyticsService:
    def __init__(self, dbpath=DEFAULT_DB, *, store=None, resolver=None, clock=None):
        self.store = store or AccountAnalyticsStore(dbpath)
        self.resolver = resolver
        self.clock = clock or utc

    def sync(self, *, client=None, token=None, force=False, ttl_hours=6):
        if type(ttl_hours) not in (int, float) or not math.isfinite(ttl_hours) or not 0 <= ttl_hours <= 720:
            raise LibraryError("Account cache TTL must be 0–720 hours")
        lock = os.open(str(self.store.dbpath) + ".account-analytics.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return {"status": "busy", "reason": "account_sync_already_running"}
            return self._sync(client=client, token=token, force=force, ttl_hours=ttl_hours)
        finally:
            os.close(lock)

    def _sync(self, *, client, token, force, ttl_hours):
        current = utc(self.clock())
        account = self.store.base.account()
        if not account or not account["connected"]:
            return {"status": "skipped", "reason": "account_not_connected"}
        history = self.store.history()
        latest = history[-1] if history else None
        if not force and latest and timedelta(0) <= current - utc(latest["fetched_at"]) < timedelta(hours=ttl_hours):
            return {"status": "skipped", "reason": "recent_attempt", "snapshot_id": latest["id"], "fetched_at": latest["fetched_at"]}
        metrics = {name: metric(reason="not_collected") for name in DEFINITIONS}
        metrics["profile_visits"] = metric(reason="no_verified_api_metric")
        metrics["net_follower_change"] = metric(reason="no_prior_capture")
        # Use the last complete UTC day and retain exact requested bounds.
        until = current.replace(hour=0, minute=0, second=0, microsecond=0)
        since = until - timedelta(days=1)
        stop = None
        errors = []
        try:
            if client is None or not token:
                resolver = self.resolver
                if resolver is None:
                    from .analytics_service import AnalyticsService
                    resolver = AnalyticsService(store=self.store.base)._client_and_token
                client, token = resolver(client, token)
        except Exception:
            stop = "authorization_unavailable"
            metrics["followers_count"] = metric(availability="error", reason=stop)
        if not stop:
            try:
                profile = checked_response(client.request("GET", "/" + account["id"], token=token, fields={"fields": "id,followers_count"}))
                if str(profile.get("id", "")) != str(account["id"]):
                    stop = "account_identity_mismatch"
                    metrics["followers_count"] = metric(availability="error", reason="invalid_response")
                else:
                    value = profile.get("followers_count")
                    metrics["followers_count"] = metric(value, availability="available") if _count(value) else metric(reason="field_omitted")
            except Exception as exc:
                error, stop = safe_error(exc)
                metrics["followers_count"] = metric(availability="error", reason=error)
                errors.append({"metric": "followers_count", "error_code": error})
        for name in ("profile_links_taps", "follows_and_unfollows"):
            if stop:
                metrics[name] = metric(availability="not_requested", reason="skipped_after_stop", window_start=since, window_end=until)
                continue
            count = metrics["followers_count"].get("value")
            if name == "follows_and_unfollows" and _count(count) and count < 100:
                metrics[name] = metric(reason="requires_100_followers", window_start=since, window_end=until)
                continue
            try:
                response = checked_response(client.request("GET", "/" + account["id"] + "/insights", token=token,
                    fields={"metric": name, "period": "day", "metric_type": "total_value", "since": int(since.timestamp()), "until": int(until.timestamp())}))
                matching = [x for x in response.get("data", []) if isinstance(x, dict) and x.get("name") == name and x.get("period") == "day"] if isinstance(response.get("data"), list) else []
                total = matching[0].get("total_value") if len(matching) == 1 else None
                value = total.get("value") if isinstance(total, dict) and not total.get("breakdowns") else None
                metrics[name] = metric(value, availability="available", window_start=since, window_end=until) if _count(value) else metric(reason="empty_response", window_start=since, window_end=until)
            except Exception as exc:
                error, stop = safe_error(exc)
                metrics[name] = metric(availability="error", reason=error, window_start=since, window_end=until)
                errors.append({"metric": name, "error_code": error})
        fetched = utc(self.clock())
        current_followers = metrics["followers_count"]
        if current_followers["availability"] == "available":
            previous = next((x for x in reversed(history) if x["metrics"]["followers_count"]["availability"] == "available" and utc(x["fetched_at"]) < fetched), None)
            if previous:
                metrics["net_follower_change"] = metric(current_followers["value"] - previous["metrics"]["followers_count"]["value"], availability="available", window_start=previous["fetched_at"], window_end=fetched)
        ident = self.store.record(account["id"], metrics, fetched_at=fetched, graph_version=getattr(client, "version", None))
        return {"status": "partial" if any(m["availability"] == "available" for m in metrics.values()) else "error", "account_id": account["id"],
                "snapshot_id": ident, "fetched_at": stamp(fetched), "metrics": metrics, "errors": errors, "stopped_reason": stop,
                "note": "Profile visits are unverified/unavailable; no follows-per-visit conversion or causal attribution is computed."}
