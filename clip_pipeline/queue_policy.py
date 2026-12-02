"""Offline, versioned automatic-stock policy and fixed-age queue model.

No credentials, network or constructor migrations. Read paths use SQLite mode=ro;
initialization and activation are explicit operator actions. All history is immutable.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

from .analytics_store import METRIC_DEFINITIONS
from .instagram_queue import CONFIRMED_RIGHTS, _clock, _file_hash, _json, _stamp
from .library import DEFAULT_DB, LibraryError

QUALITY_VERSION = "auto-quality-v1"
MODEL_VERSION = "queue-performance-v1"
PARAMETERS = {
    "quality_version": QUALITY_VERSION, "model_version": MODEL_VERSION,
    "target_cover": 10, "attempts_per_run": 10, "approvals_per_run": 5,
    "approvals_per_day": 10, "local_zone": "Asia/Kolkata", "lease_minutes": 90,
    "jit_minutes": 60, "baseline_plan_id": 1, "baseline": "max(0,100-2*(position-1))",
    "window_hours": [30, 42], "target_age_hours": 36, "pool_size": 60,
    "min_pool": 10, "min_sources": 2, "min_group": 3, "min_complement": 3,
    "effect": "5*n/(n+5)*clamp(log2((median_source+1)/(median_all+1)),-1,1)",
    "effect_limit": 5, "exploration_every": 5, "exploration_source_count_below": 3,
    "compatible_graph_versions": ["v27.0"],
    "metric": {"name": "views", "period": "lifetime", "unit": "count",
               "definition": METRIC_DEFINITIONS["views"][1]},
    "limitations": "Exploratory source associations; topic, speaker, duration and slot confound results. No view forecasts, causal claims, watch-time or follower-conversion weights.",
}
TABLES = {
    "automatic_policies": "id INTEGER PRIMARY KEY, version TEXT NOT NULL UNIQUE, digest TEXT NOT NULL UNIQUE, issue TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL",
    "automatic_runs": "id TEXT PRIMARY KEY, account_id TEXT NOT NULL, local_day TEXT NOT NULL, slot TEXT NOT NULL, policy_id INTEGER NOT NULL REFERENCES automatic_policies(id), roles_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(account_id,local_day,slot,policy_id)",
    "automatic_run_events": "id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES automatic_runs(id), state TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL",
    "automatic_revision_events": "id INTEGER PRIMARY KEY, reel_id INTEGER NOT NULL REFERENCES reels(id), previous_version_id INTEGER NOT NULL REFERENCES versions(id), version_id INTEGER NOT NULL REFERENCES versions(id), actor TEXT NOT NULL, state_digest TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL",
    "automatic_attempts": "id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES automatic_runs(id), reel_id INTEGER NOT NULL REFERENCES reels(id), created_at TEXT NOT NULL, UNIQUE(run_id,reel_id)",
    "automatic_preparations": "id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES automatic_runs(id), reel_id INTEGER NOT NULL REFERENCES reels(id), version_id INTEGER NOT NULL REFERENCES versions(id), digest TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(run_id,reel_id)",
    "automatic_evidence": "id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES automatic_runs(id), reel_id INTEGER NOT NULL REFERENCES reels(id), version_id INTEGER NOT NULL REFERENCES versions(id), digest TEXT NOT NULL UNIQUE, decision TEXT NOT NULL, review_event_id INTEGER REFERENCES reel_review_events(id), payload_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(run_id,reel_id)",
    "automatic_hold_events": "id INTEGER PRIMARY KEY, reel_id INTEGER NOT NULL REFERENCES reels(id), version_id INTEGER REFERENCES versions(id), action TEXT NOT NULL CHECK(action IN ('hold','resolve')), resolves_id INTEGER REFERENCES automatic_hold_events(id), actor TEXT NOT NULL, reason TEXT NOT NULL, evidence_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(resolves_id)",
    "queue_observations": "account_id TEXT NOT NULL, media_id TEXT NOT NULL, snapshot_id INTEGER NOT NULL REFERENCES reel_analytics_snapshots(id), payload_json TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(account_id,media_id)",
    "approved_queue_models": "id INTEGER PRIMARY KEY, account_id TEXT NOT NULL, digest TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(account_id,digest)",
    "approved_queue_plans": "id INTEGER PRIMARY KEY, account_id TEXT NOT NULL, policy_id INTEGER NOT NULL REFERENCES automatic_policies(id), model_id INTEGER NOT NULL REFERENCES approved_queue_models(id), previous_id INTEGER REFERENCES approved_queue_plans(id), change_type TEXT NOT NULL, digest TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(account_id,digest)",
    "queue_plan_activation_events": "id INTEGER PRIMARY KEY, account_id TEXT NOT NULL, previous_plan_id INTEGER, plan_id INTEGER NOT NULL REFERENCES approved_queue_plans(id), reason TEXT NOT NULL, created_at TEXT NOT NULL",
    "queue_evaluation_events": "id INTEGER PRIMARY KEY, account_id TEXT NOT NULL, local_day TEXT NOT NULL, cadence TEXT NOT NULL, model_id INTEGER NOT NULL REFERENCES approved_queue_models(id), plan_id INTEGER NOT NULL REFERENCES approved_queue_plans(id), payload_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(account_id,local_day,cadence)",
}


def digest(value):
    """Canonical semantic content; callers explicitly project out paths and clocks."""
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def control(db, account_id):
    if not exists(db, "automatic_control"):
        return None
    row = db.execute("SELECT * FROM automatic_control WHERE account_id=?", (str(account_id),)).fetchone()
    return dict(row) if row else None


def enabled(db, account_id):
    row = control(db, account_id)
    return bool(row and row["enabled"])


def holds(db, reel_id=None):
    if not exists(db, "automatic_hold_events"):
        # Read-only pre-activation view mirrors initialization without migrations.
        result=[]
        if exists(db,"reel_review_events"):
            for row in db.execute("SELECT e.* FROM reel_review_events e WHERE e.id=(SELECT MAX(id) FROM reel_review_events WHERE reel_id=e.reel_id) AND e.decision IN ('reviewed','blocked','archived') AND trim(e.note)!=''"):
                if reel_id is None or row["reel_id"]==reel_id:
                    result.append({"id":f"legacy-review:{row['id']}","reel_id":row["reel_id"],"version_id":row["version_id"],"action":"hold","actor":row["actor"],"reason":"Pre-policy review hold: "+row["note"],"evidence_json":_json({"review_event_id":row["id"],"category":"explicit_review"}),"created_at":row["reviewed_at"],"persisted":False})
        if exists(db,"review_priority_entries"):
            for row in db.execute("SELECT * FROM review_priority_entries WHERE plan_id=1 AND section='held'"):
                if reel_id is None or row["reel_id"]==reel_id:
                    result.append({"id":f"baseline:1:{row['reel_id']}","reel_id":row["reel_id"],"version_id":row["version_id"],"action":"hold","actor":"baseline-plan","reason":"Immutable baseline plan 1 repair hold: "+row["entry_json"],"evidence_json":_json({"baseline_plan_id":1}),"created_at":None,"persisted":False})
        return result
    sql = """SELECT h.* FROM automatic_hold_events h WHERE action='hold'
             AND NOT EXISTS(SELECT 1 FROM automatic_hold_events r WHERE r.resolves_id=h.id AND r.action='resolve')"""
    args = ()
    if reel_id is not None:
        sql += " AND h.reel_id=?"
        args = (reel_id,)
    return [dict(r) for r in db.execute(sql + " ORDER BY h.id", args)]


def rights(db, row):
    saved = db.execute("SELECT status,evidence FROM instagram_source_rights WHERE video_id=?", (row["video_id"],)).fetchone()
    raw = dict(saved) if saved else json.loads(row["recipe_json"]).get("rights", {})
    return raw if isinstance(raw, dict) else {}


def current_rows(db):
    return [dict(r) for r in db.execute("""SELECT r.*,x.id version_id,x.sha256,x.recipe_json,
        x.local_video_path,x.recipe_path,x.captions_path FROM reels r
        JOIN versions x ON x.id=(SELECT MAX(id) FROM versions WHERE reel_id=r.id) ORDER BY r.id""")]


def approval_account_matches(db, reel_id, account_id):
    """Automatic-origin approvals remain account-scoped even with policy disabled.

    A later explicit manual approval event (or a deliberate new approve_version
    timestamp) overrides the origin. Existing uncommitted manual/legacy approvals
    stay portable. Reserved user series additionally retain their exact account,
    job provenance, current approval, rights evidence and actual render binding.
    """
    # The publication service already calls this helper immediately before upload
    # and publish. Keep exact series provenance/rights/hash gates there as well as
    # at claim, without changing ordinary manual/automatic approval semantics.
    if exists(db, "instagram_series_entries"):
        from .instagram_queue import InstagramStore
        reader = InstagramStore.series_reader(db.execute("PRAGMA database_list").fetchone()[2])
        for entry in reader._series_entries(db):
            if entry["reel_id"] != reel_id or entry["job_id"] is None:
                continue
            if entry["account_id"] != str(account_id):
                return False
            job = db.execute("SELECT * FROM instagram_jobs WHERE id=?", (entry["job_id"],)).fetchone()
            settings = reader._settings(db)
            account = db.execute("SELECT username FROM instagram_accounts WHERE id=? AND connected=1", (str(account_id),)).fetchone()
            if (not job or entry["state"] != "reserved" or not account
                    or account[0] != settings["expected_username"] or str(settings["active_account_id"]) != str(account_id)
                    or settings["time_zone"] != entry["time_zone"] or entry["slot_time"] not in settings["slots"]
                    or any(entry[a] != job[b] for a,b in (("account_id","account_id"),("reel_id","reel_id"),("version_id","version_id"),("sha256","sha256"),("target_at","scheduled_at"),("local_date","local_date"),("slot_time","slot_time"),("time_zone","time_zone")))
                    or json.loads(job["metadata_json"]).get("selection") != reader._series_selection(entry)):
                return False
            row = next((r for r in current_rows(db) if r["id"] == reel_id), None)
            if not row or (row["version_id"],row["sha256"]) != (entry["version_id"],entry["sha256"]) or valid_render(db,row):
                return False
    if not exists(db, "automatic_evidence"):
        return True
    bound = db.execute("""SELECT r.account_id FROM automatic_evidence e
        JOIN automatic_runs r ON r.id=e.run_id JOIN reel_review_events v ON v.id=e.review_event_id
        JOIN instagram_version_approvals a ON a.reel_id=e.reel_id AND a.version_id=e.version_id AND a.sha256=v.sha256
        AND a.approved_at=v.reviewed_at WHERE e.reel_id=? AND e.decision='approve'
        AND v.id=(SELECT MAX(id) FROM reel_review_events WHERE reel_id=e.reel_id) ORDER BY e.id DESC LIMIT 1""", (reel_id,)).fetchone()
    return not bound or bound[0] == str(account_id)


def valid_render(db, row, approval=True):
    if row["status"] != "approved" and approval:
        return "Reel is no longer approved"
    if approval:
        a = db.execute("SELECT * FROM instagram_version_approvals WHERE reel_id=?", (row["id"],)).fetchone()
        if not a or (a["version_id"], a["sha256"]) != (row["version_id"], row["sha256"]):
            return "Current version lacks exact approval"
    permission = rights(db, row)
    if permission.get("status") not in CONFIRMED_RIGHTS or not isinstance(permission.get("evidence"),str) or not permission["evidence"].strip():
        return "Source permission or provenance missing"
    try:
        if _file_hash(row["local_video_path"]) != row["sha256"]:
            return "Actual render hash changed"
    except OSError:
        return "Actual render missing"
    return None


def ready_cover(db, account_id, now=None):
    current = _clock(now)
    rows = {r["id"]: r for r in current_rows(db)}
    jobs = [dict(j) for j in db.execute("SELECT * FROM instagram_jobs WHERE account_id=?", (str(account_id),))]
    used = {j["reel_id"] for j in jobs}
    account = db.execute("SELECT * FROM instagram_accounts WHERE id=? AND connected=1", (str(account_id),)).fetchone()
    settings = json.loads(db.execute("SELECT data_json FROM instagram_settings WHERE id=1").fetchone()[0])
    account_valid = bool(account and account["username"] == settings.get("expected_username") and str(settings.get("active_account_id")) == str(account_id))
    from .instagram_queue import InstagramStore
    reader = InstagramStore.series_reader(db.execute("PRAGMA database_list").fetchone()[2])
    commitments = reader._series_entries(db)
    locked = {e["reel_id"] for e in commitments if e["state"] != "cancelled"}
    unassigned = []
    for e in commitments:
        if e["account_id"] != str(account_id) or e["job_id"] is not None or e["state"] == "cancelled":
            continue
        reason = "Target elapsed; no catch-up" if _clock(e["target_at"]) <= current else reader._series_reason(db,e,settings,current)
        unassigned.append({"entry_id":e["id"],"reel_id":e["reel_id"],"target_at":e["target_at"],
                           "state":"missed" if _clock(e["target_at"]) <= current else "blocked" if reason else "pending", "ready":not reason,"reason":reason})
    unused, scheduled, invalid = [], [], []
    for row in rows.values():
        if account_valid and row["id"] not in locked and row["id"] not in used and approval_account_matches(db, row["id"], account_id) and not holds(db, row["id"]) and not valid_render(db, row):
            unused.append(row["id"])
    for job in jobs:
        if job["status"] != "scheduled" or json.loads(job["metadata_json"]).get("manual_test") or _clock(job["scheduled_at"]) <= current:
            continue
        row = rows.get(job["reel_id"])
        reason = "Account disconnected or changed" if not account_valid else "Missing current version" if not row else valid_render(db, row)
        if not reason and (job["version_id"], job["sha256"], job["local_video_path"]) != (row["version_id"], row["sha256"], row["local_video_path"]):
            reason = "Job/current render identity differs"
        if not reason and not approval_account_matches(db, row["id"], account_id):
            reason = "Automatic approval belongs to another account"
        if not reason and holds(db, row["id"]):
            reason = "Unresolved hold"
        if reason:
            invalid.append({"job_id": job["id"], "reason": reason})
        else:
            scheduled.append(job["id"])
    return {"target": PARAMETERS["target_cover"], "eligible_unused": len(unused), "eligible_unused_reel_ids": unused,
            "committed_unassigned": len(unassigned), "commitments": unassigned,
            "committed_ready": sum(e["ready"] for e in unassigned),
            "committed_blocked": sum(e["state"] == "blocked" for e in unassigned),
            "committed_missed": sum(e["state"] == "missed" for e in unassigned),
            "scheduled_valid": len(scheduled), "scheduled_valid_job_ids": scheduled, "scheduled_invalid": invalid,
            "total": len(unused) + len(scheduled), "shortfall": max(0, PARAMETERS["target_cover"] - len(unused) - len(scheduled))}


def baseline_provenance(db, candidate):
    if not exists(db, "review_priority_entries"):
        return {"status": "not_in_baseline", "baseline_plan_id": 1}
    saved = db.execute("SELECT * FROM review_priority_entries WHERE plan_id=1 AND section='ranked' AND reel_id=?", (candidate["id"],)).fetchone()
    if not saved:
        return {"status": "not_in_baseline", "baseline_plan_id": 1}
    result = {"baseline_plan_id": 1, "baseline_position": saved["position"], "baseline_version_id": saved["version_id"],
              "baseline_sha256": saved["render_sha256"], "current_version_id": candidate["version_id"], "current_sha256": candidate["sha256"]}
    if (saved["version_id"], saved["render_sha256"]) == (candidate["version_id"], candidate["sha256"]):
        return {**result, "status": "exact_baseline_version"}
    original = db.execute("SELECT * FROM versions WHERE id=? AND reel_id=? AND sha256=?", (saved["version_id"], candidate["id"], saved["render_sha256"])).fetchone()
    current = db.execute("SELECT * FROM versions WHERE id=? AND reel_id=?", (candidate["version_id"],candidate["id"])).fetchone()
    if not original or not current or not exists(db, "automatic_revision_events"):
        return {**result, "status": "baseline_version_mismatch", "reason": "No verified typography-only revision lineage"}
    chain, node = [], current
    while node and node["id"] != original["id"] and len(chain) < 100:
        event = db.execute("SELECT id,previous_version_id FROM automatic_revision_events WHERE version_id=? AND reel_id=?", (node["id"],candidate["id"])).fetchone()
        if not event or node["revision_of_id"] != event["previous_version_id"]:
            return {**result, "status": "baseline_version_mismatch", "reason": "Material/unknown revision cannot inherit saved editorial rationale"}
        chain.append(event["id"])
        node = db.execute("SELECT * FROM versions WHERE id=?", (event["previous_version_id"],)).fetchone()
    if not node or node["id"] != original["id"]:
        return {**result, "status": "baseline_version_mismatch", "reason": "Baseline parent not reached"}
    before, after = json.loads(original["recipe_json"]),json.loads(current["recipe_json"])
    fields=("source_url","start","end","question","crop","crop_schedule","speaker_name","credit","rights","source_sha256","subtitle_corrections")
    try:
        same = all(before.get(k)==after.get(k) for k in fields) and _file_hash(original["captions_path"])==_file_hash(current["captions_path"])
    except (OSError,TypeError):
        same = False
    return {**result, "status": "verified_typography_revision" if same else "baseline_version_mismatch", "revision_event_ids": chain,
            "reason": "Source/cut/question/captions/editorial inputs retained; readiness changed only" if same else "Baseline/current source/editorial/caption evidence differs"}


def baseline(db, candidates):
    relations = {r["id"]: baseline_provenance(db,r) for r in candidates}
    return sorted(candidates,key=lambda r:(0,relations[r["id"]]["baseline_position"],r["id"])
                  if relations[r["id"]]["status"] in {"exact_baseline_version","verified_typography_revision"}
                  else (1,-r["editorial_score"],r["id"]))


def cohort(db, account_id, now=None):
    """Choose one immutable actual 30–42h observation per finalized distinct post."""
    current, selected, rejected = _clock(now), [], []
    if not exists(db, "reel_analytics_snapshots"):
        return {"selected": [], "rejected": [], "source_counts": {}, "effects": {}, "comparable_posts": 0}
    frozen = {}
    if exists(db, "queue_observations"):
        frozen = {r["media_id"]: json.loads(r["payload_json"]) for r in db.execute("SELECT * FROM queue_observations WHERE account_id=?", (str(account_id),))}
    rows = db.execute("""SELECT s.*,r.video_id,m.value,m.availability,m.period,m.unit,m.definition
        FROM reel_analytics_snapshots s JOIN instagram_jobs j ON j.id=s.job_id AND j.account_id=s.account_id
        AND j.media_id=s.media_id AND j.status='published' JOIN reels r ON r.id=j.reel_id
        LEFT JOIN reel_analytics_metrics m ON m.snapshot_id=s.id AND m.name='views'
        WHERE s.account_id=? ORDER BY s.id""", (str(account_id),)).fetchall()
    grouped = {}
    for raw in rows:
        row = dict(raw)
        reason, age = None, None
        if row["graph_version"] not in PARAMETERS["compatible_graph_versions"]:
            reason = "incompatible/unverified provider version"
        elif row["age_basis"] != "meta_timestamp" or not row["media_timestamp"]:
            reason = "unverified publication basis"
        else:
            try:
                published = _clock(row["media_timestamp"])
                age = (_clock(row["fetched_at"]) - published).total_seconds() / 3600
                if (current - published).total_seconds() <= 42 * 3600:
                    reason = "publication not finalized beyond 42h"
                elif not 30 <= age <= 42:
                    reason = "outside actual 30–42h window"
            except LibraryError:
                reason = "invalid publication timestamp"
        value = row["value"]
        if reason is None and (row["availability"] != "available" or type(value) not in (float, int)
                               or not math.isfinite(value) or value < 0):
            reason = "views missing or invalid"
        if reason is None and (row["unit"], row["period"], row["definition"]) != ("count", "lifetime", METRIC_DEFINITIONS["views"][1]):
            reason = "incompatible metric definition/unit/period"
        observation = {"snapshot_id": row["id"], "media_id": row["media_id"], "job_id": row["job_id"],
                       "video_id": row["video_id"], "publication_time": row["media_timestamp"],
                       "fetched_at": row["fetched_at"], "graph_version": row["graph_version"], "age_hours": age, "views": value,
                       "availability": row["availability"], "unit": row["unit"], "period": row["period"], "definition": row["definition"]}
        if reason:
            rejected.append({**observation, "reason": reason})
        else:
            grouped.setdefault(row["media_id"], []).append(observation)
    confirmed_media = {r["media_id"] for r in rows}
    for media in sorted(set(grouped) | (set(frozen) & confirmed_media)):
        choices = grouped.get(media, [])
        chosen = frozen.get(media) or min(choices, key=lambda r: (abs(r["age_hours"] - 36), r["snapshot_id"]))
        selected.append(chosen)
        rejected.extend({**r, "reason": "one fixed-age representative per post"} for r in choices if r["snapshot_id"] != chosen["snapshot_id"])
    selected.sort(key=lambda r: (_clock(r["publication_time"]), r["media_id"]), reverse=True)
    rejected.extend({**r, "reason": "outside latest 60 finalized posts"} for r in selected[60:])
    selected = selected[:60]
    groups = {}
    for row in selected:
        groups.setdefault(str(row["video_id"]), []).append(row["views"])
    effects = {}
    overall = median([r["views"] for r in selected]) if selected else None
    for source, values in groups.items():
        n = len(values)
        effect = 0.0
        if len(selected) >= 10 and len(groups) >= 2 and n >= 3 and len(selected) - n >= 3:
            ratio = max(-1, min(1, math.log2((median(values) + 1) / (overall + 1))))
            effect = 5 * n / (n + 5) * ratio
        effects[source] = round(effect, 6)
    return {"selected": selected, "rejected": rejected, "comparable_posts": len(selected),
            "source_counts": {s: len(v) for s, v in groups.items()}, "effects": effects,
            "median_views": overall, "limits": PARAMETERS["limitations"]}


def neutral_model():
    return {"selected": [], "rejected": [], "source_counts": {}, "effects": {}, "comparable_posts": 0,
            "median_views": None, "limits": PARAMETERS["limitations"]}


def model_identity(model):
    return {"version": MODEL_VERSION, "parameters": PARAMETERS, "selected": model["selected"]}


def build_plan(db, store, account_id, model):
    rows = store._ranked(db, account_id, raw_editorial=True)
    candidates, excluded = [], []
    for row in rows:
        reasons = list(row["blockers"])
        reasons.extend(h["reason"] for h in holds(db, row["id"]))
        actual = valid_render(db, {**row, "recipe_json": db.execute("SELECT recipe_json FROM versions WHERE id=?", (row["version_id"],)).fetchone()[0]})
        if actual and actual not in reasons:
            reasons.append(actual)
        identity = {"reel_id": row["id"], "version_id": row["version_id"], "sha256": row["sha256"]}
        if reasons:
            excluded.append({**identity, "reasons": reasons})
        else:
            candidates.append(row)
    ordered = baseline(db, candidates)
    entries = []
    previous = control(db, account_id)
    previous_positions = {}
    if previous and previous["plan_id"]:
        saved = db.execute("SELECT payload_json FROM approved_queue_plans WHERE id=?", (previous["plan_id"],)).fetchone()
        if saved:
            previous_positions = {r["reel_id"]: i for i, r in enumerate(json.loads(saved[0])["entries"])}
    for pos, row in enumerate(ordered, 1):
        n = model["source_counts"].get(str(row["video_id"]), 0)
        effect = model["effects"].get(str(row["video_id"]), 0.0)
        points = max(0, 100 - 2 * (pos - 1))
        entries.append({"reel_id": row["id"], "version_id": row["version_id"], "sha256": row["sha256"],
                        "video_id": row["video_id"], "editorial_position": pos, "editorial_points": points,
                        "source_count": n, "source_effect": effect, "score": round(points + effect, 6),
                        "reason": "Immutable plan 1 eligible order, then editorial-only score; one bounded fixed-age source effect",
                        "exploration": False, "baseline_provenance": baseline_provenance(db,row)})
    entries.sort(key=lambda r: (-r["score"], previous_positions.get(r["reel_id"], r["editorial_position"]), r["reel_id"]))
    selected_jobs=[r[0] for r in db.execute("SELECT id FROM instagram_jobs WHERE account_id=? AND status!='cancelled' AND json_extract(metadata_json,'$.queue_policy.policy_version')=? ORDER BY id",(str(account_id),QUALITY_VERSION))]
    exploration_offset=len(selected_jobs)%5
    result = []
    while entries:
        if (exploration_offset + len(result) + 1) % 5 == 0:
            options = [r for r in entries if r["source_count"] < 3]
            chosen = min(options, key=lambda r: (r["editorial_position"], r["reel_id"])) if options else entries[0]
            if options:
                chosen = {**chosen, "exploration": True, "reason": "Fifth-position exploration: highest editorial undercovered source (n<3)"}
        else:
            chosen = entries[0]
        entries = [r for r in entries if r["reel_id"] != chosen["reel_id"]]
        result.append(chosen)
    return {"policy_version": QUALITY_VERSION, "model_version": MODEL_VERSION, "parameters": PARAMETERS,
            "baseline_plan_id": 1, "exploration_progress": {"selected_policy_job_ids":selected_jobs,"offset":exploration_offset},
            "entries": result, "excluded": sorted(excluded, key=lambda r: r["reel_id"]),
            "model_digest": digest(model_identity(model)), "limits": PARAMETERS["limitations"]}


def ranked_with_plan(db, account_id, rows):
    """A stale/missing identity falls back as a group to the editorial baseline."""
    ctl = control(db, account_id)
    saved = db.execute("SELECT * FROM approved_queue_plans WHERE id=?", (ctl["plan_id"],)).fetchone() if ctl and ctl["plan_id"] else None
    entries = json.loads(saved["payload_json"])["entries"] if saved else []
    by_id = {r["reel_id"]: r for r in entries}
    for row in rows:
        pending = holds(db, row["id"])
        if pending:
            row["eligible"] = False
            row["blockers"].extend("Explicit quality hold: " + h["reason"] for h in pending if "Explicit quality hold: " + h["reason"] not in row["blockers"])
        if row["eligible"]:
            raw_recipe = db.execute("SELECT recipe_json FROM versions WHERE id=?", (row["version_id"],)).fetchone()[0]
            reason = valid_render(db, {**row, "recipe_json": raw_recipe})
            if reason:
                row["eligible"] = False
                row["blockers"].append(reason)
    eligible = [r for r in rows if r["eligible"]]
    exact = bool(saved) and len(eligible) == len(entries) and all(r["id"] in by_id and (r["version_id"], r["sha256"]) == (by_id[r["id"]]["version_id"], by_id[r["id"]]["sha256"]) for r in eligible)
    positions = {r["reel_id"]: i for i, r in enumerate(entries)} if exact else {r["id"]: i for i, r in enumerate(baseline(db, eligible))}
    for row in rows:
        record = by_id.get(row["id"]) if exact else None
        row["performance_adjustment"] = record["source_effect"] if record else 0
        row["queue_policy"] = {"policy_version": QUALITY_VERSION, "model_version": MODEL_VERSION,
                               "plan_id": saved["id"] if exact else None, "model_id": saved["model_id"] if exact else None,
                               "entry": record, "fallback": not exact}
        if record:
            row["score"] = record["score"]
            row["reasons"] = [record["reason"], f"Editorial {record['editorial_points']:g}; fixed-age source effect {record['source_effect']:+g}; source n={record['source_count']}"]
        else:
            row["score"] = row["editorial_score"]
            row["reasons"].append("Current candidate identity changed: editorial fallback until readiness refresh")
    return sorted(rows, key=lambda r: (0, positions[r["id"]]) if r["id"] in positions else (1, -r["editorial_score"], r["id"]))


class QueuePolicyStore:
    def __init__(self, dbpath=DEFAULT_DB):
        self.dbpath = Path(dbpath).expanduser().resolve()
        if not self.dbpath.is_file():
            raise LibraryError("Existing catalogue required")

    @contextmanager
    def db(self, write=False):
        uri = self.dbpath.as_uri() + ("?mode=rw" if write else "?mode=ro")
        db = sqlite3.connect(uri, uri=True, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    def initialize(self, now=None):
        with self.db(write=True) as db:
            for table, columns in TABLES.items():
                # Some catalogues predate analytics schema; no observations exist until it does.
                db.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns})")
                for action in ("UPDATE", "DELETE"):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'Automatic policy history is append-only'); END")
            db.execute("""CREATE TABLE IF NOT EXISTS automatic_control(account_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
                policy_id INTEGER REFERENCES automatic_policies(id), plan_id INTEGER REFERENCES approved_queue_plans(id),
                updated_at TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS automatic_leases(account_id TEXT PRIMARY KEY,run_id TEXT NOT NULL,
                owner TEXT NOT NULL,expires_at TEXT NOT NULL,state TEXT NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO automatic_policies(version,digest,issue,payload_json,created_at) VALUES(?,?,?,?,?)",
                       (QUALITY_VERSION, digest(PARAMETERS), "https://github.com/dharmeshprataps/reel-studio/issues/29", _json(PARAMETERS), _stamp(now)))
            policy = db.execute("SELECT * FROM automatic_policies WHERE version=?", (QUALITY_VERSION,)).fetchone()
            if policy["digest"] != digest(PARAMETERS):
                raise LibraryError("Policy parameters changed without a new strategy version")
            # Preserve every existing explicit held review across render revisions.
            for row in db.execute("""SELECT e.* FROM reel_review_events e WHERE e.id=(SELECT MAX(id) FROM reel_review_events WHERE reel_id=e.reel_id)
                AND e.decision IN ('reviewed','blocked','archived') AND trim(e.note)!=''""").fetchall():
                reason = "Pre-policy review hold: " + row["note"]
                if not db.execute("SELECT 1 FROM automatic_hold_events WHERE reel_id=? AND (reason=? OR json_extract(evidence_json,'$.review_event_id')=?)", (row["reel_id"], reason, row["id"])).fetchone():
                    db.execute("INSERT INTO automatic_hold_events(reel_id,version_id,action,actor,reason,evidence_json,created_at) VALUES(?,?,'hold','legacy-import',?,?,?)",
                               (row["reel_id"], row["version_id"], reason, _json({"review_event_id": row["id"]}), _stamp(now)))
            if exists(db, "review_priority_entries"):
                for held in db.execute("SELECT * FROM review_priority_entries WHERE plan_id=1 AND section='held'").fetchall():
                    reason = "Immutable baseline plan 1 repair hold: " + held["entry_json"]
                    if not db.execute("SELECT 1 FROM automatic_hold_events WHERE reel_id=? AND reason=?", (held["reel_id"], reason)).fetchone():
                        db.execute("INSERT INTO automatic_hold_events(reel_id,version_id,action,actor,reason,evidence_json,created_at) VALUES(?,?,'hold','baseline-plan-import',?,?,?)",
                                   (held["reel_id"], held["version_id"], reason, _json({"baseline_plan_id": 1}), _stamp(now)))
            return policy["id"]

    def set_enabled(self, value, *, now=None):
        policy_id = self.initialize(now)
        with self.db(write=True) as db:
            account = str(json.loads(db.execute("SELECT data_json FROM instagram_settings WHERE id=1").fetchone()[0]).get("active_account_id") or "")
            if not account or not db.execute("SELECT 1 FROM instagram_accounts WHERE id=? AND connected=1", (account,)).fetchone():
                raise LibraryError("Active connected account required")
            db.execute("INSERT INTO automatic_control(account_id,enabled,policy_id,updated_at) VALUES(?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET enabled=excluded.enabled,policy_id=excluded.policy_id,updated_at=excluded.updated_at",
                       (account, int(value), policy_id, _stamp(now)))
        return self.status(now)

    def _store(self):
        # Avoid constructor writes on ALL read/dry-run paths.
        from .instagram_queue import InstagramStore
        store = object.__new__(InstagramStore)
        store.dbpath = self.dbpath
        return store

    def _account(self, db):
        return str(self._store()._settings(db).get("active_account_id") or "")

    def _rank(self, db, account_id, now=None, persist=False, frozen_model=None):
        model = frozen_model if frozen_model is not None else cohort(db, account_id, now)
        plan = build_plan(db, self._store(), account_id, model)
        model_digest, plan_digest = digest(model_identity(model)), digest(plan)
        if not persist:
            return {"model": model, "plan": plan, "model_digest": model_digest, "plan_digest": plan_digest, "dry_run": True}
        ctl = control(db, account_id)
        if not ctl:
            raise LibraryError("Initialize/enable policy before persisting ranking")
        policy = db.execute("SELECT * FROM automatic_policies WHERE id=?", (ctl["policy_id"],)).fetchone()
        if policy["digest"] != digest(PARAMETERS):
            raise LibraryError("Active policy/version mismatch")
        for row in model["selected"]:
            db.execute("INSERT OR IGNORE INTO queue_observations VALUES(?,?,?,?,?)", (account_id, row["media_id"], row["snapshot_id"], _json(row), _stamp(now)))
        db.execute("INSERT OR IGNORE INTO approved_queue_models(account_id,digest,payload_json,created_at) VALUES(?,?,?,?)", (account_id, model_digest, _json(model), _stamp(now)))
        model_id = db.execute("SELECT id FROM approved_queue_models WHERE account_id=? AND digest=?", (account_id, model_digest)).fetchone()[0]
        previous = db.execute("SELECT * FROM approved_queue_plans WHERE id=?", (ctl["plan_id"],)).fetchone() if ctl["plan_id"] else None
        kind = "initial"
        additional = [r["snapshot_id"] for r in model["selected"]]
        if previous:
            old_model = json.loads(db.execute("SELECT payload_json FROM approved_queue_models WHERE id=?", (previous["model_id"],)).fetchone()[0])
            old_ids = {r["snapshot_id"] for r in old_model["selected"]}
            additional = [r["snapshot_id"] for r in model["selected"] if r["snapshot_id"] not in old_ids]
            kind = "new_performance_evidence" if additional else "readiness_only"
        db.execute("INSERT OR IGNORE INTO approved_queue_plans(account_id,policy_id,model_id,previous_id,change_type,digest,payload_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                   (account_id, ctl["policy_id"], model_id, ctl["plan_id"], kind, plan_digest, _json({**plan, "additional_snapshot_ids": additional}), _stamp(now)))
        saved = db.execute("SELECT id FROM approved_queue_plans WHERE account_id=? AND digest=?", (account_id, plan_digest)).fetchone()[0]
        if saved != ctl["plan_id"]:
            db.execute("INSERT INTO queue_plan_activation_events(account_id,previous_plan_id,plan_id,reason,created_at) VALUES(?,?,?,?,?)",
                       (account_id, ctl["plan_id"], saved, kind, _stamp(now)))
        db.execute("UPDATE automatic_control SET plan_id=?,updated_at=? WHERE account_id=?", (saved, _stamp(now), account_id))
        return {"model_id": model_id, "plan_id": saved, "model": model, "plan": plan, "change_type": kind, "additional_snapshot_ids": additional, "dry_run": False}

    def rank(self, cadence="daily", *, dry_run=True, now=None, due_only=False):
        if cadence not in {"daily", "weekly", "readiness"}:
            raise LibraryError("Unknown cadence")
        current = _clock(now)
        local = current.astimezone(ZoneInfo("Asia/Kolkata"))
        if not dry_run and cadence in {"daily", "weekly"} and local.hour < 8:
            return {"due": False, "reason": "Scheduled morning evaluation is not due before08 India; use readiness for bootstrap"}
        if due_only:
            if local.hour < 8:
                return {"due": False}
            cadence = "weekly" if local.weekday() == 0 else "daily"
        with self.db(write=not dry_run) as db:
            account = self._account(db)
            if due_only and not enabled(db, account):
                return {"due": False, "enabled": False}
            if not dry_run and cadence != "readiness":
                prior = db.execute("SELECT * FROM queue_evaluation_events WHERE account_id=? AND local_day=? AND cadence IN ('daily','weekly')", (account, local.date().isoformat())).fetchone()
                if prior:
                    return {"due": False, "already_evaluated": True, "plan_id": prior["plan_id"], "model_id": prior["model_id"]}
            active_model = neutral_model() if cadence == "readiness" else None
            if cadence == "readiness":
                ctl = control(db, account)
                if ctl and ctl["plan_id"]:
                    raw = db.execute("SELECT m.payload_json FROM approved_queue_models m JOIN approved_queue_plans p ON p.model_id=m.id WHERE p.id=?", (ctl["plan_id"],)).fetchone()
                    active_model = json.loads(raw[0]) if raw else neutral_model()
            result = self._rank(db, account, now, persist=not dry_run, frozen_model=active_model)
            if not dry_run and cadence != "readiness":
                db.execute("INSERT INTO queue_evaluation_events(account_id,local_day,cadence,model_id,plan_id,payload_json,created_at) VALUES(?,?,?,?,?,?,?)",
                           (account, local.date().isoformat(), cadence, result["model_id"], result["plan_id"], _json({"rejected": result["model"]["rejected"], "audit": cadence == "weekly"}), _stamp(now)))
            return result

    def status(self, now=None):
        with self.db() as db:
            account = self._account(db)
            ctl = control(db, account)
            result = {"enabled": bool(ctl and ctl["enabled"]), "control": ctl, "parameters": PARAMETERS,
                      "ready_cover": ready_cover(db, account, now), "holds": holds(db),
                      "baseline_plan_id": 1, "history_route": "/api/instagram/automatic/history"}
            result["last_runs"] = []
            result["active_plan"] = None
            if ctl:
                result["last_runs"] = [dict(r) for r in db.execute("""SELECT r.*,(SELECT state FROM automatic_run_events e WHERE e.run_id=r.id ORDER BY id DESC LIMIT 1) state
                    FROM automatic_runs r WHERE account_id=? ORDER BY created_at DESC LIMIT 9""", (account,))]
                if ctl["plan_id"]:
                    row = db.execute("SELECT * FROM approved_queue_plans WHERE id=?", (ctl["plan_id"],)).fetchone()
                    result["active_plan"] = {**dict(row), "payload": json.loads(row["payload_json"])} if row else None
                    if row:
                        result["active_plan"].pop("payload_json")
                audit = db.execute("SELECT * FROM queue_evaluation_events WHERE account_id=? ORDER BY id DESC LIMIT 1", (account,)).fetchone()
                result["last_evaluation"] = dict(audit) if audit else None
                lease = db.execute("SELECT * FROM automatic_leases WHERE account_id=?", (account,)).fetchone()
                result["lease"] = dict(lease) if lease else None
            local = _clock(now).astimezone(ZoneInfo("Asia/Kolkata"))
            evaluated = result.get("last_evaluation")
            result["evaluation_due"] = bool(result["enabled"] and local.hour >= 8 and (not evaluated or evaluated["local_day"] != local.date().isoformat()))
            result["jobs_frozen"] = [dict(r) for r in db.execute("SELECT id,reel_id,status,scheduled_at,metadata_json FROM instagram_jobs WHERE account_id=? ORDER BY id DESC LIMIT 100", (account,))]
            result["jit_minutes"] = 60
            settings = self._store()._settings(db)
            zone = ZoneInfo(settings["time_zone"])
            current = _clock(now)
            local_now = current.astimezone(zone)
            future = []
            for offset in range(3):
                day = local_now.date() + timedelta(days=offset)
                for slot in settings["slots"]:
                    hour, minute = map(int, slot.split(":"))
                    point = datetime.combine(day, time(hour, minute), zone).astimezone(timezone.utc)
                    if point > current and point.astimezone(zone).strftime("%H:%M") == slot:
                        job = db.execute("SELECT id FROM instagram_jobs WHERE account_id=? AND scheduled_at=?", (account, _stamp(point))).fetchone()
                        future.append({"scheduled_at": _stamp(point), "local_date": day.isoformat(), "job_id": job[0] if job else None,
                                       "reservable_at": _stamp(point-timedelta(minutes=60))})
            result["next_slot"] = future[0] if future else None
            result["remaining_today_slots"] = sum(r["local_date"] == local_now.date().isoformat() for r in future)
            result["next_day_slots"] = sum(r["local_date"] == (local_now.date()+timedelta(days=1)).isoformat() for r in future)
            result["rankable_reel_ids"] = result["ready_cover"]["eligible_unused_reel_ids"]
            result["today_slots"] = [{"slot": slot, "state": next((r["state"] for r in result["last_runs"] if r["local_day"] == local.date().isoformat() and r["slot"] == slot), "not_recorded" if local.hour >= hour else "not_due")}
                                     for slot, hour in (("morning",8),("afternoon",14),("evening",20))]
            for run in result["last_runs"]:
                run["counters"] = {"attempts": db.execute("SELECT count(*) FROM automatic_attempts WHERE run_id=?", (run["id"],)).fetchone()[0],
                                   "prepared": db.execute("SELECT count(*) FROM automatic_preparations WHERE run_id=?", (run["id"],)).fetchone()[0]}
                for decision in ("approve", "hold"):
                    run["counters"][decision] = db.execute("SELECT count(*) FROM automatic_evidence WHERE run_id=? AND decision=?", (run["id"],decision)).fetchone()[0]
            return result

    def history(self):
        with self.db() as db:
            return {table: [dict(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT 100")]
                    if exists(db, table) else [] for table in TABLES}
