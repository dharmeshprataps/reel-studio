"""Append-only, local analytics evidence beside the existing Reel catalogue.

This module never opens Keychain, contacts Meta, or changes publishing tables.
The legacy importer copies only the one observation that actually exists.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .library import DEFAULT_DB, LibraryError


def utc(value=None):
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise LibraryError("Analytics requires an ISO timestamp with timezone") from None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise LibraryError("Analytics requires a timezone-aware timestamp")
    return value.astimezone(timezone.utc)


def stamp(value=None):
    return utc(value).isoformat(timespec="microseconds")


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)


METRIC_DEFINITIONS = {
    "views": ("count", "Times the Reel was played on Instagram."),
    "reach": ("count", "Unique accounts that saw the Reel; this metric is estimated."),
    "likes": ("count", "Likes on the Reel."),
    "comments": ("count", "Comments on the Reel."),
    "saved": ("count", "Saves of the Reel."),
    "shares": ("count", "Shares of the Reel."),
    "total_interactions": ("count", "Meta-reported total interactions; kept separate from our explicit four-action sum."),
    "ig_reels_avg_watch_time": ("provider_unspecified", "Average Reel watch time; unit not verified, so no seconds conversion or completion-rate inference."),
    "ig_reels_video_view_total_time": ("provider_unspecified", "Total Reel watch time including replay; unit not verified."),
}
METRICS = tuple(METRIC_DEFINITIONS)


class AnalyticsStore:
    """Own only reel_analytics_* tables in an already-existing catalogue."""

    def __init__(self, dbpath=DEFAULT_DB):
        self.dbpath = Path(dbpath).expanduser().resolve()
        if not self.dbpath.is_file():
            raise LibraryError("The existing Reel catalogue was not found; analytics does not create a second catalogue")
        with self._db() as db:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"instagram_jobs", "instagram_accounts", "instagram_metrics", "videos", "reels", "versions"} <= names:
                raise LibraryError("Analytics requires the existing Reel Studio Instagram catalogue")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS reel_analytics_run_events (
                  id INTEGER PRIMARY KEY, run_id TEXT NOT NULL, event TEXT NOT NULL,
                  account_id TEXT, created_at TEXT NOT NULL, summary_json TEXT NOT NULL,
                  UNIQUE(run_id,event));
                CREATE TABLE IF NOT EXISTS reel_analytics_snapshots (
                  id INTEGER PRIMARY KEY, run_id TEXT, account_id TEXT NOT NULL,
                  job_id INTEGER NOT NULL, reel_id INTEGER NOT NULL, media_id TEXT NOT NULL,
                  fetched_at TEXT NOT NULL, provenance TEXT NOT NULL,
                  graph_version TEXT, status TEXT NOT NULL, media_timestamp TEXT,
                  age_basis TEXT NOT NULL, response_json TEXT NOT NULL, legacy_key TEXT UNIQUE);
                CREATE INDEX IF NOT EXISTS reel_analytics_snapshots_media
                  ON reel_analytics_snapshots(account_id,media_id,fetched_at,id);
                CREATE TABLE IF NOT EXISTS reel_analytics_metrics (
                  snapshot_id INTEGER NOT NULL REFERENCES reel_analytics_snapshots(id),
                  name TEXT NOT NULL, value REAL, availability TEXT NOT NULL,
                  period TEXT NOT NULL, unit TEXT NOT NULL, definition TEXT NOT NULL,
                  error_code TEXT, PRIMARY KEY(snapshot_id,name));
                CREATE TABLE IF NOT EXISTS reel_analytics_migrations (
                  name TEXT PRIMARY KEY, completed_at TEXT NOT NULL, details_json TEXT NOT NULL);
            """)
            for table in ("reel_analytics_run_events", "reel_analytics_snapshots", "reel_analytics_metrics", "reel_analytics_migrations"):
                for action in ("UPDATE", "DELETE"):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'Analytics evidence is append-only'); END")
        self.legacy_import = self.import_legacy()

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.dbpath, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def account(self, account_id=None):
        with self._db() as db:
            if account_id is None:
                row = db.execute("SELECT data_json FROM instagram_settings WHERE id=1").fetchone()
                account_id = json.loads(row[0]).get("active_account_id") if row else None
            row = db.execute("SELECT id,username,connected FROM instagram_accounts WHERE id=?", (str(account_id or ""),)).fetchone()
        return dict(row) if row else None

    def published_jobs(self, account_id=None, limit=200):
        if type(limit) is not int or not 1 <= limit <= 200:
            raise LibraryError("Analytics sync limit must be 1–200")
        account = self.account(account_id)
        if not account:
            return []
        with self._db() as db:
            rows = db.execute("""SELECT j.id job_id,j.account_id,j.reel_id,j.version_id,
                j.media_id,j.permalink,j.question,j.scheduled_at,j.updated_at,
                r.video_id,(r.end_ms-r.start_ms)/1000.0 duration_seconds,
                v.title source_title,v.youtube_id,v.url source_url,x.recipe_json
                FROM instagram_jobs j JOIN reels r ON r.id=j.reel_id
                JOIN videos v ON v.id=r.video_id JOIN versions x ON x.id=j.version_id
                WHERE j.account_id=? AND j.status='published' AND j.media_id IS NOT NULL
                ORDER BY j.scheduled_at DESC,j.id DESC LIMIT ?""", (account["id"], limit)).fetchall()
        result = []
        for row in rows:
            job = dict(row)
            try:
                recipe = json.loads(job.pop("recipe_json"))
            except (ValueError, TypeError):
                recipe = {}
            job["speaker"] = recipe.get("speaker_name")
            job["credit"] = recipe.get("credit")
            result.append(job)
        return result

    def published_count(self, account_id=None):
        account = self.account(account_id)
        if not account:
            return 0
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM instagram_jobs WHERE account_id=? AND status='published' AND media_id IS NOT NULL", (account["id"],)).fetchone()[0]

    def start_run(self, account_id, now=None):
        run_id = uuid.uuid4().hex
        self.run_event(run_id, "started", account_id, {}, now)
        return run_id

    def run_event(self, run_id, event, account_id, summary, now=None):
        with self._db() as db:
            db.execute("INSERT INTO reel_analytics_run_events(run_id,event,account_id,created_at,summary_json) VALUES(?,?,?,?,?)",
                       (run_id, event, account_id, stamp(now), dumps(summary)))

    def record_snapshot(self, job, metrics, *, run_id=None, fetched_at=None, provenance="meta_media_insights",
                        graph_version=None, media_timestamp=None, age_basis="unknown", responses=None, legacy_key=None):
        """Persist numeric values OR explicit unavailable/error, never implicit zero.

        Callers pass a strict projected response, not transport bodies/headers.
        Metric names, errors and definitions are constrained here as a second
        boundary against accidentally saving an exception or a credential.
        """
        for name, item in metrics.items():
            if name not in METRICS or item.get("availability") not in {"available", "unavailable", "error", "not_requested"}:
                raise LibraryError("Unrecognized analytics metric or availability")
            if item["availability"] == "available" and not number(item.get("value")):
                raise LibraryError("Available analytics metrics require a finite nonnegative number")
            if item.get("error_code") and not re.fullmatch(r"[a-z_]+(?::\d+)?", item["error_code"]):
                raise LibraryError("Analytics errors must use safe structured codes")
        available = sum(m["availability"] == "available" for m in metrics.values())
        state = "success" if available == len(metrics) and available else "partial" if available else "error" if any(m["availability"] in {"error", "not_requested"} for m in metrics.values()) else "unavailable"
        with self._db() as db:
            cursor = db.execute("""INSERT INTO reel_analytics_snapshots
                (run_id,account_id,job_id,reel_id,media_id,fetched_at,provenance,graph_version,status,
                 media_timestamp,age_basis,response_json,legacy_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (run_id, str(job["account_id"]), job["job_id"], job["reel_id"], str(job["media_id"]),
                 stamp(fetched_at), provenance, graph_version, state,
                 stamp(media_timestamp) if media_timestamp else None, age_basis, dumps(responses or {}), legacy_key))
            snapshot_id = cursor.lastrowid
            for name, item in metrics.items():
                unit, definition = METRIC_DEFINITIONS[name]
                db.execute("INSERT INTO reel_analytics_metrics VALUES(?,?,?,?,?,?,?,?)", (snapshot_id, name,
                    item.get("value") if item["availability"] == "available" else None, item["availability"],
                    "lifetime", unit, definition, item.get("error_code")))
        return {"id": snapshot_id, "status": state, "available": available}

    def mirror_latest(self, job_id, metrics, fetched_at=None):
        """Compatibility projection for existing publisher ranking, not history.

        Only the numeric results of this fetch are mirrored, matching the
        publisher's previous latest-row behavior. Analytics reports never use
        this lossy table after the initial legacy migration.
        """
        values = {name: value for name, value in metrics.items() if name in METRICS and number(value)}
        if values:
            with self._db() as db:
                db.execute("""INSERT INTO instagram_metrics(job_id,metrics_json,fetched_at) VALUES(?,?,?)
                    ON CONFLICT(job_id) DO UPDATE SET metrics_json=excluded.metrics_json,fetched_at=excluded.fetched_at""",
                    (job_id, dumps(values), stamp(fetched_at)))

    def import_legacy(self, now=None):
        """One installation observation per old row, preserving its fetched_at."""
        marker = "latest_instagram_metrics_v1"
        with self._db() as db:
            if db.execute("SELECT 1 FROM reel_analytics_migrations WHERE name=?", (marker,)).fetchone():
                return {"imported": 0, "already_imported": True}
            rows = [dict(r) for r in db.execute("""SELECT m.*,j.account_id,j.reel_id,j.media_id
                FROM instagram_metrics m JOIN instagram_jobs j ON j.id=m.job_id
                WHERE j.media_id IS NOT NULL""")]
        imported, skipped = 0, 0
        for row in rows:
            try:
                values = json.loads(row["metrics_json"])
                utc(row["fetched_at"])
            except (TypeError, ValueError, LibraryError):
                skipped += 1
                continue
            if not isinstance(values, dict):
                skipped += 1
                continue
            metrics = {name: {"availability": "available", "value": value}
                       for name, value in values.items() if name in METRICS and number(value)}
            if not metrics:
                skipped += 1
                continue
            key = "instagram_metrics:" + str(row["job_id"])
            try:
                self.record_snapshot(row, metrics, fetched_at=row["fetched_at"],
                    provenance="legacy_latest_import", legacy_key=key,
                    responses={"imported_from": "instagram_metrics", "original_fetched_at": row["fetched_at"]})
                imported += 1
            except sqlite3.IntegrityError:
                # A restarted/interleaved migration may already have copied it.
                pass
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO reel_analytics_migrations VALUES(?,?,?)",
                       (marker, stamp(now), dumps({"imported": imported, "skipped": skipped})))
        return {"imported": imported, "skipped": skipped, "already_imported": False}

    def snapshots(self, account_id=None):
        account = self.account(account_id)
        if not account:
            return []
        with self._db() as db:
            snapshots = [dict(r) for r in db.execute("SELECT * FROM reel_analytics_snapshots WHERE account_id=? ORDER BY fetched_at,id", (account["id"],))]
            rows = db.execute("""SELECT m.* FROM reel_analytics_metrics m JOIN reel_analytics_snapshots s ON s.id=m.snapshot_id
                WHERE s.account_id=? ORDER BY s.fetched_at,s.id,m.name""", (account["id"],)).fetchall()
        index = {s["id"]: s for s in snapshots}
        for snapshot in snapshots:
            snapshot["metrics"] = {}
            snapshot["response"] = json.loads(snapshot.pop("response_json"))
        for row in rows:
            item = dict(row)
            index[item.pop("snapshot_id")]["metrics"][item.pop("name")] = item
        return snapshots

    def runs(self, account_id=None, limit=20):
        account = self.account(account_id)
        identifier = account["id"] if account else None
        with self._db() as db:
            rows = db.execute("""SELECT * FROM reel_analytics_run_events WHERE account_id IS ?
                ORDER BY id DESC""", (identifier,)).fetchall()
        runs = {}
        for row in rows:
            if row["run_id"] not in runs:
                runs[row["run_id"]] = {"run_id": row["run_id"], "status": "incomplete" if row["event"] == "started" else "finished",
                    "at": row["created_at"], "summary": json.loads(row["summary_json"])}
        return list(runs.values())[:limit]
