import hashlib
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, current_thread
from unittest.mock import patch

from clip_pipeline.instagram_queue import InstagramStore
from clip_pipeline.library import LibraryError, LibraryStore


class InstagramQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "library.sqlite3"
        self.store = InstagramStore(self.path)
        self.library = LibraryStore(self.path)
        self.now = datetime(2026, 11, 26, 2, 30, tzinfo=timezone.utc)  # 08:00 IST

    def reel(self, name, *, start=10, priority=None, rights="unverified", approved=False,
             source="jgQH_kplVsc", **extra):
        folder = self.root / name
        folder.mkdir()
        data = name.encode()
        video = folder / "reel.mp4"
        video.write_bytes(data)
        recipe = {"source_url": "https://www.youtube.com/watch?v=" + source,
                  "start": start, "end": start + 30, "question": "Could this change the result?",
                  "output_video_path": str(video), "rights": {"status": rights},
                  "output_sha256": hashlib.sha256(data).hexdigest(), **extra}
        if priority is not None:
            recipe["reviewed_candidate"] = {"priority": priority, "opening_quote": "No",
                                             "closing_quote": "the answer is different"}
        path = folder / "recipe.json"
        path.write_text(json.dumps(recipe))
        result = self.library.import_recipe(path)
        if approved:
            self.library.update_reel_status(result["reel_id"], "approved")
            self.store.approve_version(result["reel_id"])
        return result

    def connect(self):
        return self.store.upsert_account("123456", "indianrightwing_geopolitics", "BUSINESS",
                                         expires_at="2027-01-01T00:00:00+00:00")

    def ready(self, number=1):
        self.connect()
        rows = [self.reel("reel-" + str(i), start=i * 40, priority=i + 1,
                          approved=True, rights="owned") for i in range(number)]
        return rows

    def test_initialization_adds_no_library_records_or_activation(self):
        before = self.library.get_overview()
        InstagramStore(self.path)
        self.assertEqual(before, self.library.get_overview())
        self.assertFalse(self.store.get_settings()["enabled"])
        self.assertEqual(self.store.get_settings()["slots"], ["09:00", "12:00", "15:00", "18:00", "21:00"])
        self.assertIsNone(self.store.get_account())

    def _editorial_config(self, row):
        reel = self.library.get_reel(row["reel_id"])
        version = reel["versions"][0]
        return {"schema_version": 1, "enabled": True, "account_id": "123456",
                "series": {"diplomacy": "IRG • One question on diplomacy"}, "clips": [{
                    "id": "reviewed-source-moment", "render_sha256": version["sha256"],
                    "source_url": "https://www.youtube.com/watch?v=jgQH_kplVsc",
                    "question": reel["question"], "reviewed_context": True, "topic": "diplomacy",
                    "context": "The speaker discusses the role of negotiation.",
                    "source_evidence": {"source_range": [10, 40], "quote": "the answer is different"}}]}

    def test_planning_snapshots_contextual_caption_and_leaves_existing_job_unchanged(self):
        row = self.ready()[0]
        config = self._editorial_config(row)
        with patch("clip_pipeline.instagram_queue.load_editorial_config", return_value=config):
            planned = self.store.plan(now=self.now)["jobs"][0]
        self.assertIn("role of negotiation", planned["caption"])
        self.assertIn("Full interview: https://www.youtube.com/watch?v=jgQH_kplVsc", planned["caption"])
        self.assertEqual(planned["metadata"]["editorial_presentation"]["record_id"], "reviewed-source-moment")
        original = planned["caption"]
        config["clips"][0]["context"] = "A later separately reviewed premise."
        with patch("clip_pipeline.instagram_queue.load_editorial_config", return_value=config):
            self.assertIn("later separately", self.store.ranked_reels()[0]["editorial_presentation"]["caption"])
            self.store.plan(now=self.now)
        self.assertEqual(self.store.get_job(planned["id"])["caption"], original)

    def test_manual_test_uses_same_contextual_caption_without_losing_manual_marker(self):
        row = self.ready()[0]
        with patch("clip_pipeline.instagram_queue.load_editorial_config", return_value=self._editorial_config(row)):
            job = self.store.test_job(row["reel_id"], now=self.now)
        self.assertTrue(job["metadata"]["manual_test"])
        self.assertEqual(job["metadata"]["editorial_presentation"]["basis"], "curated_source_context")
        self.assertIn("role of negotiation", job["caption"])

    def _amendment_args(self, job):
        return {"expected_account_id": job["account_id"], "expected_reel_id": job["reel_id"],
                "expected_version_id": job["version_id"], "expected_sha256": job["sha256"],
                "note": "User approved the profile plan and source-supported caption update.", "now": self.now}

    def test_scheduled_caption_amendment_is_audited_idempotent_and_keeps_delivery_snapshot(self):
        row = self.ready()[0]
        job = self.store.plan(now=self.now)["jobs"][0]
        args = self._amendment_args(job)
        result = self.store.amend_scheduled_caption(job["id"], **args, config=self._editorial_config(row))
        amended = self.store.get_job(job["id"])
        self.assertTrue(result["changed"])
        self.assertIn("role of negotiation", amended["caption"])
        for field in ["status", "account_id", "reel_id", "version_id", "sha256", "local_video_path", "scheduled_at",
                      "local_date", "slot_time", "time_zone", "claimed_at", "container_id", "media_id"]:
            self.assertEqual(job[field], amended[field], field)
        event = amended["metadata"]["caption_amendments"][0]
        self.assertEqual(event["prior_caption"], job["caption"])
        self.assertEqual(event["new_caption"], amended["caption"])
        self.assertEqual(event["actor"], "assistant")
        self.assertEqual(event["sha256"], job["sha256"])
        self.assertIn("changed_at", event)
        repeated = self.store.amend_scheduled_caption(job["id"], **args, config=self._editorial_config(row))
        self.assertFalse(repeated["changed"])
        self.assertFalse(repeated["would_change"])
        self.assertEqual(self.store.get_job(job["id"]), amended)

    def test_caption_amendment_preview_does_not_change_job(self):
        row = self.ready()[0]
        job = self.store.plan(now=self.now)["jobs"][0]
        result = self.store.amend_scheduled_caption(job["id"], **self._amendment_args(job),
            config=self._editorial_config(row), dry_run=True)
        self.assertFalse(result["changed"])
        self.assertTrue(result["would_change"])
        self.assertEqual(self.store.get_job(job["id"]), job)

    def test_caption_amendment_excludes_started_failed_uncertain_and_published_jobs(self):
        rows = self.ready(5)
        jobs = self.store.plan(now=self.now)["jobs"]
        for job, status in zip(jobs, ["claimed", "processing", "published", "uncertain", "failed"]):
            if status == "published":
                self.store.update_job(job["id"], status="claimed")
                self.store.complete_job(job["id"], "999", "https://www.instagram.com/reel/example/", now=self.now)
            else:
                self.store.update_job(job["id"], status=status)
            before = self.store.get_job(job["id"])
            result = self.store.amend_scheduled_caption(job["id"], **self._amendment_args(job),
                config=self._editorial_config(rows[0]))
            self.assertTrue(result["skipped"], status)
            self.assertFalse(result["changed"])
            self.assertEqual(self.store.get_job(job["id"]), before)

    def test_caption_amendment_requires_exact_reviewed_source_binding(self):
        row = self.ready()[0]
        job = self.store.plan(now=self.now)["jobs"][0]
        config = self._editorial_config(row)
        for field, bad in [("source_url", "https://youtu.be/cInmJFv1aG0"),
                           ("render_sha256", "f" * 64), ("question", "Different question?")]:
            original = config["clips"][0][field]
            config["clips"][0][field] = bad
            with self.subTest(field=field), self.assertRaisesRegex(LibraryError, "reviewed context bound"):
                self.store.amend_scheduled_caption(job["id"], **self._amendment_args(job), config=config)
            config["clips"][0][field] = original
        self.assertEqual(self.store.get_job(job["id"]), job)

    def test_caption_amendment_rechecks_account_approval_rights_and_actual_file(self):
        row = self.ready()[0]
        job = self.store.plan(now=self.now)["jobs"][0]
        args = self._amendment_args(job)
        config = self._editorial_config(row)
        with self.assertRaisesRegex(LibraryError, "identity"):
            self.store.amend_scheduled_caption(job["id"], **{**args, "expected_account_id": "654321"}, config=config)
        self.store.clear_approval(job["reel_id"])
        with self.assertRaisesRegex(LibraryError, "approval"):
            self.store.amend_scheduled_caption(job["id"], **args, config=config)
        self.store.approve_version(job["reel_id"])
        self.library.update_reel_status(job["reel_id"], "reviewed")
        with self.assertRaisesRegex(LibraryError, "approval"):
            self.store.amend_scheduled_caption(job["id"], **args, config=config)
        self.library.update_reel_status(job["reel_id"], "approved")
        video_id = self.library.get_reel(job["reel_id"])["video_id"]
        self.store.declare_rights(video_id, "unverified", "Test withdrawal before a caption amendment")
        with self.assertRaisesRegex(LibraryError, "permission"):
            self.store.amend_scheduled_caption(job["id"], **args, config=config)
        self.store.declare_rights(video_id, "owned", "Restore fixture permission")
        Path(job["local_video_path"]).write_bytes(b"changed after approval")
        with self.assertRaisesRegex(LibraryError, "approved file"):
            self.store.amend_scheduled_caption(job["id"], **args, config=config)
        self.assertEqual(self.store.get_job(job["id"]), job)

    def test_caption_amendment_excludes_scheduled_job_if_connected_account_changed(self):
        row = self.ready()[0]
        job = self.store.plan(now=self.now)["jobs"][0]
        self.store.upsert_account("654321", "indianrightwing_geopolitics", "BUSINESS")
        with self.assertRaisesRegex(LibraryError, "connected Instagram account changed"):
            self.store.amend_scheduled_caption(job["id"], **self._amendment_args(job), config=self._editorial_config(row))
        self.assertEqual(self.store.get_job(job["id"]), job)

    def test_caption_amendment_commits_before_a_racing_worker_claim(self):
        from clip_pipeline.instagram_queue import _file_hash
        row = self.ready()[0]
        job = self.store.plan(now=self.now)["jobs"][0]
        self.store.save_settings(enabled=True)
        entered, release = Event(), Event()

        def inspect_file(path):
            if current_thread().name.startswith("caption-amend"):
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("Test did not release the amendment file check")
            return _file_hash(path)

        with patch("clip_pipeline.instagram_queue._file_hash", side_effect=inspect_file):
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="caption-amend") as amendments:
                amended = amendments.submit(self.store.amend_scheduled_caption, job["id"],
                    **self._amendment_args(job), config=self._editorial_config(row))
                self.assertTrue(entered.wait(5))
                with ThreadPoolExecutor(max_workers=1) as workers:
                    claimed = workers.submit(self.store.claim_due, now=self.now + timedelta(hours=1))
                    release.set()
                    self.assertTrue(amended.result(timeout=5)["changed"])
                    claimed_job = claimed.result(timeout=5)
        self.assertEqual(claimed_job["status"], "claimed")
        self.assertIn("role of negotiation", claimed_job["caption"])
        self.assertEqual(len(claimed_job["metadata"]["caption_amendments"]), 1)

    def test_credentials_are_rejected_in_nested_metadata_and_settings(self):
        with self.assertRaisesRegex(LibraryError, "credential store"):
            self.store.save_settings(access_token="secret")
        with self.assertRaisesRegex(LibraryError, "credential store"):
            self.store.upsert_account("123", "indianrightwing_geopolitics", details={"password": "secret"})
        with self.assertRaisesRegex(LibraryError, "credential store"):
            self.store.create_oauth_state({"client_secret": "secret"})

    def test_account_target_validation_and_disabled_disconnect(self):
        with self.assertRaisesRegex(LibraryError, "target"):
            self.store.upsert_account("other", "other_account")
        self.connect()
        self.store.save_settings(enabled=True)
        self.store.disconnect_account()
        self.assertFalse(self.store.get_account()["connected"])
        self.assertFalse(self.store.get_settings()["enabled"])
        with self.assertRaisesRegex(LibraryError, "Connect"):
            self.store.save_settings(enabled=True)

    def test_settings_validate_five_slots_and_timezone_and_accept_oauth_public_config(self):
        with self.assertRaisesRegex(LibraryError, "five distinct"):
            self.store.save_settings(slots=["09:00"] * 5)
        with self.assertRaisesRegex(LibraryError, "timezone"):
            self.store.save_settings(time_zone="Not/A_Zone")
        with self.assertRaisesRegex(LibraryError, "limit"):
            self.store.save_settings(daily_limit=6)
        settings = self.store.save_settings(app_id="public-app-id", graph_version="v24.0",
                                            redirect_uri="https://example.com/callback")
        self.assertEqual(settings["graph_version"], "v24.0")

    def test_optional_page_hint_is_validated_and_persists_without_migration(self):
        self.assertEqual(self.store.get_settings()["expected_page_id"], "")
        self.store.save_settings(expected_page_id="123456789")
        self.assertEqual(InstagramStore(self.path).get_settings()["expected_page_id"], "123456789")
        for value in ["../12345", "1234", "1" * 41]:
            with self.subTest(value=value), self.assertRaisesRegex(LibraryError, "Page ID"):
                self.store.save_settings(expected_page_id=value)
        self.assertEqual(self.store.get_settings()["expected_page_id"], "123456789")
        self.store.save_settings(expected_page_id="")
        self.assertEqual(self.store.get_settings()["expected_page_id"], "")

    def test_oauth_state_is_hashed_one_use_and_expiring_across_restart(self):
        state = self.store.create_oauth_state({"return_to": "/#instagram"}, now=self.now)
        with sqlite3.connect(self.path) as db:
            saved = db.execute("SELECT state_hash FROM instagram_oauth_states").fetchone()[0]
        self.assertNotEqual(saved, state)
        self.assertEqual(saved, hashlib.sha256(state.encode()).hexdigest())
        self.assertEqual(InstagramStore(self.path).consume_oauth_state(state, now=self.now), {"return_to": "/#instagram"})
        with self.assertRaisesRegex(LibraryError, "already used"):
            self.store.consume_oauth_state(state, now=self.now)
        expired = self.store.create_oauth_state(now=self.now, ttl_seconds=30)
        with self.assertRaisesRegex(LibraryError, "expired"):
            self.store.consume_oauth_state(expired, now=self.now + timedelta(seconds=31))

    def test_preview_keeps_unapproved_and_rights_blockers_honest(self):
        record = self.reel("draft", priority=1)
        ranked = self.store.ranked_reels()[0]
        self.assertFalse(ranked["eligible"])
        self.assertIn("Reel needs approval", ranked["blockers"])
        self.assertIn("Source reuse permission is unverified", ranked["blockers"])
        self.store.declare_rights(record["video_id"], "confirmed", "Publisher permission recorded by user")
        self.library.update_reel_status(record["reel_id"], "approved")
        self.store.approve_version(record["reel_id"])
        self.assertTrue(self.store.ranked_reels()[0]["eligible"])
        with sqlite3.connect(self.path) as db:
            original = json.loads(db.execute("SELECT recipe_json FROM versions").fetchone()[0])
        self.assertEqual(original["rights"]["status"], "unverified")

    def test_ranking_uses_curated_priority_and_explicit_override(self):
        first = self.reel("first", priority=2)
        second = self.reel("second", start=50, priority=1)
        self.assertEqual(self.store.ranked_reels()[0]["reel_id"], second["reel_id"])
        self.store.set_editorial_score(first["reel_id"], 100, "Strongest complete answer")
        ranking = self.store.ranked_reels()
        self.assertEqual(ranking[0]["reel_id"], first["reel_id"])
        self.assertIn("Strongest complete answer", ranking[0]["reasons"][0])
        self.assertEqual(ranking[0]["performance_adjustment"], 0)

    def test_new_revision_cannot_inherit_the_previous_render_approval(self):
        row = self.ready()[0]
        approved = self.store.approve_version(row["reel_id"])
        self.assertEqual(approved["version_id"], row["version_id"])
        revised = self.reel("unreviewed-revision", start=0, rights="owned",
                            revision_of=str(self.root / "reel-0" / "recipe.json"))
        self.assertEqual(self.library.get_reel(row["reel_id"])["status"], "approved")
        preview = self.store.ranked_reels()[0]
        self.assertFalse(preview["current_version_approved"])
        self.assertIn("Current render needs approval", preview["blockers"])
        self.assertEqual(self.store.plan(now=self.now)["created"], 0)
        approved_new = self.store.approve_version(row["reel_id"])
        self.assertEqual(approved_new["version_id"], revised["version_id"])
        self.assertTrue(self.store.ranked_reels()[0]["eligible"])
        self.assertEqual(self.store.plan(now=self.now)["created"], 1)

    def test_withdrawing_render_approval_blocks_a_previously_scheduled_job(self):
        row = self.ready()[0]
        job = self.store.plan(now=self.now)["jobs"][0]
        self.store.save_settings(enabled=True)
        self.store.clear_approval(row["reel_id"])
        self.assertIsNone(self.store.claim_due(now=self.now + timedelta(hours=1)))
        self.assertIn("Current render needs approval", self.store.get_job(job["id"])["error"])

    def test_version_approval_requires_an_approved_reel(self):
        row = self.reel("draft-needs-approval")
        with self.assertRaisesRegex(LibraryError, "Set this Reel to approved"):
            self.store.approve_version(row["reel_id"])

    def test_plan_is_version_bound_idempotent_and_capped_at_five_per_local_day(self):
        rows = self.ready(12)
        before = self.library.get_overview()
        plan = self.store.plan(days=2, now=self.now)
        self.assertEqual(plan["created"], 10)
        again = self.store.plan(days=2, now=self.now)
        self.assertEqual(again["created"], 0)
        first = plan["jobs"][0]
        self.assertEqual(first["scheduled_at"], "2026-11-26T03:30:00.000000+00:00")
        self.assertEqual(first["local_date"], "2026-11-26")
        self.assertEqual(first["version_id"], rows[0]["version_id"])
        self.assertEqual(len({j["reel_id"] for j in plan["jobs"]}), 10)
        self.assertEqual(before, self.library.get_overview())
        self.assertFalse(self.store.get_settings()["enabled"])

    def test_planning_never_backfills_elapsed_slots(self):
        self.ready(10)
        after_three_slots = self.now + timedelta(hours=8)  # 16:00 IST
        plan = self.store.plan(now=after_three_slots)
        self.assertEqual([j["slot_time"] for j in plan["jobs"]], ["18:00", "21:00"])
        self.assertIsNone(self.store.claim_due(now=after_three_slots))

    def test_claim_is_atomic_and_only_one_worker_wins(self):
        self.ready(5)
        self.store.plan(now=self.now)
        self.store.save_settings(enabled=True)
        due = self.now + timedelta(hours=1, minutes=1)
        with ThreadPoolExecutor(max_workers=3) as pool:
            claims = list(pool.map(lambda _: self.store.claim_due(now=due), range(3)))
        self.assertEqual(sum(job is not None for job in claims), 1)
        self.assertEqual(next(job for job in claims if job)["status"], "claimed")

    def test_missed_slots_are_skipped_without_catchup_burst(self):
        self.ready(5)
        self.store.plan(now=self.now)
        self.store.save_settings(enabled=True)
        due = self.now + timedelta(hours=7, minutes=1)  # 15:01 IST
        job = self.store.claim_due(now=due)
        self.assertEqual(job["slot_time"], "15:00")
        self.assertEqual(sum(j["status"] == "skipped" for j in self.store.list_jobs()), 2)

    def test_revision_after_plan_is_held_and_never_uploads_old_reviewed_version(self):
        row = self.ready()[0]
        self.store.plan(now=self.now)
        self.store.save_settings(enabled=True)
        old_recipe = self.root / "reel-0" / "recipe.json"
        self.reel("revision", start=0, rights="owned", approved=True, revision_of=str(old_recipe))
        self.assertIsNone(self.store.claim_due(now=self.now + timedelta(hours=1)))
        job = self.store.list_jobs()[0]
        self.assertEqual(job["status"], "skipped")
        self.assertIn("Render changed", job["error"])
        self.assertEqual(job["version_id"], row["version_id"])

    def test_revoked_source_rights_prevents_due_job(self):
        row = self.ready()[0]
        self.store.plan(now=self.now)
        self.store.save_settings(enabled=True)
        self.store.declare_rights(row["video_id"], "denied", "Publisher declined")
        self.assertIsNone(self.store.claim_due(now=self.now + timedelta(hours=1)))
        self.assertIn("permission", self.store.list_jobs()[0]["error"])

    def test_changed_file_is_not_claimed_even_when_database_hash_is_unchanged(self):
        self.ready()
        job = self.store.plan(now=self.now)["jobs"][0]
        self.store.save_settings(enabled=True)
        Path(job["local_video_path"]).write_bytes(b"changed outside the editor")
        self.assertIsNone(self.store.claim_due(now=self.now + timedelta(hours=1)))
        self.assertIn("fingerprint", self.store.get_job(job["id"])["error"])

    def test_performance_adjustment_requires_real_samples_and_uses_source_history(self):
        self.connect()
        for i in range(6):
            self.reel("a-" + str(i), start=i * 40, approved=True, rights="owned", source="jgQH_kplVsc")
            self.reel("b-" + str(i), start=i * 40, approved=True, rights="owned", source="cnhuY7h69Wc")
        plan = self.store.plan(days=3, now=self.now)
        self.assertEqual(plan["created"], 12)
        for i, job in enumerate(plan["jobs"][:10]):
            self.store.update_job(job["id"], status="publishing")
            self.store.complete_job(job["id"], "media-" + str(i), "https://www.instagram.com/reel/post" + str(i) + "/")
            video = self.library.get_reel(job["reel_id"])["video_id"]
            # Both source groups have >=3 posts; the first has ten times the interactions.
            self.store.record_metrics(job["id"], {"views": 1000, "likes": 100 if video == 1 else 10})
        ranked = self.store.ranked_reels()
        source_one = next(r for r in ranked if r["video_id"] == 1)
        source_two = next(r for r in ranked if r["video_id"] == 2)
        self.assertGreater(source_one["performance_adjustment"], 0)
        self.assertLess(source_two["performance_adjustment"], 0)
        self.assertLessEqual(abs(source_one["performance_adjustment"]), 10)
        self.store.save_settings(ranking_mode="editorial")
        self.assertTrue(all(r["performance_adjustment"] == 0 for r in self.store.ranked_reels()))

    def test_ambiguous_publishing_is_not_replayed_and_blocks_next_slot(self):
        self.ready(5)
        self.store.plan(now=self.now)
        self.store.save_settings(enabled=True)
        first = self.store.claim_due(now=self.now + timedelta(hours=1))
        self.store.update_job(first["id"], status="uploading", container_id="container-1")
        self.store.update_job(first["id"], status="publishing")
        self.store.update_job(first["id"], status="uncertain", error="Connection lost during publish")
        restarted = InstagramStore(self.path)
        self.assertEqual(restarted.get_job(first["id"])["container_id"], "container-1")
        with self.assertRaisesRegex(LibraryError, "Reconcile"):
            restarted.update_job(first["id"], status="scheduled")
        self.assertIsNone(restarted.claim_due(now=self.now + timedelta(hours=4)))

    def test_confirmed_publish_atomically_saves_status_link_and_is_idempotent(self):
        row = self.ready()[0]
        self.store.plan(now=self.now)
        self.store.save_settings(enabled=True)
        first = self.store.claim_due(now=self.now + timedelta(hours=1))
        link = "https://www.instagram.com/reel/test123/"
        self.store.update_job(first["id"], status="publishing", container_id="container-1")
        result = self.store.complete_job(first["id"], "media-1", link, now=self.now)
        self.store.complete_job(first["id"], "media-1", link, now=self.now)
        self.assertEqual(result["status"], "published")
        reel = self.library.get_reel(row["reel_id"])
        self.assertEqual(reel["status"], "published")
        self.assertEqual(len(reel["shared_links"]), 1)
        self.assertEqual(reel["shared_links"][0]["url"], link)
        with self.assertRaisesRegex(LibraryError, "different post"):
            self.store.complete_job(first["id"], "media-2", link)
        with self.assertRaisesRegex(LibraryError, "cannot be replayed"):
            self.store.update_job(first["id"], status="scheduled")

    def test_bad_permalink_cannot_partially_mark_library_published(self):
        row = self.ready()[0]
        self.store.plan(now=self.now)
        self.store.save_settings(enabled=True)
        first = self.store.claim_due(now=self.now + timedelta(hours=1))
        with self.assertRaisesRegex(LibraryError, "permalink"):
            self.store.complete_job(first["id"], "media-1", "https://example.com/post")
        self.assertEqual(self.library.get_reel(row["reel_id"])["status"], "approved")
        self.assertEqual(self.library.get_overview()["shared_links"], 0)

    def test_real_metrics_require_confirmed_posts_and_do_not_invent_popularity(self):
        self.ready()
        self.store.plan(now=self.now)
        self.store.save_settings(enabled=True)
        job = self.store.claim_due(now=self.now + timedelta(hours=1))
        with self.assertRaisesRegex(LibraryError, "confirmed published"):
            self.store.record_metrics(job["id"], {"views": 1000})
        self.store.complete_job(job["id"], "media-1", "https://www.instagram.com/reel/post1/")
        self.store.record_metrics(job["id"], {"views": 1000, "likes": 30, "shares": 10}, now=self.now)
        metrics = self.store.list_metrics()
        self.assertEqual(metrics[0]["metrics"]["views"], 1000)
        self.assertEqual(metrics[0]["media_id"], "media-1")
        with self.assertRaisesRegex(LibraryError, "nonnegative"):
            self.store.record_metrics(job["id"], {"views": float("nan")})

    def test_manual_job_counts_toward_the_same_five_daily_limit(self):
        rows = self.ready(7)
        manual = self.store.test_job(rows[0]["reel_id"], now=self.now)
        self.assertEqual(manual["status"], "claimed")
        self.assertFalse(self.store.get_settings()["enabled"])
        self.assertEqual(manual["slot_time"], "08:00")
        self.assertEqual(self.store.plan(days=1, now=self.now)["created"], 4)
        self.assertEqual(len(self.store.list_jobs()), 5)
        self.store.update_job(manual["id"], status="failed", error="Explicit test finished without publication")
        with self.assertRaisesRegex(LibraryError, "five-post limit"):
            self.store.test_job(rows[6]["reel_id"], now=self.now + timedelta(seconds=1))

    def test_manual_test_requires_paused_schedule_and_exact_reviewed_version(self):
        row = self.ready()[0]
        with self.assertRaisesRegex(LibraryError, "changed during review"):
            self.store.test_job(row["reel_id"], version_id=row["version_id"] + 1, now=self.now)
        self.store.save_settings(enabled=True)
        with self.assertRaisesRegex(LibraryError, "Pause automatic"):
            self.store.test_job(row["reel_id"], now=self.now)
        self.assertEqual(self.store.list_jobs(), [])

    def test_manual_test_will_not_take_over_an_existing_scheduled_job(self):
        row = self.ready()[0]
        scheduled = self.store.plan(now=self.now)["jobs"][0]
        with self.assertRaisesRegex(LibraryError, "already has a scheduled"):
            self.store.test_job(row["reel_id"], now=self.now)
        self.assertEqual(self.store.get_job(scheduled["id"])["status"], "scheduled")

    def test_manual_publishing_checkpoint_is_returned_instead_of_replaced(self):
        row = self.ready()[0]
        first = self.store.test_job(row["reel_id"], now=self.now)
        self.store.update_job(first["id"], status="publishing", container_id="12345")
        again = self.store.test_job(row["reel_id"], now=self.now + timedelta(seconds=1))
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(again["container_id"], "12345")
        self.assertEqual(len(self.store.list_jobs()), 1)

    def test_checkpoint_error_redacts_common_access_tokens(self):
        self.ready()
        job = self.store.plan(now=self.now)["jobs"][0]
        saved = self.store.update_job(job["id"], status="failed", error="access_token=secret&foo=ok Bearer token123")
        self.assertNotIn("secret", saved["error"])
        self.assertNotIn("token123", saved["error"])

class DatedSeriesTests(unittest.TestCase):
    setUp = InstagramQueueTests.setUp
    reel = InstagramQueueTests.reel
    connect = InstagramQueueTests.connect

    def setUp(self):
        InstagramQueueTests.setUp(self)
        self.connect()
        self.now = datetime(2026, 12, 3, 2, 30, tzinfo=timezone.utc)
        self.first_window = self.now + timedelta(days=1)

    def payload(self, count=3, approved=True, rights="owned"):
        rows = [self.reel("series-" + str(i), start=i*40, approved=approved, rights=rights) for i in range(count)]
        # Series readiness requires recorded source permission provenance as well as status.
        if rights == "owned":
            self.store.declare_rights(rows[0]["video_id"], "owned", "Fixture source ownership evidence")
        entries = []
        for i, row in enumerate(rows):
            version = self.library.get_reel(row["reel_id"])["versions"][0]
            entries.append({"sequence": i+1, "reel_id": row["reel_id"], "version_id": version["id"],
                            "sha256": version["sha256"], "local_date": "2026-12-04", "slot_time": ["09:00","12:00","15:00"][i]})
        return {"schema_version":1, "series_key":"fixture-series", "account_id":"123456", "time_zone":"Asia/Kolkata",
                "not_before":"2026-12-04T00:00:00+05:30", "authorization_note":"Explicit fixture direction, issue 39", "actor":"assistant", "entries":entries}

    def register(self, **kwargs):
        value = self.payload(**kwargs)
        result = self.store.register_series(value, apply=True, now=self.now)
        return value, result

    def entries(self, now=None):
        return self.store.series_status(now=now or self.now)["entries"]

    def test_future_locks_no_3dec_leak_policy_off_or_manual_test_and_normal_stock_unchanged(self):
        value, _ = self.register()
        before = self.store.get_settings()
        self.assertEqual(self.store.plan(days=30, now=self.now)["created"], 0)
        self.assertTrue(all(not r["eligible"] for r in self.store.ranked_reels()))
        with self.assertRaisesRegex(LibraryError,"not ready"):
            self.store.test_job(value["entries"][0]["reel_id"], now=self.now)
        ordinary = self.reel("ordinary", start=200, approved=True, rights="owned")
        jobs = self.store.plan(days=2, now=self.now)["jobs"]
        self.assertEqual([j["reel_id"] for j in jobs], [ordinary["reel_id"]])
        self.assertEqual(before,self.store.get_settings())

    def test_inclusive_jit_exact_targets_independent_failed_and_missed_no_shift(self):
        value, _ = self.register()
        self.assertEqual(self.store.plan(days=2,now=self.first_window-timedelta(microseconds=1))["created"],0)
        first = self.store.plan(days=2,now=self.first_window)["jobs"][0]
        self.assertEqual(first["reel_id"], value["entries"][0]["reel_id"])
        self.assertEqual(first["slot_time"],"09:00")
        self.assertEqual(self.store.plan(now=self.first_window)["created"],0)
        self.store.update_job(first["id"],status="failed",error="Fixture terminal failure")
        frozen = self.store.get_job(first["id"])
        second = self.store.plan(now=self.first_window+timedelta(hours=3))["jobs"][0]
        self.assertEqual(second["slot_time"],"12:00")
        self.assertEqual(second["reel_id"],value["entries"][1]["reel_id"])
        self.assertEqual(frozen,self.store.get_job(first["id"]))
        self.assertNotIn("queue_policy", second["metadata"])
        self.assertEqual(second["metadata"]["selection"]["basis"],"user_dated_series")
        self.assertIn("user-directed",second["rank_reasons"][0])
        self.assertEqual(self.store.plan(now=self.first_window+timedelta(hours=7))["created"],0)
        self.assertEqual(self.entries(self.first_window+timedelta(hours=7))[2]["state"],"missed")
        self.assertTrue(all(not r["eligible"] for r in self.store.ranked_reels()))

    def test_missed_first_and_blocked_second_do_not_block_ready_third(self):
        value, _ = self.register()
        self.store.clear_approval(value["entries"][1]["reel_id"])
        self.assertEqual(self.store.plan(now=self.first_window+timedelta(hours=3))["created"],0)
        e = self.entries(self.first_window+timedelta(hours=3))
        self.assertEqual(e[0]["state"],"missed")
        self.assertEqual(e[1]["state"],"blocked")
        third = self.store.plan(now=self.first_window+timedelta(hours=6))["jobs"][0]
        self.assertEqual(third["reel_id"],value["entries"][2]["reel_id"])
        self.assertEqual(third["slot_time"],"15:00")

    def test_blocked_committed_slot_has_no_generic_substitute(self):
        value, _ = self.register(count=1,approved=False,rights="unverified")
        ordinary = self.reel("ordinary",start=200,approved=True,rights="owned")
        jobs = self.store.plan(now=self.first_window)["jobs"]
        self.assertEqual([j["slot_time"] for j in jobs],["12:00"])
        self.assertEqual(jobs[0]["reel_id"],ordinary["reel_id"])
        self.assertEqual(self.entries()[0]["state"],"blocked")
        self.assertIn("approved",self.entries()[0]["reason"])
        self.assertFalse(self.library.get_reel(value["entries"][0]["reel_id"])["status"]=="approved")

    def test_registration_idempotent_changed_key_duplicate_slot_reel_frozen_job_conflicts(self):
        import copy
        value, result = self.register(count=1)
        again = self.store.register_series(value,apply=True,now=self.now+timedelta(days=5))
        self.assertTrue(again["idempotent"])
        changed = copy.deepcopy(value); changed["authorization_note"]="Changed direction"
        with self.assertRaisesRegex(LibraryError,"different payload"):
            self.store.register_series(changed,apply=True,now=self.now)
        changed=copy.deepcopy(value);changed["series_key"]="another"
        with self.assertRaisesRegex(LibraryError,"active commitment"):
            self.store.register_series(changed,apply=True,now=self.now)
        job=self.store.plan(now=self.first_window)["jobs"][0]
        with self.assertRaisesRegex(LibraryError,"frozen job"):
            self.store.register_series(changed,apply=True,now=self.now)
        self.assertEqual(job,self.store.get_job(job["id"]))
        self.assertEqual(result["digest"],again["digest"])

    def test_cancel_preview_releases_only_unassigned_and_requires_digest(self):
        value, result=self.register()
        job=self.store.plan(now=self.first_window)["jobs"][0]
        with self.assertRaisesRegex(LibraryError,"expected_digest"):
            self.store.cancel_series("fixture-series",expected_digest="wrong",reason="Fixture")
        reader=InstagramStore.series_reader(self.path)
        before=self.path.read_bytes()
        preview=reader.cancel_series("fixture-series",expected_digest=result["digest"],reason="Cancel remaining")
        self.assertEqual(before,self.path.read_bytes())
        self.assertEqual(len(preview["cancelled_entry_ids"]),2)
        cancelled=self.store.cancel_series("fixture-series",expected_digest=result["digest"],reason="Cancel remaining",apply=True)
        self.assertEqual(cancelled["frozen_jobs"],[{"entry_id":self.entries()[0]["id"],"job_id":job["id"]}])
        self.assertEqual(job,self.store.get_job(job["id"]))
        eligible={r["reel_id"] for r in self.store.ranked_reels() if r["eligible"]}
        self.assertEqual(eligible,{e["reel_id"] for e in value["entries"][1:]})

    def test_stale_version_hash_approval_rights_hold_account_and_schedule_fail_closed(self):
        value,_=self.register(count=1)
        e=value["entries"][0]
        # Each independent gate can block and recover within the same future window.
        self.store.clear_approval(e["reel_id"])
        self.assertEqual(self.store.plan(now=self.first_window)["created"],0)
        self.assertIn("approval",self.entries()[0]["reason"])
        self.store.approve_version(e["reel_id"])
        self.store.declare_rights(1,"unverified","Fixture withdrawal")
        self.assertEqual(self.store.plan(now=self.first_window)["created"],0)
        self.assertIn("permission",self.entries()[0]["reason"])
        self.store.declare_rights(1,"owned","Fixture restore")
        version=self.library.get_reel(e["reel_id"])["versions"][0]
        video=Path(version["local_video_path"]);original=video.read_bytes();video.write_bytes(b"tampered")
        self.assertEqual(self.store.plan(now=self.first_window)["created"],0)
        self.assertIn("hash",self.entries()[0]["reason"])
        video.write_bytes(original)
        self.store.review_reel(e["reel_id"],"blocked",version_id=e["version_id"],note="Manual editorial hold")
        self.assertEqual(self.store.plan(now=self.first_window)["created"],0)
        self.assertIn("hold",self.entries()[0]["reason"])
        self.store.upsert_account("654321","indianrightwing_geopolitics")
        self.assertEqual(self.store.plan(now=self.first_window)["created"],0)
        self.assertTrue(all(not r["eligible"] for r in self.store.ranked_reels()))
        self.assertIn("account",self.store.series_status("123456",now=self.now)["entries"][0]["current_reason"])

    def test_new_current_version_never_falls_back_and_registration_rejects_bad_targets(self):
        import copy
        value,_=self.register(count=1)
        e=value["entries"][0]
        recipe_path=Path(self.library.get_reel(e["reel_id"])["versions"][0]["recipe_path"])
        recipe=json.loads(recipe_path.read_text());recipe["credit"]="New version fixture"
        output=Path(recipe["output_video_path"]);output.write_bytes(b"new-render-bytes")
        recipe["output_sha256"]=hashlib.sha256(output.read_bytes()).hexdigest()
        recipe_path.write_text(json.dumps(recipe));self.library.import_recipe(recipe_path)
        self.assertEqual(self.store.plan(now=self.first_window)["created"],0)
        self.assertIn("version",self.entries()[0]["reason"])
        for field,bad in (("slot_time","10:00"),("local_date","2026-02-30"),("sha256","0"*64)):
            malformed=copy.deepcopy(value);malformed["series_key"]="invalid-"+field;malformed["entries"][0][field]=bad
            with self.assertRaises(LibraryError):self.store.register_series(malformed,now=self.now)
        with self.store._db(immediate=True) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE instagram_series_entries SET target_at='2026-12-05' WHERE id=1")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM instagram_series_events")

    def test_cap_and_slot_collision_preserve_frozen_jobs_and_cancelled_job_identity(self):
        self.register(count=1)
        # Five ordinary jobs were frozen elsewhere before the commitment window.
        for i in range(5):self.reel("ordinary-"+str(i),start=200+i*40,approved=True,rights="owned")
        jobs=self.store.plan(now=self.now)["jobs"]
        # Move fixtures to the target day as prior manual reservations, preserving all
        # real planner-created fields used by this test's frozen-row assertions.
        with self.store._db(immediate=True) as db:
            for i,j in enumerate(jobs):
                db.execute("UPDATE instagram_jobs SET local_date='2026-12-04',scheduled_at=?,slot_time='test' WHERE id=?",((self.first_window+timedelta(minutes=i)).isoformat(timespec="microseconds"),j["id"]))
        frozen=self.store.list_jobs()
        self.assertEqual(self.store.plan(now=self.first_window)["created"],0)
        self.assertIn("cap",self.entries()[0]["reason"])
        self.assertEqual(frozen,self.store.list_jobs())
        # A target collision veto remains even if cancelled: uniqueness/frozen
        # historical jobs are never adopted or rewritten as series reservations.
        with self.store._db(immediate=True) as db:
            db.execute("UPDATE instagram_jobs SET status='cancelled',scheduled_at=? WHERE id=?",((self.first_window+timedelta(hours=1)).isoformat(timespec="microseconds"),jobs[0]["id"]))
        frozen=self.store.list_jobs()
        self.assertEqual(self.store.plan(now=self.first_window)["created"],0)
        self.assertIn("slot",self.entries()[0]["reason"])
        self.assertEqual(frozen,self.store.list_jobs())

    def test_concurrent_registration_is_idempotent_and_creates_no_distant_jobs(self):
        value=self.payload(count=1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _: self.store.register_series(value,apply=True,now=self.now),range(2)))
        self.assertEqual(sum(not r["idempotent"] for r in results),1)
        self.assertEqual(results[0]["series_id"],results[1]["series_id"])
        self.assertEqual(len(self.entries()),1)
        self.assertEqual(self.store.list_jobs(),[])

    def test_atomic_reservation_and_concurrent_calls(self):
        self.register(count=1)
        with patch.object(self.store,"_series_state",side_effect=LibraryError("Fixture transaction rollback")):
            with self.assertRaisesRegex(LibraryError,"rollback"):
                self.store.plan(now=self.first_window)
        self.assertEqual(self.store.list_jobs(),[])
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _: self.store.plan(now=self.first_window),range(2)))
        self.assertEqual(sum(r["created"] for r in results),1)
        self.assertEqual(self.entries()[0]["job_id"],self.store.list_jobs()[0]["id"])

    def test_read_only_preview_status_no_constructor_migrations_clock_override_or_credentials(self):
        import io
        from scripts.instagram_publisher import main
        value=self.payload(count=1)
        path=self.root/"payload.json";path.write_text(json.dumps(value))
        before=self.path.read_bytes()
        with patch("scripts.instagram_publisher.InstagramService",side_effect=AssertionError("No service")),patch("sys.stdout",new_callable=io.StringIO):
            self.assertEqual(main(["--db",str(self.path),"series-register",str(path)]),0)
            self.assertEqual(main(["--db",str(self.path),"series-status"]),0)
        self.assertEqual(before,self.path.read_bytes())
        missing=self.root/"missing.sqlite3"
        self.assertFalse(InstagramStore.series_reader(missing).series_status()["initialized"])
        self.assertFalse(missing.exists())
        value["now"]="2026-12-04T09:00:00+05:30"
        with self.assertRaisesRegex(LibraryError,"clock overrides"):
            InstagramStore.series_reader(self.path).register_series(value)
        plain=self.root/"plain.sqlite3";LibraryStore(plain);before=plain.read_bytes()
        value.pop("now")
        preview=InstagramStore.series_reader(plain).register_series(value)
        self.assertFalse(preview["initialized"])
        self.assertEqual(before,plain.read_bytes())

    def test_claim_final_publish_revalidate_rights_hash_link_and_global_uncertain_guard(self):
        from clip_pipeline.instagram_service import InstagramService
        self.register(count=2)
        first=self.store.plan(now=self.first_window)["jobs"][0]
        self.store.save_settings(enabled=True)
        self.assertIsNone(self.store.claim_due(now=self.first_window+timedelta(minutes=59)))
        claimed=self.store.claim_due(now=self.first_window+timedelta(hours=1))
        self.assertEqual(first["id"],claimed["id"])
        second=self.store.plan(now=self.first_window+timedelta(hours=3))["jobs"][0]
        self.store.update_job(first["id"],status="uncertain")
        frozen=self.store.get_job(first["id"])
        self.assertIsNone(self.store.claim_due(now=self.first_window+timedelta(hours=4)))
        self.assertEqual(frozen,self.store.get_job(first["id"]))
        service=InstagramService.__new__(InstagramService);service.store=self.store
        service._verify_publication_snapshot(second)
        with self.store._db(immediate=True) as db:
            db.execute("UPDATE instagram_source_rights SET evidence='' WHERE video_id=1")
        with self.assertRaises(LibraryError):service._verify_publication_snapshot(second)
        self.store.declare_rights(1,"owned","Fixture restore")
        self.store.update_job(second["id"],metadata={"selection":{"basis":"user_dated_series","entry_id":999}})
        with self.assertRaises(LibraryError):service._verify_publication_snapshot(self.store.get_job(second["id"]))

    def test_malformed_linked_selection_skips_with_reason_and_stops_final_publication(self):
        from clip_pipeline.instagram_service import InstagramService
        self.register(count=2)
        self.store.save_settings(enabled=True)
        service=InstagramService.__new__(InstagramService);service.store=self.store
        for offset,selection in ((0,None),(3,[])):
            with self.subTest(selection=selection):
                job=self.store.plan(now=self.first_window+timedelta(hours=offset))["jobs"][0]
                changed=self.store.update_job(job["id"],metadata={"selection":selection})
                # The final service snapshot check must fail through its existing
                # controlled LibraryError path for both JSON shapes.
                with self.assertRaises(LibraryError):
                    service._verify_publication_snapshot(changed)
                self.assertIsNone(self.store.claim_due(now=self.first_window+timedelta(hours=offset+1)))
                skipped=self.store.get_job(job["id"])
                self.assertEqual(skipped["status"],"skipped")
                self.assertIn("provenance changed",skipped["error"])
                self.assertEqual(skipped["metadata"]["selection"],selection)
                self.assertIsNone(skipped["container_id"])
        self.assertEqual(len(self.store.list_jobs()),2)

    def test_ordinary_unrelated_selection_metadata_retains_claim_and_publication_behavior(self):
        from clip_pipeline.instagram_service import InstagramService
        for i in range(3):
            self.reel("ordinary-selection-"+str(i),start=200+i*40,approved=True,rights="owned")
        jobs=sorted(self.store.plan(now=self.now)["jobs"],key=lambda j:j["scheduled_at"])
        self.store.save_settings(enabled=True)
        service=InstagramService.__new__(InstagramService);service.store=self.store
        for job,selection in zip(jobs,(None,[],{"basis":"unrelated_note","note":"Ordinary metadata"})):
            with self.subTest(selection=selection):
                changed=self.store.update_job(job["id"],metadata={"selection":selection})
                service._verify_publication_snapshot(changed)
                claimed=self.store.claim_due(now=datetime.fromisoformat(job["scheduled_at"]))
                self.assertEqual(claimed["id"],job["id"])
                self.assertEqual(claimed["metadata"]["selection"],selection)
                self.store.update_job(job["id"],status="failed",error="Fixture terminal state releases ordinary account guard")

    def test_ready_cover_free_and_committed_separate_no_exploration_credit_or_extra_cap(self):
        from clip_pipeline.queue_policy import QueuePolicyStore,ready_cover
        self.register()
        policy=QueuePolicyStore(self.path);policy.initialize(now=self.now);policy.set_enabled(True,now=self.now)
        self.assertEqual(self.store.plan(days=30,now=self.now)["created"],0)
        self.assertEqual(self.store.plan(now=self.first_window-timedelta(microseconds=1))["created"],0)
        with self.store._db() as db:cover=ready_cover(db,"123456",self.now)
        self.assertEqual((cover["eligible_unused"],cover["committed_ready"],cover["total"]),(0,3,0))
        job=self.store.plan(now=self.first_window)["jobs"][0]
        with self.store._db() as db:cover=ready_cover(db,"123456",self.first_window)
        self.assertEqual((cover["committed_unassigned"],cover["scheduled_valid"],cover["total"]),(2,1,1))
        plan=policy.rank("readiness",dry_run=False,now=self.first_window)
        self.assertEqual(plan["plan"]["exploration_progress"]["selected_policy_job_ids"],[])
        self.assertNotIn("queue_policy",job["metadata"])



if __name__ == "__main__":
    unittest.main()
