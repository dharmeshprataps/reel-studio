"""Actual inspection trust boundary, races, stock budgets and no-network integration."""
import copy
import hashlib
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.automatic_review import AutomaticReviewStore, artifact, evidence_digest, media_artifacts
from clip_pipeline.instagram_queue import InstagramStore
from clip_pipeline.library import LibraryError
from clip_pipeline.queue_policy import QueuePolicyStore, digest, holds


class AutomaticReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "library.sqlite3"
        self.ig = InstagramStore(self.path)
        self.ig.upsert_account("123456", "indianrightwing_geopolitics", "BUSINESS")
        self.auto = AutomaticReviewStore(self.path)
        self.now = datetime(2026, 11, 29, 2, 30, tzinfo=timezone.utc)
        self.receipt = self.root / "role-receipt.json"
        self.receipt.write_text('{"agent_id":"/root/intake", "researcher_agent":"/root/research"}')
        self.roles = {"coordinator": "/root", "intake": "/root/intake", "research": "/root/research", "inspection": "/root/inspector", "review": "/root/reviewer",
                      "intake_receipt": artifact(self.receipt), "research_receipt": artifact(self.receipt), "resource_manifest": artifact(self.receipt)}
        role_manifest = self.root / "roles.json"
        role_manifest.write_text(json.dumps(self.roles))
        self.roles["role_manifest_artifact"] = artifact(role_manifest)
        self.auto.set_enabled(True, now=self.now)

    def reel(self, i, *, approved=False, layout="dominant-v1", real=False, source="jgQH_kplVsc"):
        folder = self.root / f"reel-{i}"
        folder.mkdir()
        path = folder / "reel.mp4"
        if real:
            subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=1080x1920:r=10:d=1", "-f", "lavfi", "-i", "sine=frequency=400:duration=1", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True, capture_output=True)
        else:
            path.write_bytes(f"fixture-video-{i}".encode())
        captions = folder / "captions.srt"
        captions.write_text("1\n00:00:00,000 --> 00:00:01,000\nA complete fixture answer.\n")
        context = folder / "context.json"
        context.write_text(json.dumps({"original_question": "What is the complete answer?", "before": "Original question and referents", "answer": "A complete fixture answer.", "after": "The next question starts."}))
        recipe = {"source_url": "https://www.youtube.com/watch?v=" + source, "start": i * 5, "end": i * 5 + 1, "question": "What is the complete answer?",
                  "output_video_path": str(path), "output_sha256": artifact(path)["sha256"], "captions_path": str(captions), "transcript_path": str(context),
                  "question_layout": layout, "rights": {"status": "owned", "evidence": "Fixture source owned with explicit provenance"}, "credit": "Fixture show · 2026-11-29", "speaker_name": "Fixture speaker"}
        saved = folder / "recipe.json"
        saved.write_text(json.dumps(recipe))
        row = self.ig.library.import_recipe(saved)
        self.ig.declare_rights(row["video_id"], "owned", "Fixture source owned with explicit provenance")
        if approved:
            self.ig.review_reel(row["reel_id"], "approved", now=self.now)
        return row

    def machine(self, row, directory):
        # Unit fixtures exercise provenance rejection; the integration test below
        # uses the real ffmpeg full-decode/extraction path.
        directory.mkdir()
        frames = []
        for i in range(5):
            frame = directory / f"{i}.png"
            frame.write_bytes(f"frame-{i}".encode())
            frames.append({**artifact(frame), "time": i / 5})
        path = directory / "machine.json"
        path.write_text(json.dumps({"fixture": "machine artifacts"}))
        return {"full_decode": "pass", "dimensions": [1080, 1920], "audio_present": True, "duration": 1,
                "frames": frames, "render_sha256": row["sha256"], "version_id": row["version_id"], "artifact_manifest": artifact(path)}

    def prepared(self, reel, *, slot="morning", real=False):
        run = self.auto.begin(slot, self.roles, now=self.now)
        out = self.root / f"prepared-{reel['reel_id']}-{slot}"
        if real:
            result = self.auto.prepare(run["id"], "/root", out, reel_ids=[reel["reel_id"]], now=self.now)
        else:
            with patch("clip_pipeline.automatic_review.media_artifacts", side_effect=self.machine):
                result = self.auto.prepare(run["id"], "/root", out, reel_ids=[reel["reel_id"]], now=self.now)
        return run, result["preparations"][0]

    def receipts(self, prep):
        evidence = copy.deepcopy(prep["evidence_template"])
        evidence.update(inspection_actor="/root/inspector", decision="approve", credit_assessment="Current speaker, fixture show and date inspected in all sampled frames.",
                        source_role_assessment="Source context explicitly identifies the original speaker and answer role.", boundary_assessment="The answer ends completely before the following question, with an inspected margin.")
        frames = prep["machine"]["frames"]
        evidence["visual"] = {"status": "pass", "actual_frame_paths_and_hashes": frames, "sample_times": [r["time"] for r in frames], "findings": "Question and all captions readable; face/crop, fixture source credit and transitions inspected."}
        evidence["meaning"] = {"status": "pass", "original_question_evidence": "Cached context question is exactly What is the complete answer?", "retained_context": "Cached before/after rows establish referents and following question.", "qualifications": [], "answer_and_ending_assessment": "The fixture sentence completes its answer before the next question."}
        path = self.root / f"reel-{prep['reel_id']}" / "context.json"
        evidence["source_context_artifacts"] = [artifact(path)]
        evidence["captions"].update(status="pass", all_retained_cues_checked=True, cached_transcript_provenance="Fixture original caption and complete source context; no recognition repeated.")
        evidence["audio"] = {"assessment": "caption_and_alignment_only", "full_audio_audition": False, "targeted_audition": [], "alignment_artifact": artifact(path), "unresolved": []}
        evidence["factual_verification"] = {"performed": False, "limits": "Fixture source attribution only; independent factual verification not claimed.", "material_unresolved": []}
        hashes = {r["sha256"] for r in frames} | {artifact(path)["sha256"], evidence["captions"]["artifact"]["sha256"], prep["machine"]["artifact_manifest"]["sha256"]}
        review = {"actor": "/root/reviewer", "run_id": prep["run_id"], "verdict": "approved", "evidence_digest": evidence_digest(evidence), "findings": "Independent fixture review covers the exact version, actual named artifacts and specific limitations.", "reviewed_artifact_sha256": sorted(hashes)}
        return evidence, review

    def apply(self, run, prep, evidence=None, review=None):
        if evidence is None:
            evidence, review = self.receipts(prep)
        inspection_file = self.root / ("inspection-" + str(prep["reel_id"]) + ".json")
        review_file = self.root / ("review-" + str(prep["reel_id"]) + ".json")
        clean_e = {k: v for k, v in evidence.items() if k != "inspection_receipt_artifact"}
        clean_r = {k: v for k, v in review.items() if k != "receipt_artifact"}
        inspection_file.write_text(json.dumps(clean_e))
        review_file.write_text(json.dumps(clean_r))
        evidence = {**evidence, "inspection_receipt_artifact": artifact(inspection_file)}
        review = {**review, "receipt_artifact": artifact(review_file)}
        return self.auto.apply(evidence, review, run_id=run["id"], owner="/root", expected_state=prep["state_token"], now=self.now)

    def test_read_paths_and_dry_runs_do_not_mutate_even_without_policy_schema(self):
        path = self.root / "old.sqlite3"
        store = InstagramStore(path)
        store.upsert_account("123456", "indianrightwing_geopolitics")
        with sqlite3.connect(path) as db:
            before = db.iterdump()
            before = list(before)
        cold = AutomaticReviewStore(path)
        self.assertFalse(cold.status(now=self.now)["enabled"])
        cold.preview(now=self.now)
        cold.rank(dry_run=True, now=self.now)
        cold.history()
        with sqlite3.connect(path) as db:
            self.assertEqual(before, list(db.iterdump()))
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='automatic_control'").fetchone())

    def test_atomic_approval_plan_event_and_idempotent_retry(self):
        reel = self.reel(1)
        run, prep = self.prepared(reel)
        result = self.apply(run, prep)
        self.assertEqual(result["ready_cover"]["total"], 1)
        self.assertIsNotNone(result["plan_id"])
        repeated = self.apply(run, prep)
        self.assertTrue(repeated["idempotent"])
        with self.auto.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reel_review_events").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT actor FROM reel_review_events").fetchone()[0], "assistant")
            self.assertEqual(db.execute("SELECT count(*) FROM automatic_evidence").fetchone()[0], 1)

    def test_failed_plan_rolls_back_approval_event_evidence(self):
        reel = self.reel(1)
        run, prep = self.prepared(reel)
        with patch.object(self.auto, "_rank", side_effect=LibraryError("fixture plan unavailable")), self.assertRaises(LibraryError):
            self.apply(run, prep)
        with self.auto.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reel_review_events").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM instagram_version_approvals").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM automatic_evidence").fetchone()[0], 0)

    def test_forged_missing_unreviewed_semantic_or_hash_only_evidence_rejected(self):
        run, prep = self.prepared(self.reel(1))
        original, receipt = self.receipts(prep)
        variants = []
        e = copy.deepcopy(original); e["visual"]["findings"] = "pass"; variants.append(e)
        e = copy.deepcopy(original); e["visual"]["actual_frame_paths_and_hashes"] = []; variants.append(e)
        e = copy.deepcopy(original); e["captions"]["all_retained_cues_checked"] = False; variants.append(e)
        e = copy.deepcopy(original); e["audio"]["full_audio_audition"] = True; variants.append(e)
        e = copy.deepcopy(original); e["audio"]["alignment_artifact"]["sha256"] = "f" * 64; variants.append(e)
        e = copy.deepcopy(original); e["factual_verification"]["material_unresolved"] = ["Uncertain important claim"]; variants.append(e)
        e = copy.deepcopy(original); e["inspection_actor"] = "/root/reviewer"; variants.append(e)
        e = copy.deepcopy(original); e["unresolved_holds"] = ["Ambiguous numeric word or zero-margin tail"]; variants.append(e)
        for e in variants:
            r = {**receipt, "evidence_digest": evidence_digest(e)}
            with self.subTest(e=e), self.assertRaises(LibraryError):
                self.apply(run, prep, e, r)
        for review in ({**receipt, "evidence_digest": "0"*64}, {**receipt, "reviewed_artifact_sha256": []}, {**receipt, "actor": "/root/inspector"}):
            with self.assertRaises(LibraryError):
                self.apply(run, prep, original, review)
        Path(prep["machine"]["frames"][0]["path"]).unlink()
        with self.assertRaisesRegex(LibraryError, "missing"):
            self.apply(run, prep)

    def test_changed_file_rights_recipe_caption_review_and_manual_veto_win(self):
        for mutation in ("file", "rights", "recipe", "captions", "review", "blocked", "archived", "version", "job"):
            with self.subTest(mutation=mutation):
                reel = self.reel(len(list(self.root.glob('reel-*'))) + 1)
                run, prep = self.prepared(reel)
                with self.auto.db() as db:
                    row = dict(db.execute("SELECT * FROM versions WHERE id=?", (reel["version_id"],)).fetchone())
                if mutation == "file": Path(row["local_video_path"]).write_bytes(b"changed")
                if mutation == "rights": self.ig.declare_rights(reel["video_id"], "denied", "Fixture permission withdrawn")
                if mutation == "recipe": Path(row["recipe_path"]).write_text("{}")
                if mutation == "captions": Path(row["captions_path"]).write_text("changed caption")
                if mutation in {"review", "blocked", "archived"}: self.ig.review_reel(reel["reel_id"], "reviewed" if mutation == "review" else mutation, actor="user", note="Concurrent user decision takes precedence", now=self.now)
                if mutation == "version":
                    with self.auto.db(write=True) as db:
                        db.execute("INSERT INTO versions(reel_id,question,local_video_path,recipe_path,captions_path,sha256,recipe_json,created_at) SELECT reel_id,question,local_video_path,recipe_path,captions_path,?,recipe_json,created_at FROM versions WHERE id=?", ("f"*64, row["id"]))
                if mutation == "job":
                    self.ig.review_reel(reel["reel_id"], "approved", now=self.now)
                    self.ig.plan(now=self.now)
                with self.assertRaises(LibraryError): self.apply(run, prep)
                self.auto.finish(run["id"], "/root", findings="Fixture run safely completed after stale precondition.", now=self.now)
                # Use a new local day so run uniqueness remains meaningful.
                self.now += timedelta(days=1)

    def test_existing_explicit_holds_survive_revision_and_initialize_is_idempotent(self):
        reel = self.reel(1)
        self.ig.review_reel(reel["reel_id"], "reviewed", note="Ambiguous number and estimated zero-margin tail require targeted audio", now=self.now)
        self.auto.initialize(self.now)
        self.auto.initialize(self.now)
        with self.auto.db() as db:
            pending = holds(db, reel["reel_id"])
        self.assertEqual(len(pending), 1)
        run=self.auto.begin("morning",self.roles,now=self.now)
        result=self.auto.prepare(run["id"],"/root",self.root/"known-held",reel_ids=[reel["reel_id"]],now=self.now)
        self.assertEqual(result["preparations"],[])
        self.assertEqual(result["held_candidates"][0]["reel_id"],reel["reel_id"])
        self.assertNotIn("evidence_template",result["held_candidates"][0])

    def test_failed_uncertain_or_other_account_jobs_veto_new_approval(self):
        for i, status in enumerate(("failed", "uncertain", "published", "scheduled"), 1):
            reel = self.reel(i, approved=True)
            # Legacy planner is used only to construct existing-job fixtures.
            self.auto.set_enabled(False, now=self.now)
            job = self.ig.plan(now=self.now)["jobs"][0]
            if status == "published":
                self.ig.update_job(job["id"], status="claimed")
                self.ig.complete_job(job["id"], "999", "https://www.instagram.com/reel/fixture/", now=self.now)
            else:
                self.ig.update_job(job["id"], status=status)
            self.ig.library.update_reel_status(reel["reel_id"], "draft")
            self.auto.set_enabled(True, now=self.now)
            result = self.auto.preview(now=self.now, reel_ids=[reel["reel_id"]])
            self.assertEqual(result["candidates"], [])
            self.assertIn("job", result["excluded"][0]["reason"])

    def test_five_per_run_ten_per_local_day_and_shared_target(self):
        # One long run can attempt ten distinct items but approve only five.
        rows = [self.reel(i) for i in range(1, 13)]
        preps = [self.prepared(row) for row in rows[:6]]
        for run, prep in preps[:5]: self.apply(run, prep)
        with self.assertRaisesRegex(LibraryError, "budget/target"):
            self.apply(*preps[5])
        self.auto.finish(preps[0][0]["id"], "/root", findings="Five actual fixture decisions completed within run budget.", now=self.now)
        second = [self.prepared(row, slot="afternoon") for row in rows[6:12]]
        for run, prep in second[:5]: self.apply(run, prep)
        with self.assertRaisesRegex(LibraryError, "budget/target"):
            self.apply(*second[5])
        self.assertEqual(self.auto.status(self.now)["ready_cover"]["total"], 10)
        self.assertEqual(self.ig.daily_review_status(now=self.now)["total_reviewed"], 10)
        self.auto.finish(second[0][0]["id"], "/root", findings="Second fixture run ended after five approvals and day cap.", now=self.now)
        self.ig.clear_approval(rows[0]["reel_id"])
        run, prep = self.prepared(rows[5], slot="evening")
        with self.assertRaisesRegex(LibraryError, "budget/target"):
            self.apply(run, prep)

    def test_concurrent_same_evidence_makes_exactly_one_event(self):
        run, prep = self.prepared(self.reel(1))
        evidence, review = self.receipts(prep)
        inspection = self.root/"concurrent-inspection.json"; inspection.write_text(json.dumps(evidence))
        reviewer = self.root/"concurrent-review.json"; reviewer.write_text(json.dumps(review))
        evidence["inspection_receipt_artifact"] = artifact(inspection)
        review["receipt_artifact"] = artifact(reviewer)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.auto.apply(evidence, review, run_id=run["id"], owner="/root", expected_state=prep["state_token"], now=self.now), range(2)))
        self.assertEqual(sum(bool(r.get("idempotent")) for r in results), 1)
        with self.auto.db() as db: self.assertEqual(db.execute("SELECT count(*) FROM reel_review_events").fetchone()[0], 1)

    def test_expired_lease_never_duplicates_run_and_local_day_does_not_roll(self):
        run, prep = self.prepared(self.reel(1))
        self.now += timedelta(minutes=91)
        with self.assertRaisesRegex(LibraryError, "expired"):
            self.apply(run, prep)
        with self.assertRaisesRegex(LibraryError, "reconciliation"):
            self.auto.begin("afternoon", self.roles, now=self.now)
        receipt = self.root / "recover.json"
        receipt.write_text(json.dumps({"run_id": run["id"], "owner": "/root", "workers_stopped_or_reconciled": True, "findings": "Actual fixture workers stopped; exact run checked before resuming."}))
        self.auto.recover(run["id"], "/root", receipt=artifact(receipt), now=self.now)
        self.apply(run, prep)
        self.now += timedelta(days=1)
        with self.assertRaises(LibraryError): self.auto.begin("morning", self.roles, now=self.now)

    def test_history_append_only_and_role_independence(self):
        for role in ("intake", "research", "inspection", "review"):
            roles = {**self.roles, role: "/root"}
            with self.assertRaises(LibraryError): self.auto.begin("morning", roles, now=self.now)
        run, prep = self.prepared(self.reel(1))
        self.apply(run, prep)
        with self.assertRaises(sqlite3.IntegrityError), self.auto.db(write=True) as db:
            db.execute("DELETE FROM automatic_evidence")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg required")
    def test_real_offline_decode_approval_rank_normal_planner_no_upload(self):
        reel = self.reel(1, real=True)
        run, prep = self.prepared(reel, real=True)
        self.assertEqual(prep["machine"]["dimensions"], [1080, 1920])
        result = self.apply(run, prep)
        job = self.ig.plan(days=2, now=self.now)["jobs"][0]
        self.assertEqual(job["reel_id"], reel["reel_id"])
        self.assertEqual(job["metadata"]["queue_policy"]["plan_id"], result["plan_id"])
        self.assertEqual(job["status"], "scheduled")
        self.assertEqual(self.auto.status(self.now)["ready_cover"]["total"], 1)
        self.assertEqual(self.auto.status(self.now)["ready_cover"]["scheduled_valid"], 1)

    def test_account_switch_disconnect_or_username_change_wins_over_prepared_decision(self):
        for mutation in ("switch", "disconnect", "username"):
            with self.subTest(mutation=mutation):
                if mutation == "switch": self.ig.upsert_account("123456", "indianrightwing_geopolitics")
                if mutation == "disconnect": self.ig.upsert_account("123456", "indianrightwing_geopolitics")
                self.auto.set_enabled(True, now=self.now)
                run, prep = self.prepared(self.reel(len(list(self.root.glob('reel-*'))) + 1))
                if mutation == "switch": self.ig.upsert_account("987654", "indianrightwing_geopolitics")
                if mutation == "disconnect": self.ig.disconnect_account("123456")
                if mutation == "username":
                    with self.auto.db(write=True) as db:
                        data = self.ig.get_settings(); data["expected_username"] = "another_account"
                        db.execute("UPDATE instagram_settings SET data_json=? WHERE id=1", (json.dumps(data),))
                with self.assertRaisesRegex(LibraryError, "account identity"):
                    self.apply(run, prep)
                with self.auto.db() as db: self.assertEqual(db.execute("SELECT count(*) FROM automatic_evidence").fetchone()[0], 0)
                self.auto.finish(run["id"], "/root", findings="Account fixture changed; original worker safely stopped.", now=self.now)
                self.ig.save_settings(expected_username="indianrightwing_geopolitics")
                self.ig.upsert_account("123456", "indianrightwing_geopolitics")
                self.now += timedelta(days=1)

    def test_automatic_origin_account_persists_disabled_policy_and_manual_override_is_explicit(self):
        run, prep = self.prepared(self.reel(1))
        self.apply(run, prep)
        self.auto.finish(run["id"], "/root", findings="Actual fixture approval completed; origin remains scoped.", now=self.now)
        self.auto.set_enabled(False, now=self.now)
        self.ig.upsert_account("987654", "indianrightwing_geopolitics")
        self.assertEqual(self.ig.plan(days=2, now=self.now)["created"], 0)
        self.assertIn("another account", self.ig.ranked_reels()[0]["blockers"][0])
        # An explicit user approval is a new decision, with its own event.
        self.ig.review_reel(prep["reel_id"], "approved", actor="user", note="Explicit manual approval for current fixture account", now=self.now)
        self.assertEqual(self.ig.plan(days=2, now=self.now)["created"], 1)

    def test_completed_begin_and_apply_retries_are_durable_noops_and_stale_recovery_rejected(self):
        run, prep = self.prepared(self.reel(1))
        self.apply(run, prep)
        self.auto.finish(run["id"], "/root", findings="Original slot finished with exact bound fixture evidence.", now=self.now)
        self.assertTrue(self.auto.begin("morning", self.roles, now=self.now)["already_finished"])
        self.assertTrue(self.apply(run, prep)["idempotent"])
        later = self.auto.begin("afternoon", self.roles, now=self.now)
        receipt = self.root / "stale-recovery.json"
        receipt.write_text(json.dumps({"run_id": run["id"], "owner": "/root", "workers_stopped_or_reconciled": True, "findings": "Old fixture worker stopped but newer run now owns the account."}))
        with self.assertRaisesRegex(LibraryError, "Stale recovery"):
            self.auto.recover(run["id"], "/root", receipt=artifact(receipt), now=self.now)
        self.assertEqual(self.auto.status(self.now)["lease"]["run_id"], later["id"])

    def test_unbound_role_and_semantic_receipts_fail_at_backend(self):
        run, prep = self.prepared(self.reel(1))
        evidence, review = self.receipts(prep)
        with self.assertRaisesRegex(LibraryError, "actual path"):
            self.auto.apply(evidence, review, run_id=run["id"], owner="/root", expected_state=prep["state_token"], now=self.now)
        roles = {**self.roles, "inspection": "/root/forged_actor"}
        with self.assertRaisesRegex(LibraryError, "manifest content"):
            self.auto.begin("morning", roles, now=self.now)

    def test_failed_actual_preparation_consumes_attempt_and_records_hold(self):
        reel = self.reel(1)
        run = self.auto.begin("morning", self.roles, now=self.now)
        with patch("clip_pipeline.automatic_review.media_artifacts", side_effect=LibraryError("Actual fixture decode failed; no inspection outcome invented")):
            result = self.auto.prepare(run["id"], "/root", self.root/"failed", reel_ids=[reel["reel_id"]], now=self.now)
        self.assertIn("preparation_hold", result["preparations"][0])
        with self.auto.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM automatic_attempts").fetchone()[0], 1)
            self.assertEqual(len(holds(db, reel["reel_id"])), 1)
            self.assertEqual(db.execute("SELECT count(*) FROM instagram_version_approvals").fetchone()[0], 0)

    def dominant_revision_fixture(self):
        reel = self.reel(1, layout="legacy-single-v1")
        preview = self.auto.preview(now=self.now, reel_ids=[reel["reel_id"]])["candidates"][0]
        original_path = Path(preview["recipe"]["path"])
        original = json.loads(original_path.read_text())
        source = original_path.parent/"source.mp4"
        source.write_bytes(b"cached fixture source")
        # Source path is a normal cached source input, added before the CAS token.
        original["video_path"] = str(source)
        original_path.write_text(json.dumps(original))
        with self.auto.db(write=True) as db: db.execute("UPDATE versions SET recipe_json=? WHERE id=?", (json.dumps(original), reel["version_id"]))
        preview = self.auto.preview(now=self.now, reel_ids=[reel["reel_id"]])["candidates"][0]
        folder = self.root/"new-dominant"; folder.mkdir()
        output = folder/"reel.mp4"; output.write_bytes(b"new dominant fixture render")
        (folder/"captions.srt").write_text((original_path.parent/"captions.srt").read_text())
        revised = {**original, "question_layout":"dominant-v1", "revision_of": str(original_path), "output_video_path": str(output), "output_sha256":artifact(output)["sha256"]}
        path = folder/"recipe.json"; path.write_text(json.dumps(revised))
        return reel,preview,path

    def test_selected_visual_revision_import_cas_prevents_concurrent_user_approval(self):
        reel,preview,path=self.dominant_revision_fixture()
        self.ig.review_reel(reel["reel_id"], "approved", actor="user", now=self.now)
        with self.assertRaisesRegex(LibraryError, "approved/assigned"):
            self.auto.import_dominant_revision(reel["reel_id"], path, expected_state=preview["state_token"], actor="/root/inspector", now=self.now)
        self.assertEqual(self.ig.library.get_reel(reel["reel_id"])["versions"][0]["id"], reel["version_id"])

    def test_ten_distinct_attempts_local_day_boundary_and_manual_helper_stays_capped(self):
        rows = [self.reel(i) for i in range(1,12)]
        for row in rows[:10]: self.prepared(row)
        with self.assertRaisesRegex(LibraryError, "attempt budget"):
            self.prepared(rows[10])
        # Fixed India calendar day has no daylight-saving shifts; this test
        # checks the UTC boundary, not a rolling24h budget.
        from clip_pipeline.instagram_queue import _review_day_bounds
        self.assertNotEqual(_review_day_bounds(now="2026-11-29T18:29:59+00:00")[0], _review_day_bounds(now="2026-11-29T18:30:00+00:00")[0])
        for row in rows[:5]: self.ig.review_reel(row["reel_id"],"reviewed",actor="user",note="Explicit fixture manual review context",now=self.now)
        result = self.ig.review_reel(rows[5]["reel_id"],"reviewed",actor="assistant",note="Legacy helper remains limited to filling five reviews",now=self.now,enforce_daily_quota=True)
        self.assertTrue(result["skipped"])

    def test_generic_boundary_check_needs_specific_positive_margin_and_explicit_zero_tail_cannot_pass(self):
        reel=self.reel(1)
        with self.auto.db() as db: row=dict(db.execute("SELECT * FROM versions WHERE id=?",(reel["version_id"],)).fetchone())
        recipe=json.loads(row["recipe_json"]); recipe["needs_boundary_check"]=True
        Path(row["recipe_path"]).write_text(json.dumps(recipe))
        with self.auto.db(write=True) as db: db.execute("UPDATE versions SET recipe_json=? WHERE id=?",(json.dumps(recipe),reel["version_id"]))
        run,prep=self.prepared(reel)
        evidence,review=self.receipts(prep)
        with self.assertRaises(LibraryError): self.apply(run,prep,evidence,review)
        context=evidence["source_context_artifacts"][0]
        evidence["resolved_concerns"]=[{"key":"needs_boundary_check","status":"resolved","method":"source_context_positive_margin","positive_margin_seconds":.4,"timing_basis":"source_caption_cue","findings":"Actual fixture context completes the answer and ends four-tenths before the saved cut.","artifacts":[context]}]
        review["evidence_digest"]=evidence_digest(evidence)
        self.apply(run,prep,evidence,review)

    def test_targeted_audio_must_bind_current_render_and_real_inspected_range(self):
        run,prep=self.prepared(self.reel(1))
        evidence,review=self.receipts(prep)
        evidence["audio"]={"assessment":"targeted_audition","full_audio_audition":False,"alignment_artifact":evidence["source_context_artifacts"][0],"unresolved":[],
                           "targeted_audition":[{"findings":"Fixture actual inspector reviewed this exact saved ending region.","artifact":prep["render"],"render_sha256":"f"*64,"render_range":[.2,.9]}]}
        review["evidence_digest"]=evidence_digest(evidence)
        with self.assertRaisesRegex(LibraryError,"bind actual current render"):
            self.apply(run,prep,evidence,review)
        evidence["audio"]["targeted_audition"][0]["render_sha256"]=evidence["render_sha256"]
        review["reviewed_artifact_sha256"].append(evidence["render_sha256"])
        review["evidence_digest"]=evidence_digest(evidence)
        self.apply(run,prep,evidence,review)

    def test_activation_slot_before08_does_not_consume_scheduled_morning_run_or_model(self):
        early=self.now-timedelta(hours=4)
        run=self.auto.begin("activation",self.roles,now=early)
        self.auto.rank("readiness",dry_run=False,now=early)
        self.assertFalse(self.auto.rank("daily",dry_run=False,now=early)["due"])
        self.auto.finish(run["id"],"/root",findings="Initial activation fixture complete; scheduled morning remains due.",now=early)
        morning=self.auto.begin("morning",self.roles,now=self.now)
        self.assertNotEqual(run["id"],morning["id"])
        evaluated=self.auto.rank(due_only=True,dry_run=False,now=self.now)
        self.assertIn("model_id",evaluated)
        with self.auto.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM queue_evaluation_events").fetchone()[0],1)

    def test_typography_import_rejects_changed_negation_and_subtitle_corrections_then_accepts_identical_caption(self):
        reel,preview,path=self.dominant_revision_fixture()
        captions=path.parent/"captions.srt"
        original_captions=captions.read_bytes()
        original_recipe=path.read_text()
        captions.write_text("1\n00:00:00,000 --> 00:00:01,000\nA CHANGED answer with negation removed.\n")
        with self.assertRaisesRegex(LibraryError,"changed retained captions"):
            self.auto.import_dominant_revision(reel["reel_id"],path,expected_state=preview["state_token"],actor="/root/inspector",now=self.now)
        captions.write_bytes(original_captions)
        recipe=json.loads(original_recipe); recipe["subtitle_corrections"]={"not possible":"possible"}
        path.write_text(json.dumps(recipe))
        with self.assertRaisesRegex(LibraryError,"subtitle_corrections"):
            self.auto.import_dominant_revision(reel["reel_id"],path,expected_state=preview["state_token"],actor="/root/inspector",now=self.now)
        path.write_text(original_recipe)
        result=self.auto.import_dominant_revision(reel["reel_id"],path,expected_state=preview["state_token"],actor="/root/inspector",now=self.now)
        self.assertTrue(result["new_review_required"])
        self.assertEqual(result["previous_version_id"],reel["version_id"])
        with self.auto.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM automatic_revision_events").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM instagram_version_approvals").fetchone()[0],0)

    def test_unrelated_playable_audio_cannot_resolve_explicit_linguistic_hold(self):
        reel=self.reel(1)
        run=self.auto.begin("activation",self.roles,now=self.now)
        held=self.auto.record_hold(reel["reel_id"],category="linguistic",reason="Explicit numeric word requires actual targeted source audition.",actor="/root/inspector",evidence=artifact(self.receipt),now=self.now)
        with self.auto.db() as db:
            hold=dict(db.execute("SELECT * FROM automatic_hold_events WHERE id=?",(held["hold_id"],)).fetchone())
            row=dict(db.execute("SELECT * FROM versions WHERE id=?",(reel["version_id"],)).fetchone())
        unrelated=self.root/"unrelated.mp4"; unrelated.write_bytes(b"unrelated fixture audio material")
        resolution={"hold_id":held["hold_id"],"hold_category":"linguistic","version_id":row["id"],"render_sha256":row["sha256"],"inspection_actor":"/root/inspector","review_actor":"/root/reviewer","authorization":"Issue29 permits resolving only actual independently reviewed evidence.","findings":"This deliberately unrelated fixture artifact must not clear the held word.","artifacts":[artifact(unrelated)],
                    "targeted_resolving_evidence":[{"kind":"targeted_audio_audition","findings":"Fixture claims this region resolves the word but actual artifact belongs elsewhere.","source_range":[5,6],"render_sha256":row["sha256"],"artifact":artifact(unrelated)}]}
        review=self.root/"hold-review.json"
        review.write_text(json.dumps({"actor":"/root/reviewer","hold_id":held["hold_id"],"hold_digest":digest(hold),"resolution_digest":evidence_digest(resolution),"verdict":"approved"}))
        resolution["independent_review_receipt"]=artifact(review)
        path=self.root/"hold-resolution.json"; path.write_text(json.dumps(resolution))
        with self.assertRaisesRegex(LibraryError,"actual current render or verified cached parent"):
            self.auto.resolve_hold(held["hold_id"],receipt=artifact(path),now=self.now)
        with self.auto.db() as db: self.assertEqual(len(holds(db,reel["reel_id"])),1)

    def test_preinitialization_readonly_holds_are_truthful_and_outside_selection(self):
        path=self.root/"pre-policy.sqlite3"
        cold_ig=InstagramStore(path); cold_ig.upsert_account("123456","indianrightwing_geopolitics")
        reel=self.reel(1)
        # Import the actual fixture media/recipe into a separate pre-policy catalogue.
        with self.auto.db() as db: recipe_path=db.execute("SELECT recipe_path FROM versions WHERE id=?",(reel["version_id"],)).fetchone()[0]
        cold_reel=cold_ig.library.import_recipe(recipe_path)
        cold_ig.review_reel(cold_reel["reel_id"],"reviewed",note="Explicit numeric word and zero-margin tail remain held",now=self.now)
        cold=AutomaticReviewStore(path)
        with sqlite3.connect(path) as db: before=list(db.iterdump())
        status=cold.status(self.now); preview=cold.preview(now=self.now)
        self.assertEqual(len(status["holds"]),1)
        self.assertFalse(status["holds"][0]["persisted"])
        self.assertEqual(preview["candidates"],[])
        self.assertEqual(preview["held_candidates"][0]["holds"][0]["reason"],status["holds"][0]["reason"])
        with sqlite3.connect(path) as db: self.assertEqual(before,list(db.iterdump()))

    def test_null_permission_provenance_and_null_credit_are_missing_not_text(self):
        reel=self.reel(1)
        with self.auto.db(write=True) as db:
            row=dict(db.execute("SELECT * FROM versions WHERE id=?",(reel["version_id"],)).fetchone())
            recipe=json.loads(row["recipe_json"]); recipe["rights"]["evidence"]=None
            Path(row["recipe_path"]).write_text(json.dumps(recipe))
            db.execute("UPDATE versions SET recipe_json=? WHERE id=?",(json.dumps(recipe),row["id"]))
            db.execute("DELETE FROM instagram_source_rights WHERE video_id=?",(reel["video_id"],))
        preview=self.auto.preview(now=self.now)
        self.assertEqual(preview["candidates"],[])
        self.assertIn("provenance missing",preview["excluded"][0]["reason"])
        self.ig.declare_rights(reel["video_id"],"owned","Actual textual fixture ownership declaration restored")
        recipe["credit"]=None
        Path(row["recipe_path"]).write_text(json.dumps(recipe))
        with self.auto.db(write=True) as db: db.execute("UPDATE versions SET recipe_json=? WHERE id=?",(json.dumps(recipe),row["id"]))
        preview=self.auto.preview(now=self.now)
        self.assertEqual(preview["candidates"],[])
        self.assertIn("credit",preview["excluded"][0]["reason"])
