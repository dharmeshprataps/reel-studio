#!/usr/bin/env python3
"""Operate the default-disabled local automatic-review and fixed-age queue policy.

status/history/prepare --dry-run/rank --dry-run open the existing DB read-only.
No subcommand contacts Meta, Keychain or changes a publishing schedule.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clip_pipeline.automatic_review import AutomaticReviewStore, artifact, evidence_digest
from clip_pipeline.library import LibraryError


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data/reel-library.sqlite3"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    sub.add_parser("history")
    sub.add_parser("initialize", help="Install immutable schema/policy; remains disabled")
    sub.add_parser("enable", help="Explicit reviewed operator activation")
    sub.add_parser("disable", help="Disable new automatic approvals/model/JIT, retain all history/jobs")
    prepare = sub.add_parser("prepare", help="Select/check cached candidates; never claim inspection")
    prepare.add_argument("--slot", choices=["morning", "afternoon", "evening", "activation"], default="morning")
    prepare.add_argument("--dry-run", action="store_true")
    prepare.add_argument("--roles", help="Actual role manifest JSON for a durable run")
    prepare.add_argument("--run-id", help="Resume the same durable run")
    prepare.add_argument("--output-dir", help="New artifact directory for actual decode/frames/templates")
    prepare.add_argument("--reel-id", type=int, action="append")
    prepare.add_argument("--sample-time", type=float, action="append", help="Additional issue/camera sample time in rendered seconds; baseline and crop transitions are automatic")
    apply = sub.add_parser("apply")
    apply.add_argument("evidence")
    apply.add_argument("--review", required=True, help="Separate exact-evidence receipt authored by actual independent reviewer")
    apply.add_argument("--run-id", required=True)
    apply.add_argument("--owner", required=True)
    apply.add_argument("--expected-state", required=True)
    rank = sub.add_parser("rank")
    rank.add_argument("--cadence", choices=["daily", "weekly", "readiness"], required=True)
    rank.add_argument("--dry-run", action="store_true")
    finish = sub.add_parser("finish")
    finish.add_argument("--run-id", required=True)
    finish.add_argument("--owner", required=True)
    finish.add_argument("--state", choices=["complete", "incomplete", "uncertain"], default="complete")
    finish.add_argument("--findings", required=True)
    recover = sub.add_parser("recover")
    recover.add_argument("--run-id", required=True)
    recover.add_argument("--owner", required=True)
    recover.add_argument("--receipt", required=True)
    migrate = sub.add_parser("import-dominant-revision", help="CAS import of a selected qa revise --no-library result")
    migrate.add_argument("reel_id", type=int)
    migrate.add_argument("recipe")
    migrate.add_argument("--expected-state", required=True)
    migrate.add_argument("--actor", required=True)
    hold = sub.add_parser("hold")
    hold.add_argument("reel_id", type=int)
    hold.add_argument("--category", required=True)
    hold.add_argument("--reason", required=True)
    hold.add_argument("--actor", required=True)
    hold.add_argument("--evidence", required=True)
    resolve = sub.add_parser("resolve-hold")
    resolve.add_argument("hold_id", type=int)
    resolve.add_argument("--receipt", required=True)
    ed = sub.add_parser("evidence-digest", help="Calculate content digest for actual independent review")
    ed.add_argument("evidence")
    args = parser.parse_args(argv)
    try:
        if args.command == "evidence-digest":
            result = {"evidence_digest": evidence_digest(load(args.evidence))}
        else:
            store = AutomaticReviewStore(args.db)
            if args.command == "status":
                result = store.status()
            elif args.command == "history":
                result = store.history()
            elif args.command == "initialize":
                result = {"policy_id": store.initialize(), "enabled": store.status()["enabled"]}
            elif args.command in {"enable", "disable"}:
                result = store.set_enabled(args.command == "enable")
            elif args.command == "rank":
                result = store.rank(args.cadence, dry_run=args.dry_run)
            elif args.command == "prepare":
                if args.dry_run:
                    result = store.preview(reel_ids=args.reel_id)
                else:
                    if not args.roles or not args.output_dir:
                        raise LibraryError("Actual preparation requires --roles and a new --output-dir")
                    roles = load(args.roles)
                    roles["role_manifest_artifact"] = artifact(args.roles)
                    run = store.begin(args.slot, roles)
                    if run.get("already_finished"):
                        print(json.dumps(run, indent=2))
                        return 0
                    if args.run_id and args.run_id != run["id"]:
                        raise LibraryError("Requested run differs from durable day/slot run")
                    result = store.prepare(run["id"], roles["coordinator"], args.output_dir, reel_ids=args.reel_id, sample_times=args.sample_time)
            elif args.command == "apply":
                evidence, review = load(args.evidence), load(args.review)
                # Persist authored receipt file identities with the decision.
                review["receipt_artifact"] = artifact(args.review)
                evidence["inspection_receipt_artifact"] = artifact(args.evidence)
                result = store.apply(evidence, review, run_id=args.run_id, owner=args.owner, expected_state=args.expected_state)
            elif args.command == "finish":
                result = store.finish(args.run_id, args.owner, args.state, findings=args.findings)
            elif args.command == "recover":
                result = store.recover(args.run_id, args.owner, receipt=artifact(args.receipt))
            elif args.command == "import-dominant-revision":
                result = store.import_dominant_revision(args.reel_id, args.recipe, expected_state=args.expected_state, actor=args.actor)
            elif args.command == "hold":
                result = store.record_hold(args.reel_id, category=args.category, reason=args.reason, actor=args.actor, evidence=artifact(args.evidence))
            elif args.command == "resolve-hold":
                result = store.resolve_hold(args.hold_id, receipt=artifact(args.receipt))
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (LibraryError, OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
