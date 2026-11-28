#!/usr/bin/env python3
"""Preview or explicitly amend reviewed copy on one unclaimed scheduled job.

This local-only helper does not contact Meta, publish, plan, or alter media.
By default it previews; --apply is required to save the caption amendment.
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
    parser.add_argument("job_id", type=int)
    parser.add_argument("--db", default=str(ROOT / "data/reel-library.sqlite3"))
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--reel-id", type=int, required=True)
    parser.add_argument("--version-id", type=int, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--actor", choices=("assistant", "user"), default="assistant")
    parser.add_argument("--note", required=True)
    parser.add_argument("--apply", action="store_true", help="Save the reviewed caption if every identity/review guard still passes")
    args = parser.parse_args(argv)
    try:
        result = InstagramStore(args.db).amend_scheduled_caption(args.job_id,
            expected_account_id=args.account_id, expected_reel_id=args.reel_id,
            expected_version_id=args.version_id, expected_sha256=args.sha256,
            actor=args.actor, note=args.note, dry_run=not args.apply)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return 0
    except LibraryError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
