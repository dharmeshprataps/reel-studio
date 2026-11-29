"""Distinct actual worker identities and honest legacy/resource handoffs."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from clip_pipeline.development_queue import DevelopmentQueue, DevelopmentQueueError
from test_development_fixtures import intake, worker_result


class DistinctRolePolicyTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.queue=DevelopmentQueue(Path(temp.name)/'queue.sqlite3')
        self.key='owner/reel-studio#20'
        self.payload={'ticket_key':self.key,'title':'Distinct roles','state':'research',
                      'scope':'code','eligible':True,'revision':'a'*40,'dependencies':[],
                      'metadata':{'acceptance':['Bounded scope'],'intake_receipt':intake('creator')}}

    def put(self,**updates):
        data=deepcopy(self.payload);data.update(updates)
        return self.queue.upsert_ticket(data)['ticket']

    def state(self,state,**updates):
        task=self.queue.get_ticket(self.key)
        return self.queue.upsert_ticket({**task,'state':state,'eligible':True,**updates})['ticket']

    def claim(self,stage,thread=None):
        run=self.queue.claim(self.key,stage,'random-dispatch-label-'+stage)
        if thread:self.queue.bind(run['run_id'],run['token'],thread)
        return run

    def complete(self,run,result=None):
        return self.queue.complete(run['run_id'],run['token'],worker_result(result or {}))

    def researched(self):
        self.put();r=self.claim('research','researcher');self.complete(r)
        self.state('ready');return r

    def implemented(self):
        research=self.researched();run=self.claim('implementation','implementer')
        self.complete(run,{'head_sha':'b'*40});return research,run

    def test_intake_and_real_research_are_required_before_new_claims(self):
        self.put(metadata={'acceptance':['Bounded scope']})
        with self.assertRaisesRegex(DevelopmentQueueError,'intake-agent receipt'):
            self.claim('research')
        self.assertEqual(self.queue.get_ticket(self.key)['runs'],[])
        self.queue.record_intake(self.key,intake('creator'));self.state('ready')
        with self.assertRaisesRegex(DevelopmentQueueError,'completed bound research'):
            self.claim('implementation')
        self.assertEqual(self.queue.get_ticket(self.key)['state'],'ready')

    def test_actual_creator_is_rejected_at_bind_and_uncertain_recovery(self):
        self.put();run=self.claim('research')
        with self.assertRaisesRegex(DevelopmentQueueError,'intake agent'):
            self.queue.bind(run['run_id'],run['token'],'creator')
        self.queue.mark_uncertain(run['run_id'],run['token'],'Spawn outcome unclear')
        with self.assertRaisesRegex(DevelopmentQueueError,'intake agent'):
            self.queue.reconcile(run['run_id'],run['token'],'running','Observed identity',thread_id='creator')
        self.queue.reconcile(run['run_id'],run['token'],'running','Observed independent child',thread_id='researcher')
        self.complete(run)

    def test_four_distinct_actual_roles_complete_and_pin_research(self):
        research,implementation=self.implemented()
        policy=self.queue.get_ticket(self.key)['runs'][-1]['role_policy']
        self.assertEqual(policy['research_run_id'],research['run_id'])
        self.assertEqual(policy['intake_agent_id'],'creator')
        run=self.claim('review')
        for reused in ['creator','researcher','implementer']:
            with self.subTest(reused=reused),self.assertRaises(DevelopmentQueueError):
                self.queue.bind(run['run_id'],run['token'],reused)
        self.queue.bind(run['run_id'],run['token'],'reviewer')
        self.complete(run,{'head_sha':'b'*40,'verdict':'approved'})
        self.assertEqual(self.queue.get_ticket(self.key)['state'],'awaiting_merge')
        self.assertEqual([r['thread_id'] for r in self.queue.get_ticket(self.key)['runs']],['researcher','implementer','reviewer'])

    def test_recovery_cannot_relabel_researcher_as_implementer(self):
        self.researched();run=self.claim('implementation')
        self.queue.mark_uncertain(run['run_id'],run['token'],'Verify spawn')
        with self.assertRaisesRegex(DevelopmentQueueError,'different actual worker'):
            self.queue.reconcile(run['run_id'],run['token'],'running','Observed child',thread_id='researcher')
        self.queue.reconcile(run['run_id'],run['token'],'running','Observed new child',thread_id='implementer')
        self.complete(run,{'head_sha':'b'*40})

    def test_failed_cross_role_identity_is_not_forgotten_on_retry(self):
        self.put();old=self.claim('research','failed-researcher')
        self.queue.reconcile(old['run_id'],old['token'],'retry','Verified stopped')
        current=self.claim('research','researcher');self.complete(current);self.state('ready')
        implementation=self.claim('implementation')
        with self.assertRaisesRegex(DevelopmentQueueError,'different actual worker'):
            self.queue.bind(implementation['run_id'],implementation['token'],'failed-researcher')
        self.queue.bind(implementation['run_id'],implementation['token'],'implementer')

    def test_intake_receipt_is_idempotent_and_cannot_overwrite_history(self):
        self.put();first=intake('creator')
        self.assertFalse(self.queue.record_intake(self.key,first)['changed'])
        with self.assertRaisesRegex(DevelopmentQueueError,'cannot be overwritten'):
            self.queue.record_intake(self.key,intake('other-creator'))
        with self.assertRaisesRegex(DevelopmentQueueError,'cannot be overwritten'):
            self.put(metadata={'acceptance':['Changed'],'intake_receipt':intake('other-creator')})
        task=self.queue.get_ticket(self.key)
        self.assertEqual(task['intake_receipt'],first)
        self.assertEqual(task['metadata']['acceptance'],['Bounded scope'])
        with self.queue._db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM development_events WHERE event_type='intake_recorded'").fetchone()[0],1)
        self.put(metadata={'acceptance':['Bounded scope']})
        self.assertEqual(self.queue.get_ticket(self.key)['intake_receipt'],first)

    def test_workers_must_acknowledge_actual_resources_and_research_artifact(self):
        self.put();run=self.claim('research','researcher')
        with self.assertRaisesRegex(DevelopmentQueueError,'resource-usage receipt'):
            self.queue.complete(run['run_id'],run['token'],{'artifact':'research.md'})
        with self.assertRaisesRegex(DevelopmentQueueError,'research artifact'):
            self.queue.complete(run['run_id'],run['token'],{'resource_usage':worker_result({})['resource_usage']})
        result=worker_result({'resource_usage':{'used':['issue and local source'],'unavailable':['optional connector not needed'],'limitations':['No external claims verified']}})
        self.queue.complete(run['run_id'],run['token'],result)
        self.queue.complete(run['run_id'],run['token'],result)
        self.assertEqual(self.queue.get_ticket(self.key)['runs'][0]['result'],result)

    def test_rework_reuses_research_pin_and_can_keep_implementation_owner(self):
        research,implementation=self.implemented();review=self.claim('review','reviewer')
        self.complete(review,{'head_sha':'b'*40,'verdict':'changes_requested'})
        second=self.claim('implementation','implementer');self.complete(second,{'head_sha':'c'*40})
        saved=self.queue.get_ticket(self.key)['runs'][-1]
        self.assertEqual(saved['role_policy']['research_run_id'],research['run_id'])
        self.assertEqual(saved['input_revision'],'b'*40)

    def test_material_scope_change_blocks_stale_research_and_review(self):
        self.implemented();task=self.queue.get_ticket(self.key)
        changed={**task['metadata'],'acceptance':['New material requirement']}
        self.state('code_review',metadata=changed)
        with self.assertRaisesRegex(DevelopmentQueueError,'scope changed'):
            self.claim('review')
        self.state('ready')
        with self.assertRaisesRegex(DevelopmentQueueError,'completed bound research'):
            self.claim('implementation')
        self.state('research');research=self.claim('research','new-researcher');self.complete(research)
        self.state('ready');self.claim('implementation','implementer')

    def test_active_scope_cannot_be_replaced_by_metadata_only_update(self):
        self.put();run=self.claim('research','researcher');task=self.queue.get_ticket(self.key)
        with self.assertRaisesRegex(DevelopmentQueueError,'Reconcile'):
            self.queue.upsert_ticket({**task,'metadata':{**task['metadata'],'acceptance':['Changed while running']}})
        self.assertEqual(self.queue.get_ticket(self.key)['runs'][0]['thread_id'],'researcher')

    def test_manual_flag_vetoes_automatic_claim_even_with_stray_eligibility(self):
        self.put(metadata={**self.payload['metadata'],'execution':'manual'})
        self.assertFalse(self.queue.get_ticket(self.key)['eligible'])
        with self.queue._db() as db:db.execute('UPDATE development_tickets SET eligible=1')
        with self.assertRaisesRegex(DevelopmentQueueError,'Manual tickets'):
            self.claim('research')

    def test_explicit_retry_preserves_manual_ineligibility(self):
        self.put();run=self.claim('research','researcher')
        with self.queue._db() as db:
            row=db.execute('SELECT metadata_json FROM development_tickets').fetchone()
            meta=json.loads(row[0]);meta['execution']='manual'
            db.execute('UPDATE development_tickets SET metadata_json=?',(json.dumps(meta),))
        self.queue.reconcile(run['run_id'],run['token'],'retry','Verified stopped worker')
        self.assertFalse(self.queue.get_ticket(self.key)['eligible'])
        self.assertEqual(self.queue.get_ticket(self.key)['runs'][0]['state'],'failed')

    def test_new_review_does_not_relabel_legacy_implementation_as_compliant(self):
        self.implemented()
        with self.queue._db() as db:
            row=db.execute("SELECT e.id,e.data_json FROM development_events e JOIN development_runs r ON r.run_id=e.run_id WHERE e.event_type='dispatch_intent' AND r.stage='implementation'").fetchone()
            data=json.loads(row['data_json']);data.pop('role_policy')
            db.execute('UPDATE development_events SET data_json=? WHERE id=?',(json.dumps(data),row['id']))
        with self.assertRaisesRegex(DevelopmentQueueError,'lacks role-policy provenance'):
            self.claim('review')
        self.assertEqual(self.queue.get_ticket(self.key)['state'],'code_review')
        self.assertEqual(self.queue.get_ticket(self.key)['runs'][-1]['state'],'completed')

    def test_legacy_active_run_is_not_rewritten_or_falsely_adopted(self):
        self.put();run=self.claim('research')
        # Fixture for a dispatch persisted by the previous binary, before policy1.
        with self.queue._db() as db:
            row=db.execute("SELECT id,data_json FROM development_events WHERE event_type='dispatch_intent'").fetchone()
            event=json.loads(row['data_json']);event.pop('role_policy')
            db.execute('UPDATE development_events SET data_json=? WHERE id=?',(json.dumps(event),row['id']))
            db.execute("DELETE FROM development_events WHERE event_type='intake_recorded'")
            meta=json.loads(db.execute('SELECT metadata_json FROM development_tickets').fetchone()[0]);meta.pop('intake_receipt',None)
            db.execute('UPDATE development_tickets SET metadata_json=?',(json.dumps(meta),))
        self.queue.mark_uncertain(run['run_id'],run['token'],'Old spawn needs reconciliation')
        self.queue.record_intake(self.key,{**intake('adoption-agent'),'operation':'adopted'})
        self.queue.reconcile(run['run_id'],run['token'],'running','Verified old worker',thread_id='creator')
        self.queue.complete(run['run_id'],run['token'],{'summary':'Legacy completion without new-policy receipt'})
        saved=self.queue.get_ticket(self.key)['runs'][0]
        self.assertIsNone(saved['role_policy']);self.assertEqual(saved['thread_id'],'creator')
        self.state('ready')
        with self.assertRaisesRegex(DevelopmentQueueError,'completed bound research'):
            self.claim('implementation')


if __name__=='__main__':unittest.main()
