#!/usr/bin/env python3
"""Read cached Reel analytics or explicitly synchronize read-only Meta insights."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clip_pipeline.analytics_report import build_report, write_report
from clip_pipeline.analytics_service import AnalyticsService
from clip_pipeline.analytics_store import AnalyticsStore
from clip_pipeline.library import LibraryError


def register_generated_report(store, report, paths):
    """Link standard project reports without scanning an external export folder."""
    path = Path(paths["report.md"]).resolve()
    report_root = (ROOT / "subprojects/analytics-insights/reports").resolve()
    if not path.is_relative_to(report_root):
        return {"registered": False, "reason": "Export is outside the project's analytics report directory"}
    account = report.get("account")
    if not account:
        return {"registered": False, "reason": "There is no account to associate with this report"}
    from clip_pipeline.knowledge_store import KnowledgeStore

    knowledge = KnowledgeStore(store.dbpath, workspace_root=ROOT)
    registered = knowledge.register_report(path, kind="analytics", account_id=account["id"],
        metadata={"as_of": report["as_of"], "summary": report["summary"],
                  "metric_reference": report["metric_reference"]},
        snapshot_ids=[s["id"] for s in report["history"]],
        reel_links=[{key: r[key] for key in ("reel_id", "version_id", "job_id")}
                    for r in report["reels"]])
    return {"registered": True, "report": registered}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data/reel-library.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="Offline cache and freshness status")
    status.add_argument("--json", action="store_true")
    sync = commands.add_parser("sync", help="Explicit read-only Meta fetch using existing Keychain grant")
    sync.add_argument("--force", action="store_true", help="Bypass the six-hour recent-attempt cache")
    sync.add_argument("--limit", type=int, default=200)
    sync.add_argument("--ttl-hours", type=float, default=6)
    sync.add_argument("--json", action="store_true")
    sync.add_argument("--media-only", action="store_true", help="Skip account-profile collection")
    profile = commands.add_parser("profile-status", help="Offline cached account-profile history")
    profile.add_argument("--json", action="store_true")
    profile_sync = commands.add_parser("profile-sync", help="Explicit read-only account-profile collection")
    profile_sync.add_argument("--force", action="store_true")
    profile_sync.add_argument("--ttl-hours", type=float, default=6)
    profile_sync.add_argument("--json", action="store_true")
    for name in ("report", "analyze", "export"):
        command = commands.add_parser(name, help="Write offline Markdown, JSON and CSV evidence bundle")
        command.add_argument("--output-dir", help="A new directory; existing reports are never overwritten")
    args = parser.parse_args(argv)
    try:
        store = AnalyticsStore(args.db)
        if args.command in {"profile-status", "profile-sync"}:
            from clip_pipeline.account_analytics import AccountAnalyticsService, AccountAnalyticsStore
            profile_store = AccountAnalyticsStore(analytics_store=store)
            result = profile_store.status() if args.command == "profile-status" else AccountAnalyticsService(store=profile_store).sync(force=args.force, ttl_hours=args.ttl_hours)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2 if result.get("status") == "error" else 0
        if args.command == "sync":
            result = AnalyticsService(store=store).sync(force=args.force, limit=args.limit, ttl_hours=args.ttl_hours, include_account=not args.media_only)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2 if result["status"] == "error" else 0
        if args.command == "status":
            result = AnalyticsService(store=store).status()
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                account = result["account"] or {}
                print(f"Offline analytics for @{account.get('username', 'not connected')} as of {result['as_of']}")
                for key, value in result["summary"].items():
                    if key != "totals_last_known":
                        print(f"{key}: {value}")
                for limitation in result["limitations"]:
                    print("- " + limitation)
            return 0
        report = build_report(store)
        result = write_report(report, args.output_dir)
        result["catalogue"] = register_generated_report(store, report, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except LibraryError as exc:
        # Only our local, fixed validation messages reach this boundary.
        print(str(exc), file=sys.stderr)
        return 2
    except (sqlite3.Error, OSError, ValueError, TypeError):
        print("Analytics could not read or write the local evidence store; check the catalogue and output directory", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
