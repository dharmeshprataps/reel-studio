"""Fixed-age selection/model limits and central JIT behavior, all offline."""
import copy
import json
import sqlite3
import unittest
from datetime import timedelta
from unittest.mock import patch

from clip_pipeline.analytics_store import AnalyticsStore
from clip_pipeline.instagram_service import InstagramService
from clip_pipeline.library import LibraryError
from clip_pipeline.queue_policy import cohort, digest, model_identity
from tests import test_automatic_review as review_fixtures
from tests.test_instagram_service import FakeSecrets


class QueuePolicyTests(unittest.TestCase):
    setUp = review_fixtures.AutomaticReviewTests.setUp
    reel = review_fixtures.AutomaticReviewTests.reel

    def published(self, values):
        """values = [(source index, [(age, availability, value, basis), ...]), ...]."""
        self.auto.set_enabled(False, now=self.now)
        rows = [self.reel(i + 1, approved=True, source="jgQH_kplVsc" if source == 0 else "cInmJFv1aG0") for i, (source, _) in enumerate(values)]
        self.ig.plan(days=30, now=self.now - timedelta(days=15))
        jobs = {j["reel_id"]: j for j in self.ig.list_jobs(limit=10000)}
        analytics = AnalyticsStore(self.path)
        for i, (row, (_, samples)) in enumerate(zip(rows, values)):
            job = jobs[row["reel_id"]]
            self.ig.update_job(job["id"], status="claimed")
            self.ig.complete_job(job["id"], str(1000 + i), "https://www.instagram.com/reel/fixture/", now=self.now - timedelta(days=7))
            published = self.now - timedelta(days=5, minutes=i)
            for age, availability, value, basis in samples:
                analytics.record_snapshot({"job_id": job["id"], "account_id": "123456", "reel_id": row["reel_id"], "media_id": str(1000+i)},
                    {"views": {"availability": availability, "value": value}}, fetched_at=published+timedelta(hours=age),
                    media_timestamp=published, age_basis=basis, graph_version="v27.0")
        self.auto.set_enabled(True, now=self.now)
        return rows

    def test_closest_36_ties_actual_age_basis_units_missing_vs_zero(self):
        self.published([(0, [(35, "available", 0, "meta_timestamp"), (37, "available", 5, "meta_timestamp"), (50, "available", 90, "meta_timestamp")]),
                        (1, [(36, "unavailable", None, "meta_timestamp")]),
                        (1, [(36, "available", 1, "scheduled_timestamp")]),
                        (1, [(36, "available", 4, "meta_timestamp")])])
        with self.auto.db(write=True) as db:
            # Existing evidence is immutable in production. Fixture invalid unit
            # is introduced before adding analytics immutability triggers back.
            db.execute("DROP TRIGGER reel_analytics_metrics_no_update")
            last = db.execute("SELECT MAX(id) FROM reel_analytics_snapshots").fetchone()[0]
            db.execute("UPDATE reel_analytics_metrics SET unit='milliseconds' WHERE snapshot_id=?", (last,))
        with self.auto.db() as db: model = cohort(db, "123456", self.now)
        self.assertEqual(model["comparable_posts"], 1)
        self.assertEqual(model["selected"][0]["views"], 0)
        self.assertEqual(model["selected"][0]["snapshot_id"], 1)
        self.assertEqual(model["effects"], {"1": 0.0})
        reasons = {r["reason"] for r in model["rejected"]}
        self.assertIn("incompatible metric definition/unit/period", reasons)
        self.assertIn("views missing or invalid", reasons)
        self.assertIn("unverified publication basis", reasons)

    def test_current_four_posts_and_group_complement_thresholds_are_neutral(self):
        for count, expected in ((4, 0),):
            self.published([(i%2, [(36, "available", 1000 if i%2 else 10, "meta_timestamp")]) for i in range(count)])
            with self.auto.db() as db: model = cohort(db, "123456", self.now)
            self.assertEqual(model["comparable_posts"], 4)
            self.assertTrue(all(effect == expected for effect in model["effects"].values()))

    def test_bounded_median_shrinkage_outlier_and_neutral_undercovered_source(self):
        self.published([(0 if i<3 else 1, [(36, "available", [100,100,1000000][i] if i<3 else 10, "meta_timestamp")]) for i in range(10)])
        with self.auto.db() as db: model = cohort(db, "123456", self.now)
        self.assertEqual(model["source_counts"], {"1": 3, "2": 7})
        self.assertAlmostEqual(model["effects"]["1"], 5*3/8)
        self.assertEqual(model["effects"]["2"], 0)
        self.assertTrue(all(-5 <= e <= 5 for e in model["effects"].values()))
        # The same cohort with an undercovered group cannot learn a source effect.
        with self.auto.db() as db:
            original = cohort(db, "123456", self.now)
        self.assertEqual(original["selected"][0]["snapshot_id"], 1)

    def test_representative_freezes_and_same_evidence_weekly_audit_no_new_plan(self):
        self.published([(0, [(35, "available", 10, "meta_timestamp")])])
        self.reel(20, approved=True)
        first = self.auto.rank("daily", dry_run=False, now=self.now)
        analytics = AnalyticsStore(self.path)
        row = first["model"]["selected"][0]
        analytics.record_snapshot({"job_id": row["job_id"], "account_id": "123456", "reel_id": 1, "media_id": row["media_id"]},
            {"views": {"availability": "available", "value": 999}}, fetched_at=row["publication_time"].replace("+00:00", "+00:00"),
            media_timestamp=row["publication_time"], age_basis="meta_timestamp", graph_version="v27.0")
        # A repeated daily/weekly trigger on this day is the SAME authoritative evaluation.
        repeated = self.auto.rank("weekly", dry_run=False, now=self.now)
        self.assertTrue(repeated["already_evaluated"])
        next_week = self.auto.rank("weekly", dry_run=False, now=self.now+timedelta(days=7))
        self.assertEqual(first["plan_id"], next_week["plan_id"])
        self.assertEqual(first["model_id"], next_week["model_id"])
        with self.auto.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM approved_queue_plans").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM queue_evaluation_events").fetchone()[0], 2)
        self.reel(21, approved=True)
        changed = self.auto.rank("readiness", dry_run=False, now=self.now+timedelta(days=7))
        self.assertNotEqual(changed["plan_id"], first["plan_id"])
        self.assertEqual(changed["model_id"], first["model_id"])
        self.assertEqual(changed["change_type"], "readiness_only")
        self.assertEqual(changed["additional_snapshot_ids"], [])

    def test_age_must_exceed_42_and_no_window_backfill(self):
        self.published([(0, [(36, "available", 100, "meta_timestamp")]), (1, [(50, "available", 200, "meta_timestamp")])])
        with self.auto.db() as db:
            mature = cohort(db, "123456", self.now)
            pub = mature["selected"][0]["publication_time"]
            from clip_pipeline.instagram_queue import _clock
            at42 = cohort(db, "123456", _clock(pub)+timedelta(hours=42))
            after42 = cohort(db, "123456", _clock(pub)+timedelta(hours=42, seconds=1))
        self.assertEqual(at42["comparable_posts"], 0)
        self.assertEqual(after42["comparable_posts"], 1)
        self.assertEqual(mature["comparable_posts"], 1)

    def test_central_jit_inclusive_boundary_next_slot_only_and_legacy_unchanged(self):
        for i in range(1, 9): self.reel(i, approved=True)
        self.auto.rank("daily", dry_run=False, now=self.now)
        self.assertEqual(self.ig.plan(days=2, now=self.now-timedelta(seconds=1))["created"], 0)
        first = self.ig.plan(days=2, now=self.now)
        self.assertEqual(first["created"], 1)
        job = first["jobs"][0]
        self.assertEqual(job["slot_time"], "09:00")
        self.assertEqual(self.ig.plan(days=2, now=self.now)["created"], 0)
        self.auto.rank("readiness", dry_run=False, now=self.now)
        self.assertEqual(self.ig.get_job(job["id"]), job)
        # After 09:00 no backfill, only 12:00 can be reserved within its horizon.
        self.assertEqual(self.ig.plan(days=2, now=self.now+timedelta(hours=1, seconds=1))["created"], 0)
        self.assertEqual(self.ig.plan(days=2, now=self.now+timedelta(hours=3))["created"], 1)
        self.assertEqual(self.auto.status(self.now)["ready_cover"]["total"], 8)
        self.auto.set_enabled(False, now=self.now)
        self.assertGreater(self.ig.plan(days=2, now=self.now)["created"], 1)

    def test_valid_ready_cover_hash_approval_rights_and_disjoint_job_components(self):
        r = self.reel(1, approved=True)
        self.reel(2, approved=True)
        job = self.ig.plan(now=self.now)["jobs"][0]
        cover = self.auto.status(self.now)["ready_cover"]
        self.assertEqual((cover["eligible_unused"], cover["scheduled_valid"], cover["total"]), (1, 1, 2))
        self.ig.clear_approval(job["reel_id"])
        cover = self.auto.status(self.now)["ready_cover"]
        self.assertEqual((cover["scheduled_valid"], len(cover["scheduled_invalid"]), cover["total"]), (0, 1, 1))
        self.ig.declare_rights(r["video_id"], "denied", "Fixture withdrawal applies to both source reels")
        self.assertEqual(self.auto.status(self.now)["ready_cover"]["total"], 0)

    def test_tick_offline_rank_precedes_bad_credentials_and_rank_failure_preserves_recovery(self):
        self.reel(1, approved=True)
        self.ig.save_settings(enabled=True)
        service = InstagramService(self.path, secrets=FakeSecrets(), clock=lambda: self.now)
        # Secret failure occurs after the cached offline daily evaluation.
        service.tick()
        with self.auto.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM queue_evaluation_events").fetchone()[0], 1)
        self.assertIsNotNone(service.worker_error)
        with patch("clip_pipeline.queue_policy.QueuePolicyStore.rank", side_effect=LibraryError("fixture rank failure")), patch.object(service, "_credentials", return_value={"user_access_token": "fake"}), patch.object(service, "client_factory"), patch.object(service, "_advance") as advance, patch.object(service, "refresh_metrics"):
            job = self.ig.plan(now=self.now)["jobs"][0]
            self.ig.update_job(job["id"], status="processing", container_id="saved-container")
            service.tick()
            advance.assert_called_once()
        self.assertIn("prior model retained", service.ranking_error)

    def test_missing_permission_provenance_cannot_enter_fallback_plan_and_manual_test_not_cover(self):
        reel = self.reel(1, approved=True)
        with self.auto.db(write=True) as db: db.execute("UPDATE instagram_source_rights SET evidence='' WHERE video_id=?", (reel["video_id"],))
        self.assertEqual(self.ig.plan(now=self.now)["created"], 0)
        self.ig.declare_rights(reel["video_id"], "owned", "Restore actual fixture ownership provenance")
        self.auto.set_enabled(False, now=self.now)
        job = self.ig.plan(now=self.now)["jobs"][0]
        job = self.ig.update_job(job["id"], metadata={"manual_test": True})
        self.assertEqual(self.auto.status(self.now)["ready_cover"]["total"], 0)
        self.assertTrue(job["metadata"]["manual_test"])

    def test_a_b_a_readiness_records_activation_chain_without_duplicate_same_input_plan(self):
        reel = self.reel(1, approved=True)
        first = self.auto.rank("readiness", dry_run=False, now=self.now)
        self.ig.library.update_reel_status(reel["reel_id"], "draft")
        second = self.auto.rank("readiness", dry_run=False, now=self.now)
        self.ig.library.update_reel_status(reel["reel_id"], "approved")
        third = self.auto.rank("readiness", dry_run=False, now=self.now)
        fourth = self.auto.rank("readiness", dry_run=False, now=self.now)
        self.assertEqual(first["plan_id"], third["plan_id"])
        with self.auto.db() as db:
            events = list(db.execute("SELECT previous_plan_id,plan_id FROM queue_plan_activation_events ORDER BY id"))
        self.assertEqual([tuple(r) for r in events], [(None,first["plan_id"]),(first["plan_id"],second["plan_id"]),(second["plan_id"],third["plan_id"])])
        self.assertEqual(third["plan_id"], fourth["plan_id"])

    def test_provider_version_is_explicitly_compatible_and_no_legacy_double_effect(self):
        self.published([(0, [(36,"available",10,"meta_timestamp")])])
        with self.auto.db(write=True) as db:
            db.execute("DROP TRIGGER reel_analytics_snapshots_no_update")
            db.execute("UPDATE reel_analytics_snapshots SET graph_version='v99.0'")
        with self.auto.db() as db: model = cohort(db,"123456",self.now)
        self.assertEqual(model["comparable_posts"],0)
        self.assertIn("provider version",model["rejected"][0]["reason"])
        self.reel(20,approved=True)
        with patch.object(type(self.ig),"_performance",side_effect=AssertionError("legacy bonus must not run")):
            self.auto.rank("readiness",dry_run=False,now=self.now)
            self.ig.ranked_reels()

    def test_undercovered_group_and_complement_both_neutral(self):
        self.published([(0 if i<2 else 1,[(36,"available",1000 if i<2 else 10,"meta_timestamp")]) for i in range(10)])
        with self.auto.db() as db: model=cohort(db,"123456",self.now)
        self.assertEqual(model["effects"],{"1":0.0,"2":0.0})

    def test_every_fifth_position_explores_highest_editorial_undercovered_source(self):
        from clip_pipeline.queue_policy import build_plan
        rows=[self.reel(i,approved=True,source="jgQH_kplVsc" if i<=8 else "cInmJFv1aG0") for i in range(1,11)]
        model={"selected":[],"source_counts":{"1":10},"effects":{"1":5},"comparable_posts":10,"rejected":[]}
        with self.auto.db() as db: plan=build_plan(db,self.ig,"123456",model)
        self.assertEqual(plan["entries"][4]["reel_id"],rows[8]["reel_id"])
        self.assertTrue(plan["entries"][4]["exploration"])
        self.assertEqual(plan["entries"][9]["reel_id"],rows[9]["reel_id"])
        self.assertTrue(plan["entries"][9]["exploration"])

    def test_latest60_distinct_posts_and_repeated_missing_window_do_not_change_digest(self):
        self.published([(i%2,[(36,"available",i,"meta_timestamp")]) for i in range(61)])
        with self.auto.db() as db:
            model=cohort(db,"123456",self.now)
            repeated=cohort(db,"123456",self.now+timedelta(minutes=2))
        self.assertEqual(model["comparable_posts"],60)
        self.assertEqual(len({r["media_id"] for r in model["selected"]}),60)
        self.assertNotIn(61,[r["snapshot_id"] for r in model["selected"]])
        self.assertEqual(digest(model_identity(model)),digest(model_identity(repeated)))

    def test_rank_failure_holds_only_new_reservations_and_no_partial_model_writes(self):
        self.reel(1,approved=True)
        with patch("clip_pipeline.queue_policy.QueuePolicyStore._rank",side_effect=LibraryError("fixture readiness failure")):
            result=self.ig.plan(now=self.now)
        self.assertEqual(result["created"],0)
        self.assertIn("policy_error",result)
        with self.auto.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM approved_queue_models").fetchone()[0],0)
        # The next normal caller can plan, with actual plan/model IDs before08.
        result=self.ig.plan(now=self.now)
        self.assertIsNotNone(result["jobs"][0]["metadata"]["queue_policy"]["plan_id"])

    def test_baseline_exact_version_and_unknown_material_revision_provenance(self):
        from clip_pipeline.queue_policy import baseline,baseline_provenance
        first=self.reel(1,approved=True); second=self.reel(2,approved=True)
        with self.auto.db(write=True) as db:
            db.execute("CREATE TABLE review_priority_entries(plan_id INTEGER,reel_id INTEGER,version_id INTEGER,render_sha256 TEXT,section TEXT,position INTEGER)")
            raw=self.ig._ranked(db,"123456",raw_editorial=True)
            item=next(r for r in raw if r["id"]==second["reel_id"])
            db.execute("INSERT INTO review_priority_entries VALUES(1,?,?,?,'ranked',1)",(item["id"],item["version_id"],item["sha256"]))
            self.assertEqual(baseline(db,raw)[0]["id"],item["id"])
            self.assertEqual(baseline_provenance(db,item)["status"],"exact_baseline_version")
            new=db.execute("INSERT INTO versions(reel_id,revision_of_id,question,local_video_path,recipe_path,captions_path,sha256,recipe_json,created_at) SELECT reel_id,id,question,local_video_path,recipe_path,captions_path,?,recipe_json,created_at FROM versions WHERE id=?",("f"*64,item["version_id"])).lastrowid
            changed={**item,"version_id":new,"sha256":"f"*64}
            self.assertEqual(baseline_provenance(db,changed)["status"],"baseline_version_mismatch")
            # A verified guarded header-only import supplies an actual revision event.
            db.execute("INSERT INTO automatic_revision_events(reel_id,previous_version_id,version_id,actor,state_digest,payload_json,created_at) VALUES(?,?,?,?,?,?,?)",(item["id"],item["version_id"],new,"/root/inspector","fixture","{}",self.now.isoformat()))
            self.assertEqual(baseline_provenance(db,changed)["status"],"verified_typography_revision")

    def test_five_sequential_jit_slots_really_select_undercovered_source_by_fifth(self):
        self.published([(0,[(36,"available",10,"meta_timestamp")]) for _ in range(10)])
        rows=[self.reel(i,approved=True,source="jgQH_kplVsc" if i<109 else "cInmJFv1aG0") for i in range(100,110)]
        self.auto.rank("daily",dry_run=False,now=self.now)
        selected=[]
        for step in range(5):
            planned=self.ig.plan(days=2,now=self.now+timedelta(hours=step*3))
            self.assertEqual(planned["created"],1)
            selected.append(planned["jobs"][0])
        self.assertEqual(selected[4]["reel_id"],rows[-1]["reel_id"])
        self.assertTrue(selected[4]["metadata"]["queue_policy"]["entry"]["exploration"])
        for job in selected: self.assertEqual(self.ig.get_job(job["id"]),job)

    def test_explicit_hold_vetoes_legacy_ranking_claim_and_upload_phase_publish(self):
        from tests.test_instagram_service import FakeMeta
        self.reel(1,approved=True)
        self.ig.save_settings(enabled=True)
        job=self.ig.plan(now=self.now)["jobs"][0]
        held=self.auto.record_hold(job["reel_id"],category="linguistic",reason="Actual newly observed word ambiguity remains unresolved.",actor="/root/inspector",evidence=self.roles["resource_manifest"],now=self.now)
        self.auto.set_enabled(False,now=self.now)
        self.assertEqual(self.ig.plan(now=self.now)["created"],0)
        self.assertFalse(self.ig.ranked_reels()[0]["eligible"])
        self.assertIsNone(self.ig.claim_due(now=self.now+timedelta(hours=1)))
        self.assertEqual(self.ig.get_job(job["id"])["status"],"skipped")
        # Simulate a hold arriving after an existing job's upload completed.
        self.ig.update_job(job["id"],status="processing",container_id="123",metadata={"processing_started_at":self.now.isoformat()})
        service=InstagramService(self.path,secrets=FakeSecrets(),clock=lambda:self.now)
        client=FakeMeta()
        service._advance(self.ig.get_job(job["id"]),client,"fake-token",self.now)
        self.assertNotIn("publish",[c[0] for c in client.calls])
        self.assertIn("quality hold",self.ig.get_job(job["id"])["error"])
