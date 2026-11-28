"""Immutable, evidence-bound review orders in the existing Reel catalogue.

A plan is a saved editorial decision, never a publisher score or an approval.
Current render/readiness is overlaid when read; it cannot rewrite its order.
This module performs no provider, credential, publishing or recognition calls.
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


CHANGE_TYPES = {"baseline", "new_evidence", "readiness_update", "correction", "editorial_revision"}
PARAMETER_ROLES = {"gate", "hypothesis", "measurement", "context"}
SECRET_KEYS = {"access_token", "user_access_token", "page_access_token", "refresh_token", "app_secret",
               "client_secret", "password", "authorization", "cookie"}
ENTRY_TEXT = ("speaker", "source_credit", "topic", "rationale", "qualification_to_keep", "next_action",
              "readiness", "inspection_scope", "relation", "required_action", "hold")


def _json(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    except (ValueError, TypeError):
        raise LibraryError("Review plans require finite JSON data") from None


def _integer(value, label):
    if type(value) is not int or value < 1:
        raise LibraryError(label + " must be a positive integer")
    return value


def _text(value, label, *, required=True, limit=10000):
    if value is None and not required:
        return ""
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise LibraryError(label + " must be nonempty display text")
    if any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise LibraryError(label + " contains invalid control characters")
    return value.strip()


def _key(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
        raise LibraryError(label + " must be a stable identifier")
    return value


def _guard(value):
    if isinstance(value, dict):
        if SECRET_KEYS.intersection(str(k).lower() for k in value):
            raise LibraryError("Credentials cannot be saved in a review plan")
        for child in value.values():
            _guard(child)
    elif isinstance(value, list):
        for child in value:
            _guard(child)


def _public_url(value):
    if value is None:
        return None
    try:
        parsed = urlsplit(value)
        if (not isinstance(value, str) or len(value) > 4096 or parsed.scheme not in {"http", "https"}
                or not parsed.hostname or parsed.username or parsed.password
                or any("token" in key.lower() or key.lower() in SECRET_KEYS for key, _ in parse_qsl(parsed.query))):
            raise ValueError
    except (ValueError, TypeError):
        raise LibraryError("Source links must be credential-free public HTTP(S) URLs") from None
    return value


class ReviewPriorityStore:
    def __init__(self, dbpath=DEFAULT_DB, *, clock=None):
        self.dbpath = Path(dbpath).expanduser().resolve()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        if not self.dbpath.is_file():
            raise LibraryError("Review priorities require the existing Reel catalogue")
        with self._db() as db:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"instagram_accounts", "instagram_settings", "instagram_jobs", "reels", "versions",
                        "reel_analytics_snapshots", "knowledge_reports", "knowledge_report_versions",
                        "knowledge_recommendations", "knowledge_recommendation_events"}
            if not required <= names:
                raise LibraryError("Review priorities require the existing analytics and knowledge catalogue")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS review_priority_plans (
                  id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES instagram_accounts(id),
                  strategy_key TEXT NOT NULL, strategy_version TEXT NOT NULL, title TEXT NOT NULL,
                  previous_plan_id INTEGER REFERENCES review_priority_plans(id), change_type TEXT NOT NULL,
                  change_reason TEXT NOT NULL, content_sha256 TEXT NOT NULL, payload_json TEXT NOT NULL,
                  report_version_id INTEGER NOT NULL REFERENCES knowledge_report_versions(id),
                  recommendation_event_id INTEGER NOT NULL REFERENCES knowledge_recommendation_events(id),
                  created_at TEXT NOT NULL, UNIQUE(account_id,strategy_key,content_sha256));
                CREATE TABLE IF NOT EXISTS review_priority_entries (
                  plan_id INTEGER NOT NULL REFERENCES review_priority_plans(id),
                  reel_id INTEGER NOT NULL REFERENCES reels(id), version_id INTEGER NOT NULL REFERENCES versions(id),
                  render_sha256 TEXT NOT NULL, section TEXT NOT NULL CHECK(section IN ('ranked','held')),
                  position INTEGER, entry_json TEXT NOT NULL, PRIMARY KEY(plan_id,reel_id),
                  UNIQUE(plan_id,section,position));
                CREATE TABLE IF NOT EXISTS review_priority_snapshots (
                  plan_id INTEGER NOT NULL REFERENCES review_priority_plans(id),
                  snapshot_id INTEGER NOT NULL REFERENCES reel_analytics_snapshots(id),
                  PRIMARY KEY(plan_id,snapshot_id));
                CREATE INDEX IF NOT EXISTS review_priority_account_strategy
                  ON review_priority_plans(account_id,strategy_key,id);
            """)
            for table in ("review_priority_plans", "review_priority_entries", "review_priority_snapshots"):
                for action in ("UPDATE", "DELETE"):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} "
                               "BEGIN SELECT RAISE(ABORT,'Review priority history is append-only'); END")

    @contextmanager
    def _db(self, *, immediate=False):
        db = sqlite3.connect(self.dbpath, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if immediate:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _account(self, db, account_id=None):
        if account_id is None:
            row = db.execute("SELECT data_json FROM instagram_settings WHERE id=1").fetchone()
            account_id = json.loads(row[0]).get("active_account_id") if row else None
        account = db.execute("SELECT id,username FROM instagram_accounts WHERE id=?", (str(account_id or ""),)).fetchone()
        if not account:
            raise LibraryError("Select an existing Instagram account for the review plan")
        return dict(account)

    @staticmethod
    def _strategy(raw):
        if not isinstance(raw, dict):
            raise LibraryError("A review plan requires an explicit strategy and parameters")
        params = raw.get("parameters")
        if not isinstance(params, list) or not params:
            raise LibraryError("Declare the parameters used for this review order")
        normalized, seen = [], set()
        for parameter in params:
            if not isinstance(parameter, dict):
                raise LibraryError("Parameters must be structured objects")
            key = _key(parameter.get("key"), "Parameter key")
            if key in seen:
                raise LibraryError("Parameter keys must be unique")
            seen.add(key)
            role = parameter.get("role")
            if role not in PARAMETER_ROLES:
                raise LibraryError("Parameter role must distinguish gate, hypothesis, measurement or context")
            if parameter.get("weight") is not None:
                raise LibraryError("This editorial order has no validated numeric weights; use null")
            normalized.append({"key": key, "title": _text(parameter.get("title", key), "Parameter title"),
                "definition": _text(parameter.get("definition"), "Parameter definition"), "role": role,
                "status": _text(parameter.get("status", "provisional" if role == "hypothesis" else "declared"), "Parameter status"),
                "weight": None})
        version = raw.get("version")
        if not isinstance(version, str) and (type(version) is not int or version < 1):
            raise LibraryError("Strategy version must be an explicit stable version")
        result = {"key": _key(raw.get("key"), "Strategy key"), "version": _key(str(version), "Strategy version"),
                  "title": _text(raw.get("title"), "Strategy title"), "parameters": normalized}
        for key in ("review_policy", "decision_policy"):
            policy = raw.get(key, {})
            if not isinstance(policy, dict):
                raise LibraryError(key + " must be structured JSON")
            _json(policy)
            result[key] = policy
        return result

    def _evidence(self, db, account_id, raw):
        if not isinstance(raw, dict):
            raise LibraryError("A review plan requires explicit evidence bindings")
        ids = raw.get("snapshot_ids")
        if not isinstance(ids, list) or not ids:
            raise LibraryError("Name the actual metric snapshot IDs used for this order")
        snapshots = sorted({_integer(x, "Snapshot ID") for x in ids})
        for sid in snapshots:
            row = db.execute("SELECT account_id FROM reel_analytics_snapshots WHERE id=?", (sid,)).fetchone()
            if not row or row[0] != account_id:
                raise LibraryError("A review-plan snapshot is missing or belongs to another account")
        report_id = _integer(raw.get("report_id"), "Report ID")
        report = db.execute("SELECT account_id,current_version_id FROM knowledge_reports WHERE id=?", (report_id,)).fetchone()
        if not report or report[0] != account_id:
            raise LibraryError("The review-plan report is missing or belongs to another account")
        report_version = raw.get("report_version_id", report[1])
        row = db.execute("SELECT report_id FROM knowledge_report_versions WHERE id=?", (_integer(report_version, "Report version ID"),)).fetchone()
        if not row or row[0] != report_id:
            raise LibraryError("The report version does not belong to the evidence report")
        rid = _key(raw.get("recommendation_id"), "Recommendation ID")
        rec = db.execute("SELECT id,current_event_id FROM knowledge_recommendations WHERE account_id=? AND external_id=?", (account_id, rid)).fetchone()
        if not rec:
            raise LibraryError("The review-plan recommendation is not registered for this account")
        event_id = raw.get("recommendation_event_id", rec[1])
        event = db.execute("SELECT recommendation_id FROM knowledge_recommendation_events WHERE id=?", (_integer(event_id, "Recommendation event ID"),)).fetchone()
        if not event or event[0] != rec[0]:
            raise LibraryError("The recommendation event does not belong to this recommendation")
        result = {"snapshot_ids": snapshots, "report_id": report_id, "report_version_id": report_version,
                  "recommendation_id": rid, "recommendation_event_id": event_id,
                  "window_context": _text(raw.get("window_context"), "Evidence window context", required=False)}
        for field in ("captured_at_note", "confidence"):
            if raw.get(field) is not None:
                result[field] = _text(raw[field], field, required=False)
        if raw.get("source_report_id") is not None:
            source_id = _integer(raw["source_report_id"], "Source report ID")
            source = db.execute("SELECT account_id,current_version_id FROM knowledge_reports WHERE id=?", (source_id,)).fetchone()
            if not source or source[0] != account_id:
                raise LibraryError("The source insight report belongs to another account or is missing")
            source_version = _integer(raw.get("source_report_version_id", source[1]), "Source report version ID")
            source_row = db.execute("SELECT report_id FROM knowledge_report_versions WHERE id=?", (source_version,)).fetchone()
            if not source_row or source_row[0] != source_id:
                raise LibraryError("The source insight version does not belong to its report")
            result.update(source_report_id=source_id, source_report_version_id=source_version)
        if raw.get("baseline_age_hours") is not None:
            values = raw["baseline_age_hours"]
            if not isinstance(values, dict) or any(type(v) not in {int, float} or not 0 <= v <= 100000 for v in values.values()):
                raise LibraryError("Baseline observation ages must be finite nonnegative hours")
            result["baseline_age_hours"] = values
        if "future_measurement_window_applied_to_baseline" in raw:
            if type(raw["future_measurement_window_applied_to_baseline"]) is not bool:
                raise LibraryError("The baseline measurement-window flag must be explicit boolean")
            result["future_measurement_window_applied_to_baseline"] = raw["future_measurement_window_applied_to_baseline"]
        return result

    def _entry(self, db, raw, section, parameter_keys):
        if not isinstance(raw, dict):
            raise LibraryError("Ranked and held entries must be structured objects")
        rid, vid = _integer(raw.get("reel_id"), "Reel ID"), _integer(raw.get("version_id"), "Render version ID")
        version = db.execute("SELECT reel_id,sha256,question FROM versions WHERE id=?", (vid,)).fetchone()
        if not version or version[0] != rid:
            raise LibraryError("The saved render version belongs to another Reel or is missing")
        sha = raw.get("render_sha256", version[1] if section == "held" else None)
        if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha) or sha != version[1]:
            raise LibraryError("The saved render hash does not match the catalogue version")
        question = _text(raw.get("question", version[2]), "Saved question")
        if question != version[2]:
            raise LibraryError("The saved question does not match its render version")
        rank = _integer(raw.get("rank"), "Rank") if section == "ranked" else None
        result = {"reel_id": rid, "version_id": vid, "render_sha256": sha, "rank": rank, "question": question}
        for field in ENTRY_TEXT:
            value = raw.get(field)
            if value is not None:
                result[field] = _text(value, field, required=False)
        for field in (("rationale", "qualification_to_keep", "next_action", "readiness") if section == "ranked" else ("required_action", "hold")):
            if not result.get(field):
                raise LibraryError("Each saved position/hold needs its " + field)
        duration = raw.get("duration_seconds")
        if duration is not None:
            if type(duration) not in (int, float) or not 0 < duration < 7201:
                raise LibraryError("Duration must be finite positive seconds")
            result["duration_seconds"] = duration
        for field in ("source_url",):
            if raw.get(field):
                result[field] = _public_url(raw[field])
        if raw.get("publication_date"):
            result["publication_date"] = _text(raw["publication_date"], "Publication date", limit=40)
        assessments = raw.get("parameter_assessments", {})
        if not isinstance(assessments, dict) or not set(assessments) <= parameter_keys:
            raise LibraryError("Entry assessments must use the declared parameter keys")
        cleaned = {}
        for key, value in assessments.items():
            if not isinstance(value, dict) or set(value) - {"value", "reason"}:
                raise LibraryError("Parameter assessments require value and reason fields")
            cleaned[key] = {"value": _text(value.get("value"), "Parameter assessment"),
                            "reason": _text(value.get("reason"), "Assessment reason")}
        result["parameter_assessments"] = cleaned
        return result

    def import_plan(self, payload):
        """Append one explicitly explained plan; importing it again is a no-op.

        Generation timestamps and local artifact paths are intentionally ignored.
        New evidence changes require new snapshots; corrections/reconsiderations
        stay explicitly labelled rather than masquerading as measured changes.
        """
        if not isinstance(payload, dict) or payload.get("schema_version") != 1:
            raise LibraryError("Review plan requires schema_version 1")
        _guard(payload)
        with self._db(immediate=True) as db:
            account = self._account(db, payload.get("account_id"))
            strategy = self._strategy(payload.get("strategy"))
            evidence = self._evidence(db, account["id"], payload.get("evidence"))
            change_type = payload.get("change_type", "baseline" if payload.get("previous_plan_id") is None else None)
            if change_type not in CHANGE_TYPES:
                raise LibraryError("Declare a baseline, new_evidence, readiness_update, correction or editorial_revision change")
            reason = _text(payload.get("change_reason"), "Change reason")
            previous_id = payload.get("previous_plan_id")
            if previous_id is not None:
                _integer(previous_id, "Previous plan ID")
            ranked, held = payload.get("ranked_reels"), payload.get("repair_queue", [])
            if not isinstance(ranked, list) or not ranked or not isinstance(held, list):
                raise LibraryError("A plan requires a ranked list and an optional repair list")
            keys = {x["key"] for x in strategy["parameters"]}
            ranked = [self._entry(db, item, "ranked", keys) for item in ranked]
            held = [self._entry(db, item, "held", keys) for item in held]
            if [x["rank"] for x in ranked] != list(range(1, len(ranked) + 1)):
                raise LibraryError("Saved ranks must preserve a contiguous ordered list starting at 1")
            if len({x["reel_id"] for x in ranked + held}) != len(ranked + held):
                raise LibraryError("A Reel may occur only once in a plan")
            content = {"schema_version": 1, "account_id": account["id"], "strategy": strategy,
                       "title": _text(payload.get("title", strategy["title"]), "Review plan title"),
                       "evidence": evidence, "previous_plan_id": previous_id, "change_type": change_type,
                       "change_reason": reason, "ranked_reels": ranked, "repair_queue": held}
            requested = {**content, "evidence": dict(evidence)}
            for field in ("report_version_id", "recommendation_event_id", "source_report_version_id"):
                if field not in payload["evidence"]:
                    requested["evidence"].pop(field, None)
            request_digest = hashlib.sha256(_json(requested).encode()).hexdigest()
            # Re-importing an old unchanged artifact must return its original
            # frozen report/event bindings even if their current pointers moved.
            for saved in db.execute("SELECT id,payload_json FROM review_priority_plans WHERE account_id=? AND strategy_key=?",
                                    (account["id"], strategy["key"])):
                if json.loads(saved["payload_json"]).get("import_fingerprint") == request_digest:
                    return {"created": False, "plan": self._get_plan(db, saved["id"])}
            content["import_fingerprint"] = request_digest
            digest = hashlib.sha256(_json(content).encode()).hexdigest()
            existing = db.execute("SELECT id FROM review_priority_plans WHERE account_id=? AND strategy_key=? AND content_sha256=?",
                                  (account["id"], strategy["key"], digest)).fetchone()
            if existing:
                return {"created": False, "plan": self._get_plan(db, existing[0])}
            for earlier in db.execute("SELECT payload_json FROM review_priority_plans WHERE account_id=? AND strategy_key=? AND strategy_version=?",
                                      (account["id"], strategy["key"], strategy["version"])):
                if json.loads(earlier[0])["strategy"] != strategy:
                    raise LibraryError("A strategy version label cannot be reused with different parameter or policy definitions")
            latest = db.execute("SELECT * FROM review_priority_plans WHERE account_id=? AND strategy_key=? ORDER BY id DESC LIMIT 1",
                                (account["id"], strategy["key"])).fetchone()
            if latest:
                if previous_id != latest["id"] or change_type == "baseline":
                    raise LibraryError("A revision must name the latest previous plan and explain its change type")
                prior = json.loads(latest["payload_json"])
                if strategy != prior["strategy"] and strategy["version"] == prior["strategy"]["version"]:
                    raise LibraryError("Parameter or policy changes require an explicit strategy version change")
                if change_type == "new_evidence":
                    if not set(evidence["snapshot_ids"]) - set(prior["evidence"]["snapshot_ids"]):
                        raise LibraryError("A new-evidence rerank requires additional actual snapshot IDs")
                    if not evidence["window_context"]:
                        raise LibraryError("Explain the comparable observation window for new evidence")
            elif previous_id is not None or change_type != "baseline":
                raise LibraryError("The first plan is an explicit baseline without invented previous ranks")
            for item in ranked + held:
                current = db.execute("SELECT id,sha256,local_video_path FROM versions WHERE reel_id=? ORDER BY id DESC LIMIT 1", (item["reel_id"],)).fetchone()
                if current[0] != item["version_id"] or current[1] != item["render_sha256"]:
                    raise LibraryError("A selected render changed; inspect the current version before importing a plan")
                if not Path(current[2]).is_file():
                    raise LibraryError("A selected rendered MP4 is missing")
                digest_file = hashlib.sha256()
                with Path(current[2]).open("rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        digest_file.update(chunk)
                if digest_file.hexdigest() != item["render_sha256"]:
                    raise LibraryError("A selected MP4 no longer matches its saved render hash")
            stamp = self.clock()
            if not isinstance(stamp, datetime) or stamp.tzinfo is None:
                raise LibraryError("Review plan clock requires a timezone-aware timestamp")
            identifier = db.execute("""INSERT INTO review_priority_plans(account_id,strategy_key,strategy_version,title,
                previous_plan_id,change_type,change_reason,content_sha256,payload_json,report_version_id,
                recommendation_event_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (account["id"], strategy["key"], strategy["version"], content["title"], previous_id, change_type, reason,
                 digest, _json(content), evidence["report_version_id"], evidence["recommendation_event_id"],
                 stamp.astimezone(timezone.utc).isoformat())).lastrowid
            for section, rows in (("ranked", ranked), ("held", held)):
                for item in rows:
                    db.execute("INSERT INTO review_priority_entries VALUES(?,?,?,?,?,?,?)",
                               (identifier, item["reel_id"], item["version_id"], item["render_sha256"], section, item["rank"], _json(item)))
            db.executemany("INSERT INTO review_priority_snapshots VALUES(?,?)", [(identifier, sid) for sid in evidence["snapshot_ids"]])
            return {"created": True, "plan": self._get_plan(db, identifier)}

    @staticmethod
    def _summary(row):
        data = json.loads(row["payload_json"])
        return {key: row[key] for key in ("id", "account_id", "title", "strategy_key", "strategy_version", "created_at",
                                          "previous_plan_id", "change_type", "change_reason")} | {
            "ranked_count": len(data["ranked_reels"]), "held_count": len(data["repair_queue"])}

    def list_plans(self, account_id=None):
        with self._db() as db:
            account = self._account(db, account_id)
            return [self._summary(row) for row in db.execute("SELECT * FROM review_priority_plans WHERE account_id=? ORDER BY id DESC", (account["id"],))]

    @staticmethod
    def _overlay(db, plan_id, account_id, entry, section):
        current = db.execute("SELECT r.status,x.id version_id,x.sha256,x.local_video_path FROM reels r JOIN versions x ON x.id=(SELECT MAX(id) FROM versions WHERE reel_id=r.id) WHERE r.id=?", (entry["reel_id"],)).fetchone()
        job = db.execute("SELECT id,status FROM instagram_jobs WHERE account_id=? AND reel_id=? ORDER BY id DESC LIMIT 1", (account_id, entry["reel_id"])).fetchone()
        missing = not current or not Path(current["local_video_path"]).is_file()
        reasons = []
        if not current or current["version_id"] != entry["version_id"] or current["sha256"] != entry["render_sha256"]:
            reasons.append("render_changed")
        if missing:
            reasons.append("render_missing")
        status = current["status"] if current else "missing"
        return {**entry, "section": section, "current_status": status,
                "current_version_id": current["version_id"] if current else None,
                "stale": bool(reasons), "stale_reasons": reasons, "existing_job": dict(job) if job else None,
                "review_available": not missing,
                "ready_for_review": not reasons and section == "ranked" and not job
                    and status not in {"published", "archived", "blocked"}
                    and entry.get("readiness") not in {"header_revision_before_final_review", "held", "needs_revision"},
                "review_url": f"#review/{entry['reel_id']}?plan={plan_id}"}

    @staticmethod
    def _changes(current, previous):
        if previous is None:
            return {"baseline": True, "parameters": [], "ranks": []}
        before = {p["key"]: p for p in previous["strategy"]["parameters"]}
        after = {p["key"]: p for p in current["strategy"]["parameters"]}
        parameters = [{"key": key, "before": before.get(key), "after": after.get(key)}
                      for key in sorted(before.keys() | after.keys()) if before.get(key) != after.get(key)]
        old = {p["reel_id"]: p.get("rank") for p in previous["ranked_reels"] + previous["repair_queue"]}
        new = {p["reel_id"]: p.get("rank") for p in current["ranked_reels"] + current["repair_queue"]}
        ranks = []
        for rid in sorted(old.keys() | new.keys()):
            if rid not in old or rid not in new or old[rid] != new[rid]:
                change = "added" if rid not in old else "removed" if rid not in new else "moved"
                ranks.append({"reel_id": rid, "from_rank": old.get(rid), "to_rank": new.get(rid), "change": change})
        return {"baseline": False, "parameters": parameters, "ranks": ranks}

    def _get_plan(self, db, identifier):
        row = db.execute("SELECT * FROM review_priority_plans WHERE id=?", (identifier,)).fetchone()
        if not row:
            return None
        data = json.loads(row["payload_json"])
        prior = db.execute("SELECT payload_json FROM review_priority_plans WHERE id=?", (row["previous_plan_id"],)).fetchone() if row["previous_plan_id"] else None
        return {**self._summary(row), "content_sha256": row["content_sha256"], "strategy": data["strategy"],
                "evidence": data["evidence"], "changes": self._changes(data, json.loads(prior[0]) if prior else None),
                "ranked_reels": [self._overlay(db, row["id"], row["account_id"], item, "ranked") for item in data["ranked_reels"]],
                "repair_queue": [self._overlay(db, row["id"], row["account_id"], item, "held") for item in data["repair_queue"]],
                "history": [self._summary(r) for r in db.execute("SELECT * FROM review_priority_plans WHERE account_id=? AND strategy_key=? ORDER BY id DESC", (row["account_id"], row["strategy_key"]))]}

    def get_plan(self, plan_id, account_id=None):
        _integer(plan_id, "Plan ID")
        with self._db() as db:
            account = self._account(db, account_id)
            row = db.execute("SELECT account_id FROM review_priority_plans WHERE id=?", (plan_id,)).fetchone()
            return self._get_plan(db, plan_id) if row and row[0] == account["id"] else None

    def get_reel_plan_context(self, plan_id, reel_id, account_id=None):
        _integer(reel_id, "Reel ID")
        plan = self.get_plan(plan_id, account_id)
        if plan is None:
            return None
        rows = plan["ranked_reels"]
        matched = next((item for item in rows + plan["repair_queue"] if item["reel_id"] == reel_id), None)
        if matched is None:
            return None
        index = next((i for i, item in enumerate(rows) if item["reel_id"] == reel_id), None)
        def adjacent(offset):
            i = index + offset if index is not None else -1
            return {key: rows[i][key] for key in ("reel_id", "rank", "question")} if index is not None and 0 <= i < len(rows) else None
        return {"plan_id": plan_id, "strategy_key": plan["strategy_key"], "strategy_version": plan["strategy_version"],
                "rank": matched["rank"], "entry": matched, "previous": adjacent(-1), "next": adjacent(1),
                "plan_url": f"#priorities/{plan_id}"}
