#!/usr/bin/env python3
"""Inspect daily Reel review progress or save one attributed review decision.

This local helper does not inspect media, contact Meta, publish, or change the
posting schedule. Review the actual current render before saving a decision.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clip_pipeline.instagram_queue import InstagramStore
from clip_pipeline.library import LibraryError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data/reel-library.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="Show today's five-Reel goal and draft candidates")
    status.add_argument("--date", help="India calendar date, YYYY-MM-DD; defaults to today")
    decide = commands.add_parser("decide", help="Record a decision after inspecting the exact render")
    decide.add_argument("reel_id", type=int)
    decide.add_argument("--version-id", required=True, type=int)
    decide.add_argument("--decision", required=True, choices=["reviewed", "approved", "blocked", "archived"])
    decide.add_argument("--actor", choices=["assistant", "user"], default="assistant")
    decide.add_argument("--note", required=True, help="What was inspected, findings, and remaining limitations")
    args = parser.parse_args(argv)
    try:
        store = InstagramStore(args.db)
        if args.command == "status":
            result = store.daily_review_status(args.date)
        else:
            decision = store.review_reel(args.reel_id, args.decision, actor=args.actor,
                version_id=args.version_id, note=args.note, enforce_daily_quota=args.actor == "assistant")
            result = {"reel_id": args.reel_id, "decision": args.decision, "skipped": decision["skipped"],
                "reason": decision["reason"], "review_event": decision["review_event"],
                "progress": store.daily_review_status()}
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except LibraryError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
