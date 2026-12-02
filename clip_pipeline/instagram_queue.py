"""Durable Instagram queue and explainable ranking for the local Reel library.

This module makes no network calls. Credentials belong in the OS credential
store, never these tables. A job is tied to one reviewed render version and
hash, and an interrupted publishing request is held for reconciliation rather
than retried automatically. ``enabled`` is false until explicitly configured.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .editorial_presentation import build_instagram_presentation, load_editorial_config
from .library import DEFAULT_DB, LibraryError, LibraryStore


DEFAULT_SETTINGS = {
    "enabled": False,
    "expected_username": "indianrightwing_geopolitics",
    "time_zone": "Asia/Kolkata",
    "slots": ["09:00", "12:00", "15:00", "18:00", "21:00"],
    "daily_limit": 5,
    "ranking_mode": "editorial_then_performance",
    "active_account_id": None,
    "app_id": "",
    "redirect_uri": "https://localhost:8879/instagram/callback",
    "graph_version": "v27.0",
    "config_id": "",
    "expected_page_id": "",
}
ACTIVE_STATUSES = {"claimed", "uploading", "processing", "publishing"}
JOB_STATUSES = {"scheduled", *ACTIVE_STATUSES, "published", "failed", "uncertain", "skipped", "cancelled"}
SECRET_KEYS = {"password", "access_token", "refresh_token", "app_secret", "client_secret", "authorization", "cookie", "cookies", "code"}
CONFIRMED_RIGHTS = {"confirmed", "permission_granted", "owned", "licensed", "public_domain"}
REVIEW_DECISIONS = {"reviewed", "approved", "blocked", "archived"}
REVIEW_ZONE = ZoneInfo("Asia/Kolkata")


def _review_day_bounds(day=None, now=None):
    current = _clock(now)
    if day is None:
        local_day = current.astimezone(REVIEW_ZONE).date()
    else:
        if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise LibraryError("Review date must be YYYY-MM-DD")
        try:
            local_day = datetime.strptime(day, "%Y-%m-%d").date()
        except ValueError as exc:
            raise LibraryError("Review date must be a valid YYYY-MM-DD") from exc
    beginning = datetime.combine(local_day, time.min, REVIEW_ZONE)
    ending = datetime.combine(local_day + timedelta(days=1), time.min, REVIEW_ZONE)
    return local_day.isoformat(), _stamp(beginning), _stamp(ending)


def _clock(value=None):
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise LibraryError("Require an ISO timestamp with timezone") from exc
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise LibraryError("Require a timezone-aware timestamp")
    return value.astimezone(timezone.utc)


def _stamp(value=None):
    return _clock(value).isoformat(timespec="microseconds")


def _json(value):
    _reject_secrets(value)
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise LibraryError("Require finite JSON-compatible metadata") from exc


def _reject_secrets(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in SECRET_KEYS:
                raise LibraryError("Credentials must be saved in the OS credential store")
            _reject_secrets(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_secrets(item)


def _text(value, limit=2000):
    if not isinstance(value, str):
        raise LibraryError("Require text")
    return value.strip()[:limit]


def _username(value):
    value = _text(value, 100).lstrip("@").lower()
    if not re.fullmatch(r"[a-z0-9_.]{1,30}", value):
        raise LibraryError("Require an Instagram username")
    return value


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _score(value):
    if not _number(value) or value < 0 or value > 100:
        return None
    return value * 100 if value <= 1 else value * 10 if value <= 10 else value


def _clean_error(value):
    value = _text(value, 3000)
    value = re.sub(r"(?i)((?:access_token|client_secret|app_secret|refresh_token)=)[^\s&]+", r"\1[redacted]", value)
    return re.sub(r"(?i)Bearer\s+[^\s]+", "Bearer [redacted]", value)


def _file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class InstagramStore:
    """Add publishing metadata to the existing SQLite library without media copies."""

    def __init__(self, dbpath=DEFAULT_DB):
        self.library = LibraryStore(dbpath)
        self.dbpath = self.library.dbpath
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS instagram_accounts (
                  id TEXT PRIMARY KEY, username TEXT NOT NULL, account_type TEXT,
                  connected INTEGER NOT NULL DEFAULT 1, metadata_json TEXT NOT NULL,
                  connected_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS instagram_settings (
                  id INTEGER PRIMARY KEY CHECK(id=1), data_json TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS instagram_oauth_states (
                  state_hash TEXT PRIMARY KEY, context_json TEXT NOT NULL,
                  expires_at TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS instagram_source_rights (
                  video_id INTEGER PRIMARY KEY REFERENCES videos(id), status TEXT NOT NULL,
                  evidence TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS instagram_editorial_scores (
                  reel_id INTEGER PRIMARY KEY REFERENCES reels(id), score REAL NOT NULL,
                  note TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS instagram_version_approvals (
                  reel_id INTEGER PRIMARY KEY REFERENCES reels(id),
                  version_id INTEGER NOT NULL REFERENCES versions(id), sha256 TEXT NOT NULL,
                  approved_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS instagram_jobs (
                  id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES instagram_accounts(id),
                  reel_id INTEGER NOT NULL REFERENCES reels(id), version_id INTEGER NOT NULL REFERENCES versions(id),
                  sha256 TEXT NOT NULL, local_video_path TEXT NOT NULL,
                  question TEXT NOT NULL, caption TEXT NOT NULL,
                  scheduled_at TEXT NOT NULL, local_date TEXT NOT NULL, slot_time TEXT NOT NULL,
                  time_zone TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'scheduled',
                  rank_score REAL NOT NULL, rank_reasons_json TEXT NOT NULL,
                  container_id TEXT, media_id TEXT, permalink TEXT, error TEXT,
                  metadata_json TEXT NOT NULL DEFAULT '{}', claimed_at TEXT,
                  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                  UNIQUE(account_id,reel_id), UNIQUE(account_id,scheduled_at));
                CREATE INDEX IF NOT EXISTS instagram_jobs_due ON instagram_jobs(account_id,status,scheduled_at);
                CREATE TABLE IF NOT EXISTS instagram_series (
                  id INTEGER PRIMARY KEY, series_key TEXT NOT NULL, account_id TEXT NOT NULL REFERENCES instagram_accounts(id),
                  time_zone TEXT NOT NULL, not_before TEXT NOT NULL, authorization_note TEXT NOT NULL, actor TEXT NOT NULL,
                  digest TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(account_id,series_key));
                CREATE TABLE IF NOT EXISTS instagram_series_entries (
                  id INTEGER PRIMARY KEY, series_id INTEGER NOT NULL REFERENCES instagram_series(id), account_id TEXT NOT NULL REFERENCES instagram_accounts(id),
                  sequence INTEGER NOT NULL, reel_id INTEGER NOT NULL REFERENCES reels(id), version_id INTEGER NOT NULL REFERENCES versions(id),
                  sha256 TEXT NOT NULL, local_date TEXT NOT NULL, slot_time TEXT NOT NULL, target_at TEXT NOT NULL,
                  state TEXT NOT NULL CHECK(state IN ('pending','blocked','reserved','missed','cancelled')), reason TEXT NOT NULL,
                  job_id INTEGER UNIQUE REFERENCES instagram_jobs(id), updated_at TEXT NOT NULL, UNIQUE(series_id,sequence));
                CREATE UNIQUE INDEX IF NOT EXISTS instagram_series_active_reel ON instagram_series_entries(account_id,reel_id) WHERE state!='cancelled';
                CREATE UNIQUE INDEX IF NOT EXISTS instagram_series_active_slot ON instagram_series_entries(account_id,target_at) WHERE state!='cancelled';
                CREATE TABLE IF NOT EXISTS instagram_series_events (
                  id INTEGER PRIMARY KEY, entry_id INTEGER NOT NULL REFERENCES instagram_series_entries(id),
                  state TEXT NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TRIGGER IF NOT EXISTS instagram_series_immutable BEFORE UPDATE ON instagram_series
                  BEGIN SELECT RAISE(ABORT,'Series identity is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS instagram_series_no_delete BEFORE DELETE ON instagram_series
                  BEGIN SELECT RAISE(ABORT,'Series history is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS instagram_series_entry_identity BEFORE UPDATE OF series_id,account_id,sequence,reel_id,version_id,sha256,local_date,slot_time,target_at ON instagram_series_entries
                  BEGIN SELECT RAISE(ABORT,'Series entry identity is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS instagram_series_entry_frozen BEFORE UPDATE ON instagram_series_entries WHEN OLD.job_id IS NOT NULL OR OLD.state='cancelled'
                  BEGIN SELECT RAISE(ABORT,'Reserved or cancelled series entry is frozen'); END;
                CREATE TRIGGER IF NOT EXISTS instagram_series_entry_no_delete BEFORE DELETE ON instagram_series_entries
                  BEGIN SELECT RAISE(ABORT,'Series entry history is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS instagram_series_events_no_update BEFORE UPDATE ON instagram_series_events
                  BEGIN SELECT RAISE(ABORT,'Series events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS instagram_series_events_no_delete BEFORE DELETE ON instagram_series_events
                  BEGIN SELECT RAISE(ABORT,'Series events are append-only'); END;
                CREATE TABLE IF NOT EXISTS instagram_metrics (
                  job_id INTEGER PRIMARY KEY REFERENCES instagram_jobs(id), metrics_json TEXT NOT NULL,
                  fetched_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reel_review_events (
                  id INTEGER PRIMARY KEY, reel_id INTEGER NOT NULL REFERENCES reels(id),
                  version_id INTEGER NOT NULL REFERENCES versions(id), sha256 TEXT NOT NULL,
                  actor TEXT NOT NULL CHECK(actor IN ('user','assistant','legacy')),
                  decision TEXT NOT NULL CHECK(decision IN ('reviewed','approved','blocked','archived')),
                  note TEXT NOT NULL, reviewed_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS reel_review_events_day ON reel_review_events(reviewed_at,reel_id);
                CREATE TRIGGER IF NOT EXISTS reel_review_events_no_update BEFORE UPDATE ON reel_review_events
                  BEGIN SELECT RAISE(ABORT,'Review events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS reel_review_events_no_delete BEFORE DELETE ON reel_review_events
                  BEGIN SELECT RAISE(ABORT,'Review events are append-only'); END;
                CREATE TABLE IF NOT EXISTS reel_review_tracking (
                  id INTEGER PRIMARY KEY CHECK(id=1), initialized_at TEXT NOT NULL);
            """)
            db.execute("INSERT OR IGNORE INTO instagram_settings(id,data_json,updated_at) VALUES(1,?,?)", (_json(DEFAULT_SETTINGS), _stamp()))
            # Only the installation snapshot is legacy. Later approvals must
            # be recorded through an explicit reviewer action, never inferred
            # from mutable Reel timestamps or publication/import side effects.
            if db.execute("INSERT OR IGNORE INTO reel_review_tracking(id,initialized_at) VALUES(1,?)", (_stamp(),)).rowcount:
                for row in db.execute("""SELECT a.* FROM instagram_version_approvals a
                    JOIN versions x ON x.id=a.version_id AND x.reel_id=a.reel_id AND x.sha256=a.sha256""").fetchall():
                    try:
                        reviewed_at = _stamp(row["approved_at"])
                    except LibraryError:
                        continue
                    db.execute("""INSERT INTO reel_review_events(reel_id,version_id,sha256,actor,decision,note,reviewed_at)
                        VALUES(?,?,?,'legacy','approved',?,?)""", (row["reel_id"], row["version_id"], row["sha256"],
                        "Approval predates reviewer tracking; reviewer identity is unknown.", reviewed_at))

    @contextmanager
    def _db(self, immediate=False):
        if getattr(self, "_series_read_only", False):
            if immediate:
                raise LibraryError("Series inspection is read-only")
            if not Path(self.dbpath).is_file():
                raise LibraryError("Series catalogue does not exist; read-only preview creates nothing")
            db = sqlite3.connect(Path(self.dbpath).as_uri() + "?mode=ro", uri=True, timeout=30)
        else:
            db = sqlite3.connect(self.dbpath, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                if immediate:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        except sqlite3.Error as exc:
            raise LibraryError(f"Instagram queue operation failed: {exc}") from exc
        finally:
            db.close()

    @classmethod
    def series_reader(cls, dbpath=DEFAULT_DB):
        """Open series inspection/previews without constructors or schema writes."""
        reader = cls.__new__(cls)
        reader.dbpath = Path(dbpath).expanduser().resolve()
        reader._series_read_only = True
        return reader

    @staticmethod
    def _series_exists(db):
        return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='instagram_series'").fetchone())

    def _series_entries(self, db, account_id=None):
        if not self._series_exists(db):
            return []
        where, args = (" WHERE s.account_id=?", (str(account_id),)) if account_id is not None else ("", ())
        return [dict(r) for r in db.execute("""SELECT e.*,s.series_key,s.digest,s.account_id,s.time_zone,s.not_before,
            s.authorization_note,s.actor FROM instagram_series_entries e JOIN instagram_series s ON s.id=e.series_id"""
            + where + " ORDER BY e.target_at,e.id", args)]

    def _series_reason(self, db, entry, settings, current, *, claim=False):
        """Exact immutable intent plus all normal readiness gates; no predecessor dependency."""
        from .queue_policy import current_rows, holds, approval_account_matches, valid_render
        account = db.execute("SELECT * FROM instagram_accounts WHERE id=? AND connected=1", (entry["account_id"],)).fetchone()
        if (str(settings["active_account_id"]) != entry["account_id"] or not account
                or account["username"] != settings["expected_username"]):
            return "Committed account is not the connected target account"
        if settings["time_zone"] != entry["time_zone"] or entry["slot_time"] not in settings["slots"]:
            return "Committed timezone or slot no longer matches the saved schedule"
        if _clock(entry["target_at"]) < _clock(entry["not_before"]):
            return "Committed target precedes not_before"
        if claim and current < _clock(entry["not_before"]):
            return "Dated series not_before has not arrived"
        row = next((r for r in current_rows(db) if r["id"] == entry["reel_id"]), None)
        if not row or (row["version_id"], row["sha256"]) != (entry["version_id"], entry["sha256"]):
            return "Committed current version or render hash changed"
        if holds(db, entry["reel_id"]):
            return "Explicit quality hold requires authorized resolution"
        reason = valid_render(db, row)
        if reason:
            return reason
        if not approval_account_matches(db, entry["reel_id"], entry["account_id"]):
            return "Approval account or reserved series snapshot no longer matches"
        if not claim and db.execute("SELECT 1 FROM instagram_jobs WHERE account_id=? AND reel_id=?", (entry["account_id"], entry["reel_id"])).fetchone():
            return "Committed Reel already has an Instagram job"
        return None

    def series_status(self, account_id=None, *, now=None):
        if not Path(self.dbpath).is_file():
            return {"initialized": False, "series": [], "entries": []}
        with self._db() as db:
            if not self._series_exists(db):
                return {"initialized": False, "series": [], "entries": []}
            settings, current = self._settings(db), _clock(now)
            account_id = str(account_id) if account_id is not None else None
            entries = self._series_entries(db, account_id)
            for e in entries:
                e["job_status"] = None
                if e["job_id"] is not None:
                    job = db.execute("SELECT status FROM instagram_jobs WHERE id=?", (e["job_id"],)).fetchone()
                    e["job_status"] = job[0] if job else None
                elif e["state"] != "cancelled":
                    e["current_reason"] = ("Target elapsed; no catch-up" if _clock(e["target_at"]) <= current
                        else self._series_reason(db, e, settings, current))
                    e["effective_state"] = "missed" if _clock(e["target_at"]) <= current else "blocked" if e["current_reason"] else "pending"
                    e["ready"] = not e["current_reason"]
                e["events"] = [dict(r) for r in db.execute("SELECT state,reason,actor,created_at FROM instagram_series_events WHERE entry_id=? ORDER BY id", (e["id"],))]
            where, args = (" WHERE account_id=?", (account_id,)) if account_id is not None else ("", ())
            series = [dict(r) for r in db.execute("SELECT id,series_key,digest,account_id,time_zone,not_before,authorization_note,actor,created_at FROM instagram_series" + where + " ORDER BY id", args)]
            return {"initialized": True, "active_account_id": settings["active_account_id"], "series": series, "entries": entries}

    def _series_payload(self, payload):
        fields = {"schema_version", "series_key", "account_id", "time_zone", "not_before", "authorization_note", "actor", "entries"}
        if not isinstance(payload, dict) or set(payload) != fields or len(_json(payload).encode()) > 65536:
            raise LibraryError("Require exactly the dated series fields, at most 64 KiB; clock overrides are not accepted")
        if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
            raise LibraryError("Require series schema_version 1")
        result = dict(payload)
        if not isinstance(result["series_key"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", result["series_key"]):
            raise LibraryError("Require a stable series_key of 1–80 letters, digits, underscores or hyphens")
        if not isinstance(result["account_id"], str) or not re.fullmatch(r"\d{1,40}", result["account_id"]):
            raise LibraryError("Require the exact account_id as a numeric string")
        if not isinstance(result["actor"], str) or result["actor"] not in {"user", "assistant"}:
            raise LibraryError("Require truthful user or assistant actor")
        note = result["authorization_note"]
        if not isinstance(note, str) or not note.strip() or len(note) > 2000:
            raise LibraryError("Require a nonempty authorization_note of at most 2000 characters")
        result["not_before"] = _stamp(result["not_before"])
        try:
            zone = ZoneInfo(result["time_zone"])
        except (ZoneInfoNotFoundError, TypeError, ValueError) as exc:
            raise LibraryError("Require a valid IANA timezone") from exc
        entries = result["entries"]
        if not isinstance(entries, list) or not 1 <= len(entries) <= 30:
            raise LibraryError("Require 1–30 ordered series entries")
        normalized, reels, targets = [], set(), set()
        for sequence, e in enumerate(entries, 1):
            if not isinstance(e, dict) or set(e) != {"sequence", "reel_id", "version_id", "sha256", "local_date", "slot_time"}:
                raise LibraryError("Require exact series entry fields")
            if type(e["sequence"]) is not int or e["sequence"] != sequence:
                raise LibraryError("Require contiguous sequence 1..N")
            if any(type(e[k]) is not int or e[k] < 1 for k in ("reel_id", "version_id")):
                raise LibraryError("Require numeric Reel/current version IDs")
            if not isinstance(e["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", e["sha256"]):
                raise LibraryError("Require an exact lowercase SHA-256 fingerprint")
            if not isinstance(e["local_date"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", e["local_date"]):
                raise LibraryError("Require local_date YYYY-MM-DD")
            if not isinstance(e["slot_time"], str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", e["slot_time"]):
                raise LibraryError("Require slot_time HH:MM")
            try:
                wall = datetime.fromisoformat(e["local_date"] + "T" + e["slot_time"])
            except ValueError as exc:
                raise LibraryError("Require a valid local date") from exc
            local = wall.replace(tzinfo=zone)
            point = local.astimezone(timezone.utc)
            if point.astimezone(zone).replace(tzinfo=None) != wall or local.utcoffset() != wall.replace(tzinfo=zone, fold=1).utcoffset():
                raise LibraryError("Nonexistent or ambiguous local target time")
            target = _stamp(point)
            if e["reel_id"] in reels or target in targets or (normalized and target <= normalized[-1]["target_at"]):
                raise LibraryError("Require distinct Reels and strictly increasing target slots")
            reels.add(e["reel_id"])
            targets.add(target)
            normalized.append({**e, "target_at": target})
        if (datetime.fromisoformat(normalized[-1]["local_date"]).date() - datetime.fromisoformat(normalized[0]["local_date"]).date()).days > 29:
            raise LibraryError("Series must fit within 30 local dates")
        if _clock(result["not_before"]) > _clock(normalized[0]["target_at"]):
            raise LibraryError("not_before must not be later than the first target")
        result["entries"] = normalized
        return result

    def register_series(self, payload, *, apply=False, now=None):
        """Preview by default; register exact intent without granting approval or rights."""
        if type(apply) is not bool:
            raise LibraryError("apply must be true or false")
        if apply and getattr(self, "_series_read_only", False):
            raise LibraryError("Read-only series reader cannot apply changes")
        value, current = self._series_payload(payload), _clock(now)
        digest = hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
        with self._db(immediate=apply) as db:
            initialized = self._series_exists(db)
            previous = db.execute("SELECT * FROM instagram_series WHERE account_id=? AND series_key=?", (value["account_id"], value["series_key"])).fetchone() if initialized else None
            if previous:
                if previous["digest"] != digest:
                    raise LibraryError("series_key already records a different payload")
                return {"applied": apply, "idempotent": True, "digest": digest, "series_id": previous["id"]}
            if not initialized and not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='instagram_settings'").fetchone():
                return {"applied": False, "initialized": False, "digest": digest, "payload": value,
                        "effect": "Instagram schema initialization required; preview creates nothing"}
            settings = self._settings(db)
            account = db.execute("SELECT * FROM instagram_accounts WHERE id=? AND connected=1", (value["account_id"],)).fetchone()
            if not account or account["username"] != settings["expected_username"] or str(settings["active_account_id"]) != value["account_id"]:
                raise LibraryError("Series account must be the connected target account")
            if value["time_zone"] != settings["time_zone"]:
                raise LibraryError("Series timezone must match the saved schedule")
            existing = self._series_entries(db, value["account_id"])
            for e in value["entries"]:
                if _clock(e["target_at"]) <= current:
                    raise LibraryError("Series target must be strictly future; no catch-up")
                if e["slot_time"] not in settings["slots"]:
                    raise LibraryError("Series target must use an existing daily slot")
                row = db.execute("SELECT x.* FROM versions x WHERE x.reel_id=? ORDER BY x.id DESC LIMIT 1", (e["reel_id"],)).fetchone()
                if not row or (row["id"], row["sha256"]) != (e["version_id"], e["sha256"]):
                    raise LibraryError("Require the exact current Reel/version/hash")
                try:
                    path = Path(row["local_video_path"])
                    if path.suffix.lower() != ".mp4" or not 0 < path.stat().st_size <= 300 * 1024 * 1024 or _file_hash(path) != e["sha256"]:
                        raise LibraryError("Committed MP4 is invalid or its actual hash changed")
                except OSError:
                    raise LibraryError("Committed MP4 is missing or unreadable") from None
                if db.execute("SELECT 1 FROM instagram_jobs WHERE account_id=? AND (reel_id=? OR scheduled_at=?)", (value["account_id"], e["reel_id"], e["target_at"])).fetchone():
                    raise LibraryError("An existing frozen job conflicts with the Reel or target")
                if any(r["state"] != "cancelled" and (r["reel_id"] == e["reel_id"] or r["target_at"] == e["target_at"]) for r in existing):
                    raise LibraryError("An active commitment conflicts with the Reel or target")
            if apply:
                stamp = _stamp(current)
                identifier = db.execute("INSERT INTO instagram_series(series_key,account_id,time_zone,not_before,authorization_note,actor,digest,payload_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)", (value["series_key"], value["account_id"], value["time_zone"], value["not_before"], value["authorization_note"], value["actor"], digest, _json(value), stamp)).lastrowid
                for e in value["entries"]:
                    entry_id = db.execute("INSERT INTO instagram_series_entries(series_id,account_id,sequence,reel_id,version_id,sha256,local_date,slot_time,target_at,state,reason,updated_at) VALUES(?,?,?,?,?,?,?,?,?,'pending','Intent registered; readiness remains independently gated',?)", (identifier, value["account_id"], e["sequence"], e["reel_id"], e["version_id"], e["sha256"], e["local_date"], e["slot_time"], e["target_at"], stamp)).lastrowid
                    db.execute("INSERT INTO instagram_series_events(entry_id,state,reason,actor,created_at) VALUES(?,'pending',?,?,?)", (entry_id, value["authorization_note"], value["actor"], stamp))
            else:
                identifier = None
            return {"applied": apply, "idempotent": False, "initialized": initialized, "digest": digest, "series_id": identifier, "payload": value,
                    "effect": "Locks exact Reels from generic selection; grants no approval, rights or jobs"}

    def cancel_series(self, series_key, *, expected_digest, reason, actor="user", apply=False, now=None):
        if type(apply) is not bool or not isinstance(actor, str) or actor not in {"user", "assistant"} or not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
            raise LibraryError("Require apply boolean, truthful actor and nonempty reason (at most 2000 characters)")
        if apply and getattr(self, "_series_read_only", False):
            raise LibraryError("Read-only series reader cannot apply changes")
        with self._db(immediate=apply) as db:
            if not self._series_exists(db):
                raise LibraryError("Series schema is uninitialized")
            account_id = str(self._settings(db)["active_account_id"] or "")
            row = db.execute("SELECT * FROM instagram_series WHERE account_id=? AND series_key=?", (account_id, series_key)).fetchone()
            if not row or row["digest"] != expected_digest:
                raise LibraryError("Require the exact account series and expected_digest")
            entries = [r for r in self._series_entries(db, account_id) if r["series_id"] == row["id"]]
            cancelled = [e["id"] for e in entries if e["job_id"] is None and e["state"] != "cancelled"]
            frozen = [{"entry_id": e["id"], "job_id": e["job_id"]} for e in entries if e["job_id"] is not None]
            if apply:
                for entry_id in cancelled:
                    self._series_state(db, entry_id, "cancelled", reason, now, actor=actor)
            return {"applied": apply, "cancelled_entry_ids": cancelled, "frozen_jobs": frozen,
                    "effect": "Unassigned cancelled Reels return to ordinary eligibility; existing jobs remain frozen"}

    def _series_state(self, db, entry_id, state, reason, now, *, job_id=None, actor="planner"):
        row = db.execute("SELECT state,reason,job_id FROM instagram_series_entries WHERE id=?", (entry_id,)).fetchone()
        if row and (row["state"], row["reason"], row["job_id"]) == (state, reason, job_id):
            return
        stamp = _stamp(now)
        db.execute("UPDATE instagram_series_entries SET state=?,reason=?,job_id=?,updated_at=? WHERE id=?", (state, reason, job_id, stamp, entry_id))
        db.execute("INSERT INTO instagram_series_events(entry_id,state,reason,actor,created_at) VALUES(?,?,?,?,?)", (entry_id, state, reason, actor, stamp))

    def _series_job_reason(self, db, row, current):
        metadata = json.loads(row["metadata_json"])
        selection = metadata.get("selection", {})
        if not isinstance(selection, dict) or selection.get("basis") != "user_dated_series":
            # Malformed or removed tags must not bypass the durable reverse job
            # binding. Unrelated ordinary metadata keeps its existing semantics.
            linked = db.execute("SELECT 1 FROM instagram_series_entries WHERE job_id=?", (row["id"],)).fetchone()
            return "Dated series job provenance changed" if linked else None
        e = next((e for e in self._series_entries(db, row["account_id"]) if e["id"] == selection.get("entry_id")), None)
        if (not e or e["job_id"] != row["id"] or e["state"] != "reserved"
                or any(e[a] != row[b] for a,b in (("account_id","account_id"),("reel_id","reel_id"),("version_id","version_id"),("sha256","sha256"),("target_at","scheduled_at"),("local_date","local_date"),("slot_time","slot_time"),("time_zone","time_zone")))
                or selection != self._series_selection(e)):
            return "Dated series job no longer matches its immutable commitment"
        return self._series_reason(db, e, self._settings(db), current, claim=True)

    @staticmethod
    def _series_selection(e):
        return {"basis": "user_dated_series", "series_key": e["series_key"], "digest": e["digest"],
                "entry_id": e["id"], "sequence": e["sequence"], "target_at": e["target_at"],
                "not_before": e["not_before"], "authorization_note": e["authorization_note"], "actor": e["actor"],
                "reel_id": e["reel_id"], "version_id": e["version_id"], "sha256": e["sha256"], "account_id": e["account_id"]}

    def _settings(self, db):
        row = db.execute("SELECT data_json FROM instagram_settings WHERE id=1").fetchone()
        return {**DEFAULT_SETTINGS, **json.loads(row[0])}

    def get_settings(self):
        with self._db() as db:
            return self._settings(db)

    def save_settings(self, **updates):
        """Save nonsecret configuration. Exactly five distinct daily slots are required."""
        _reject_secrets(updates)
        unknown = set(updates) - set(DEFAULT_SETTINGS)
        if unknown:
            raise LibraryError("Unknown Instagram setting: " + ", ".join(sorted(unknown)))
        with self._db(immediate=True) as db:
            result = {**self._settings(db), **updates}
            if type(result["enabled"]) is not bool:
                raise LibraryError("enabled must be true or false")
            result["expected_username"] = _username(result["expected_username"])
            try:
                ZoneInfo(result["time_zone"])
            except (ZoneInfoNotFoundError, TypeError, ValueError) as exc:
                raise LibraryError("Require a valid IANA timezone") from exc
            slots = result["slots"]
            if not isinstance(slots, list) or len(slots) != 5 or len(set(str(x) for x in slots)) != 5 or any(not isinstance(x, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", x) for x in slots):
                raise LibraryError("Require five distinct daily HH:MM slots")
            result["slots"] = sorted(slots)
            if type(result["daily_limit"]) is not int or result["daily_limit"] != 5:
                raise LibraryError("The daily posting limit is five")
            if result["ranking_mode"] not in {"editorial", "editorial_then_performance"}:
                raise LibraryError("Unknown ranking mode")
            for key in ("app_id", "redirect_uri", "graph_version", "config_id", "expected_page_id"):
                result[key] = _text(result[key], 2048)
            if result["config_id"] and not result["config_id"].isdigit():
                raise LibraryError("Business Login configuration ID must contain digits")
            if result["expected_page_id"] and not re.fullmatch(r"\d{5,40}", result["expected_page_id"]):
                raise LibraryError("Facebook Page ID must contain 5–40 digits or be empty")
            active = result["active_account_id"]
            if active is not None:
                result["active_account_id"] = str(active)
            account = db.execute("SELECT * FROM instagram_accounts WHERE id=? AND connected=1", (result["active_account_id"],)).fetchone()
            if account and account["username"].lower() != result["expected_username"]:
                raise LibraryError("Connected account does not match the target username")
            if result["enabled"] and not account:
                raise LibraryError("Connect the target Instagram account before enabling posting")
            db.execute("UPDATE instagram_settings SET data_json=?,updated_at=? WHERE id=1", (_json(result), _stamp()))
        return result

    def upsert_account(self, account_id, username, account_type=None, **metadata):
        identifier = str(account_id).strip()
        if not identifier or len(identifier) > 200:
            raise LibraryError("Require an Instagram account ID")
        username = _username(username)
        metadata_json = _json(metadata)
        if account_type is not None:
            account_type = _text(account_type, 100)
        stamp = _stamp()
        with self._db(immediate=True) as db:
            settings = self._settings(db)
            if username != settings["expected_username"]:
                raise LibraryError("Authorized account does not match the target username")
            db.execute("""INSERT INTO instagram_accounts(id,username,account_type,connected,metadata_json,connected_at,updated_at)
                VALUES(?,?,?,1,?,?,?) ON CONFLICT(id) DO UPDATE SET username=excluded.username,
                account_type=excluded.account_type,connected=1,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                (identifier, username, account_type, metadata_json, stamp, stamp))
            settings["active_account_id"] = identifier
            db.execute("UPDATE instagram_settings SET data_json=?,updated_at=? WHERE id=1", (_json(settings), stamp))
        return self.get_account(identifier)

    def get_account(self, account_id=None):
        with self._db() as db:
            identifier = account_id if account_id is not None else self._settings(db)["active_account_id"]
            row = db.execute("SELECT * FROM instagram_accounts WHERE id=?", (str(identifier),)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["connected"] = bool(item["connected"])
        item["account_id"] = item["id"]
        item["metadata"] = json.loads(item.pop("metadata_json"))
        return item

    def disconnect_account(self, account_id=None):
        with self._db(immediate=True) as db:
            settings = self._settings(db)
            identifier = account_id if account_id is not None else settings["active_account_id"]
            db.execute("UPDATE instagram_accounts SET connected=0,updated_at=? WHERE id=?", (_stamp(), str(identifier)))
            if str(identifier) == str(settings["active_account_id"]):
                settings["enabled"] = False
                db.execute("UPDATE instagram_settings SET data_json=?,updated_at=? WHERE id=1", (_json(settings), _stamp()))
        return self.get_account(identifier)

    def create_oauth_state(self, context=None, ttl_seconds=600, now=None):
        if type(ttl_seconds) is not int or not 30 <= ttl_seconds <= 3600:
            raise LibraryError("OAuth state lifetime must be 30–3600 seconds")
        if context is not None and not isinstance(context, dict):
            raise LibraryError("OAuth context must be an object")
        raw, current = secrets.token_urlsafe(32), _clock(now)
        with self._db(immediate=True) as db:
            db.execute("DELETE FROM instagram_oauth_states WHERE expires_at<?", (_stamp(current),))
            db.execute("INSERT INTO instagram_oauth_states VALUES(?,?,?,?)", (hashlib.sha256(raw.encode()).hexdigest(), _json(context or {}), _stamp(current + timedelta(seconds=ttl_seconds)), _stamp(current)))
        return raw

    def consume_oauth_state(self, raw_state, now=None):
        if not isinstance(raw_state, str) or not raw_state or len(raw_state) > 1024:
            raise LibraryError("Missing or invalid OAuth state")
        digest, current = hashlib.sha256(raw_state.encode()).hexdigest(), _stamp(now)
        with self._db(immediate=True) as db:
            row = db.execute("SELECT * FROM instagram_oauth_states WHERE state_hash=?", (digest,)).fetchone()
            db.execute("DELETE FROM instagram_oauth_states WHERE state_hash=?", (digest,))
        if row is None or row["expires_at"] <= current:
            raise LibraryError("OAuth state is invalid, expired, or already used")
        return json.loads(row["context_json"])

    def declare_rights(self, video_id, status, evidence):
        if status in CONFIRMED_RIGHTS:
            status = "confirmed"
        if status not in {"confirmed", "unverified", "denied"}:
            raise LibraryError("Unknown rights status")
        evidence = _text(evidence, 4000)
        if status == "confirmed" and not evidence:
            raise LibraryError("Record the basis for reuse permission")
        with self._db(immediate=True) as db:
            if not db.execute("SELECT 1 FROM videos WHERE id=?", (video_id,)).fetchone():
                raise LibraryError("Unknown source video")
            db.execute("""INSERT INTO instagram_source_rights VALUES(?,?,?,?) ON CONFLICT(video_id)
                DO UPDATE SET status=excluded.status,evidence=excluded.evidence,updated_at=excluded.updated_at""", (video_id, status, evidence, _stamp()))
        return {"video_id": video_id, "status": status, "evidence": evidence}

    def set_editorial_score(self, reel_id, score, note=""):
        if not _number(score) or not 0 <= score <= 100:
            raise LibraryError("Editorial score must be between zero and 100")
        with self._db() as db:
            if not db.execute("SELECT 1 FROM reels WHERE id=?", (reel_id,)).fetchone():
                raise LibraryError("Unknown Reel")
            db.execute("""INSERT INTO instagram_editorial_scores VALUES(?,?,?,?) ON CONFLICT(reel_id)
                DO UPDATE SET score=excluded.score,note=excluded.note,updated_at=excluded.updated_at""", (reel_id, score, _text(note), _stamp()))
        return {"reel_id": reel_id, "score": score, "note": note}

    def review_reel(self, reel_id, decision, *, actor="user", version_id=None,
                    note="", now=None, enforce_daily_quota=False):
        """Save one decision, render approval, and attributed event atomically.

        The assistant's daily helper may fill only the shortfall to five. Its
        quota check shares this write transaction with the decision, so a
        user's concurrent reviews cannot cause another automated batch of five.
        """
        from .library import REEL_STATUSES
        if type(reel_id) is not int or reel_id < 1 or not isinstance(decision, str) or decision not in REEL_STATUSES:
            raise LibraryError("Unknown Reel or invalid review status")
        if not isinstance(actor, str) or actor not in {"user", "assistant"}:
            raise LibraryError("Review actor must be user or assistant")
        if version_id is not None and (type(version_id) is not int or version_id < 1):
            raise LibraryError("Require the numeric current render version ID")
        note = _text(note, 4000)
        if actor == "assistant" and decision in REVIEW_DECISIONS and not note:
            raise LibraryError("Record what the assistant inspected and any remaining review limits")
        current, event, skipped = _clock(now), None, False
        stamp = _stamp(current)
        day, beginning, ending = _review_day_bounds(now=current)
        with self._db(immediate=True) as db:
            row = db.execute("""SELECT r.id,x.id version_id,x.sha256,x.local_video_path FROM reels r
                JOIN versions x ON x.id=(SELECT MAX(id) FROM versions WHERE reel_id=r.id) WHERE r.id=?""", (reel_id,)).fetchone()
            if row is None:
                raise LibraryError("Unknown Reel or missing rendered version")
            if version_id is not None and row["version_id"] != version_id:
                raise LibraryError("This Reel changed while you were reviewing it; reload and review the current render")
            if enforce_daily_quota and actor == "assistant" and decision in REVIEW_DECISIONS:
                total = db.execute("SELECT count(DISTINCT reel_id) FROM reel_review_events WHERE reviewed_at>=? AND reviewed_at<?", (beginning, ending)).fetchone()[0]
                skipped = total >= 5
            if not skipped:
                if decision == "approved":
                    try:
                        matches = _file_hash(row["local_video_path"]) == row["sha256"]
                    except OSError:
                        raise LibraryError("Rendered MP4 is missing or unreadable; approval was not saved") from None
                    if not matches:
                        raise LibraryError("Rendered MP4 changed during review; approval was not saved")
                db.execute("UPDATE reels SET status=?,updated_at=? WHERE id=?", (decision, stamp, reel_id))
                if decision == "approved":
                    db.execute("""INSERT INTO instagram_version_approvals(reel_id,version_id,sha256,approved_at)
                        VALUES(?,?,?,?) ON CONFLICT(reel_id) DO UPDATE SET version_id=excluded.version_id,
                        sha256=excluded.sha256,approved_at=excluded.approved_at""", (reel_id, row["version_id"], row["sha256"], stamp))
                else:
                    db.execute("DELETE FROM instagram_version_approvals WHERE reel_id=?", (reel_id,))
                if decision in REVIEW_DECISIONS:
                    previous = db.execute("SELECT * FROM reel_review_events WHERE reel_id=? ORDER BY id DESC LIMIT 1", (reel_id,)).fetchone()
                    repeated = bool(previous and previous["version_id"] == row["version_id"]
                        and previous["actor"] == actor and previous["decision"] == decision and previous["note"] == note
                        and beginning <= previous["reviewed_at"] < ending)
                    if repeated:
                        event = dict(previous)
                    else:
                        event_id = db.execute("""INSERT INTO reel_review_events(reel_id,version_id,sha256,actor,decision,note,reviewed_at)
                            VALUES(?,?,?,?,?,?,?)""", (reel_id, row["version_id"], row["sha256"], actor, decision, note, stamp)).lastrowid
                        event = dict(db.execute("SELECT * FROM reel_review_events WHERE id=?", (event_id,)).fetchone())
                        from .queue_policy import exists as policy_table_exists
                        if decision in {"reviewed", "blocked", "archived"} and note and policy_table_exists(db, "automatic_hold_events"):
                            db.execute("INSERT INTO automatic_hold_events(reel_id,version_id,action,actor,reason,evidence_json,created_at) VALUES(?,?,'hold',?,?,?,?)",
                                (reel_id, row["version_id"], actor, "Explicit review hold: " + note,
                                 _json({"review_event_id": event_id, "category": "explicit_review"}), stamp))
        return {"reel": self.library.get_reel(reel_id), "review_event": event, "skipped": skipped,
                "reason": "Daily review target already met" if skipped else None, "review_date": day}

    def daily_review_status(self, day=None, *, now=None):
        """Count distinct Reels from actual decisions, never publisher timestamps."""
        day, beginning, ending = _review_day_bounds(day, now)
        with self._db() as db:
            events = [dict(row) for row in db.execute("SELECT * FROM reel_review_events WHERE reviewed_at>=? AND reviewed_at<? ORDER BY reviewed_at,id", (beginning, ending))]
            reviewed = {event["reel_id"] for event in events}
            by_actor = {actor: len({event["reel_id"] for event in events if event["actor"] == actor})
                        for actor in ("user", "assistant", "legacy")}
            settings = self._settings(db)
            used = {row[0] for row in db.execute("SELECT DISTINCT reel_id FROM instagram_jobs")}
            candidates = []
            for reel in self._ranked(db, str(settings["active_account_id"] or "")):
                if reel["status"] != "draft" or reel["reel_id"] in reviewed or reel["reel_id"] in used:
                    continue
                candidate = {key: reel.get(key) for key in ("reel_id", "version_id", "sha256", "question", "local_video_path",
                    "captions_path", "speaker_name", "credit", "duration", "score", "rights_status")}
                candidate["recipe_path"] = db.execute("SELECT recipe_path FROM versions WHERE id=?", (reel["version_id"],)).fetchone()[0]
                candidate["review_url"] = "http://127.0.0.1:8878/#review/" + str(reel["reel_id"])
                candidates.append(candidate)
                if len(candidates) >= 10:
                    break
        return {"date": day, "time_zone": "Asia/Kolkata", "target": 5, "total_reviewed": len(reviewed),
                "remaining": max(0, 5 - len(reviewed)), "reviewed_reel_ids": sorted(reviewed),
                "by_actor": by_actor, "events": events, "candidates": candidates,
                "counting_note": "Distinct Reel IDs per local day. Actor counts may overlap; legacy reviewer identity is unknown."}

    def approve_version(self, reel_id, version_id=None):
        """Bind explicit approval to the current render; later revisions need approval again."""
        with self._db(immediate=True) as db:
            row = db.execute("""SELECT r.status,x.id version_id,x.sha256 FROM reels r
                JOIN versions x ON x.id=(SELECT MAX(id) FROM versions WHERE reel_id=r.id)
                WHERE r.id=?""", (reel_id,)).fetchone()
            if row is None or row["status"] != "approved":
                raise LibraryError("Set this Reel to approved before approving its current render")
            if version_id is not None and row["version_id"] != version_id:
                raise LibraryError("The render changed during review; approve the current version explicitly")
            stamp = _stamp()
            db.execute("""INSERT INTO instagram_version_approvals(reel_id,version_id,sha256,approved_at)
                VALUES(?,?,?,?) ON CONFLICT(reel_id) DO UPDATE SET version_id=excluded.version_id,
                sha256=excluded.sha256,approved_at=excluded.approved_at""",
                (reel_id, row["version_id"], row["sha256"], stamp))
        return {"reel_id": reel_id, "version_id": row["version_id"], "sha256": row["sha256"], "approved_at": stamp}

    def clear_approval(self, reel_id):
        """Withdraw the Instagram approval without rewriting historic render recipes."""
        with self._db(immediate=True) as db:
            db.execute("DELETE FROM instagram_version_approvals WHERE reel_id=?", (reel_id,))
        return {"reel_id": reel_id, "approved": False}

    def _ranked(self, db, account_id, *, raw_editorial=False):
        from .queue_policy import enabled as automatic_enabled, ranked_with_plan, approval_account_matches, holds as policy_holds
        automatic = automatic_enabled(db, account_id)
        settings = self._settings(db)
        rows = db.execute("""SELECT r.*,v.youtube_id,v.title source_title,x.id version_id,x.sha256,
            x.local_video_path,x.captions_path,x.recipe_json FROM reels r JOIN videos v ON v.id=r.video_id
            JOIN versions x ON x.id=(SELECT MAX(id) FROM versions WHERE reel_id=r.id)""").fetchall()
        rights = {r["video_id"]: dict(r) for r in db.execute("SELECT * FROM instagram_source_rights")}
        overrides = {r["reel_id"]: dict(r) for r in db.execute("SELECT * FROM instagram_editorial_scores")}
        approvals = {r["reel_id"]: dict(r) for r in db.execute("SELECT * FROM instagram_version_approvals")}
        used = {r["reel_id"]: r["status"] for r in db.execute("SELECT reel_id,status FROM instagram_jobs WHERE account_id=?", (account_id,))}
        committed = {e["reel_id"] for e in self._series_entries(db) if e["state"] != "cancelled"}
        performance = self._performance(db, account_id) if not automatic and not raw_editorial and settings["ranking_mode"] == "editorial_then_performance" else {}
        result = []
        presentation_config = load_editorial_config()
        for row in rows:
            item = dict(row)
            recipe = json.loads(item.pop("recipe_json"))
            candidate = recipe.get("reviewed_candidate")
            candidate = candidate if isinstance(candidate, dict) else recipe
            reasons, score = [], 45.0
            direct = _score(candidate.get("score", recipe.get("score")))
            priority = candidate.get("priority")
            if direct is not None:
                score = direct
                reasons.append("Saved editorial/model score; not measured popularity")
            elif _number(priority) and priority > 0:
                score = max(40, 90 - (priority - 1) * 10)
                reasons.append(f"Curated editorial priority {priority:g}")
            else:
                reasons.append("No saved priority: neutral editorial baseline")
            if candidate.get("opening_quote") and candidate.get("closing_quote"):
                score += 4
                reasons.append("Source opening and ending quotes recorded")
            if len(item["question"].split()) <= 16 and "?" in item["question"]:
                score += 3
                reasons.append("Short question hook")
            duration = (item["end_ms"] - item["start_ms"]) / 1000
            if 10 <= duration <= 75:
                score += 3
                reasons.append("Compact answer duration")
            if item["id"] in overrides:
                score = overrides[item["id"]]["score"]
                reasons = ["Explicit editorial score" + (": " + overrides[item["id"]]["note"] if overrides[item["id"]]["note"] else "")]
            score = round(max(0, min(100, score)), 2)
            adjustment = performance.get(item["video_id"], 0)
            if adjustment:
                reasons.append("Small adjustment from measured engagement on this source's previous Reels")
            raw_rights = recipe.get("rights")
            raw_rights = raw_rights if isinstance(raw_rights, dict) else {}
            rights_status = rights.get(item["video_id"], {}).get("status", raw_rights.get("status", "unverified"))
            blockers = []
            if item["status"] != "approved":
                blockers.append("Reel needs approval" if item["status"] not in {"published", "archived", "blocked"} else "Reel is " + item["status"])
            approval = approvals.get(item["id"])
            current_approved = bool(approval and approval["version_id"] == item["version_id"] and approval["sha256"] == item["sha256"])
            if item["status"] == "approved" and not current_approved:
                blockers.append("Current render needs approval")
            if rights_status not in CONFIRMED_RIGHTS:
                blockers.append("Source reuse permission is " + str(rights_status))
            blockers.extend("Explicit quality hold: " + h["reason"] for h in policy_holds(db,item["id"]))
            if not approval_account_matches(db, item["id"], account_id):
                blockers.append("Automatic approval belongs to another account")
            if item["id"] in committed:
                blockers.append("Reel is locked to an explicit dated series commitment")
            if item["id"] in used:
                blockers.append("Already has an Instagram job (" + used[item["id"]] + ")")
            if not Path(item["local_video_path"]).is_file():
                blockers.append("Rendered MP4 is missing")
            item.update(reel_id=item["id"], score=round(max(0, min(100, score + adjustment)), 2),
                        editorial_score=score, performance_adjustment=adjustment, reasons=reasons,
                        eligible=not blockers, blockers=blockers, rights_status=rights_status,
                        current_version_approved=current_approved,
                        start=item["start_ms"] / 1000, end=item["end_ms"] / 1000, duration=duration,
                        speaker_name=recipe.get("speaker_name"), credit=recipe.get("credit"),
                        publication_date=recipe.get("publication_date"))
            item["editorial_presentation"] = build_instagram_presentation(
                recipe, item["sha256"], account_id=account_id, config=presentation_config)
            result.append(item)
        if automatic and not raw_editorial:
            return ranked_with_plan(db, account_id, result)
        return sorted(result, key=lambda item: (-item["score"], item["id"]))

    def ranked_reels(self, account_id=None, limit=50):
        if type(limit) is not int or not 1 <= limit <= 10000:
            raise LibraryError("Ranking limit must be 1–10000")
        with self._db() as db:
            account_id = str(account_id or self._settings(db)["active_account_id"] or "")
            return self._ranked(db, account_id)[:limit]

    def _performance(self, db, account_id):
        samples = []
        for row in db.execute("""SELECT r.video_id,m.metrics_json FROM instagram_metrics m
            JOIN instagram_jobs j ON j.id=m.job_id JOIN reels r ON r.id=j.reel_id
            WHERE j.account_id=? AND j.status='published'""", (account_id,)):
            metrics = json.loads(row["metrics_json"])
            views = max(metrics.get("views", 0), metrics.get("reach", 0))
            if views >= 100:
                rate = sum(metrics.get(k, 0) for k in ("likes", "comments", "saved", "shares")) / views
                samples.append((row["video_id"], rate))
        if len(samples) < 5:
            return {}
        overall = sum(rate for _, rate in samples) / len(samples)
        if overall <= 0:
            return {}
        groups = {}
        for source, rate in samples:
            groups.setdefault(source, []).append(rate)
        return {source: round(max(-10, min(10, 5 * math.log2((sum(rates) / len(rates) + .001) / (overall + .001)))), 2)
                for source, rates in groups.items() if len(rates) >= 3}

    def _job(self, row):
        if row is None:
            return None
        item = dict(row)
        item["rank_reasons"] = json.loads(item.pop("rank_reasons_json"))
        item["metadata"] = json.loads(item.pop("metadata_json"))
        return item

    def get_job(self, job_id):
        with self._db() as db:
            return self._job(db.execute("SELECT * FROM instagram_jobs WHERE id=?", (job_id,)).fetchone())

    def list_jobs(self, account_id=None, limit=100):
        if type(limit) is not int or not 1 <= limit <= 10000:
            raise LibraryError("Job limit must be 1–10000")
        with self._db() as db:
            account_id = str(account_id or self._settings(db)["active_account_id"] or "")
            return [self._job(r) for r in db.execute("SELECT * FROM instagram_jobs WHERE account_id=? ORDER BY scheduled_at DESC,id DESC LIMIT ?", (account_id, limit))]

    def test_job(self, reel_id, version_id=None, now=None):
        """Create or resume one explicitly requested test, without enabling slots.

        Its real local day counts toward the same five-job cap. The durable
        account/Reel uniqueness also applies to tests: a failed or ambiguous
        attempt is returned for inspection, never replaced by another upload.
        """
        if type(reel_id) is not int or reel_id < 1:
            raise LibraryError("Require a numeric Reel ID")
        if version_id is not None and (type(version_id) is not int or version_id < 1):
            raise LibraryError("Require a numeric render version ID")
        current = _clock(now)
        with self._db(immediate=True) as db:
            settings = self._settings(db)
            account_id = str(settings["active_account_id"] or "")
            account = db.execute("SELECT * FROM instagram_accounts WHERE id=? AND connected=1", (account_id,)).fetchone()
            if account is None or account["username"] != settings["expected_username"]:
                raise LibraryError("Connect the target Instagram account before a test post")
            previous = db.execute("SELECT * FROM instagram_jobs WHERE reel_id=? ORDER BY id DESC", (reel_id,)).fetchall()
            for row in previous:
                manual = json.loads(row["metadata_json"]).get("manual_test") is True
                if manual and row["account_id"] != account_id:
                    raise LibraryError("The connected account changed since this Reel's test; inspect the existing job")
                if row["account_id"] == account_id:
                    if not manual:
                        raise LibraryError("This Reel already has a scheduled Instagram job; inspect that job")
                    existing = self._job(row)
                    break
            else:
                existing = None
            if existing and existing["status"] in {"published", "failed", "skipped", "cancelled", "uncertain", "publishing"}:
                return existing
            if settings["enabled"]:
                raise LibraryError("Pause automatic publishing before running a manual test")
            if db.execute("SELECT 1 FROM instagram_jobs WHERE account_id=? AND status IN ('claimed','uploading','processing','publishing','uncertain') AND id!=?", (account_id, existing["id"] if existing else -1)).fetchone():
                raise LibraryError("Another active or uncertain Instagram job must finish or be reconciled first")
            if existing:
                return existing
            reel = next((item for item in self._ranked(db, account_id) if item["id"] == reel_id), None)
            if not reel:
                raise LibraryError("Unknown Reel")
            if not reel["eligible"]:
                raise LibraryError("This Reel is not ready: " + "; ".join(reel["blockers"]))
            if version_id is not None and reel["version_id"] != version_id:
                raise LibraryError("This Reel changed during review; approve its current render")
            path = Path(reel["local_video_path"])
            try:
                if path.suffix.lower() != ".mp4" or not 0 < path.stat().st_size <= 300 * 1024 * 1024:
                    raise LibraryError("Test MP4 is empty, invalid, or above Meta's 300 MB limit")
                if _file_hash(path) != reel["sha256"]:
                    raise LibraryError("Test MP4 changed after approval")
            except OSError:
                raise LibraryError("Approved test MP4 is missing or unreadable") from None
            if not 3 <= reel["duration"] <= 900:
                raise LibraryError("Test Reel is outside Meta's 3-second to 15-minute range")
            local = current.astimezone(ZoneInfo(settings["time_zone"]))
            day, stamp = local.date().isoformat(), _stamp(current)
            count = db.execute("SELECT count(*) FROM instagram_jobs WHERE account_id=? AND local_date=? AND status!='cancelled'", (account_id, day)).fetchone()[0]
            if count >= 5:
                raise LibraryError("Today's five-post limit is already reserved")
            if db.execute("SELECT 1 FROM instagram_jobs WHERE account_id=? AND scheduled_at=?", (account_id, stamp)).fetchone():
                raise LibraryError("Another Instagram job already occupies this time")
            presentation = reel["editorial_presentation"]
            caption = presentation["caption"]
            identifier = db.execute("""INSERT INTO instagram_jobs(account_id,reel_id,version_id,sha256,
                local_video_path,question,caption,scheduled_at,local_date,slot_time,time_zone,status,rank_score,
                rank_reasons_json,metadata_json,claimed_at,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,'claimed',?,?,?,?,?,?)""",
                (account_id, reel_id, reel["version_id"], reel["sha256"], reel["local_video_path"],
                 reel["question"], caption, stamp, day, local.strftime("%H:%M"), settings["time_zone"],
                 reel["score"], _json(reel["reasons"]), _json({"manual_test": True,
                    "editorial_presentation": {k: v for k, v in presentation.items() if k != "caption"}}), stamp, stamp, stamp)).lastrowid
        return self.get_job(identifier)

    def plan(self, account_id=None, days=1, now=None):
        """Fill future slots only. No publish calls, activation, or retroactive bursts."""
        if type(days) is not int or not 1 <= days <= 30:
            raise LibraryError("Plan between one and 30 days")
        current, created = _clock(now), []
        with self._db(immediate=True) as db:
            settings = self._settings(db)
            account_id = str(account_id or settings["active_account_id"] or "")
            account = db.execute("SELECT * FROM instagram_accounts WHERE id=? AND connected=1", (account_id,)).fetchone()
            if account is None:
                raise LibraryError("Connect the target Instagram account before planning")
            from .queue_policy import enabled as automatic_enabled
            automatic = automatic_enabled(db, account_id)
            if automatic:
                # Refresh exact-current readiness inside the same reservation transaction.
                # This never changes the daily/weekly fixed-age model coefficients.
                from .queue_policy import QueuePolicyStore, neutral_model
                policy = QueuePolicyStore(self.dbpath)
                db.execute("SAVEPOINT automatic_readiness")
                try:
                    with_model = db.execute("SELECT m.payload_json FROM automatic_control c JOIN approved_queue_plans p ON p.id=c.plan_id JOIN approved_queue_models m ON m.id=p.model_id WHERE c.account_id=?", (account_id,)).fetchone()
                    policy._rank(db, account_id, current, persist=True, frozen_model=json.loads(with_model[0]) if with_model else neutral_model())
                    db.execute("RELEASE automatic_readiness")
                    self.policy_plan_error = None
                except (LibraryError, sqlite3.Error, ValueError):
                    db.execute("ROLLBACK TO automatic_readiness")
                    db.execute("RELEASE automatic_readiness")
                    self.policy_plan_error = "Current queue plan unavailable; new reservations held, existing jobs retain recovery guards"
                    return {"created": 0, "job_ids": [], "jobs": [], "time_zone": settings["time_zone"], "daily_limit": 5, "policy_error": self.policy_plan_error}
            commitments = self._series_entries(db, account_id)
            for e in commitments:
                if e["job_id"] is None and e["state"] != "cancelled" and _clock(e["target_at"]) <= current:
                    self._series_state(db, e["id"], "missed", "Target elapsed; no catch-up or automatic shift", current)
            commitments = {e["target_at"]: e for e in self._series_entries(db, account_id) if e["job_id"] is None and e["state"] != "cancelled"}
            eligible = [r for r in self._ranked(db, account_id) if r["eligible"]]
            raw_reels = None
            zone = ZoneInfo(settings["time_zone"])
            local_now = current.astimezone(zone)
            next_future_seen = False
            for offset in range(days):
                day = local_now.date() + timedelta(days=offset)
                count = db.execute("SELECT count(*) FROM instagram_jobs WHERE account_id=? AND local_date=? AND status!='cancelled'", (account_id, day.isoformat())).fetchone()[0]
                for slot in settings["slots"]:
                    hour, minute = (int(part) for part in slot.split(":"))
                    local = datetime.combine(day, time(hour, minute), tzinfo=zone)
                    scheduled = local.astimezone(timezone.utc)
                    # Reject nonexistent local wall times at DST transitions.
                    if scheduled.astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None) or scheduled <= current:
                        continue
                    is_next = not next_future_seen
                    next_future_seen = True
                    entry = commitments.get(_stamp(scheduled))
                    if entry:
                        # User-directed commitments always use JIT, including legacy mode.
                        if not is_next or scheduled > current + timedelta(minutes=60):
                            continue
                        reason = self._series_reason(db, entry, settings, current)
                        if db.execute("SELECT 1 FROM instagram_jobs WHERE account_id=? AND scheduled_at=?", (account_id, _stamp(scheduled))).fetchone():
                            reason = "Committed slot already has a frozen Instagram job"
                        if count >= 5:
                            reason = "Daily five-job cap is already reserved"
                        if reason:
                            self._series_state(db, entry["id"], "blocked", reason, current)
                            continue
                        if raw_reels is None:
                            raw_reels = {r["id"]: r for r in self._ranked(db, account_id, raw_editorial=True)}
                        reel = raw_reels[entry["reel_id"]]
                        reel = {**reel, "score": 0.0, "reasons": ["Explicit user-directed dated series; no model or performance ranking credit"]}
                    else:
                        if automatic and (not is_next or scheduled > current + timedelta(minutes=60)):
                            continue
                        if count >= 5 or not eligible:
                            continue
                        if db.execute("SELECT 1 FROM instagram_jobs WHERE account_id=? AND scheduled_at=?", (account_id, _stamp(scheduled))).fetchone():
                            continue
                        reel = eligible.pop(0)
                    presentation = reel["editorial_presentation"]
                    caption = presentation["caption"]
                    stamp = _stamp(current)
                    identifier = db.execute("""INSERT INTO instagram_jobs(account_id,reel_id,version_id,sha256,
                        local_video_path,question,caption,scheduled_at,local_date,slot_time,time_zone,rank_score,
                        rank_reasons_json,metadata_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (account_id, reel["id"], reel["version_id"], reel["sha256"], reel["local_video_path"],
                         reel["question"], caption, _stamp(scheduled), day.isoformat(), slot,
                         settings["time_zone"], reel["score"], _json(reel["reasons"]),
                         _json({"editorial_presentation": {k: v for k, v in presentation.items() if k != "caption"},
                                **({"selection": self._series_selection(entry)} if entry else {"queue_policy": reel["queue_policy"]} if automatic else {})}), stamp, stamp)).lastrowid
                    if entry:
                        self._series_state(db, entry["id"], "reserved", "Exact job reserved inside its own JIT window", current, job_id=identifier)
                    created.append(identifier)
                    count += 1
        return {"created": len(created), "job_ids": created, "jobs": [self.get_job(i) for i in created],
                "time_zone": settings["time_zone"], "daily_limit": 5}

    def claim_due(self, account_id=None, now=None, grace_seconds=900):
        """Claim one due job transactionally; skip missed or changed renders.

        A job more than 15 minutes late is skipped by default. An active or
        uncertain job blocks another claim so a wake/restart cannot cause a
        burst or duplicate an ambiguous remote publish. Worker recovery must
        inspect the persisted phase/container before resuming it.
        """
        if type(grace_seconds) is not int or not 0 <= grace_seconds <= 3600:
            raise LibraryError("Grace window must be zero–3600 seconds")
        from .queue_policy import approval_account_matches, holds as policy_holds
        current = _clock(now)
        selected = None
        with self._db(immediate=True) as db:
            settings = self._settings(db)
            account_id = str(account_id or settings["active_account_id"] or "")
            account = db.execute("SELECT * FROM instagram_accounts WHERE id=? AND connected=1", (account_id,)).fetchone()
            if not settings["enabled"] or account is None or account["username"] != settings["expected_username"]:
                return None
            if db.execute("SELECT 1 FROM instagram_jobs WHERE account_id=? AND status IN ('claimed','uploading','processing','publishing','uncertain')", (account_id,)).fetchone():
                return None
            cutoff, stamp = _stamp(current - timedelta(seconds=grace_seconds)), _stamp(current)
            db.execute("UPDATE instagram_jobs SET status='skipped',error='Scheduled slot missed; no catch-up burst',updated_at=? WHERE account_id=? AND status='scheduled' AND scheduled_at<?", (stamp, account_id, cutoff))
            rows = db.execute("SELECT * FROM instagram_jobs WHERE account_id=? AND status='scheduled' AND scheduled_at<=? ORDER BY scheduled_at,id", (account_id, stamp)).fetchall()
            for row in rows:
                version = db.execute("SELECT x.*,r.status reel_status,r.video_id FROM versions x JOIN reels r ON r.id=x.reel_id WHERE x.id=?", (row["version_id"],)).fetchone()
                latest = db.execute("SELECT MAX(id) FROM versions WHERE reel_id=?", (row["reel_id"],)).fetchone()[0]
                approval = db.execute("SELECT version_id,sha256 FROM instagram_version_approvals WHERE reel_id=?", (row["reel_id"],)).fetchone()
                rights = db.execute("SELECT status FROM instagram_source_rights WHERE video_id=?", (version["video_id"],)).fetchone() if version else None
                recipe_rights = json.loads(version["recipe_json"]).get("rights", {}) if version else {}
                recipe_rights = recipe_rights if isinstance(recipe_rights, dict) else {}
                right_status = rights[0] if rights else recipe_rights.get("status", "unverified")
                reason = self._series_job_reason(db, row, current)
                if reason:
                    pass
                elif not version or version["reel_status"] != "approved":
                    reason = "Reel is no longer approved"
                elif latest != row["version_id"] or version["sha256"] != row["sha256"]:
                    reason = "Render changed after scheduling; approve and plan the new version explicitly"
                elif not approval or approval["version_id"] != row["version_id"] or approval["sha256"] != row["sha256"]:
                    reason = "Current render needs approval"
                elif policy_holds(db,row["reel_id"]):
                    reason = "Explicit quality hold requires authorized resolution"
                elif not approval_account_matches(db, row["reel_id"], account_id):
                    reason = "Automatic approval belongs to another account"
                elif right_status not in CONFIRMED_RIGHTS:
                    reason = "Source reuse permission is not confirmed"
                else:
                    try:
                        if _file_hash(row["local_video_path"]) != row["sha256"]:
                            reason = "Scheduled MP4 no longer matches its approved fingerprint"
                    except OSError:
                        reason = "Scheduled MP4 is missing or unreadable"
                if reason:
                    db.execute("UPDATE instagram_jobs SET status='skipped',error=?,updated_at=? WHERE id=?", (reason, stamp, row["id"]))
                    continue
                db.execute("UPDATE instagram_jobs SET status='claimed',claimed_at=?,updated_at=? WHERE id=? AND status='scheduled'", (stamp, stamp, row["id"]))
                selected = row["id"]
                break
        return self.get_job(selected) if selected is not None else None

    def amend_scheduled_caption(self, job_id, *, expected_account_id, expected_reel_id,
                                expected_version_id, expected_sha256, note, actor="assistant",
                                dry_run=False, now=None, config=None):
        """Apply reviewed editorial copy only before delivery has been claimed.

        The same immediate SQLite transaction checks identity, current approval,
        source rights and file hash, then amends only caption/provenance. A worker
        claim either happens before this check (and is excluded) or after commit
        (and sees the amended caption). This never advances or replans a job.
        """
        if (type(job_id) is not int or job_id <= 0 or type(expected_reel_id) is not int
                or expected_reel_id <= 0 or type(expected_version_id) is not int or expected_version_id <= 0
                or not isinstance(expected_account_id, str) or not expected_account_id.isdigit()
                or not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256)):
            raise LibraryError("Caption amendment requires exact job, account, Reel, version and SHA256 identities")
        if actor not in {"user", "assistant"} or type(dry_run) is not bool:
            raise LibraryError("Caption amendment needs a valid actor and dry-run flag")
        if not isinstance(note, str) or not note.strip() or len(note) > 2000:
            raise LibraryError("Caption amendment needs a nonempty note of at most 2000 characters")
        stamp = _stamp(now)
        result = {"job_id": job_id, "changed": False, "skipped": False, "dry_run": dry_run}
        with self._db(immediate=True) as db:
            row = db.execute("SELECT * FROM instagram_jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise LibraryError("Unknown Instagram job")
            if (row["account_id"] != expected_account_id or row["reel_id"] != expected_reel_id
                    or row["version_id"] != expected_version_id or row["sha256"] != expected_sha256):
                raise LibraryError("Caption amendment identity does not match the saved job")
            if row["status"] != "scheduled" or any(row[k] for k in ("claimed_at", "container_id", "media_id", "permalink")):
                return {**result, "skipped": True,
                        "reason": "Only an unclaimed scheduled job can have its caption amended",
                        "status": row["status"]}
            settings = self._settings(db)
            account = db.execute("SELECT * FROM instagram_accounts WHERE id=? AND connected=1", (expected_account_id,)).fetchone()
            if (str(settings["active_account_id"]) != expected_account_id or not account
                    or account["username"] != settings["expected_username"]):
                raise LibraryError("The connected Instagram account changed; caption amendment stopped")
            version = db.execute("""SELECT x.*,r.status reel_status,r.video_id FROM versions x
                JOIN reels r ON r.id=x.reel_id WHERE x.id=? AND x.reel_id=?""",
                (expected_version_id, expected_reel_id)).fetchone()
            latest = db.execute("SELECT MAX(id) FROM versions WHERE reel_id=?", (expected_reel_id,)).fetchone()[0]
            approval = db.execute("SELECT version_id,sha256 FROM instagram_version_approvals WHERE reel_id=?", (expected_reel_id,)).fetchone()
            if (not version or version["reel_status"] != "approved" or latest != expected_version_id
                    or version["sha256"] != expected_sha256 or not approval
                    or approval["version_id"] != expected_version_id or approval["sha256"] != expected_sha256):
                raise LibraryError("Current scheduled render and its approval must still match before a caption amendment")
            recipe = json.loads(version["recipe_json"])
            if recipe.get("question") != row["question"] or version["question"] != row["question"]:
                raise LibraryError("Scheduled question no longer matches its source recipe")
            rights = db.execute("SELECT status FROM instagram_source_rights WHERE video_id=?", (version["video_id"],)).fetchone()
            recipe_rights = recipe.get("rights") if isinstance(recipe.get("rights"), dict) else {}
            if (rights[0] if rights else recipe_rights.get("status", "unverified")) not in CONFIRMED_RIGHTS:
                raise LibraryError("Source reuse permission must remain confirmed before a caption amendment")
            try:
                if (Path(version["local_video_path"]) != Path(row["local_video_path"])
                        or _file_hash(row["local_video_path"]) != expected_sha256):
                    raise LibraryError("Scheduled MP4 no longer matches the approved file")
            except OSError:
                raise LibraryError("Scheduled MP4 is missing or unreadable") from None
            presentation = build_instagram_presentation(recipe, expected_sha256,
                account_id=expected_account_id, config=config)
            if presentation["basis"] != "curated_source_context":
                raise LibraryError("Caption amendment needs reviewed context bound to this exact source, question and render")
            caption = presentation["caption"]
            result.update(prior_caption=row["caption"], new_caption=caption,
                          reel_id=expected_reel_id, version_id=expected_version_id,
                          account_id=expected_account_id, sha256=expected_sha256)
            if caption == row["caption"]:
                return {**result, "reason": "Caption already matches the reviewed draft", "would_change": False}
            result["would_change"] = True
            if dry_run:
                return {**result, "reason": "Preview only; no job fields changed"}
            metadata = json.loads(row["metadata_json"])
            amendments = metadata.get("caption_amendments", [])
            if not isinstance(amendments, list):
                raise LibraryError("Existing caption amendment history is malformed; inspect the saved job")
            amendments = [*amendments, {"changed_at": stamp, "actor": actor, "note": note.strip(),
                "prior_caption": row["caption"], "new_caption": caption,
                "account_id": expected_account_id, "reel_id": expected_reel_id,
                "version_id": expected_version_id, "sha256": expected_sha256,
                "source_url": presentation["source_url"], "record_id": presentation["record_id"],
                "prior_editorial_presentation": metadata.get("editorial_presentation")}]
            metadata.update(caption_amendments=amendments,
                            editorial_presentation={k: v for k, v in presentation.items() if k != "caption"})
            changed = db.execute("""UPDATE instagram_jobs SET caption=?,metadata_json=?,updated_at=?
                WHERE id=? AND status='scheduled' AND claimed_at IS NULL AND container_id IS NULL
                AND media_id IS NULL AND permalink IS NULL""", (caption, _json(metadata), stamp, job_id)).rowcount
            if changed != 1:
                raise LibraryError("Job delivery state changed; caption amendment was not saved")
            result.update(changed=True, reason="Reviewed caption saved before delivery claim", changed_at=stamp)
        return result

    def update_job(self, job_id, status=None, container_id=None, media_id=None, permalink=None, error=None, metadata=None):
        """Persist a worker checkpoint. Published/uncertain jobs cannot be replayed."""
        if status is not None and status not in JOB_STATUSES:
            raise LibraryError("Unknown Instagram job status")
        with self._db(immediate=True) as db:
            row = db.execute("SELECT * FROM instagram_jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise LibraryError("Unknown Instagram job")
            if row["status"] == "published" and status not in {None, "published"}:
                raise LibraryError("Published jobs cannot be replayed")
            if row["status"] in {"uncertain", "publishing"} and status in {"scheduled", "claimed", "uploading"}:
                raise LibraryError("Reconcile the existing publish instead of replaying it")
            if status == "published":
                raise LibraryError("Use complete_job to record a publication atomically")
            merged = {**json.loads(row["metadata_json"]), **(metadata or {})}
            values = {"status": status or row["status"], "container_id": container_id if container_id is not None else row["container_id"],
                      "media_id": media_id if media_id is not None else row["media_id"],
                      "permalink": permalink if permalink is not None else row["permalink"],
                      "error": _clean_error(error) if error is not None else row["error"],
                      "metadata_json": _json(merged), "updated_at": _stamp()}
            for key in ("container_id", "media_id", "permalink"):
                if values[key] is not None:
                    values[key] = _text(str(values[key]), 4096)
            db.execute("UPDATE instagram_jobs SET status=:status,container_id=:container_id,media_id=:media_id,permalink=:permalink,error=:error,metadata_json=:metadata_json,updated_at=:updated_at WHERE id=:id", {**values, "id": job_id})
        return self.get_job(job_id)

    def complete_job(self, job_id, media_id, permalink, now=None):
        """Atomically save a confirmed post, its link, and the library status."""
        media_id, permalink, stamp = _text(str(media_id), 200), _text(permalink, 4096), _stamp(now)
        try:
            parsed = urlsplit(permalink)
            if parsed.scheme != "https" or parsed.hostname not in {"instagram.com", "www.instagram.com"} or parsed.username or parsed.password:
                raise ValueError
        except ValueError as exc:
            raise LibraryError("Require the confirmed Instagram permalink") from exc
        if not media_id:
            raise LibraryError("Require the published media ID")
        with self._db(immediate=True) as db:
            row = db.execute("SELECT * FROM instagram_jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise LibraryError("Unknown Instagram job")
            if row["status"] == "published" and (row["media_id"] != media_id or row["permalink"] != permalink):
                raise LibraryError("Job already records a different post")
            if row["status"] not in ACTIVE_STATUSES | {"uncertain", "published"}:
                raise LibraryError("Only a started job can record a confirmed publication")
            db.execute("UPDATE instagram_jobs SET status='published',media_id=?,permalink=?,error=NULL,updated_at=? WHERE id=?", (media_id, permalink, stamp, job_id))
            db.execute("UPDATE reels SET status='published',updated_at=? WHERE id=?", (stamp, row["reel_id"]))
            db.execute("""INSERT INTO shared_links(reel_id,url,provider,label,is_local_url,created_at,updated_at)
                VALUES(?,?,'instagram','Published Reel',0,?,?) ON CONFLICT(reel_id,url) DO UPDATE SET updated_at=excluded.updated_at""", (row["reel_id"], permalink, stamp, stamp))
        return self.get_job(job_id)

    def record_metrics(self, job_id, metrics, now=None):
        if not isinstance(metrics, dict) or not metrics or len(metrics) > 100 or any(not isinstance(k, str) or len(k) > 100 or not _number(v) or v < 0 for k, v in metrics.items()):
            raise LibraryError("Metrics must be an object of nonnegative finite numbers")
        stamp = _stamp(now)
        with self._db() as db:
            row = db.execute("SELECT status FROM instagram_jobs WHERE id=?", (job_id,)).fetchone()
            if not row or row["status"] != "published":
                raise LibraryError("Metrics require a confirmed published job")
            db.execute("""INSERT INTO instagram_metrics VALUES(?,?,?) ON CONFLICT(job_id)
                DO UPDATE SET metrics_json=excluded.metrics_json,fetched_at=excluded.fetched_at""", (job_id, _json(metrics), stamp))
        return {"job_id": job_id, "metrics": metrics, "fetched_at": stamp}

    def list_metrics(self, account_id=None):
        with self._db() as db:
            account_id = str(account_id or self._settings(db)["active_account_id"] or "")
            rows = db.execute("""SELECT m.*,j.media_id,j.reel_id,r.video_id FROM instagram_metrics m
                JOIN instagram_jobs j ON j.id=m.job_id JOIN reels r ON r.id=j.reel_id WHERE j.account_id=? ORDER BY m.fetched_at DESC""", (account_id,)).fetchall()
        return [{**{k: row[k] for k in row.keys() if k != "metrics_json"}, "metrics": json.loads(row["metrics_json"])} for row in rows]
