#!/usr/bin/env python3
"""Import or read frozen review orders; never approve, schedule or publish."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clip_pipeline.library import LibraryError
from clip_pipeline.review_priorities import ReviewPriorityStore


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data/reel-library.sqlite3"))
    parser.add_argument("--account-id")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    command = commands.add_parser("import")
    command.add_argument("path", help="Explicit strategy/evidence/order JSON artifact")
    command = commands.add_parser("show")
    command.add_argument("plan_id", type=int)
    command = commands.add_parser("context")
    command.add_argument("plan_id", type=int)
    command.add_argument("reel_id", type=int)
    args = parser.parse_args(argv)
    try:
        store = ReviewPriorityStore(args.db)
        if args.command == "import":
            path = Path(args.path).expanduser()
            if path.stat().st_size > 8 * 1024 * 1024:
                raise LibraryError("Review plan JSON exceeds 8 MiB")
            payload = json.loads(path.read_text())
            if args.account_id is not None and str(payload.get("account_id")) != args.account_id:
                raise LibraryError("The imported review plan belongs to another account")
            result = store.import_plan(payload)
        elif args.command == "list":
            result = {"plans": store.list_plans(args.account_id)}
        elif args.command == "show":
            result = store.get_plan(args.plan_id, args.account_id)
        else:
            if store.get_plan(args.plan_id, args.account_id) is None:
                raise LibraryError("Plan not found for this account")
            result = store.get_reel_plan_context(args.plan_id, args.reel_id, args.account_id)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return 0
    except LibraryError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error):
        print("Review priorities could not read or validate the local plan and catalogue", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
