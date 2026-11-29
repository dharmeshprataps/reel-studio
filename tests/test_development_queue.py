"""Concurrency, fencing, recovery and independent-review checks in temporary DBs."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import contextlib
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from clip_pipeline.development_queue import DevelopmentQueue, DevelopmentQueueError
from scripts.reel_development_queue import main
from test_development_fixtures import ready_ticket, worker_result, intake


class DevelopmentQueueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name); self.db = self.root / "queue.sqlite3"
        self.now = datetime(2026,11,29,tzinfo=timezone.utc)
        self.queue = DevelopmentQueue(self.db,clock=lambda:self.now)
        self.payload = {"ticket_key":"owner/reel-studio#1", "board_id":"1", "github_url":"https://github.com/owner/reel-studio/issues/1", "title":"Bounded task", "state":"ready", "scope":"code", "eligible":True, "revision":"a"*40, "dependencies":[], "metadata":{"acceptance":["run checks"]}}

    def ticket(self,key=None,**updates):
        payload=deepcopy(self.payload)
        if key:payload['ticket_key']=key
        payload.update(updates)
        return ready_ticket(self.queue,payload)

    def complete(self,run_id,token,result):
        return self.queue.complete(run_id,token,worker_result(result))

    def claim(self,stage="implementation",agent="implementer",key=None):
        return self.queue.claim(key or self.payload['ticket_key'],stage,agent)

    def bind(self,run,thread="worker-one"):
        return self.queue.bind(run['run_id'],run['token'],thread)

    def finish_implementation(self,sha="b"*40,agent="implementer"):
        run=self.claim(agent=agent); self.bind(run)
        self.complete(run['run_id'],run['token'],{"head_sha":sha,"checks":["unit"]})
        return run

    def test_upsert_is_idempotent_and_credentials_rejected(self):
        first=self.queue.upsert_ticket(self.payload); second=self.queue.upsert_ticket(self.payload)
        self.assertTrue(first['created']); self.assertFalse(second['changed'])
        with sqlite3.connect(self.db) as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM development_events').fetchone()[0],1)
        payload=deepcopy(self.payload);payload['metadata']={'access_token':'private'}
        with self.assertRaises(DevelopmentQueueError):self.queue.upsert_ticket(payload)
        self.assertNotIn('token_hash',json.dumps(self.queue.status()))

    def test_simultaneous_claims_create_one_durable_dispatch_intent(self):
        self.ticket(); barrier=threading.Barrier(2)
        def claim(n):
            q=DevelopmentQueue(self.db,clock=lambda:self.now);barrier.wait()
            try:return q.claim(self.payload['ticket_key'],'implementation',f'agent-{n}')
            except DevelopmentQueueError:return None
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(claim,[1,2]))
        self.assertEqual(sum(r is not None for r in results),1)
        active=self.queue.status()['active_runs'];self.assertEqual(len(active),1)
        self.assertEqual(active[0]['state'],'dispatching');self.assertIsNone(active[0]['thread_id'])

    def test_concurrency_and_single_implementation_limit(self):
        self.ticket(); self.claim()
        self.ticket('owner/reel-studio#2')
        with self.assertRaisesRegex(DevelopmentQueueError,'concurrency'):self.claim(key='owner/reel-studio#2')
        self.ticket('owner/reel-studio#3',state='inbox',scope='research')
        self.claim(stage='research',agent='researcher',key='owner/reel-studio#3')
        self.ticket('owner/reel-studio#4',state='inbox',scope='research')
        with self.assertRaisesRegex(DevelopmentQueueError,'concurrency'):self.claim(stage='research',key='owner/reel-studio#4')

    def test_dependencies_eligibility_and_scope_gate(self):
        self.ticket(eligible=False)
        with self.assertRaisesRegex(DevelopmentQueueError,'eligible'):self.claim()
        self.ticket(dependencies=['owner/reel-studio#2'])
        with self.assertRaisesRegex(DevelopmentQueueError,'dependencies'):self.claim()
        self.ticket('owner/reel-studio#2',state='done')
        self.ticket(state='research',dependencies=['owner/reel-studio#2'])
        research=self.claim(stage='research',agent='dependency-research')
        self.bind(research,'dependency-research-worker');self.complete(research['run_id'],research['token'],{})
        self.ticket(dependencies=['owner/reel-studio#2'])
        self.assertEqual(self.claim()['state'],'dispatching')
        self.ticket('owner/reel-studio#3',scope='research')
        with self.assertRaisesRegex(DevelopmentQueueError,'Research-only'):self.claim(key='owner/reel-studio#3')

    def test_expiry_never_reclaims_or_completes_ambiguous_dispatch(self):
        self.ticket();run=self.claim();self.now+=timedelta(hours=4)
        self.assertTrue(self.queue.status()['active_runs'][0]['lease_expired'])
        with self.assertRaises(DevelopmentQueueError):self.claim()
        with self.assertRaisesRegex(DevelopmentQueueError,'bound running'):self.complete(run['run_id'],run['token'],{'head_sha':'b'*40})
        self.queue.mark_uncertain(run['run_id'],run['token'],'Task creation response was lost')
        with self.assertRaises(DevelopmentQueueError):self.queue.bind(run['run_id'],run['token'],'possible-worker')
        with self.assertRaises(DevelopmentQueueError):self.claim()
        self.queue.reconcile(run['run_id'],run['token'],'running','Verified matching task is running',thread_id='verified-worker')
        self.assertEqual(self.queue.status()['active_runs'][0]['thread_id'],'verified-worker')

    def test_retry_fences_stale_worker(self):
        self.ticket();run=self.claim();self.bind(run)
        self.queue.reconcile(run['run_id'],run['token'],'retry','Verified worker stopped without output')
        replacement=self.claim();self.bind(replacement,'replacement')
        with self.assertRaisesRegex(DevelopmentQueueError,'stale fencing'):self.complete(run['run_id'],run['token'],{'head_sha':'b'*40})
        with self.assertRaisesRegex(DevelopmentQueueError,'stale fencing'):self.queue.block(run['run_id'],run['token'],'late block')

    def test_current_revision_and_worker_identity_cannot_change_during_run(self):
        self.ticket();run=self.claim();self.bind(run)
        with self.assertRaisesRegex(DevelopmentQueueError,'Reconcile'):self.ticket(revision='c'*40)
        with self.assertRaisesRegex(DevelopmentQueueError,'another worker'):self.bind(run,'other-worker')
        with self.assertRaisesRegex(DevelopmentQueueError,'Unknown run'):self.complete(run['run_id'],'wrong',{'head_sha':'b'*40})

    def test_review_is_independent_and_bound_to_implementation_sha(self):
        self.ticket();self.finish_implementation()
        with self.assertRaisesRegex(DevelopmentQueueError,'different agent'):self.claim(stage='review')
        with self.assertRaisesRegex(DevelopmentQueueError,'revision changed'):self.queue.claim(self.payload['ticket_key'],'review','reviewer','c'*40)
        review=self.claim(stage='review',agent='reviewer')
        with self.assertRaisesRegex(DevelopmentQueueError,'Reviewer thread'):self.bind(review)
        self.queue.mark_uncertain(review['run_id'],review['token'],'Dispatch needs reconciliation')
        with self.assertRaisesRegex(DevelopmentQueueError,'Reviewer thread'):self.queue.reconcile(review['run_id'],review['token'],'running','Verified worker',thread_id='worker-one')
        self.queue.reconcile(review['run_id'],review['token'],'running','Verified independent worker',thread_id='review-thread')
        with self.assertRaisesRegex(DevelopmentQueueError,'claimed commit'):self.complete(review['run_id'],review['token'],{'head_sha':'c'*40,'verdict':'approved'})
        result={'head_sha':'b'*40,'verdict':'approved','findings':[]}
        self.complete(review['run_id'],review['token'],result)
        self.assertEqual(self.queue.get_ticket(self.payload['ticket_key'])['state'],'awaiting_merge')
        self.complete(review['run_id'],review['token'],result) # same result retry is safe

    def test_new_head_requires_an_actual_new_completed_implementation(self):
        self.ticket();self.finish_implementation()
        self.ticket(state='code_review',revision='c'*40)
        with self.assertRaisesRegex(DevelopmentQueueError,'latest completed'):self.claim(stage='review',agent='reviewer')

    def test_two_rework_cycles_are_the_limit(self):
        self.ticket()
        for n,sha in enumerate(['b'*40,'c'*40,'d'*40]):
            self.finish_implementation(sha)
            review=self.claim(stage='review',agent=f'reviewer-{n}');self.bind(review,f'review-{n}')
            self.complete(review['run_id'],review['token'],{'head_sha':sha,'verdict':'changes_requested'})
        self.assertEqual(self.queue.get_ticket(self.payload['ticket_key'])['state'],'blocked')
        with self.assertRaises(DevelopmentQueueError):self.claim()
        self.ticket(state='ready',revision='d'*40)
        with self.assertRaisesRegex(DevelopmentQueueError,'rework limit'):self.claim()

    def test_research_does_not_self_authorize_implementation(self):
        self.ticket(state='inbox');run=self.claim(stage='research',agent='researcher');self.bind(run)
        self.complete(run['run_id'],run['token'],{'findings':['Add focused tests']})
        task=self.queue.get_ticket(self.payload['ticket_key'])
        self.assertEqual(task['state'],'researched');self.assertFalse(task['eligible'])
        with self.assertRaises(DevelopmentQueueError):self.claim()

    def test_blocked_run_is_terminal_and_not_eligible(self):
        self.ticket();run=self.claim();self.bind(run)
        self.queue.block(run['run_id'],run['token'],'Acceptance criteria require user input')
        self.assertEqual(self.queue.get_ticket(self.payload['ticket_key'])['state'],'blocked')
        with self.assertRaises(DevelopmentQueueError):self.complete(run['run_id'],run['token'],{'head_sha':'b'*40})

    def test_production_database_is_refused_before_migration(self):
        path=self.root/'reel-library.sqlite3'
        with self.assertRaises(DevelopmentQueueError):DevelopmentQueue(path)
        self.assertFalse(path.exists())
        other=self.root/'renamed.sqlite3'
        with sqlite3.connect(other) as db:db.execute('CREATE TABLE instagram_jobs(id INTEGER)')
        with self.assertRaises(DevelopmentQueueError):DevelopmentQueue(other)
        with sqlite3.connect(other) as db:self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='development_tickets'").fetchone())

    def test_cli_json_and_private_path_failure(self):
        out=io.StringIO()
        with contextlib.redirect_stdout(out):self.assertEqual(main(['--db',str(self.db),'init']),0)
        self.assertEqual(json.loads(out.getvalue())['active_runs'],[])
        err=io.StringIO()
        with contextlib.redirect_stderr(err):self.assertEqual(main(['--db',str(self.db),'upsert',str(self.root/'missing-private-path')]),2)
        self.assertNotIn(str(self.root),err.getvalue())


if __name__=='__main__':unittest.main()
