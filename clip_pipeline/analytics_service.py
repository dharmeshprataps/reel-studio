"""Explicit read-only Meta fetches; all other analytics operations stay offline."""
from __future__ import annotations

import math
import re
import fcntl
import os
from datetime import timedelta

from .analytics_store import AnalyticsStore, METRICS, number, stamp, utc
from .library import DEFAULT_DB, LibraryError


STOP_CODES = {190: "authorization", 102: "authorization", 200: "permission_denied", 10: "permission_denied", 80002: "rate_limited", 4: "rate_limited", 17: "rate_limited", 32: "rate_limited", 613: "rate_limited"}


def safe_error(exc):
    """Never serialize exception text: it can contain URL query credentials."""
    code = getattr(exc, "code", None)
    http_status = getattr(exc, "http_status", None)
    stop = STOP_CODES.get(code) if type(code) is int else None
    if http_status in (401, 403):
        stop = "authorization" if http_status == 401 else "permission_denied"
    elif http_status == 429:
        stop = "rate_limited"
    elif type(http_status) is int and http_status >= 500:
        stop = "provider_unavailable"
    elif getattr(exc, "transient", False) and code is None:
        stop = "transport_unavailable"
    if type(code) is int and code >= 0:
        return "meta_error:" + str(code), stop
    if type(http_status) is int:
        return "http_error:" + str(http_status), stop
    return "request_failed", stop


class _ResponseError(Exception):
    def __init__(self, code):
        self.code = code


def checked_response(response):
    if not isinstance(response, dict):
        raise _ResponseError(None)
    error = response.get("error")
    if isinstance(error, dict):
        raise _ResponseError(error.get("code"))
    return response


def parse_metric(name, response):
    """Use only an unbroken aggregate; a breakdown is not a scalar total."""
    response = checked_response(response)
    projected = {"data": []}
    for item in response.get("data", []) if isinstance(response.get("data"), list) else []:
        if not isinstance(item, dict) or item.get("name") != name:
            continue
        total = item.get("total_value")
        value = total.get("value") if isinstance(total, dict) else None
        representation = "total_value"
        if value is None:
            values = item.get("values")
            value = values[-1].get("value") if isinstance(values, list) and values and isinstance(values[-1], dict) else None
            representation = "values_last"
        if number(value):
            # Strict projection: no paging, trace IDs, request IDs, descriptions,
            # errors, arbitrary strings, headers, or tokens reach SQLite.
            projected["data"].append({"name": name, "period": "lifetime", "value": value, "representation": representation})
            return {"availability": "available", "value": value}, projected
    return {"availability": "unavailable", "value": None}, projected


class AnalyticsService:
    def __init__(self, dbpath=DEFAULT_DB, *, store=None, instagram_service=None,
                 secrets=None, client_factory=None, clock=None):
        self.store = store or AnalyticsStore(dbpath)
        self.instagram_service = instagram_service
        self.secrets = secrets
        self.client_factory = client_factory
        self.clock = clock or utc

    def _client_and_token(self, client, token):
        if client is not None and token:
            return client, token
        if self.instagram_service is None:
            # Import/construct only in explicit sync, after TTL eligibility.
            from .instagram_service import InstagramService
            self.instagram_service = InstagramService(self.store.dbpath, secrets=self.secrets,
                client_factory=self.client_factory, clock=self.clock)
        service = self.instagram_service
        config = service._config()
        if not token:
            token = service._credentials()["user_access_token"]
        return client or service.client_factory(config["graph_version"]), token

    def status(self, *, ttl_hours=6):
        from .analytics_report import build_report
        report = build_report(self.store, now=self.clock(), ttl_hours=ttl_hours)
        return {"account": report["account"], "as_of": report["as_of"], "summary": report["summary"],
                "runs": report["runs"], "reels": report["reels"], "limitations": report["limitations"]}

    def sync(self, *, client=None, token=None, limit=200, force=False, ttl_hours=6, include_account=False):
        # CLI, the library worker and manual refresh share one bounded lease.
        # No wait, credential read or API request occurs when another sync owns it.
        lock_path = str(self.store.dbpath) + ".analytics.lock"
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return {"status": "busy", "saved": 0, "partial": 0, "unavailable": 0, "failed": 0,
                    "errors": [], "skipped": [], "stopped_reason": "sync_already_running"}
            result = self._sync_unlocked(client=client, token=token, limit=limit, force=force, ttl_hours=ttl_hours)
            if include_account and result.get("stopped_reason"):
                result["account_profile"] = {"status": "skipped", "reason": "media_sync_stopped"}
            elif include_account:
                from .account_analytics import AccountAnalyticsService, AccountAnalyticsStore
                result["account_profile"] = AccountAnalyticsService(
                    store=AccountAnalyticsStore(analytics_store=self.store),
                    resolver=self._client_and_token, clock=self.clock).sync(
                        client=client, token=token, force=force, ttl_hours=ttl_hours)
            return result
        finally:
            os.close(descriptor)

    def _sync_unlocked(self, *, client=None, token=None, limit=200, force=False, ttl_hours=6):
        if type(ttl_hours) not in (int, float) or not math.isfinite(ttl_hours) or not 0 <= ttl_hours <= 24 * 30:
            raise LibraryError("Analytics cache TTL must be 0–720 hours")
        current = utc(self.clock())
        account = self.store.account()
        jobs = self.store.published_jobs(limit=limit)
        run_id = self.store.start_run(account["id"] if account else None, current)
        result = {"run_id": run_id, "account_id": account["id"] if account else None,
            "status": "success", "considered": len(jobs), "saved": 0, "partial": 0,
            "unavailable": 0, "failed": 0, "errors": [], "skipped": [], "stopped_reason": None,
            "force": bool(force), "ttl_hours": ttl_hours, "legacy_import": self.store.legacy_import,
            "note": "Only explicit sync contacts Meta. Metrics may lag 48 hours; missing is not zero."}
        snapshots = self.store.snapshots()
        latest = {s["media_id"]: s for s in snapshots}
        metadata = {s["media_id"]: s for s in snapshots if s["age_basis"] == "meta_timestamp" and s["media_timestamp"]}
        due = []
        seen = set()
        for job in jobs:
            media_id = str(job["media_id"])
            if media_id in seen:
                result["skipped"].append({"job_id": job["job_id"], "reason": "duplicate_media"})
                continue
            seen.add(media_id)
            prior = latest.get(media_id)
            if not force and prior and timedelta(0) <= current - utc(prior["fetched_at"]) < timedelta(hours=ttl_hours):
                result["skipped"].append({"job_id": job["job_id"], "reason": "recent_attempt", "last_attempt_at": prior["fetched_at"]})
            else:
                due.append(job)
        if not account or not account["connected"]:
            result["stopped_reason"] = "account_not_connected"
        if due and not result["stopped_reason"]:
            try:
                client, token = self._client_and_token(client, token)
            except Exception:
                # Keychain and injected credentials errors can contain secrets.
                result["errors"].append({"error_code": "authorization_unavailable"})
                result["stopped_reason"] = "authorization_unavailable"
        graph_version = getattr(client, "version", None)
        # Never store an arbitrary injected object's string representation.
        if not isinstance(graph_version, str) or not re.fullmatch(r"v\d+\.\d+", graph_version):
            graph_version = None
        unknown_failures = 0

        def failure(exc):
            nonlocal unknown_failures
            error, stop = safe_error(exc)
            if error == "request_failed" and stop is None:
                unknown_failures += 1
                if unknown_failures >= 3:
                    stop = "repeated_request_failures"
            return error, stop

        for job in due:
            if result["stopped_reason"]:
                result["skipped"].append({"job_id": job["job_id"], "reason": result["stopped_reason"]})
                continue
            if not str(job["media_id"]).isdigit():
                result["errors"].append({"job_id": job["job_id"], "error_code": "invalid_media_id"})
                result["failed"] += 1
                continue
            prior = metadata.get(str(job["media_id"]))
            media_timestamp = prior["media_timestamp"] if prior else None
            age_basis = "meta_timestamp" if prior else "unknown"
            responses = {}
            if not media_timestamp:
                try:
                    detail = checked_response(client.request("GET", "/" + str(job["media_id"]), token=token, fields={"fields": "timestamp"}))
                    if detail.get("timestamp"):
                        media_timestamp = stamp(detail["timestamp"])
                        age_basis = "meta_timestamp"
                        responses["media"] = {"timestamp": media_timestamp}
                    unknown_failures = 0
                except Exception as exc:
                    error, stop = failure(exc)
                    responses["media"] = {"availability": "error", "error_code": error}
                    result["errors"].append({"job_id": job["job_id"], "field": "timestamp", "error_code": error})
                    result["stopped_reason"] = stop
            if not media_timestamp:
                # An operational timestamp is an estimate, never publication proof.
                try:
                    media_timestamp = stamp(job["updated_at"])
                    age_basis = "job_updated_at_estimate"
                except LibraryError:
                    pass
            metrics = {}
            for name in METRICS:
                if result["stopped_reason"]:
                    metrics[name] = {"availability": "not_requested", "error_code": "skipped_after_stop"}
                    continue
                try:
                    response = client.request("GET", "/" + str(job["media_id"]) + "/insights", token=token, fields={"metric": name})
                    metrics[name], responses[name] = parse_metric(name, response)
                    unknown_failures = 0
                except Exception as exc:
                    error, stop = failure(exc)
                    metrics[name] = {"availability": "error", "error_code": error}
                    responses[name] = {"availability": "error", "error_code": error}
                    result["errors"].append({"job_id": job["job_id"], "metric": name, "error_code": error})
                    result["stopped_reason"] = stop
            fetched_at = self.clock()
            saved = self.store.record_snapshot(job, metrics, run_id=run_id, fetched_at=fetched_at,
                graph_version=graph_version, media_timestamp=media_timestamp, age_basis=age_basis, responses=responses)
            if saved["available"]:
                self.store.mirror_latest(job["job_id"], {name: item["value"] for name, item in metrics.items() if item["availability"] == "available"}, fetched_at)
                result["saved"] += 1
                result["partial"] += int(saved["status"] == "partial")
            elif saved["status"] == "unavailable":
                result["unavailable"] += 1
            else:
                result["failed"] += 1
        if result["errors"] or result["stopped_reason"]:
            result["status"] = "partial" if result["saved"] else "error"
        elif not jobs:
            result["status"] = "no_published_posts"
        elif not due:
            result["status"] = "skipped"
        elif result["partial"] or result["unavailable"]:
            result["status"] = "partial"
        self.store.run_event(run_id, "finished", result["account_id"], result, self.clock())
        return result
