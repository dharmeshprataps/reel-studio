"""Offline evidence reports. No provider client, credentials, or network code."""
from __future__ import annotations

import csv
import json
import math
import statistics
from datetime import timezone
from pathlib import Path

from .analytics_store import AnalyticsStore, METRICS, METRIC_DEFINITIONS, stamp, utc
from .library import LibraryError


ROOT = Path(__file__).resolve().parents[1]
REPORT_ROOT = ROOT / "subprojects/analytics-insights/reports"
DOCUMENTATION_URL = "https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media/insights"
ACTION_METRICS = ("likes", "comments", "saved", "shares")


def _hours(later, earlier):
    return round((utc(later) - utc(earlier)).total_seconds() / 3600, 3) if earlier else None


def _metric_view(snapshots, name, now, ttl_hours):
    attempted = next((s for s in reversed(snapshots) if name in s["metrics"]), None)
    good = next((s for s in reversed(snapshots) if s["metrics"].get(name, {}).get("availability") == "available"), None)
    last = attempted["metrics"][name] if attempted else {}
    age = _hours(now, good["fetched_at"]) if good else None
    publication = next((s for s in reversed(snapshots) if s["age_basis"] == "meta_timestamp" and s["media_timestamp"]), None)
    publication = publication or (good if good and good["media_timestamp"] else None)
    unit, definition = METRIC_DEFINITIONS[name]
    if good:
        unit = good["metrics"][name]["unit"]
        definition = good["metrics"][name]["definition"]
    value = good["metrics"][name]["value"] if good else None
    if value is not None and unit == "count" and float(value).is_integer():
        value = int(value)
    return {"value": value, "unit": unit, "definition": definition, "period": "lifetime",
        "value_fetched_at": good["fetched_at"] if good else None,
        "value_snapshot_id": good["id"] if good else None,
        "value_age_hours": age, "stale": age is None or age < 0 or age >= ttl_hours,
        "observation_post_age_hours": _hours(good["fetched_at"], publication["media_timestamp"]) if good and publication else None,
        "observation_age_basis": publication["age_basis"] if publication else "unknown",
        "last_attempt_at": attempted["fetched_at"] if attempted else None,
        "last_attempt_availability": last.get("availability", "never_fetched"),
        "last_attempt_error_code": last.get("error_code"),
        "cached_after_unavailable": bool(good and attempted and good["id"] != attempted["id"]),
        "provenance": good["provenance"] if good else None}


def _engagement(snapshots):
    """Require an actual single observation of all numerator/denominator parts."""
    for snapshot in reversed(snapshots):
        values = snapshot["metrics"]
        if not all(values.get(n, {}).get("availability") == "available" for n in (*ACTION_METRICS, "reach")):
            continue
        numerator = sum(values[n]["value"] for n in ACTION_METRICS)
        denominator = values["reach"]["value"]
        return {"value_percent": round(100 * numerator / denominator, 3) if denominator > 0 else None,
            "numerator": numerator, "numerator_definition": "likes + comments + saved + shares",
            "denominator": denominator, "denominator_definition": "reach (unique accounts, estimated by Meta)",
            "fetched_at": snapshot["fetched_at"], "snapshot_id": snapshot["id"],
            "note": "Actions per reached account, not a unique-person engagement probability; repeated actions can exceed 100%."}
    return {"value_percent": None, "numerator": None, "denominator": None,
        "numerator_definition": "likes + comments + saved + shares", "denominator_definition": "reach",
        "fetched_at": None, "snapshot_id": None,
        "note": "Unavailable: all four actions and reach must be numeric in the same snapshot. Missing does not mean zero."}


def _comparative_snapshot(snapshots):
    candidates = []
    for snapshot in snapshots:
        if snapshot["age_basis"] != "meta_timestamp" or not snapshot["media_timestamp"]:
            continue
        age = _hours(snapshot["fetched_at"], snapshot["media_timestamp"])
        if 30 <= age <= 42 and snapshot["metrics"].get("views", {}).get("availability") == "available":
            candidates.append((abs(age - 36), snapshot["id"], snapshot, age))
    if not candidates:
        return None
    _, _, chosen, age = min(candidates, key=lambda c: (c[0], c[1]))
    return {"snapshot_id": chosen["id"], "age_hours": age, "fetched_at": chosen["fetched_at"],
        "views": chosen["metrics"]["views"]["value"], "window": "30–42 hours after Meta publication timestamp (36h ±6h)"}


def build_report(store, *, now=None, ttl_hours=6):
    if not isinstance(store, AnalyticsStore):
        store = AnalyticsStore(store)
    if type(ttl_hours) not in (int, float) or not math.isfinite(ttl_hours) or ttl_hours < 0:
        raise LibraryError("Analytics cache TTL must be a finite nonnegative number")
    now = utc(now)
    account = store.account()
    jobs = store.published_jobs(limit=200)
    snapshots = store.snapshots()
    by_media = {}
    for snapshot in snapshots:
        by_media.setdefault(snapshot["media_id"], []).append(snapshot)
    reels = []
    seen = set()
    for job in jobs:
        if job["media_id"] in seen:
            continue
        seen.add(job["media_id"])
        history = by_media.get(job["media_id"], [])
        latest = history[-1] if history else None
        publication = next((s for s in reversed(history) if s["media_timestamp"] and s["age_basis"] == "meta_timestamp"), None)
        estimate = next((s for s in reversed(history) if s["media_timestamp"]), None)
        age_source = publication or estimate
        age = _hours(now, age_source["media_timestamp"]) if age_source else None
        metrics = {name: _metric_view(history, name, now, ttl_hours) for name in METRICS}
        reels.append({**job, "snapshot_count": len(history),
            "latest_attempt_at": latest["fetched_at"] if latest else None,
            "latest_attempt_status": latest["status"] if latest else "never_fetched",
            "published_at": age_source["media_timestamp"] if age_source else None,
            "publication_age_basis": age_source["age_basis"] if age_source else "unknown",
            "publication_age_hours": age,
            "exposure_cohort": "unknown" if age is None or age < 0 else "fresh_under_36h" if age < 36 else "at_least_36h",
            "metrics": metrics, "engagement": _engagement(history),
            "age_aligned_36h": _comparative_snapshot(history)})
    # Sum ONE last-known lifetime value per media, never historical observations.
    totals = {name: {"value": sum(r["metrics"][name]["value"] for r in reels if r["metrics"][name]["value"] is not None),
        "posts_with_value": sum(r["metrics"][name]["value"] is not None for r in reels),
        "posts_missing": sum(r["metrics"][name]["value"] is None for r in reels),
        "stale_values": sum(r["metrics"][name]["value"] is not None and r["metrics"][name]["stale"] for r in reels),
        "unit": METRIC_DEFINITIONS[name][0],
        "aggregation": "sum_of_per_media_reach_not_unique_account_reach" if name == "reach" else "sum_of_one_last_known_lifetime_value_per_media"} for name in METRICS if name != "ig_reels_avg_watch_time"}
    for metric in totals.values():
        if not metric["posts_with_value"]:
            metric["value"] = None
    total_posts = store.published_count()
    summary = {"published_posts_total": total_posts, "posts_in_scope": len(reels),
        "posts_outside_scope": max(0, total_posts - len(jobs)), "scope_limit": 200,
        "historical_snapshots": len(snapshots),
        "posts_without_views": sum(r["metrics"]["views"]["value"] is None for r in reels),
        "posts_with_stale_views": sum(r["metrics"]["views"]["value"] is not None and r["metrics"]["views"]["stale"] for r in reels),
        "posts_with_fresh_views": sum(r["metrics"]["views"]["value"] is not None and not r["metrics"]["views"]["stale"] and not r["metrics"]["views"]["cached_after_unavailable"] for r in reels),
        "posts_using_cached_views_after_unavailable": sum(r["metrics"]["views"]["cached_after_unavailable"] for r in reels),
        "latest_attempts_failed": sum(r["latest_attempt_status"] == "error" for r in reels),
        "latest_attempts_partial": sum(r["latest_attempt_status"] == "partial" for r in reels),
        "age_aligned_36h_posts": sum(r["age_aligned_36h"] is not None for r in reels),
        "ttl_hours": ttl_hours, "totals_last_known": totals}
    available = [r for r in reels if r["metrics"]["views"]["value"] is not None]
    # Latest counts are cases to inspect, not an exposure-controlled ranking.
    ranked = sorted(available, key=lambda r: (-r["metrics"]["views"]["value"], r["job_id"]))
    cases = [{"job_id": r["job_id"], "reel_id": r["reel_id"], "question": r["question"], "permalink": r["permalink"],
        "views": r["metrics"]["views"]["value"], "views_fetched_at": r["metrics"]["views"]["value_fetched_at"],
        "views_stale": r["metrics"]["views"]["stale"],
        "views_observation_age_hours": r["metrics"]["views"]["observation_post_age_hours"],
        "views_observation_age_basis": r["metrics"]["views"]["observation_age_basis"],
        "current_post_age_hours": r["publication_age_hours"],
        "publication_age_basis": r["publication_age_basis"],
        "interpretation": "Exploratory case; unequal time online and other differences prevent a fair winner claim."} for r in ranked]
    observations = [{"statement": f"The local cache contains {len(reels)} published media with {len(snapshots)} historical observations.", "evidence": {"job_ids": [r["job_id"] for r in reels]}},
        {"statement": f"Views are unavailable for {summary['posts_without_views']} posts; {summary['posts_with_stale_views']} posts have an older last-known views value.", "evidence": {"ttl_hours": ttl_hours}}]
    if available:
        observations.append({"statement": f"Median last-known views among the {len(available)} posts with a value is {statistics.median(r['metrics']['views']['value'] for r in available):g}.",
            "evidence": {"job_ids": [r["job_id"] for r in available], "warning": "Descriptive, exposure ages and fetch times can differ."}})
    limitations = ["This is an observational cache, not a causal experiment or prediction of virality.",
        "Metrics can lag up to 48 hours. Empty, unsupported, failed and never-fetched metrics are not zero.",
        "Totals use one last-known lifetime value per media; they can mix fetch times. Historical snapshots are never added together.",
        "Summed media reach can count the same account on several Reels; it is not unique account-level reach.",
        "Watch-time units have not been verified in the current reference. Values stay in provider units; no completion rate is inferred.",
        "Publication age from job updated_at is an estimate. Only Meta publication timestamps qualify for the 36h ±6h comparison.",
        "Latest views ordering is for case inspection; compare the same age window before making performance claims."]
    if len(reels) < 5:
        limitations.insert(0, f"Only {len(reels)} published posts are in scope (fewer than 5). Evidence is too small for stable conclusions; do not change editorial ranking from this sample.")
    if summary["age_aligned_36h_posts"] < 5:
        limitations.append("Fewer than 5 posts have a captured views observation in the 30–42h window; age-aligned conclusions are not supported yet.")
    if total_posts > 200:
        limitations.append("This report is bounded to the newest 200 published jobs. Remaining posts are outside its totals and comparisons.")
    return {"schema_version": 1, "as_of": stamp(now), "mode": "offline", "account": account,
        "summary": summary, "reels": reels, "ranked_cases": cases, "observations": observations,
        "hypotheses": [{"hypothesis": "A clearer, self-contained question may improve views or actions at a comparable publication age.",
            "basis": "Unproven editorial hypothesis, not inferred causally from this small sample.",
            "test": "Predeclare the question feature and compare repeated posts at 36h ±6h, balancing source, topic, duration and slot; keep observations and decisions in the local experiment log."}],
        "recommendations": [{"action": "Collect age-aligned observations before altering selection or posting rules.",
            "reason": "Different exposure ages and small samples make raw lifetime totals incomparable.", "automatic_change": False}],
        "limitations": limitations, "runs": store.runs(),
        "metric_reference": {"url": DOCUMENTATION_URL, "verified_on": "2026-11-27", "graph_version": "v27.0", "period": "lifetime"},
        "history": snapshots}


def _cell(value):
    if value is None:
        return "unavailable"
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def render_markdown(report):
    summary = report["summary"]
    account = report["account"] or {}
    lines = ["# Reel Studio analytics", "", f"Account: @{account.get('username', 'not connected')}. Offline report generated {report['as_of']}.", "",
        "## Evidence limits", "", *["- " + s for s in report["limitations"]], "",
        "## Cache status", "", "| Measure | Count |", "| --- | ---: |"]
    for key in ("published_posts_total", "posts_in_scope", "historical_snapshots", "posts_without_views", "posts_with_fresh_views", "posts_with_stale_views", "posts_using_cached_views_after_unavailable", "latest_attempts_failed", "latest_attempts_partial", "age_aligned_36h_posts"):
        lines.append(f"| {key.replace('_', ' ')} | {summary[key]} |")
    lines += ["", "## Last-known Reel metrics", "", "Missing is shown explicitly; a numeric zero means the provider actually returned zero. Watch time retains unverified provider units.", "",
        "| Job / Reel | Question | Views | Reach | Likes | Comments | Saves | Shares | Avg watch | Total watch | Views as of | Latest attempt | Post age when views measured |", "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |"]
    for r in report["reels"]:
        m = r["metrics"]
        values = [_cell(m[n]["value"]) for n in ("views", "reach", "likes", "comments", "saved", "shares", "ig_reels_avg_watch_time", "ig_reels_video_view_total_time")]
        observation_age = m["views"]["observation_post_age_hours"]
        age = f"{observation_age}h ({m['views']['observation_age_basis']})" if observation_age is not None else "unknown"
        lines.append("| " + " | ".join([f"{r['job_id']} / {r['reel_id']}", _cell(r["question"]), *values,
            _cell(m["views"]["value_fetched_at"]) + (" (stale)" if m["views"]["stale"] else ""),
            _cell(r["latest_attempt_status"]) + " / " + _cell(r["latest_attempt_at"]), _cell(age)]) + " |")
    lines += ["", "## Engagement calculation", "", "Actions / reach = (likes + comments + saves + shares) / reach × 100, from a single snapshot. This counts actions per reached account, not unique engaged people. Missing ingredients or zero reach produce an unavailable rate.", "",
        "| Job | Actions | Reach | Actions / reach | Snapshot as of |", "| --- | ---: | ---: | ---: | --- |"]
    for r in report["reels"]:
        e = r["engagement"]
        lines.append(f"| {r['job_id']} | {_cell(e['numerator'])} | {_cell(e['denominator'])} | {_cell(e['value_percent'])}" + ("%" if e["value_percent"] is not None else "") + f" | {_cell(e['fetched_at'])} |")
    lines += ["", "## Observations", "", *["- " + o["statement"] for o in report["observations"]], "", "## Cases to inspect", "", "Ordered by last-known views. Their time online and cache age can differ; these are not controlled winners.", ""]
    for case in report["ranked_cases"][:10]:
        lines.append(f"- Job {case['job_id']}, Reel {case['reel_id']}: {_cell(case['question'])} — {case['views']} views, fetched {case['views_fetched_at']}, post age when measured {_cell(case['views_observation_age_hours'])}h ({case['views_observation_age_basis']}); current post age {_cell(case['current_post_age_hours'])}h. {case['permalink'] or ''}")
    lines += ["", "## Hypotheses to test", "", *["- " + h["hypothesis"] + " " + h["test"] for h in report["hypotheses"]], "", "## Recommendations", "", *["- " + r["action"] + " " + r["reason"] for r in report["recommendations"]], "",
        f"Metric reference: [Meta media insights]({DOCUMENTATION_URL}), checked 2026-11-27. `report.json` contains per-metric definitions, units, latest attempt availability, successful-value timestamps, historical snapshots, and safe run history.", ""]
    return "\n".join(lines)


def _csv_safe(value):
    # Keep a question/caption from becoming a spreadsheet formula on opening.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def write_report(report, output_dir=None):
    if output_dir is None:
        base = REPORT_ROOT / utc(report["as_of"]).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = base
        suffix = 1
        while destination.exists():
            destination = Path(str(base) + f"-{suffix}")
            suffix += 1
    else:
        destination = Path(output_dir).expanduser().resolve()
    try:
        destination.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise LibraryError("Analytics output directory already exists; choose a new directory") from None
    (destination / "report.md").write_text(render_markdown(report), encoding="utf-8")
    (destination / "report.json").write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    fields = ["job_id", "reel_id", "media_id", "question", "speaker", "source_title", "source_url", "duration_seconds", "permalink", "published_at", "publication_age_basis", "publication_age_hours", "latest_attempt_at", "latest_attempt_status"]
    fields += [field for name in METRICS for field in (name, name + "_as_of", name + "_availability", name + "_stale", name + "_post_age_hours", name + "_post_age_basis")]
    fields += ["engagement_percent", "engagement_numerator", "engagement_denominator", "engagement_as_of"]
    with (destination / "reels.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for reel in report["reels"]:
            row = {k: reel.get(k) for k in fields}
            for name, metric in reel["metrics"].items():
                row.update({name: metric["value"], name + "_as_of": metric["value_fetched_at"], name + "_availability": metric["last_attempt_availability"], name + "_stale": metric["stale"], name + "_post_age_hours": metric["observation_post_age_hours"], name + "_post_age_basis": metric["observation_age_basis"]})
            row.update({"engagement_percent": reel["engagement"]["value_percent"], "engagement_numerator": reel["engagement"]["numerator"], "engagement_denominator": reel["engagement"]["denominator"], "engagement_as_of": reel["engagement"]["fetched_at"]})
            writer.writerow({key: _csv_safe(value) for key, value in row.items()})
    historical_fields = ["snapshot_id", "account_id", "job_id", "reel_id", "media_id", "fetched_at", "provenance", "graph_version", "media_timestamp", "age_basis", "name", "value", "availability", "period", "unit", "definition", "error_code"]
    with (destination / "metrics.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=historical_fields)
        writer.writeheader()
        for snapshot in report["history"]:
            for name, metric in snapshot["metrics"].items():
                row = {key: snapshot.get(key) for key in historical_fields}
                row.update({"snapshot_id": snapshot["id"], "name": name, **metric})
                writer.writerow({key: _csv_safe(value) for key, value in row.items()})
    return {"output_dir": str(destination), **{name: str(destination / name) for name in ("report.md", "report.json", "reels.csv", "metrics.csv")}}
