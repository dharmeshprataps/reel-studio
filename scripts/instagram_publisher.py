#!/usr/bin/env python3
"""Inspect or advance the same Instagram queue used by Reel Studio.

Normal operation needs only the Reel library service; it already runs the
publisher. This CLI also supports headless operation without duplicate posts.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clip_pipeline.instagram_service import InstagramService
from clip_pipeline.library import LibraryError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data/reel-library.sqlite3"))
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "plan", "tick", "metrics", "run", "pause"):
        sub.add_parser(name)
    test_post = sub.add_parser("test-post", help="Create or advance one approved Reel test while the schedule stays paused")
    test_post.add_argument("reel_id", type=int)
    test_post.add_argument("--version-id", type=int)
    resume = sub.add_parser("resume", help="Resume the same container after a failed pre-publication processing timeout")
    resume.add_argument("job_id", type=int)
    reconcile = sub.add_parser("reconcile", help="Record an already-published Instagram media ID without reposting")
    reconcile.add_argument("job_id", type=int)
    reconcile.add_argument("media_id")
    sub.add_parser("series-status", help="Read dated commitments without credentials or schema writes")
    register = sub.add_parser("series-register", help="Preview exact dated intent; --apply registers without approval or jobs")
    register.add_argument("payload_file", type=Path)
    register.add_argument("--apply", action="store_true")
    cancel = sub.add_parser("series-cancel", help="Preview cancellation of unassigned entries; existing jobs stay frozen")
    cancel.add_argument("series_key")
    cancel.add_argument("--expected-digest", required=True)
    cancel.add_argument("--reason", required=True)
    cancel.add_argument("--actor", choices=("user", "assistant"), default="user")
    cancel.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command.startswith("series-"):
            from clip_pipeline.instagram_queue import InstagramStore
            store = InstagramStore(args.db) if getattr(args, "apply", False) else InstagramStore.series_reader(args.db)
            if args.command == "series-status":
                result = store.series_status()
            elif args.command == "series-register":
                if args.payload_file.stat().st_size > 65536:
                    raise LibraryError("Series payload must be at most 64 KiB")
                result = store.register_series(json.loads(args.payload_file.read_text()), apply=args.apply)
            else:
                result = store.cancel_series(args.series_key, expected_digest=args.expected_digest,
                    reason=args.reason, actor=args.actor, apply=args.apply)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        service = InstagramService(args.db)
        if args.command == "run":
            print("Instagram queue worker running; Ctrl-C stops this process. Saved schedule controls posting.", flush=True)
            service.start()
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                pass
            finally:
                service.close()
            return 0
        if args.command == "pause":
            result = service.save_schedule({"enabled": False})
        elif args.command == "plan":
            service._credentials()
            result = service.store.plan(days=2, now=service.clock())
        elif args.command == "tick":
            service.tick()
            result = {"last_tick": service.last_tick, "error": service.worker_error}
        elif args.command == "metrics":
            result = service.refresh_metrics()
        elif args.command == "reconcile":
            result = service.reconcile(args.job_id, args.media_id)
        elif args.command == "test-post":
            result = service.test_post(args.reel_id, version_id=args.version_id)
        elif args.command == "resume":
            result = service.resume(args.job_id)
        else:
            result = service.status()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (LibraryError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
