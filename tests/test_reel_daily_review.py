import contextlib
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from clip_pipeline.instagram_queue import InstagramStore
from clip_pipeline.library import LibraryError
from scripts.reel_daily_review import main


class DailyReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dbpath = self.root / "library.sqlite3"
        self.store = InstagramStore(self.dbpath)
        self.now = datetime(2026, 11, 27, 2, tzinfo=timezone.utc)

    def reel(self, number):
        folder = self.root / str(number)
        folder.mkdir()
        media = folder / "reel.mp4"
        data = ("test render " + str(number)).encode()
        media.write_bytes(data)
        recipe = {"source_url": "https://youtu.be/jgQH_kplVsc", "start": number * 30,
            "end": number * 30 + 20, "question": "Is this the complete answer?",
            "output_video_path": str(media), "output_sha256": hashlib.sha256(data).hexdigest(),
            "rights": {"status": "owned"}}
        path = folder / "recipe.json"
        path.write_text(json.dumps(recipe))
        return self.store.library.import_recipe(path)

    def decide(self, row, actor="user", decision="reviewed", **extra):
        return self.store.review_reel(row["reel_id"], decision, actor=actor,
            version_id=row["version_id"], now=self.now, note="Inspected rendered frames and subtitles; audio not auditioned.", **extra)

    def progress(self, **extra):
        return self.store.daily_review_status(now=self.now, **extra)

    def test_distinct_union_actor_counts_and_same_day_repeat_are_idempotent(self):
        row = self.reel(1)
        first = self.decide(row)
        repeat = self.decide(row)
        self.assertEqual(first["review_event"]["id"], repeat["review_event"]["id"])
        self.decide(row, actor="assistant", decision="blocked")
        status = self.progress()
        self.assertEqual(status["total_reviewed"], 1)
        self.assertEqual(status["by_actor"], {"user": 1, "assistant": 1, "legacy": 0})
        self.assertEqual(len(status["events"]), 2)
        self.assertEqual(status["remaining"], 4)

    def test_india_midnight_uses_half_open_bounds(self):
        moments = ["2026-11-26T18:29:59+00:00", "2026-11-26T18:30:00+00:00",
                   "2026-11-27T18:29:59+00:00", "2026-11-27T18:30:00+00:00"]
        rows = [self.reel(i + 1) for i in range(4)]
        for row, moment in zip(rows, moments):
            self.store.review_reel(row["reel_id"], "reviewed", now=moment)
        status = self.store.daily_review_status("2026-11-27")
        self.assertEqual(status["reviewed_reel_ids"], [rows[1]["reel_id"], rows[2]["reel_id"]])
        self.assertEqual(status["total_reviewed"], 2)

    def test_date_and_actor_validation_do_not_record_decisions(self):
        row = self.reel(1)
        for day in ["2026-02-30", "2026-1-1", "tomorrow", 123]:
            with self.subTest(day=day), self.assertRaises(LibraryError):
                self.store.daily_review_status(day)
        for actor in ["legacy", "bot", None, []]:
            with self.subTest(actor=actor), self.assertRaises(LibraryError):
                self.store.review_reel(row["reel_id"], "reviewed", actor=actor)
        with self.assertRaisesRegex(LibraryError, "inspected"):
            self.store.review_reel(row["reel_id"], "reviewed", actor="assistant")
        self.assertEqual(self.progress()["total_reviewed"], 0)

    def test_approval_is_atomic_version_bound_and_cleared_by_block(self):
        row = self.reel(1)
        self.decide(row, decision="approved")
        ranked = self.store.ranked_reels()[0]
        self.assertTrue(ranked["eligible"])
        self.assertTrue(ranked["current_version_approved"])
        self.decide(row, decision="blocked")
        self.assertFalse(self.store.ranked_reels()[0]["eligible"])
        with self.store._db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM instagram_version_approvals").fetchone()[0], 0)
        self.assertEqual(self.progress()["total_reviewed"], 1)

    def test_stale_or_failed_approval_leaves_no_status_approval_or_event(self):
        row = self.reel(1)
        with self.assertRaisesRegex(LibraryError, "changed"):
            self.store.review_reel(row["reel_id"], "approved", version_id=row["version_id"] + 1)
        (self.root / "1" / "reel.mp4").write_bytes(b"tampered after review")
        with self.assertRaisesRegex(LibraryError, "changed"):
            self.decide(row, decision="approved")
        self.assertEqual(self.store.library.get_reel(row["reel_id"])["status"], "draft")
        with self.store._db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM instagram_version_approvals").fetchone()[0], 0)
        self.assertEqual(self.progress()["total_reviewed"], 0)

    def test_import_and_publication_timestamps_are_not_review_events(self):
        row = self.reel(1)
        self.store.library.import_recipe(self.root / "1" / "recipe.json")
        # These are the pre-tracking library call and publisher SQL path.
        self.store.library.update_reel_status(row["reel_id"], "approved")
        self.store.approve_version(row["reel_id"])
        with self.store._db() as db:
            db.execute("UPDATE reels SET status='published',updated_at=?", (self.now.isoformat(),))
        InstagramStore(self.dbpath)
        self.assertEqual(self.progress()["total_reviewed"], 0)

    def test_draft_and_published_status_changes_do_not_count(self):
        row = self.reel(1)
        self.decide(row, decision="draft")
        self.decide(row, decision="published")
        self.assertEqual(self.progress()["total_reviewed"], 0)

    def test_legacy_approvals_seed_once_with_unknown_actor_original_time(self):
        row = self.reel(1)
        self.store.library.update_reel_status(row["reel_id"], "approved")
        self.store.approve_version(row["reel_id"])
        original = self.now - timedelta(hours=1)
        with sqlite3.connect(self.dbpath) as db:
            db.execute("UPDATE instagram_version_approvals SET approved_at=?", (original.isoformat(),))
            db.execute("DROP TABLE reel_review_events")
            db.execute("DROP TABLE reel_review_tracking")
        self.store = InstagramStore(self.dbpath)
        status = self.progress()
        self.assertEqual(status["by_actor"], {"user": 0, "assistant": 0, "legacy": 1})
        self.assertEqual(status["events"][0]["reviewed_at"], original.isoformat(timespec="microseconds"))
        self.assertIn("unknown", status["events"][0]["note"])
        InstagramStore(self.dbpath)
        self.assertEqual(len(self.progress()["events"]), 1)
        self.assertEqual(self.store.library.get_reel(row["reel_id"])["status"], "approved")

    def test_assistant_quota_is_atomic_and_users_can_exceed_five(self):
        rows = [self.reel(i + 1) for i in range(7)]
        for row in rows[:4]:
            self.decide(row)
        def review(row):
            store = InstagramStore(self.dbpath)
            return store.review_reel(row["reel_id"], "approved", actor="assistant", note="Simulated inspected render.",
                version_id=row["version_id"], now=self.now, enforce_daily_quota=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(review, rows[4:6]))
        self.assertEqual(sum(result["skipped"] for result in results), 1)
        self.assertEqual(self.progress()["total_reviewed"], 5)
        skipped = next(result for result in results if result["skipped"])
        self.assertEqual(skipped["reel"]["status"], "draft")
        with self.store._db() as db:
            self.assertIsNone(db.execute("SELECT * FROM instagram_version_approvals WHERE reel_id=?", (skipped["reel"]["id"],)).fetchone())
        self.decide(rows[6])
        self.assertEqual(self.progress()["total_reviewed"], 6)

    def test_status_candidates_exclude_decided_and_non_draft_reels(self):
        first, second = self.reel(1), self.reel(2)
        self.decide(first, decision="reviewed")
        candidates = self.progress()["candidates"]
        self.assertEqual([item["reel_id"] for item in candidates], [second["reel_id"]])
        self.assertTrue(candidates[0]["recipe_path"].endswith("recipe.json"))
        self.assertIn("#review/", candidates[0]["review_url"])

    def test_candidates_never_revive_a_draft_with_any_existing_instagram_job(self):
        first, second = self.reel(1), self.reel(2)
        self.store.upsert_account("123456", "indianrightwing_geopolitics")
        self.store.review_reel(first["reel_id"], "approved", now=self.now - timedelta(days=1))
        job = self.store.test_job(first["reel_id"], now=self.now)
        self.store.library.update_reel_status(first["reel_id"], "draft")
        for state in ["claimed", "failed", "uncertain", "cancelled", "scheduled", "published"]:
            with self.subTest(state=state):
                with self.store._db() as db:
                    db.execute("UPDATE instagram_jobs SET status=? WHERE id=?", (state, job["id"]))
                self.assertEqual([item["reel_id"] for item in self.progress()["candidates"]], [second["reel_id"]])

    def test_events_cannot_be_rewritten_or_deleted(self):
        self.decide(self.reel(1))
        for statement in ["UPDATE reel_review_events SET actor='assistant'", "DELETE FROM reel_review_events"]:
            with sqlite3.connect(self.dbpath) as db, self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                db.execute(statement)

    def test_cli_repeats_same_decision_without_inflating_count(self):
        row = self.reel(1)
        args = ["--db", str(self.dbpath), "decide", str(row["reel_id"]), "--version-id", str(row["version_id"]),
            "--decision", "reviewed", "--actor", "assistant", "--note", "Inspected frames and subtitles; audio remains unverified."]
        results = []
        for _ in range(2):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(args), 0)
            results.append(json.loads(output.getvalue()))
        self.assertEqual(results[0]["review_event"]["id"], results[1]["review_event"]["id"])
        self.assertEqual(results[1]["progress"]["total_reviewed"], 1)
        self.assertEqual(self.store.library.get_reel(row["reel_id"])["status"], "reviewed")


if __name__ == "__main__":
    unittest.main()
