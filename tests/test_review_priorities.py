"""Meaningful frozen-order/provenance checks against isolated real catalogues."""
from copy import deepcopy
import contextlib
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from clip_pipeline.analytics_store import AnalyticsStore
from clip_pipeline.instagram_queue import InstagramStore
from clip_pipeline.knowledge_store import KnowledgeStore
from clip_pipeline.library import LibraryError
from clip_pipeline.review_priorities import ReviewPriorityStore
from scripts.reel_review_priorities import main


class ReviewPriorityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dbpath = self.root / "catalogue.sqlite3"
        self.account = "123456"
        self.now = datetime(2026, 11, 29, tzinfo=timezone.utc)
        self.instagram = InstagramStore(self.dbpath)
        self.instagram.upsert_account(self.account, "indianrightwing_geopolitics", "BUSINESS")
        stamp = self.now.isoformat()
        self.files, self.hashes = {}, {}
        with sqlite3.connect(self.dbpath) as db:
            db.execute("INSERT INTO videos(id,youtube_id,url,title,created_at,updated_at) VALUES(1,'example','https://youtube.com/watch?v=example','Interview',?,?)", (stamp, stamp))
            for rid in (1, 2, 3, 4):
                path = self.root / f"reel-{rid}.mp4"
                path.write_bytes(f"fixture render {rid}".encode())
                self.files[rid] = path
                self.hashes[rid] = hashlib.sha256(path.read_bytes()).hexdigest()
                db.execute("INSERT INTO reels(id,video_id,start_ms,end_ms,question,status,created_at,updated_at) VALUES(?,1,?,?,?,'draft',?,?)", (rid, rid * 1000, rid * 1000 + 30000, f"Question {rid}?", stamp, stamp))
                db.execute("INSERT INTO versions(id,reel_id,question,local_video_path,recipe_path,sha256,recipe_json,created_at) VALUES(?,?,?,?,?,?,?,?)", (rid, rid, f"Question {rid}?", str(path), str(path.with_suffix('.json')), self.hashes[rid], '{}', stamp))
            db.execute("""INSERT INTO instagram_jobs(id,account_id,reel_id,version_id,sha256,local_video_path,question,caption,scheduled_at,local_date,slot_time,time_zone,status,rank_score,rank_reasons_json,media_id,created_at,updated_at)
                VALUES(1,?,4,4,?,?,'Question 4?','Credit',?,'2026-11-28','09:00','Asia/Kolkata','published',50,'[]','800001',?,?)""", (self.account, self.hashes[4], str(self.files[4]), stamp, stamp, stamp))
        self.analytics = AnalyticsStore(self.dbpath)
        job = self.analytics.published_jobs()[0]
        self.snapshot = self.analytics.record_snapshot(job, {"views": {"value": 100, "availability": "available"}}, fetched_at=self.now)["id"]
        self.knowledge = KnowledgeStore(self.dbpath, workspace_root=self.root, clock=lambda: self.now)
        report = self.root / "subprojects/reach-research/reports/initial/strategy-feedback.md"
        report.parent.mkdir(parents=True)
        report.write_text("# Initial strategy\nEarly evidence.\n")
        self.report_path = report
        self.report = self.knowledge.register_report(report, kind="strategy", account_id=self.account, snapshot_ids=[self.snapshot])
        with sqlite3.connect(self.dbpath) as db:
            db.execute("INSERT INTO knowledge_recommendations(id,account_id,external_id,created_at) VALUES(1,?,'RR-11',?)", (self.account, stamp))
            db.execute("INSERT INTO knowledge_recommendation_events(id,recommendation_id,report_version_id,status,data_json,sha256,event_type,actor,note,created_at) VALUES(1,1,?,'proposed','{}',?,'import','fixture','',?)", (self.report['version_id'], 'a' * 64, stamp))
            db.execute("UPDATE knowledge_recommendations SET current_event_id=1 WHERE id=1")
        self.store = ReviewPriorityStore(self.dbpath, clock=lambda: self.now)
        self.payload = {
            "schema_version": 1, "account_id": self.account, "created_at": stamp,
            "title": "Initial insight review order", "strategy": {
                "key": "explanation-led-qa", "version": 1, "title": "Concrete explanations",
                "parameters": [
                    {"key": "explanation", "title": "Explanation", "definition": "Concrete incentives or constraints", "role": "hypothesis", "status": "provisional", "weight": None},
                    {"key": "meaning", "title": "Meaning", "definition": "Keep the qualification", "role": "gate", "weight": None}],
                "review_policy": {"measurement_window_hours": {"target": 36, "tolerance": 6}},
                "decision_policy": {"automatic_reranking": False}},
            "evidence": {"snapshot_ids": [self.snapshot], "report_id": self.report['id'], "recommendation_id": "RR-11",
                         "baseline_age_hours": {"first": 2.463}, "future_measurement_window_applied_to_baseline": False},
            "previous_plan_id": None, "change_type": "baseline", "change_reason": "Initial evidence-led order; no earlier ranks were stored.",
            "ranked_reels": [self.entry(1, 1), self.entry(2, 2)],
            "repair_queue": [{"reel_id": 3, "version_id": 3, "question": "Question 3?", "required_action": "Confirm a disputed word", "hold": "subtitle_check"}],
        }

    def entry(self, rid, rank):
        return {"reel_id": rid, "version_id": rid, "render_sha256": self.hashes[rid], "question": f"Question {rid}?", "rank": rank,
                "rationale": "Explains a concrete constraint", "qualification_to_keep": "Keep if", "next_action": "Review current render", "readiness": "review_next",
                "local_video_path": str(self.files[rid]), "recipe_path": "/not/served.json",
                "parameter_assessments": {"explanation": {"value": "promising", "reason": "Specific mechanism in retained answer"}}}

    def import_baseline(self):
        return self.store.import_plan(self.payload)["plan"]

    def revision(self, previous, change_type="editorial_revision"):
        payload = deepcopy(self.payload)
        payload.update(previous_plan_id=previous['id'], change_type=change_type, change_reason="Explicitly reconsidered order; not new measured evidence")
        payload['ranked_reels'] = [self.entry(2, 1), self.entry(1, 2)]
        return payload

    def test_refuses_new_or_incomplete_catalogue(self):
        absent = self.root / "other.sqlite3"
        with self.assertRaises(LibraryError):
            ReviewPriorityStore(absent)
        self.assertFalse(absent.exists())

    def test_import_is_idempotent_and_does_not_change_operational_state(self):
        with sqlite3.connect(self.dbpath) as db:
            before = {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('instagram_jobs', 'instagram_version_approvals', 'reel_review_events')}
        first = self.store.import_plan(self.payload)
        changed_timestamp = deepcopy(self.payload)
        changed_timestamp['created_at'] = '2026-12-01T00:00:00+00:00'
        changed_timestamp['ranked_reels'][0]['local_video_path'] = '/irrelevant/new/path'
        again = self.store.import_plan(changed_timestamp)
        self.assertTrue(first['created'])
        self.assertFalse(again['created'])
        self.assertEqual(first['plan']['id'], again['plan']['id'])
        self.assertEqual(first['plan']['changes'], {'baseline': True, 'parameters': [], 'ranks': []})
        self.assertNotIn('/irrelevant', json.dumps(first['plan']))
        self.assertNotIn('/not/served', json.dumps(first['plan']))
        self.assertNotIn('local_video_path', json.dumps(first['plan']))
        with sqlite3.connect(self.dbpath) as db:
            self.assertEqual(before, {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in before})
            self.assertEqual(db.execute('SELECT status FROM reels WHERE id=1').fetchone()[0], 'draft')
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_history_relations_are_physically_append_only(self):
        self.import_baseline()
        for table in ('review_priority_plans', 'review_priority_entries', 'review_priority_snapshots'):
            for operation in (f'DELETE FROM {table}', f'UPDATE {table} SET plan_id=plan_id' if table != 'review_priority_plans' else f'UPDATE {table} SET title=title'):
                with self.subTest(operation=operation), sqlite3.connect(self.dbpath) as db:
                    with self.assertRaisesRegex(sqlite3.IntegrityError, 'append-only'):
                        db.execute(operation)

    def test_freezes_report_and_recommendation_versions_across_later_imports(self):
        first = self.import_baseline()
        self.report_path.write_text('# Rewritten strategy\nLater evidence.\n')
        report = self.knowledge.register_report(self.report_path, kind='strategy', account_id=self.account)
        with sqlite3.connect(self.dbpath) as db:
            db.execute("INSERT INTO knowledge_recommendation_events(id,recommendation_id,report_version_id,status,data_json,sha256,event_type,actor,note,created_at) VALUES(2,1,?,'inconclusive','{}',?,'status_change','fixture','later',?)", (report['version_id'], 'b' * 64, self.now.isoformat()))
            db.execute('UPDATE knowledge_recommendations SET current_event_id=2 WHERE id=1')
        again = self.store.import_plan(self.payload)
        self.assertFalse(again['created'])
        self.assertEqual(again['plan']['evidence']['report_version_id'], first['evidence']['report_version_id'])
        self.assertEqual(again['plan']['evidence']['recommendation_event_id'], 1)
        self.assertEqual(again['plan']['evidence']['baseline_age_hours']['first'], 2.463)
        self.assertFalse(again['plan']['evidence']['future_measurement_window_applied_to_baseline'])

    def test_rejects_bad_identity_hash_question_and_missing_file(self):
        for mutate in (lambda p: p['ranked_reels'][0].update(version_id=2),
                       lambda p: p['ranked_reels'][0].update(render_sha256='c' * 64),
                       lambda p: p['ranked_reels'][0].update(question='Invented question?'),
                       lambda p: p['ranked_reels'][0].update(rank=2)):
            payload = deepcopy(self.payload)
            mutate(payload)
            with self.assertRaises(LibraryError):
                self.store.import_plan(payload)
        self.files[1].write_bytes(b'changed file')
        with self.assertRaisesRegex(LibraryError, 'hash'):
            self.store.import_plan(self.payload)

    def test_rejects_cross_account_or_mismatched_evidence_bindings(self):
        for fields in ({'report_id': 999}, {'report_version_id': 999}, {'recommendation_event_id': 999}, {'snapshot_ids': [999]}):
            payload = deepcopy(self.payload)
            payload['evidence'].update(fields)
            with self.assertRaises(LibraryError):
                self.store.import_plan(payload)
        with sqlite3.connect(self.dbpath) as db:
            db.execute("INSERT INTO instagram_accounts(id,username,account_type,connected,metadata_json,connected_at,updated_at) VALUES('999999','other_account','BUSINESS',0,'{}',?,?)", (self.now.isoformat(), self.now.isoformat()))
        payload = deepcopy(self.payload)
        payload['account_id'] = '999999'
        with self.assertRaisesRegex(LibraryError, 'another account'):
            self.store.import_plan(payload)
        first = self.import_baseline()
        self.assertIsNone(self.store.get_plan(first['id'], account_id='999999'))

    def test_revision_requires_latest_predecessor_and_labels_same_evidence_reconsideration(self):
        first = self.import_baseline()
        revision = self.revision(first)
        broken = deepcopy(revision)
        broken['previous_plan_id'] = None
        with self.assertRaisesRegex(LibraryError, 'previous plan'):
            self.store.import_plan(broken)
        broken = deepcopy(revision)
        broken['change_reason'] = ' '
        with self.assertRaises(LibraryError):
            self.store.import_plan(broken)
        new = self.store.import_plan(revision)['plan']
        self.assertEqual(new['change_type'], 'editorial_revision')
        self.assertEqual(new['changes']['ranks'], [
            {'reel_id': 1, 'from_rank': 1, 'to_rank': 2, 'change': 'moved'},
            {'reel_id': 2, 'from_rank': 2, 'to_rank': 1, 'change': 'moved'}])
        self.assertEqual(len(new['history']), 2)
        self.assertEqual([x['reel_id'] for x in self.store.get_plan(first['id'])['ranked_reels']], [1, 2])

    def test_new_evidence_rerank_requires_new_actual_snapshots_and_window_context(self):
        first = self.import_baseline()
        revision = self.revision(first, 'new_evidence')
        with self.assertRaisesRegex(LibraryError, 'additional'):
            self.store.import_plan(revision)
        job = self.analytics.published_jobs()[0]
        second = self.analytics.record_snapshot(job, {'views': {'value': 200, 'availability': 'available'}}, fetched_at=self.now)['id']
        revision['evidence']['snapshot_ids'].append(second)
        with self.assertRaisesRegex(LibraryError, 'window'):
            self.store.import_plan(revision)
        revision['evidence']['window_context'] = 'Actual captures in the declared 30–42 hour window; no missing age is backfilled.'
        self.assertTrue(self.store.import_plan(revision)['created'])

    def test_parameter_changes_need_new_version_and_old_label_cannot_be_redefined(self):
        first = self.import_baseline()
        revision = self.revision(first)
        revision['strategy']['parameters'][0]['definition'] = 'A revised explicit hypothesis'
        with self.assertRaises(LibraryError):
            self.store.import_plan(revision)
        revision['strategy']['version'] = 2
        second = self.store.import_plan(revision)['plan']
        self.assertEqual(second['changes']['parameters'][0]['key'], 'explanation')
        third = self.revision(second)
        third['strategy']['parameters'][0]['definition'] = 'A different v1 definition'
        with self.assertRaisesRegex(LibraryError, 'version label'):
            self.store.import_plan(third)
        # An explicit, labelled return to the identical old definition is visible history.
        third['strategy'] = deepcopy(self.payload['strategy'])
        third['change_type'] = 'correction'
        third['change_reason'] = 'Return to original definition after an explicit correction.'
        self.assertTrue(self.store.import_plan(third)['created'])

    def test_updated_render_or_readiness_does_not_reorder_or_rebind_saved_plan(self):
        first = self.import_baseline()
        stamp = self.now.isoformat()
        with sqlite3.connect(self.dbpath) as db:
            db.execute("UPDATE reels SET status='blocked' WHERE id=1")
            db.execute("INSERT INTO versions(id,reel_id,question,local_video_path,recipe_path,sha256,recipe_json,created_at) VALUES(5,1,'Revised question?',?,'/new.json',?,'{}',?)", (str(self.files[1]), 'd' * 64, stamp))
        read = self.store.get_plan(first['id'])
        self.assertEqual([x['reel_id'] for x in read['ranked_reels']], [1, 2])
        entry = read['ranked_reels'][0]
        self.assertEqual(entry['version_id'], 1)
        self.assertEqual(entry['question'], 'Question 1?')
        self.assertEqual(entry['current_version_id'], 5)
        self.assertEqual(entry['current_status'], 'blocked')
        self.assertTrue(entry['stale'])
        self.assertFalse(entry['ready_for_review'])
        nav = self.store.get_reel_plan_context(first['id'], 1)
        self.assertIsNone(nav['previous'])
        self.assertEqual(nav['next']['reel_id'], 2)
        self.assertIsNone(self.store.get_reel_plan_context(first['id'], 999))
        self.assertIsNone(self.store.get_plan(999))
        self.assertEqual(self.store.list_plans(self.account)[0]['id'], first['id'])

    def test_unknown_parameter_assessments_and_credentials_are_rejected(self):
        payload = deepcopy(self.payload)
        payload['ranked_reels'][0]['parameter_assessments']['invented'] = {'value': 'high', 'reason': 'No definition'}
        with self.assertRaisesRegex(LibraryError, 'declared'):
            self.store.import_plan(payload)
        payload = deepcopy(self.payload)
        payload['strategy']['parameters'][0]['weight'] = 95
        with self.assertRaisesRegex(LibraryError, 'weights'):
            self.store.import_plan(payload)
        payload = deepcopy(self.payload)
        payload['strategy']['access_token'] = 'secret'
        with self.assertRaisesRegex(LibraryError, 'Credentials'):
            self.store.import_plan(payload)

    def test_cli_imports_and_reads_the_same_history_with_safe_errors(self):
        seed = self.root / 'plan.json'
        seed.write_text(json.dumps(self.payload))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(['--db', str(self.dbpath), 'import', str(seed)])
        self.assertEqual(code, 0)
        plan_id = json.loads(output.getvalue())['plan']['id']
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(['--db', str(self.dbpath), 'context', str(plan_id), '1'])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())['next']['reel_id'], 2)
        self.assertNotIn('local_video_path', output.getvalue())
        seed.write_text('{"access_token":"do-not-echo"}')
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            code = main(['--db', str(self.dbpath), 'import', str(seed)])
        self.assertEqual(code, 2)
        self.assertNotIn('do-not-echo', error.getvalue())


if __name__ == '__main__':
    unittest.main()
