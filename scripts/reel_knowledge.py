#!/usr/bin/env python3
"""Manage local insight/research relations in the existing Reel catalogue."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clip_pipeline.knowledge_store import KnowledgeStore, STATUSES
from clip_pipeline.library import LibraryError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data/reel-library.sqlite3"))
    parser.add_argument("--workspace-root", default=str(ROOT))
    parser.add_argument("--account-id")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "sync-workspace", "sources", "reports", "recommendations"):
        commands.add_parser(name)
    for name in ("recommendation", "reel", "report"):
        command = commands.add_parser(name)
        command.add_argument("id", type=str if name == "recommendation" else int)
    status = commands.add_parser("set-status", help="Record knowledge-task state only; never approves or publishes a Reel")
    status.add_argument("id")
    status.add_argument("status", choices=sorted(STATUSES))
    status.add_argument("--note", required=True)
    status.add_argument("--actor", choices=("user", "assistant"), default="user")
    args = parser.parse_args(argv)
    try:
        store = KnowledgeStore(args.db, workspace_root=args.workspace_root)
        if args.command == "sync-workspace":
            result = store.sync_workspace(account_id=args.account_id)
        elif args.command == "status":
            result = store.summary(args.account_id)
        elif args.command in {"sources", "reports", "recommendations"}:
            result = getattr(store, "list_" + args.command)(account_id=args.account_id)
        elif args.command == "set-status":
            result = store.set_recommendation_status(args.id, args.status, note=args.note, actor=args.actor, account_id=args.account_id)
        else:
            result = getattr(store, {"recommendation": "get_recommendation", "report": "get_report", "reel": "get_reel_knowledge"}[args.command])(args.id, account_id=args.account_id)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return 0
    except LibraryError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
        print("Knowledge could not read or register the local project evidence; check the catalogue and artifact records", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
