#!/usr/bin/env python3
"""Manage fenced development-agent work, separate from the live Reel database."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clip_pipeline.development_queue import DevelopmentQueue, DevelopmentQueueError


def _read(path):
    source = Path(path).expanduser()
    if source.stat().st_size > 128 * 1024:
        raise DevelopmentQueueError("Input JSON exceeds 128 KiB")
    return json.loads(source.read_text())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data/development/queue.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("status")
    commands.add_parser("list")
    p = commands.add_parser("upsert"); p.add_argument("path")
    p = commands.add_parser("show"); p.add_argument("ticket_key")
    p = commands.add_parser("claim")
    p.add_argument("ticket_key"); p.add_argument("--stage", choices=["research", "implementation", "review"], required=True)
    p.add_argument("--agent-id", required=True); p.add_argument("--input-revision"); p.add_argument("--lease-seconds", type=int, default=3600)
    for name in ("bind", "complete", "block", "uncertain", "reconcile"):
        p = commands.add_parser(name)
        p.add_argument("run_id"); p.add_argument("--token", required=True, help="Local run fencing nonce; not an account credential")
        if name == "bind":
            p.add_argument("--thread-id", required=True); p.add_argument("--host-id", default="local")
        elif name == "complete":
            p.add_argument("--result", required=True, help="Result JSON file")
        elif name == "reconcile":
            p.add_argument("--decision", required=True, choices=["running", "retry", "blocked"])
            p.add_argument("--reason", required=True); p.add_argument("--thread-id"); p.add_argument("--host-id", default="local")
        else:
            p.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    try:
        store = DevelopmentQueue(args.db)
        if args.command in {"init", "status"}: result = store.status()
        elif args.command == "list": result = {"tickets": store.list_tickets()}
        elif args.command == "show": result = store.get_ticket(args.ticket_key)
        elif args.command == "upsert": result = store.upsert_ticket(_read(args.path))
        elif args.command == "claim": result = store.claim(args.ticket_key, args.stage, args.agent_id, args.input_revision, args.lease_seconds)
        elif args.command == "bind": result = store.bind(args.run_id, args.token, args.thread_id, args.host_id)
        elif args.command == "complete": result = store.complete(args.run_id, args.token, _read(args.result))
        elif args.command == "block": result = store.block(args.run_id, args.token, args.reason)
        elif args.command == "uncertain": result = store.mark_uncertain(args.run_id, args.token, args.reason)
        else: result = store.reconcile(args.run_id, args.token, args.decision, args.reason, args.thread_id, args.host_id)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return 0
    except DevelopmentQueueError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, sqlite3.Error):
        print(json.dumps({"error": "Development queue could not read or validate the local request"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
