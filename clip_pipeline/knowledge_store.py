"""Local, relational research/insight evidence in the existing Reel catalogue.

This module never contacts Meta, opens Keychain, or changes publishing state.
Files remain useful artifacts; immutable database versions make their contents
and exact evidence relationships available to the management service.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qsl, urlsplit

from .library import DEFAULT_DB, LibraryError

ROOT = Path(__file__).resolve().parents[1]
KINDS = {"analytics", "insight", "research_digest", "strategy", "reel_audit"}
STATUSES = {"proposed", "needs_verification", "being_evaluated", "supported", "inconclusive", "superseded", "rejected", "implemented"}
SECRET_KEYS = {"access_token", "user_access_token", "page_access_token", "refresh_token", "app_secret", "client_secret", "password", "authorization", "cookie"}


def _json(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (ValueError, TypeError):
        raise LibraryError("Knowledge evidence must be finite JSON data") from None


def _guard(value):
    if isinstance(value, dict):
        if SECRET_KEYS.intersection(str(k).lower() for k in value):
            raise LibraryError("Credentials cannot be imported as knowledge evidence")
        for item in value.values():
            _guard(item)
    elif isinstance(value, list):
        for item in value:
            _guard(item)


def _key(value, label="Knowledge ID"):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
        raise LibraryError(label + " must be a stable letters/numbers identifier")
    return value


def _integer(value, label):
    if type(value) is not int or value <= 0:
        raise LibraryError(label + " must be a positive integer")
    return value


def _url(value):
    if not isinstance(value, str) or len(value) > 4096:
        raise LibraryError("Research sources require a public HTTP(S) URL")
    try:
        p = urlsplit(value)
        if p.scheme not in {"http", "https"} or not p.hostname or p.username or p.password:
            raise ValueError
        if any(k.lower() in SECRET_KEYS or "token" in k.lower() for k, _ in parse_qsl(p.query)):
            raise ValueError
    except ValueError:
        raise LibraryError("Research source URLs must not contain credentials") from None
    return value


class KnowledgeStore:
    def __init__(self, dbpath=DEFAULT_DB, *, workspace_root=ROOT, clock=None):
        self.dbpath = Path(dbpath).expanduser().resolve()
        self.workspace_root = Path(workspace_root).expanduser().resolve()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        if not self.dbpath.is_file():
            raise LibraryError("Knowledge requires the existing Reel catalogue; it does not create another database")
        with self._db() as db:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"instagram_accounts", "instagram_settings", "instagram_jobs", "reels", "versions", "reel_analytics_snapshots"} <= names:
                raise LibraryError("Knowledge requires the existing Instagram and analytics catalogue")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS knowledge_sources (
                  id TEXT PRIMARY KEY, url TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS knowledge_source_versions (
                  id INTEGER PRIMARY KEY, source_id TEXT NOT NULL REFERENCES knowledge_sources(id),
                  sha256 TEXT NOT NULL, data_json TEXT NOT NULL, note_text TEXT NOT NULL,
                  note_path TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(source_id,sha256));
                CREATE TABLE IF NOT EXISTS knowledge_account_sources (
                  account_id TEXT NOT NULL REFERENCES instagram_accounts(id),
                  source_version_id INTEGER NOT NULL REFERENCES knowledge_source_versions(id),
                  created_at TEXT NOT NULL, PRIMARY KEY(account_id,source_version_id));
                CREATE TABLE IF NOT EXISTS knowledge_reports (
                  id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES instagram_accounts(id),
                  path TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL,
                  current_version_id INTEGER REFERENCES knowledge_report_versions(id),
                  UNIQUE(account_id,path,kind));
                CREATE TABLE IF NOT EXISTS knowledge_report_versions (
                  id INTEGER PRIMARY KEY, report_id INTEGER NOT NULL REFERENCES knowledge_reports(id),
                  sha256 TEXT NOT NULL, revision_sha256 TEXT NOT NULL, title TEXT NOT NULL, content_text TEXT NOT NULL,
                  metadata_json TEXT NOT NULL, created_at TEXT NOT NULL,
                  UNIQUE(report_id,revision_sha256));
                CREATE TABLE IF NOT EXISTS knowledge_report_sources (
                  report_version_id INTEGER NOT NULL REFERENCES knowledge_report_versions(id),
                  source_version_id INTEGER NOT NULL REFERENCES knowledge_source_versions(id),
                  PRIMARY KEY(report_version_id,source_version_id));
                CREATE TABLE IF NOT EXISTS knowledge_report_snapshots (
                  report_version_id INTEGER NOT NULL REFERENCES knowledge_report_versions(id),
                  snapshot_id INTEGER NOT NULL REFERENCES reel_analytics_snapshots(id),
                  PRIMARY KEY(report_version_id,snapshot_id));
                CREATE TABLE IF NOT EXISTS knowledge_report_reels (
                  report_version_id INTEGER NOT NULL REFERENCES knowledge_report_versions(id),
                  link_key TEXT NOT NULL, reel_id INTEGER NOT NULL REFERENCES reels(id),
                  version_id INTEGER REFERENCES versions(id), job_id INTEGER REFERENCES instagram_jobs(id),
                  PRIMARY KEY(report_version_id,link_key));
                CREATE TABLE IF NOT EXISTS knowledge_recommendations (
                  id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES instagram_accounts(id),
                  external_id TEXT NOT NULL, created_at TEXT NOT NULL,
                  current_event_id INTEGER REFERENCES knowledge_recommendation_events(id),
                  UNIQUE(account_id,external_id));
                CREATE TABLE IF NOT EXISTS knowledge_recommendation_events (
                  id INTEGER PRIMARY KEY, recommendation_id INTEGER NOT NULL REFERENCES knowledge_recommendations(id),
                  report_version_id INTEGER NOT NULL REFERENCES knowledge_report_versions(id),
                  status TEXT NOT NULL, data_json TEXT NOT NULL, sha256 TEXT NOT NULL,
                  event_type TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL,
                  created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS knowledge_recommendation_sources (
                  event_id INTEGER NOT NULL REFERENCES knowledge_recommendation_events(id),
                  source_version_id INTEGER NOT NULL REFERENCES knowledge_source_versions(id),
                  PRIMARY KEY(event_id,source_version_id));
                CREATE TABLE IF NOT EXISTS knowledge_recommendation_snapshots (
                  event_id INTEGER NOT NULL REFERENCES knowledge_recommendation_events(id),
                  snapshot_id INTEGER NOT NULL REFERENCES reel_analytics_snapshots(id), PRIMARY KEY(event_id,snapshot_id));
                CREATE TABLE IF NOT EXISTS knowledge_recommendation_reels (
                  event_id INTEGER NOT NULL REFERENCES knowledge_recommendation_events(id),
                  link_key TEXT NOT NULL, reel_id INTEGER NOT NULL REFERENCES reels(id),
                  version_id INTEGER REFERENCES versions(id), job_id INTEGER REFERENCES instagram_jobs(id),
                  PRIMARY KEY(event_id,link_key));
                CREATE TABLE IF NOT EXISTS knowledge_imports (
                  id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES instagram_accounts(id),
                  path TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL,
                  report_version_id INTEGER REFERENCES knowledge_report_versions(id),
                  UNIQUE(account_id,path,sha256));
                CREATE INDEX IF NOT EXISTS knowledge_reports_account ON knowledge_reports(account_id,kind);
                CREATE INDEX IF NOT EXISTS knowledge_recommendations_account ON knowledge_recommendations(account_id,external_id);
            """)
            immutable = ("knowledge_source_versions", "knowledge_account_sources", "knowledge_report_versions", "knowledge_report_sources", "knowledge_report_snapshots", "knowledge_report_reels", "knowledge_recommendation_events", "knowledge_recommendation_sources", "knowledge_recommendation_snapshots", "knowledge_recommendation_reels", "knowledge_imports")
            for table in immutable:
                for action in ("UPDATE", "DELETE"):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'Knowledge history is append-only'); END")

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

    def _now(self):
        value = self.clock()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise LibraryError("Knowledge clock must return a timezone-aware timestamp")
        return value.astimezone(timezone.utc).isoformat()

    def _account(self, db, account_id=None, *, required=True):
        if account_id is None:
            row = db.execute("SELECT data_json FROM instagram_settings WHERE id=1").fetchone()
            account_id = json.loads(row[0]).get("active_account_id") if row else None
        row = db.execute("SELECT id,username,connected FROM instagram_accounts WHERE id=?", (str(account_id or ""),)).fetchone()
        if not row and required:
            raise LibraryError("Select an existing Instagram account for knowledge records")
        return dict(row) if row else None

    def _artifact(self, value, *, source=False):
        if not isinstance(value, (str, Path)) or "://" in str(value):
            raise LibraryError("Knowledge artifacts must be local project files")
        path = Path(value).expanduser()
        path = (self.workspace_root / path if not path.is_absolute() else path).resolve()
        bases = [self.workspace_root / "subprojects/reach-research/sources"] if source else [self.workspace_root / "subprojects/analytics-insights/reports", self.workspace_root / "subprojects/reach-research/reports"]
        if not any(path.is_relative_to(base.resolve()) for base in bases) or path.suffix.lower() not in {".md", ".json"}:
            raise LibraryError("Knowledge artifacts must be Markdown/JSON files in the approved project report or source folders")
        try:
            raw = path.read_bytes()
            if len(raw) > 8 * 1024 * 1024:
                raise LibraryError("Knowledge artifact exceeds 8 MiB")
            text = raw.decode("utf-8")
        except (OSError, UnicodeError):
            raise LibraryError("Knowledge artifact is missing or unreadable") from None
        return path, str(path.relative_to(self.workspace_root)), text, hashlib.sha256(raw).hexdigest()

    def _read_json(self, value, *, source=False):
        path, relative, text, digest = self._artifact(value, source=source)
        try:
            data = json.loads(text)
        except ValueError:
            raise LibraryError("Knowledge import JSON is unreadable") from None
        if not isinstance(data, dict):
            raise LibraryError("Knowledge import JSON must be an object")
        _guard(data)
        return path, relative, data, digest

    def _refs(self, db, account_id, source_ids=(), snapshot_ids=(), reel_links=()):
        sources, snapshots, reels = [], [], []
        for identifier in sorted(set(source_ids or [])):
            _key(identifier, "Source ID")
            row = db.execute("""SELECT v.id FROM knowledge_source_versions v JOIN knowledge_account_sources a
                ON a.source_version_id=v.id WHERE a.account_id=? AND v.source_id=? ORDER BY v.id DESC LIMIT 1""", (account_id, identifier)).fetchone()
            if not row:
                raise LibraryError("A knowledge source reference is not registered for this account")
            sources.append(row[0])
        for identifier in sorted(set(snapshot_ids or [])):
            _integer(identifier, "Snapshot ID")
            row = db.execute("SELECT account_id,job_id,reel_id,media_id FROM reel_analytics_snapshots WHERE id=?", (identifier,)).fetchone()
            if not row or row["account_id"] != account_id:
                raise LibraryError("A snapshot reference is missing or belongs to another account")
            job = db.execute("SELECT account_id,reel_id,media_id FROM instagram_jobs WHERE id=?", (row["job_id"],)).fetchone()
            if not job or job["account_id"] != account_id or job["reel_id"] != row["reel_id"] or str(job["media_id"]) != str(row["media_id"]):
                raise LibraryError("Snapshot evidence does not match its catalogue job")
            snapshots.append(identifier)
        for link in reel_links or []:
            if not isinstance(link, dict):
                raise LibraryError("Reel evidence links must be objects")
            rid = _integer(link.get("reel_id"), "Reel ID")
            if not db.execute("SELECT 1 FROM reels WHERE id=?", (rid,)).fetchone():
                raise LibraryError("A linked Reel does not exist")
            vid, jid = link.get("version_id"), link.get("job_id")
            if vid is not None:
                _integer(vid, "Version ID")
                row = db.execute("SELECT reel_id FROM versions WHERE id=?", (vid,)).fetchone()
                if not row or row[0] != rid:
                    raise LibraryError("Linked render version belongs to another Reel")
            if jid is not None:
                _integer(jid, "Job ID")
                row = db.execute("SELECT account_id,reel_id,version_id FROM instagram_jobs WHERE id=?", (jid,)).fetchone()
                if not row or row["account_id"] != account_id or row["reel_id"] != rid or (vid is not None and row["version_id"] != vid):
                    raise LibraryError("Linked publication job does not match account, Reel and version")
                vid = row["version_id"]
            reels.append({"reel_id": rid, "version_id": vid, "job_id": jid, "link_key": f"{rid}:{vid or 0}:{jid or 0}"})
        unique = {r["link_key"]: r for r in reels}
        return sources, snapshots, [unique[k] for k in sorted(unique)]

    def _add_links(self, db, prefix, owner_column, owner_id, refs):
        sources, snapshots, reels = refs
        for sid in sources:
            db.execute(f"INSERT OR IGNORE INTO {prefix}_sources({owner_column},source_version_id) VALUES(?,?)", (owner_id, sid))
        for sid in snapshots:
            db.execute(f"INSERT OR IGNORE INTO {prefix}_snapshots({owner_column},snapshot_id) VALUES(?,?)", (owner_id, sid))
        for link in reels:
            db.execute(f"INSERT OR IGNORE INTO {prefix}_reels VALUES(?,?,?,?,?)", (owner_id, link["link_key"], link["reel_id"], link["version_id"], link["job_id"]))

    def _source_catalogue(self, db, path, account_id):
        source_path, _, data, _ = self._read_json(path, source=True)
        if not isinstance(data.get("sources"), list):
            raise LibraryError("Research catalogue requires a sources array")
        identifiers = []
        for item in data["sources"]:
            if not isinstance(item, dict):
                raise LibraryError("Research source records must be objects")
            identifier = _key(item.get("id"), "Source ID")
            canonical = _url(item.get("url"))
            _url(item.get("read_url", canonical))
            note, relative, content, _ = self._artifact(source_path.parent / str(item.get("local_note", "")), source=True)
            payload = {**item, "catalogue_checked_at": data.get("checked_at"), "discovery": data.get("discovery"), "note_path": relative}
            digest = hashlib.sha256((_json(payload) + "\n" + content).encode()).hexdigest()
            existing = db.execute("SELECT url FROM knowledge_sources WHERE id=?", (identifier,)).fetchone()
            if existing and existing[0] != canonical:
                raise LibraryError("A stable source ID cannot silently change canonical URL")
            db.execute("INSERT OR IGNORE INTO knowledge_sources VALUES(?,?,?)", (identifier, canonical, self._now()))
            db.execute("""INSERT OR IGNORE INTO knowledge_source_versions(source_id,sha256,data_json,note_text,note_path,created_at)
                VALUES(?,?,?,?,?,?)""", (identifier, digest, _json(payload), content, relative, self._now()))
            version = db.execute("SELECT id FROM knowledge_source_versions WHERE source_id=? AND sha256=?", (identifier, digest)).fetchone()[0]
            db.execute("INSERT OR IGNORE INTO knowledge_account_sources VALUES(?,?,?)", (account_id, version, self._now()))
            identifiers.append(identifier)
        return identifiers

    def _report(self, db, path, *, kind, account_id, metadata=None, source_ids=(), snapshot_ids=(), reel_links=()):
        if kind not in KINDS:
            raise LibraryError("Unknown knowledge report kind")
        artifact, relative, content, digest = self._artifact(path)
        # A caller cannot relabel a report that already declares another
        # account through its explicit sidecar or linked analytics evidence.
        sidecar = artifact.parent / "recommendations.json"
        if sidecar.is_file():
            _, _, owner, _ = self._read_json(sidecar)
            if str(owner.get("account_id", "")) != account_id:
                raise LibraryError("Report sidecar belongs to another account")
        self._linked_analytics(db, artifact, account_id)
        metadata = metadata or {}
        _guard(metadata)
        refs = self._refs(db, account_id, source_ids, snapshot_ids, reel_links)
        revision = hashlib.sha256(_json({"content_sha256": digest, "metadata": metadata,
            "source_versions": refs[0], "snapshots": refs[1], "reels": refs[2]}).encode()).hexdigest()
        db.execute("INSERT OR IGNORE INTO knowledge_reports(account_id,path,kind,created_at) VALUES(?,?,?,?)", (account_id, relative, kind, self._now()))
        report_id = db.execute("SELECT id FROM knowledge_reports WHERE account_id=? AND path=? AND kind=?", (account_id, relative, kind)).fetchone()[0]
        title = next((line.lstrip("# ").strip() for line in content.splitlines() if line.strip()), Path(relative).name)[:500]
        db.execute("""INSERT OR IGNORE INTO knowledge_report_versions(report_id,sha256,revision_sha256,title,content_text,metadata_json,created_at)
            VALUES(?,?,?,?,?,?,?)""", (report_id, digest, revision, title, content, _json(metadata), self._now()))
        version = db.execute("SELECT id FROM knowledge_report_versions WHERE report_id=? AND revision_sha256=?", (report_id, revision)).fetchone()[0]
        self._add_links(db, "knowledge_report", "report_version_id", version, refs)
        db.execute("UPDATE knowledge_reports SET current_version_id=? WHERE id=?", (version, report_id))
        return {"id": report_id, "version_id": version, "path": relative, "sha256": digest, "kind": kind}

    def register_report(self, path, *, kind, account_id=None, metadata=None, source_ids=None, snapshot_ids=None, reel_links=None):
        with self._db() as db:
            account = self._account(db, account_id)
            return self._report(db, path, kind=kind, account_id=account["id"], metadata=metadata,
                                source_ids=source_ids, snapshot_ids=snapshot_ids, reel_links=reel_links)

    def _analytics_evidence(self, db, path, expected_account=None):
        _, _, data, _ = self._read_json(path)
        if not isinstance(data.get("account"), dict) or not data["account"].get("id"):
            raise LibraryError("Analytics report must name its actual account")
        account = self._account(db, data["account"]["id"])
        if expected_account is not None and account["id"] != expected_account:
            raise LibraryError("Analytics report evidence belongs to another account")
        if not isinstance(data.get("history", []), list) or not isinstance(data.get("reels", []), list):
            raise LibraryError("Analytics report history and Reels must be arrays")
        snapshots = []
        for record in data.get("history", []):
            if not isinstance(record, dict):
                raise LibraryError("Analytics snapshot evidence must be structured")
            sid = _integer(record.get("id"), "Snapshot ID")
            actual = db.execute("SELECT account_id,job_id,reel_id,media_id FROM reel_analytics_snapshots WHERE id=?", (sid,)).fetchone()
            if not actual or any(str(record.get(k)) != str(actual[k]) for k in ("account_id", "job_id", "reel_id", "media_id") if k in record):
                raise LibraryError("Analytics report snapshot identity does not match the catalogue")
            snapshots.append(sid)
        reels = []
        for record in data.get("reels", []):
            if not isinstance(record, dict):
                raise LibraryError("Analytics Reel evidence must be structured")
            reels.append({k: record.get(k) for k in ("reel_id", "version_id", "job_id")})
        self._refs(db, account["id"], snapshot_ids=snapshots, reel_links=reels)
        return account["id"], snapshots, reels, {k: data.get(k) for k in ("as_of", "summary", "metric_reference", "observations", "limitations")}

    def _linked_analytics(self, db, path, expected_account=None, *, skip_other=False):
        artifact, _, text, _ = self._artifact(path)
        candidates = [artifact.parent / "report.json"]
        for link in re.findall(r"\]\(([^)]+)\)", text):
            if "://" not in link and link.split("#")[0].endswith("report.json"):
                candidates.append(artifact.parent / link.split("#")[0])
        for candidate in candidates:
            if candidate.is_file():
                if skip_other and expected_account is not None:
                    _, _, payload, _ = self._read_json(candidate)
                    owner = (payload.get("account") or {}).get("id")
                    if owner and str(owner) != expected_account:
                        return str(owner), [], [], {}
                return self._analytics_evidence(db, candidate, expected_account)
        return None

    def register_analytics_bundle(self, directory, *, account_id=None):
        folder = Path(directory)
        if not folder.is_absolute():
            folder = self.workspace_root / folder
        with self._db() as db:
            account, snapshots, reels, metadata = self._analytics_evidence(db, folder / "report.json", account_id)
            registered = [self._report(db, folder / "report.md", kind="analytics", account_id=account,
                metadata=metadata, snapshot_ids=snapshots, reel_links=reels)]
            if (folder / "insights.md").is_file():
                registered.append(self._report(db, folder / "insights.md", kind="insight", account_id=account,
                    metadata=metadata, snapshot_ids=snapshots, reel_links=reels))
            return {"registered": registered}

    def _recommendation_event(self, db, rid, report_version, data, refs, *, event_type="import", actor="workspace_import", note=""):
        digest = hashlib.sha256(_json({"data": data, "report_version_id": report_version,
            "source_versions": refs[0], "snapshots": refs[1], "reels": refs[2]}).encode()).hexdigest()
        current = db.execute("SELECT e.sha256 FROM knowledge_recommendations r LEFT JOIN knowledge_recommendation_events e ON e.id=r.current_event_id WHERE r.id=?", (rid,)).fetchone()
        if current and current[0] == digest:
            return None
        cursor = db.execute("""INSERT INTO knowledge_recommendation_events(recommendation_id,report_version_id,status,data_json,sha256,event_type,actor,note,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)""", (rid, report_version, data["status"], _json(data), digest, event_type, actor, note, self._now()))
        event_id = cursor.lastrowid
        self._add_links(db, "knowledge_recommendation", "event_id", event_id, refs)
        db.execute("UPDATE knowledge_recommendations SET current_event_id=? WHERE id=?", (event_id, rid))
        return event_id

    def _recommendation_sidecar(self, db, path, expected_account=None):
        _, relative, payload, digest = self._read_json(path)
        if not payload.get("account_id"):
            raise LibraryError("Recommendation sidecar must name its actual account")
        account = self._account(db, payload.get("account_id"))
        aid = account["id"]
        if expected_account is not None and aid != expected_account:
            raise LibraryError("Recommendation sidecar belongs to another account")
        if payload.get("schema_version") != 1 or not isinstance(payload.get("recommendations"), list):
            raise LibraryError("Recommendation sidecar requires schema_version 1 and recommendations array")
        _, _, _, report_hash = self._artifact(payload.get("report_path"))
        digest = hashlib.sha256((digest + ":" + report_hash).encode()).hexdigest()
        prior = db.execute("SELECT report_version_id FROM knowledge_imports WHERE account_id=? AND path=? AND sha256=?", (aid, relative, digest)).fetchone()
        if prior:
            if prior[0]:
                db.execute("UPDATE knowledge_reports SET current_version_id=? WHERE id=(SELECT report_id FROM knowledge_report_versions WHERE id=?)", (prior[0], prior[0]))
            return {"account_id": aid, "imported": 0, "unchanged": True}
        prepared = []
        for item in payload["recommendations"]:
            if not isinstance(item, dict):
                raise LibraryError("Recommendations must be structured objects")
            identifier = _key(item.get("id"), "Recommendation ID")
            if item.get("status", "proposed") not in STATUSES:
                raise LibraryError("Unknown recommendation status")
            for field in ("title", "confidence", "action", "measurement", "evidence"):
                if field not in item:
                    raise LibraryError("Recommendation is missing a required evidence field")
            priority = item.get("priority")
            if type(priority) is int and 0 <= priority <= 3:
                priority = "P" + str(priority)
            if priority is not None and priority not in {"P0", "P1", "P2", "P3"}:
                raise LibraryError("Recommendation priority must be P0–P3")
            refs = self._refs(db, aid, item.get("source_ids"), item.get("snapshot_ids"), item.get("reel_links"))
            data = {k: item.get(k) for k in ("id", "title", "confidence", "action", "measurement", "evidence")}
            data.update(priority=priority, status=item.get("status", "proposed"), source_ids=item.get("source_ids", []), snapshot_ids=item.get("snapshot_ids", []), reel_links=item.get("reel_links", []))
            current = db.execute("""SELECT e.status FROM knowledge_recommendations r JOIN knowledge_recommendation_events e ON e.id=r.current_event_id
                WHERE r.account_id=? AND r.external_id=?""", (aid, identifier)).fetchone()
            if current:
                data["status"] = current[0]  # Metadata refresh never resets a managed state.
            prepared.append((identifier, data, refs))
        union_sources = sorted({s for item in payload["recommendations"] for s in item.get("source_ids", [])})
        union_snapshots = sorted({s for item in payload["recommendations"] for s in item.get("snapshot_ids", [])})
        union_reels = [r for item in payload["recommendations"] for r in item.get("reel_links", [])]
        report = self._report(db, payload.get("report_path"), kind="strategy", account_id=aid,
            metadata={"sidecar_path": relative}, source_ids=union_sources, snapshot_ids=union_snapshots, reel_links=union_reels)
        imported = 0
        for identifier, data, refs in prepared:
            db.execute("INSERT OR IGNORE INTO knowledge_recommendations(account_id,external_id,created_at) VALUES(?,?,?)", (aid, identifier, self._now()))
            rid = db.execute("SELECT id FROM knowledge_recommendations WHERE account_id=? AND external_id=?", (aid, identifier)).fetchone()[0]
            imported += self._recommendation_event(db, rid, report["version_id"], data, refs) is not None
        db.execute("INSERT INTO knowledge_imports(account_id,path,sha256,created_at,report_version_id) VALUES(?,?,?,?,?)", (aid, relative, digest, self._now(), report["version_id"]))
        return {"account_id": aid, "imported": imported, "unchanged": False}

    def sync_workspace(self, *, account_id=None):
        base = self.workspace_root / "subprojects"
        results = {"sources": 0, "reports": 0, "recommendations_imported": 0, "skipped": []}
        with self._db() as db:
            account = self._account(db, account_id)
            aid = account["id"]
            catalogue = base / "reach-research/sources/sources.json"
            sources = self._source_catalogue(db, catalogue, aid) if catalogue.is_file() else []
            results["sources"] = len(sources)
            analytics = base / "analytics-insights/reports"
            for path in sorted(analytics.rglob("*.md")) if analytics.is_dir() else []:
                if path.name not in {"report.md", "insights.md"}:
                    continue
                evidence = self._linked_analytics(db, path, aid, skip_other=True)
                if not evidence:
                    results["skipped"].append({"path": str(path.relative_to(self.workspace_root)), "reason": "no_linked_analytics_evidence"})
                    continue
                if evidence[0] != aid:
                    results["skipped"].append({"path": str(path.relative_to(self.workspace_root)), "reason": "belongs_to_another_account"})
                    continue
                _, snapshots, reels, metadata = evidence
                self._workspace_report(db, path, kind="analytics" if path.name == "report.md" else "insight", account_id=aid, metadata=metadata, snapshot_ids=snapshots, reel_links=reels)
                results["reports"] += 1
            reach = base / "reach-research/reports"
            kinds = {"research-digest.md": "research_digest", "strategy-feedback.md": "strategy", "reel-audit.md": "reel_audit"}
            for folder in sorted(p for p in reach.iterdir() if p.is_dir()) if reach.is_dir() else []:
                sidecar = folder / "recommendations.json"
                sidecar_account = None
                if sidecar.is_file():
                    _, _, payload, _ = self._read_json(sidecar)
                    sidecar_account = payload.get("account_id")
                    if str(sidecar_account) != aid:
                        results["skipped"].append({"path": str(folder.relative_to(self.workspace_root)), "reason": "belongs_to_another_account"})
                        continue
                for name, kind in kinds.items():
                    path = folder / name
                    if not path.is_file():
                        continue
                    if name == "strategy-feedback.md" and sidecar.is_file():
                        results["reports"] += 1
                        continue  # Sidecar owns this artifact's explicit bindings.
                    evidence = self._linked_analytics(db, path, aid, skip_other=not bool(sidecar_account))
                    if evidence and evidence[0] != aid:
                        results["skipped"].append({"path": str(path.relative_to(self.workspace_root)), "reason": "belongs_to_another_account"})
                        continue
                    if not evidence and not sidecar_account:
                        results["skipped"].append({"path": str(path.relative_to(self.workspace_root)), "reason": "no_account_or_analytics_evidence"})
                        continue
                    snapshots, reels, metadata = (evidence[1], evidence[2], evidence[3]) if evidence else ([], [], {})
                    self._workspace_report(db, path, kind=kind, account_id=aid, metadata=metadata,
                        source_ids=sources if kind in {"strategy", "research_digest"} else [], snapshot_ids=snapshots, reel_links=reels)
                    results["reports"] += 1
                if sidecar.is_file():
                    results["recommendations_imported"] += self._recommendation_sidecar(db, sidecar, aid)["imported"]
        return {"account_id": aid, **results, "summary": self.summary(aid)}

    def _workspace_report(self, db, path, **kwargs):
        """A source recheck must not silently rebind an unchanged old report.

        Explicit register_report is the intentional re-binding operation. A
        workspace scan changes only when its file or explicit analytics
        evidence changes; current source revisions are not part of its marker.
        """
        _, relative, _, content_hash = self._artifact(path)
        marker = relative + "::workspace-report"
        evidence = {"file": content_hash, "metadata": kwargs.get("metadata"),
            "snapshots": kwargs.get("snapshot_ids"), "reels": kwargs.get("reel_links")}
        digest = hashlib.sha256(_json(evidence).encode()).hexdigest()
        aid = kwargs["account_id"]
        prior = db.execute("SELECT report_version_id FROM knowledge_imports WHERE account_id=? AND path=? AND sha256=?", (aid, marker, digest)).fetchone()
        if prior:
            if prior[0]:
                db.execute("UPDATE knowledge_reports SET current_version_id=? WHERE id=(SELECT report_id FROM knowledge_report_versions WHERE id=?)", (prior[0], prior[0]))
            return None
        result = self._report(db, path, **kwargs)
        db.execute("INSERT INTO knowledge_imports(account_id,path,sha256,created_at,report_version_id) VALUES(?,?,?,?,?)", (aid, marker, digest, self._now(), result["version_id"]))
        return result

    def _sources(self, db, account_id, version_ids=None):
        if version_ids is not None:
            if not version_ids:
                return []
            placeholders = ",".join("?" for _ in version_ids)
            rows = db.execute(f"""SELECT s.url,v.* FROM knowledge_source_versions v JOIN knowledge_sources s ON s.id=v.source_id
                JOIN knowledge_account_sources a ON a.source_version_id=v.id WHERE a.account_id=? AND v.id IN ({placeholders}) ORDER BY s.id""", (account_id, *version_ids)).fetchall()
        else:
            rows = db.execute("""SELECT s.url,v.* FROM knowledge_source_versions v JOIN knowledge_sources s ON s.id=v.source_id
                JOIN knowledge_account_sources a ON a.source_version_id=v.id WHERE a.account_id=?
                AND v.id=(SELECT MAX(v2.id) FROM knowledge_source_versions v2 JOIN knowledge_account_sources a2 ON a2.source_version_id=v2.id
                  WHERE a2.account_id=? AND v2.source_id=s.id) ORDER BY s.id""", (account_id, account_id)).fetchall()
        results = []
        for row in rows:
            data = json.loads(row["data_json"])
            # Explicit aliases prevent the source ID / version ID name collision.
            results.append({**data, "id": row["source_id"], "url": row["url"], "version_id": row["id"],
                "sha256": row["sha256"], "note_path": row["note_path"], "note_text": row["note_text"], "registered_at": row["created_at"]})
        return results

    def list_sources(self, account_id=None):
        with self._db() as db:
            account = self._account(db, account_id, required=False)
            return self._sources(db, account["id"]) if account else []

    def _reports(self, db, account_id):
        rows = db.execute("""SELECT r.*,v.id version_id,v.sha256,v.title,v.created_at updated_at,
            (SELECT COUNT(*) FROM knowledge_report_sources WHERE report_version_id=v.id) source_count,
            (SELECT COUNT(*) FROM knowledge_report_snapshots WHERE report_version_id=v.id) snapshot_count,
            (SELECT COUNT(*) FROM knowledge_report_reels WHERE report_version_id=v.id) reel_count
            FROM knowledge_reports r JOIN knowledge_report_versions v ON v.id=r.current_version_id
            WHERE r.account_id=? ORDER BY r.id DESC""", (account_id,)).fetchall()
        return [dict(row) for row in rows]

    def list_reports(self, account_id=None):
        with self._db() as db:
            account = self._account(db, account_id, required=False)
            return self._reports(db, account["id"]) if account else []

    def _reels_for(self, db, table, owner_column, owner):
        rows = db.execute(f"""SELECT l.reel_id,l.version_id,l.job_id,COALESCE(v.question,r.question) question
            FROM {table} l JOIN reels r ON r.id=l.reel_id LEFT JOIN versions v ON v.id=l.version_id
            WHERE l.{owner_column}=? ORDER BY l.reel_id,l.version_id,l.job_id""", (owner,)).fetchall()
        return [dict(row) for row in rows]

    def get_report(self, report_id, account_id=None):
        _integer(report_id, "Report ID")
        with self._db() as db:
            account = self._account(db, account_id, required=False)
            if not account:
                return None
            row = db.execute("""SELECT r.*,v.id version_id,v.sha256,v.title,v.content_text,v.metadata_json,v.created_at updated_at
                FROM knowledge_reports r JOIN knowledge_report_versions v ON v.id=r.current_version_id WHERE r.id=? AND r.account_id=?""", (report_id, account["id"])).fetchone()
            if not row:
                return None
            result = dict(row)
            version = result["version_id"]
            result["metadata"] = json.loads(result.pop("metadata_json"))
            result["content"] = result["content_text"]
            result["content_type"] = "text/plain; charset=utf-8"
            result["sources"] = self._sources(db, account["id"], [r[0] for r in db.execute("SELECT source_version_id FROM knowledge_report_sources WHERE report_version_id=?", (version,))])
            result["snapshot_ids"] = [r[0] for r in db.execute("SELECT snapshot_id FROM knowledge_report_snapshots WHERE report_version_id=? ORDER BY snapshot_id", (version,))]
            result["reels"] = self._reels_for(db, "knowledge_report_reels", "report_version_id", version)
            result["versions"] = [dict(r) for r in db.execute("SELECT id,sha256,title,created_at FROM knowledge_report_versions WHERE report_id=? ORDER BY id", (report_id,))]
            return result

    def get_report_artifact(self, report_id, account_id=None):
        report = self.get_report(report_id, account_id)
        if report is None:
            return None
        return {k: report[k] for k in ("id", "title", "content", "content_text", "content_type", "sha256", "path", "version_id")}

    def _recommendations(self, db, account_id, identifier=None):
        query = """SELECT r.id record_id,r.external_id,r.account_id,r.created_at record_created_at,e.*,
            v.report_id FROM knowledge_recommendations r JOIN knowledge_recommendation_events e ON e.id=r.current_event_id
            JOIN knowledge_report_versions v ON v.id=e.report_version_id WHERE r.account_id=?"""
        args = [account_id]
        if identifier is not None:
            query += " AND r.external_id=?"
            args.append(identifier)
        rows = db.execute(query + " ORDER BY r.external_id", args).fetchall()
        result = []
        for row in rows:
            data = json.loads(row["data_json"])
            event_id = row["id"]
            data.update(id=row["external_id"], account_id=account_id, record_id=row["record_id"], event_id=event_id,
                report_id=row["report_id"], report_version_id=row["report_version_id"], updated_at=row["created_at"], status=row["status"])
            data["sources"] = self._sources(db, account_id, [r[0] for r in db.execute("SELECT source_version_id FROM knowledge_recommendation_sources WHERE event_id=?", (event_id,))])
            data["snapshot_ids"] = [r[0] for r in db.execute("SELECT snapshot_id FROM knowledge_recommendation_snapshots WHERE event_id=? ORDER BY snapshot_id", (event_id,))]
            data["reels"] = self._reels_for(db, "knowledge_recommendation_reels", "event_id", event_id)
            result.append(data)
        return result

    def list_recommendations(self, account_id=None):
        with self._db() as db:
            account = self._account(db, account_id, required=False)
            return self._recommendations(db, account["id"]) if account else []

    def get_recommendation(self, identifier, account_id=None):
        _key(identifier, "Recommendation ID")
        with self._db() as db:
            account = self._account(db, account_id, required=False)
            rows = self._recommendations(db, account["id"], identifier) if account else []
            if not rows:
                return None
            result = rows[0]
            result["history"] = [{**dict(row), "data": json.loads(row["data_json"])} for row in db.execute("""SELECT id,status,event_type,actor,note,created_at,report_version_id,data_json
                FROM knowledge_recommendation_events WHERE recommendation_id=? ORDER BY id""", (result["record_id"],))]
            for row in result["history"]:
                row.pop("data_json", None)
            return result

    def set_recommendation_status(self, identifier, status, *, note, actor="user", account_id=None):
        _key(identifier, "Recommendation ID")
        if status not in STATUSES or actor not in {"user", "assistant"} or not isinstance(note, str) or not note.strip() or len(note) > 4000:
            raise LibraryError("Record a valid recommendation status, actor and explanatory note")
        with self._db() as db:
            account = self._account(db, account_id)
            rows = self._recommendations(db, account["id"], identifier)
            if not rows:
                raise LibraryError("Recommendation was not found on this account")
            row = rows[0]
            original = db.execute("SELECT data_json FROM knowledge_recommendation_events WHERE id=?", (row["event_id"],)).fetchone()
            data = json.loads(original[0])
            data["status"] = status
            validated = self._refs(db, account["id"], snapshot_ids=data.get("snapshot_ids"), reel_links=data.get("reel_links"))
            refs = ([source["version_id"] for source in row["sources"]], validated[1], validated[2])
            self._recommendation_event(db, row["record_id"], row["report_version_id"], data, refs, event_type="status_change", actor=actor, note=note.strip())
        return self.get_recommendation(identifier, account["id"])

    def summary(self, account_id=None):
        with self._db() as db:
            account = self._account(db, account_id, required=False)
            if not account:
                return {"account": None, "counts": {"sources": 0, "reports": 0, "recommendations": 0}, "latest_metric_at": None}
            aid = account["id"]
            count = lambda table: db.execute(f"SELECT COUNT(*) FROM {table} WHERE account_id=?", (aid,)).fetchone()[0]
            source_count = db.execute("""SELECT COUNT(DISTINCT v.source_id) FROM knowledge_source_versions v JOIN knowledge_account_sources a ON a.source_version_id=v.id WHERE a.account_id=?""", (aid,)).fetchone()[0]
            latest = db.execute("SELECT MAX(fetched_at) FROM reel_analytics_snapshots WHERE account_id=?", (aid,)).fetchone()[0]
            return {"account": account, "counts": {"sources": source_count, "reports": count("knowledge_reports"), "recommendations": count("knowledge_recommendations")},
                "latest_metric_at": latest,
                "report_versions": db.execute("SELECT COUNT(*) FROM knowledge_report_versions v JOIN knowledge_reports r ON r.id=v.report_id WHERE r.account_id=?", (aid,)).fetchone()[0],
                "recommendation_events": db.execute("SELECT COUNT(*) FROM knowledge_recommendation_events e JOIN knowledge_recommendations r ON r.id=e.recommendation_id WHERE r.account_id=?", (aid,)).fetchone()[0]}

    def get_reel_knowledge(self, reel_id, account_id=None):
        _integer(reel_id, "Reel ID")
        with self._db() as db:
            account = self._account(db, account_id, required=False)
            reel = db.execute("SELECT id,question FROM reels WHERE id=?", (reel_id,)).fetchone()
            if not account or not reel:
                return None
            aid = account["id"]
            report_ids = {r[0] for r in db.execute("""SELECT DISTINCT r.id FROM knowledge_reports r JOIN knowledge_report_reels l ON l.report_version_id=r.current_version_id
                WHERE r.account_id=? AND l.reel_id=?""", (aid, reel_id))}
            recommendations = [r for r in self._recommendations(db, aid) if any(link["reel_id"] == reel_id for link in r["reels"])]
            snapshots = [dict(r) for r in db.execute("SELECT id,job_id,reel_id,media_id,fetched_at,provenance,status FROM reel_analytics_snapshots WHERE account_id=? AND reel_id=? ORDER BY fetched_at,id", (aid, reel_id))]
            for snapshot in snapshots:
                snapshot["metrics"] = {r["name"]: {k: r[k] for k in ("value", "availability", "period", "unit", "definition")} for r in db.execute("SELECT * FROM reel_analytics_metrics WHERE snapshot_id=?", (snapshot["id"],))}
            return {"account": account, "reel": dict(reel), "reports": [r for r in self._reports(db, aid) if r["id"] in report_ids],
                "recommendations": recommendations, "snapshots": snapshots}
