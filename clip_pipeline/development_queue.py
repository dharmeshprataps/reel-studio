"""Local development dispatch ledger; never opens the live Reel catalogue or Meta.

External board state is imported explicitly. Claims are fenced, durable dispatch
intents. Time expiry is informational and never silently requeues a worker.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import uuid
from urllib.parse import urlparse

DEFAULT_DB = "data/development/queue.sqlite3"
STAGES = {"research", "implementation", "review"}
ACTIVE = {"dispatching", "running", "uncertain"}
STATES = {"inbox", "research", "researched", "ready", "doing", "code_review", "changes_requested", "awaiting_merge", "done", "blocked"}
SECRET_KEYS = {"password", "access_token", "refresh_token", "authorization", "cookie", "cookies", "client_secret", "app_secret", "private_key", "token", "api_key"}


class DevelopmentQueueError(ValueError):
    pass


def _text(value, name, limit=1000, optional=False):
    if optional and value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise DevelopmentQueueError(f"Invalid {name}")
    return value.strip()


def _safe_json(value):
    def check(item):
        if isinstance(item, dict):
            for key, child in item.items():
                if str(key).lower() in SECRET_KEYS:
                    raise DevelopmentQueueError("Credentials are not permitted in development metadata")
                check(child)
        elif isinstance(item, list):
            for child in item:
                check(child)
    check(value)
    try:
        result = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        raise DevelopmentQueueError("Require finite JSON metadata") from None
    if len(result) > 128 * 1024:
        raise DevelopmentQueueError("Development metadata exceeds 128 KiB")
    return result


class DevelopmentQueue:
    def __init__(self, dbpath=DEFAULT_DB, clock=None):
        self.dbpath = Path(dbpath).expanduser().resolve()
        # A control-plane ledger must never share the production catalogue.
        if self.dbpath.name == "reel-library.sqlite3":
            raise DevelopmentQueueError("Use a separate development queue database")
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.dbpath.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "instagram_jobs" in existing or {"videos", "reels", "versions"} <= existing:
                raise DevelopmentQueueError("Use a separate development queue database")
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS development_tickets (
                    ticket_key TEXT PRIMARY KEY, title TEXT NOT NULL, board_id TEXT,
                    github_url TEXT, state TEXT NOT NULL, scope TEXT NOT NULL,
                    eligible INTEGER NOT NULL, revision TEXT NOT NULL,
                    dependencies_json TEXT NOT NULL, metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS development_runs (
                    run_id TEXT PRIMARY KEY, ticket_key TEXT NOT NULL REFERENCES development_tickets(ticket_key),
                    token_hash TEXT NOT NULL, stage TEXT NOT NULL, agent_id TEXT NOT NULL,
                    input_revision TEXT NOT NULL, attempt INTEGER NOT NULL, state TEXT NOT NULL,
                    thread_id TEXT, host_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    lease_expires_at TEXT NOT NULL, reason TEXT, result_json TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS development_one_active_ticket
                    ON development_runs(ticket_key) WHERE state IN ('dispatching','running','uncertain');
                CREATE INDEX IF NOT EXISTS development_runs_stage ON development_runs(stage,state);
                CREATE TABLE IF NOT EXISTS development_events (
                    id INTEGER PRIMARY KEY, ticket_key TEXT NOT NULL,
                    run_id TEXT, event_type TEXT NOT NULL, data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)
            # Refuse even a renamed copy of a Reel catalogue.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='instagram_jobs'").fetchone():
                raise DevelopmentQueueError("Use a separate development queue database")
        try:
            self.dbpath.chmod(0o600)
        except OSError:
            pass

    def _now(self):
        value = self.clock()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise DevelopmentQueueError("Require a timezone-aware clock")
        return value.astimezone(timezone.utc)

    @contextmanager
    def _db(self, immediate=False):
        db = sqlite3.connect(self.dbpath, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                if immediate:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def _event(self, db, key, run_id, kind, data):
        db.execute("INSERT INTO development_events(ticket_key,run_id,event_type,data_json,created_at) VALUES(?,?,?,?,?)",
                   (key, run_id, kind, _safe_json(data), self._now().isoformat()))

    @staticmethod
    def _ticket(row):
        if row is None:
            return None
        result = dict(row)
        result["eligible"] = bool(result["eligible"])
        result["dependencies"] = json.loads(result.pop("dependencies_json"))
        result["metadata"] = json.loads(result.pop("metadata_json"))
        return result

    def _run(self, row):
        result = dict(row)
        result.pop("token_hash", None)
        body = result.pop("result_json")
        result["result"] = json.loads(body) if body else None
        result["lease_expired"] = result["state"] in ACTIVE and datetime.fromisoformat(result["lease_expires_at"]) < self._now()
        return result

    def upsert_ticket(self, payload):
        if not isinstance(payload, dict):
            raise DevelopmentQueueError("Require a ticket object")
        key = _text(payload.get("ticket_key"), "ticket key", 300)
        title = _text(payload.get("title"), "title", 500)
        state = payload.get("state", "inbox")
        scope = payload.get("scope", "code")
        if state not in STATES or scope not in {"code", "research"} or type(payload.get("eligible", False)) is not bool:
            raise DevelopmentQueueError("Invalid ticket state, scope or eligibility")
        revision = _text(payload.get("revision", "initial"), "revision", 300)
        board = _text(str(payload["board_id"]), "board ID", 300) if payload.get("board_id") is not None else None
        github = _text(payload.get("github_url"), "GitHub URL", 2000, optional=True)
        if github:
            parsed = urlparse(github)
            if parsed.scheme != "https" or parsed.hostname != "github.com" or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise DevelopmentQueueError("Require a credential-free GitHub HTTPS URL")
        dependencies = payload.get("dependencies", [])
        if not isinstance(dependencies, list):
            raise DevelopmentQueueError("Require dependency ticket keys")
        dependencies = sorted({_text(x, "dependency", 300) for x in dependencies})
        if key in dependencies:
            raise DevelopmentQueueError("A ticket cannot depend on itself")
        metadata = payload.get("metadata", {})
        if not isinstance(metadata, dict):
            raise DevelopmentQueueError("Require metadata object")
        deps_json, meta_json = _safe_json(dependencies), _safe_json(metadata)
        now = self._now().isoformat()
        values = (title, board, github, state, scope, int(payload.get("eligible", False)), revision, deps_json, meta_json)
        with self._db(immediate=True) as db:
            old = db.execute("SELECT * FROM development_tickets WHERE ticket_key=?", (key,)).fetchone()
            columns = ("title", "board_id", "github_url", "state", "scope", "eligible", "revision", "dependencies_json", "metadata_json")
            changed = old is None or tuple(old[c] for c in columns) != values
            active = db.execute("SELECT 1 FROM development_runs WHERE ticket_key=? AND state IN ('dispatching','running','uncertain')", (key,)).fetchone()
            if old and active and (old["state"] != state or old["revision"] != revision or old["eligible"] != values[5] or old["scope"] != scope):
                raise DevelopmentQueueError("Reconcile the active run before changing ticket execution state")
            if old is None:
                db.execute("INSERT INTO development_tickets VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (key, *values, now, now))
            elif changed:
                db.execute("UPDATE development_tickets SET title=?,board_id=?,github_url=?,state=?,scope=?,eligible=?,revision=?,dependencies_json=?,metadata_json=?,updated_at=? WHERE ticket_key=?", (*values, now, key))
            if changed:
                self._event(db, key, None, "ticket_upserted", {"state": state, "revision": revision})
            result = self._ticket(db.execute("SELECT * FROM development_tickets WHERE ticket_key=?", (key,)).fetchone())
            return {"created": old is None, "changed": changed, "ticket": result}

    def get_ticket(self, ticket_key):
        with self._db() as db:
            ticket = self._ticket(db.execute("SELECT * FROM development_tickets WHERE ticket_key=?", (ticket_key,)).fetchone())
            if ticket:
                ticket["runs"] = [self._run(r) for r in db.execute("SELECT * FROM development_runs WHERE ticket_key=? ORDER BY created_at,run_id", (ticket_key,))]
            return ticket

    def list_tickets(self):
        with self._db() as db:
            return [self._ticket(r) for r in db.execute("SELECT * FROM development_tickets ORDER BY created_at,ticket_key")]

    def status(self):
        with self._db() as db:
            return {"tickets": dict(db.execute("SELECT state,COUNT(*) FROM development_tickets GROUP BY state")),
                    "runs": dict(db.execute("SELECT state,COUNT(*) FROM development_runs GROUP BY state")),
                    "active_runs": [self._run(r) for r in db.execute("SELECT * FROM development_runs WHERE state IN ('dispatching','running','uncertain') ORDER BY created_at")],
                    "limits": {"active_workers": 2, "implementation_workers": 1, "implementation_reworks": 2}}

    def claim(self, ticket_key, stage, agent_id, input_revision=None, lease_seconds=3600):
        if stage not in STAGES:
            raise DevelopmentQueueError("Invalid worker stage")
        agent_id = _text(agent_id, "agent ID", 300)
        if type(lease_seconds) is not int or not 60 <= lease_seconds <= 86400:
            raise DevelopmentQueueError("Lease must be 60–86400 seconds")
        now = self._now()
        with self._db(immediate=True) as db:
            ticket = db.execute("SELECT * FROM development_tickets WHERE ticket_key=?", (ticket_key,)).fetchone()
            if not ticket or not ticket["eligible"]:
                raise DevelopmentQueueError("Ticket is missing or not eligible")
            if ticket["scope"] != "code" and stage != "research":
                raise DevelopmentQueueError("Research-only ticket cannot run code workers")
            valid = {"research": {"inbox", "research"}, "implementation": {"ready", "changes_requested"}, "review": {"code_review"}}
            if ticket["state"] not in valid[stage]:
                raise DevelopmentQueueError("Ticket is not ready for this stage")
            revision = input_revision or ticket["revision"]
            if revision != ticket["revision"]:
                raise DevelopmentQueueError("Ticket revision changed before claim")
            for dep in json.loads(ticket["dependencies_json"]):
                found = db.execute("SELECT state FROM development_tickets WHERE ticket_key=?", (dep,)).fetchone()
                if not found or found["state"] != "done":
                    raise DevelopmentQueueError("Ticket dependencies are unfinished")
            active = db.execute("SELECT * FROM development_runs WHERE state IN ('dispatching','running','uncertain')").fetchall()
            if any(r["ticket_key"] == ticket_key for r in active):
                raise DevelopmentQueueError("Ticket already has an active run; reconcile it first")
            if len(active) >= 2 or (stage == "implementation" and any(r["stage"] == stage for r in active)):
                raise DevelopmentQueueError("Worker concurrency limit reached")
            count = db.execute("SELECT COUNT(*) FROM development_runs WHERE ticket_key=? AND stage=?", (ticket_key, stage)).fetchone()[0]
            if stage == "implementation" and count >= 3:
                raise DevelopmentQueueError("Implementation rework limit reached")
            completed = db.execute("SELECT 1 FROM development_runs WHERE ticket_key=? AND stage=? AND input_revision=? AND state='completed'", (ticket_key, stage, revision)).fetchone()
            if completed:
                raise DevelopmentQueueError("This stage and revision already completed")
            if stage == "review":
                implemented = db.execute("SELECT * FROM development_runs WHERE ticket_key=? AND stage='implementation' AND state='completed' ORDER BY created_at DESC,rowid DESC LIMIT 1", (ticket_key,)).fetchone()
                result = json.loads(implemented["result_json"]) if implemented else {}
                if not implemented or result.get("head_sha") != revision:
                    raise DevelopmentQueueError("Review must match the latest completed implementation SHA")
                if implemented["agent_id"] == agent_id:
                    raise DevelopmentQueueError("Review must use a different agent from the implementer")
            token = secrets.token_urlsafe(32)
            identifier = uuid.uuid4().hex
            state = {"research": "research", "implementation": "doing", "review": "code_review"}[stage]
            db.execute("INSERT INTO development_runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (identifier, ticket_key, hashlib.sha256(token.encode()).hexdigest(), stage, agent_id, revision, count + 1, "dispatching", None, None, now.isoformat(), now.isoformat(), (now + timedelta(seconds=lease_seconds)).isoformat(), None, None))
            db.execute("UPDATE development_tickets SET state=?,updated_at=? WHERE ticket_key=?", (state, now.isoformat(), ticket_key))
            self._event(db, ticket_key, identifier, "dispatch_intent", {"stage": stage, "agent_id": agent_id, "input_revision": revision})
            result = self._run(db.execute("SELECT * FROM development_runs WHERE run_id=?", (identifier,)).fetchone())
            result["token"] = token
            return result

    def _owned(self, db, run_id, token):
        row = db.execute("SELECT * FROM development_runs WHERE run_id=?", (run_id,)).fetchone()
        if not row or not isinstance(token, str) or not secrets.compare_digest(row["token_hash"], hashlib.sha256(token.encode()).hexdigest()):
            raise DevelopmentQueueError("Unknown run or stale fencing token")
        return row

    def bind(self, run_id, token, thread_id, host_id="local"):
        thread = _text(thread_id, "thread ID", 300)
        host = _text(host_id, "host ID", 300)
        with self._db(immediate=True) as db:
            row = self._owned(db, run_id, token)
            if row["state"] not in {"dispatching", "running"}:
                raise DevelopmentQueueError("Run cannot bind until its dispatch is reconciled")
            if row["thread_id"] and (row["thread_id"] != thread or row["host_id"] != host):
                raise DevelopmentQueueError("Run already belongs to another worker thread")
            if row["stage"] == "review":
                implementation = db.execute("SELECT thread_id FROM development_runs WHERE ticket_key=? AND stage='implementation' AND state='completed' ORDER BY created_at DESC,rowid DESC LIMIT 1", (row["ticket_key"],)).fetchone()
                if implementation and implementation["thread_id"] == thread:
                    raise DevelopmentQueueError("Reviewer thread must differ from the implementation thread")
            db.execute("UPDATE development_runs SET state='running',thread_id=?,host_id=?,updated_at=? WHERE run_id=?", (thread, host, self._now().isoformat(), run_id))
            self._event(db, row["ticket_key"], run_id, "worker_bound", {"thread_id": thread, "host_id": host})
            return self._run(db.execute("SELECT * FROM development_runs WHERE run_id=?", (run_id,)).fetchone())

    def complete(self, run_id, token, result):
        if not isinstance(result, dict):
            raise DevelopmentQueueError("Require worker result object")
        body = _safe_json(result)
        with self._db(immediate=True) as db:
            row = self._owned(db, run_id, token)
            if row["state"] == "completed" and row["result_json"] == body:
                return self._run(row)
            if row["state"] != "running":
                raise DevelopmentQueueError("Only a bound running worker can complete")
            ticket = db.execute("SELECT * FROM development_tickets WHERE ticket_key=?", (row["ticket_key"],)).fetchone()
            if ticket["revision"] != row["input_revision"]:
                raise DevelopmentQueueError("Result refers to a stale ticket revision")
            revision = ticket["revision"]
            if row["stage"] == "implementation":
                revision = _text(result.get("head_sha"), "implementation head SHA", 64)
                if len(revision) not in {40, 64} or any(c not in "0123456789abcdef" for c in revision):
                    raise DevelopmentQueueError("Require a full implementation commit SHA")
                state = "code_review"
            elif row["stage"] == "review":
                if result.get("head_sha") != row["input_revision"] or result.get("verdict") not in {"approved", "changes_requested"}:
                    raise DevelopmentQueueError("Review verdict must match the claimed commit SHA")
                state = "awaiting_merge" if result["verdict"] == "approved" else "changes_requested"
                if state == "changes_requested":
                    attempts = db.execute("SELECT COUNT(*) FROM development_runs WHERE ticket_key=? AND stage='implementation'", (row["ticket_key"],)).fetchone()[0]
                    if attempts >= 3:
                        state = "blocked"
            else:
                state = "researched"
            now = self._now().isoformat()
            db.execute("UPDATE development_runs SET state='completed',result_json=?,updated_at=? WHERE run_id=?", (body, now, run_id))
            db.execute("UPDATE development_tickets SET state=?,revision=?,eligible=?,updated_at=? WHERE ticket_key=?", (state, revision, 0 if row["stage"] == "research" or state == "blocked" else ticket["eligible"], now, row["ticket_key"]))
            self._event(db, row["ticket_key"], run_id, "completed", {"state": state, "revision": revision})
            return self._run(db.execute("SELECT * FROM development_runs WHERE run_id=?", (run_id,)).fetchone())

    def mark_uncertain(self, run_id, token, reason):
        return self._hold(run_id, token, reason, "uncertain")

    def block(self, run_id, token, reason):
        return self._hold(run_id, token, reason, "blocked")

    def _hold(self, run_id, token, reason, state):
        reason = _text(reason, "reason", 2000)
        with self._db(immediate=True) as db:
            row = self._owned(db, run_id, token)
            if row["state"] not in ACTIVE:
                raise DevelopmentQueueError("Run is already terminal")
            now = self._now().isoformat()
            db.execute("UPDATE development_runs SET state=?,reason=?,updated_at=? WHERE run_id=?", (state, reason, now, run_id))
            if state == "blocked":
                db.execute("UPDATE development_tickets SET state='blocked',eligible=0,updated_at=? WHERE ticket_key=?", (now, row["ticket_key"]))
            self._event(db, row["ticket_key"], run_id, state, {"reason": reason})
            return self._run(db.execute("SELECT * FROM development_runs WHERE run_id=?", (run_id,)).fetchone())

    def reconcile(self, run_id, token, decision, reason, thread_id=None, host_id="local"):
        """Explicit coordinator reconciliation after checking real worker state.

        `retry` fences the old worker and restores stage readiness; the caller
        must first establish that it is stopped. Expiry alone is insufficient.
        """
        if decision not in {"running", "retry", "blocked"}:
            raise DevelopmentQueueError("Invalid reconciliation decision")
        reason = _text(reason, "reconciliation reason", 2000)
        with self._db(immediate=True) as db:
            row = self._owned(db, run_id, token)
            if row["state"] not in ACTIVE:
                raise DevelopmentQueueError("Only an active run can be reconciled")
            now = self._now()
            if decision == "running":
                thread = _text(thread_id or row["thread_id"], "verified thread ID", 300)
                host = _text(host_id, "host ID", 300)
                if row["thread_id"] and thread != row["thread_id"]:
                    raise DevelopmentQueueError("Cannot replace a known worker with another thread")
                if row["stage"] == "review":
                    implementation = db.execute("SELECT thread_id FROM development_runs WHERE ticket_key=? AND stage='implementation' AND state='completed' ORDER BY created_at DESC,rowid DESC LIMIT 1", (row["ticket_key"],)).fetchone()
                    if implementation and implementation["thread_id"] == thread:
                        raise DevelopmentQueueError("Reviewer thread must differ from the implementation thread")
                db.execute("UPDATE development_runs SET state='running',thread_id=?,host_id=?,reason=?,lease_expires_at=?,updated_at=? WHERE run_id=?", (thread, host, reason, (now + timedelta(hours=1)).isoformat(), now.isoformat(), run_id))
            else:
                old_state = "failed" if decision == "retry" else "blocked"
                target = {"research": "research", "implementation": "ready", "review": "code_review"}[row["stage"]] if decision == "retry" else "blocked"
                # Rotate the capability so late completions from the old worker fail.
                db.execute("UPDATE development_runs SET state=?,token_hash=?,reason=?,updated_at=? WHERE run_id=?", (old_state, hashlib.sha256(secrets.token_bytes(32)).hexdigest(), reason, now.isoformat(), run_id))
                db.execute("UPDATE development_tickets SET state=?,eligible=?,updated_at=? WHERE ticket_key=?", (target, int(decision == "retry"), now.isoformat(), row["ticket_key"]))
            self._event(db, row["ticket_key"], run_id, "reconciled", {"decision": decision, "reason": reason})
            return self._run(db.execute("SELECT * FROM development_runs WHERE run_id=?", (run_id,)).fetchone())
