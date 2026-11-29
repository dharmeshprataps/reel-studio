"""Crash recovery and bounded dispatch using temporary ledgers and mocked APIs."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from clip_pipeline.development_queue import DevelopmentQueue, DevelopmentQueueError
from scripts import reel_development_dispatch as dispatch
from test_development_fixtures import ready_ticket, worker_result


class DevelopmentDispatchTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix='development dispatch ')
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.state=self.root/'data/development'
        self.queue=DevelopmentQueue(self.state/'queue.sqlite3')
        self.config={'repository':'owner/reel-studio'}
        self.head='b'*40
        self.comments=[]
        self.posts=[]
        self.api_calls=[]
        def github(method,path,payload=None):
            self.api_calls.append((method,path,payload))
            if method=='GET' and '/pulls/' in path:
                return {'head':{'sha':self.head},'base':{'repo':{'full_name':self.config['repository']}}}
            if method=='GET' and '/comments?' in path:
                return list(self.comments)
            if method=='POST' and path.endswith('/comments'):
                self.posts.append(payload['body'])
                self.comments.append({'body':payload['body']})
                return {'id':len(self.posts)}
            raise AssertionError('Unexpected mocked GitHub operation: '+method+' '+path)
        patches=[patch.object(dispatch,'ROOT',self.root),patch.object(dispatch,'STATE',self.state),
                 patch.object(dispatch,'store',return_value=self.queue),
                 patch.object(dispatch,'load_config',return_value=self.config),
                 patch.object(dispatch,'sync',return_value=[]),
                 patch.object(dispatch,'set_stage'),
                 patch.object(dispatch,'gh_api',side_effect=github),
                 patch.object(dispatch.subprocess,'run',side_effect=AssertionError('No real Git command in dispatch tests'))]
        self.mocks=[]
        for item in patches:
            self.mocks.append(item.start());self.addCleanup(item.stop)
        self.sync=self.mocks[4]
        self.set_stage=self.mocks[5]

    def ticket(self,number=1,**updates):
        data={'ticket_key':f'owner/reel-studio#{number}','title':'Bounded task','state':'ready',
              'eligible':True,'scope':'code','revision':'a'*40,'dependencies':[],'metadata':{'priority':2}}
        data.update(updates)
        return ready_ticket(self.queue,data)

    def claim(self,number=1,stage='research',worker='worker-one'):
        ticket=self.queue.get_ticket(f'owner/reel-studio#{number}')
        claim=self.queue.claim(ticket['ticket_key'],stage,stage+'-agent')
        self.queue.bind(claim['run_id'],claim['token'],worker)
        manifest={**claim,'ticket':ticket,'source_root':str(self.root),'worker_id':worker}
        path=self.state/'runs'/claim['run_id']/'claim.json'
        dispatch.write(path,manifest,private=True)
        return path,manifest

    def event(self,path,manifest,result):
        target=self.state/'outbox'/(manifest['run_id']+'.json')
        dispatch.write(target,{'state':'pending','manifest':str(path),'result':worker_result(result)},private=True)
        return target

    def completed_events(self):
        with sqlite3.connect(self.queue.dbpath) as db:
            return db.execute("SELECT COUNT(*) FROM development_events WHERE event_type='completed' AND run_id NOT IN (SELECT run_id FROM development_runs WHERE agent_id='fixture-prerequisite')").fetchone()[0]

    def command(self,*args):
        output=io.StringIO()
        with patch('sys.argv',['reel_development_dispatch.py',*map(str,args)]),redirect_stdout(output):
            dispatch.main()
        return json.loads(output.getvalue())

    def test_finish_persists_private_intent_before_completion_and_replays_once(self):
        self.ticket(state='inbox')
        path,manifest=self.claim()
        result=worker_result({'summary':'Evidence saved','artifact':'research-note.md'})
        result_path=path.parent/'result.json';dispatch.write(result_path,result)
        target=self.state/'outbox'/(manifest['run_id']+'.json')
        complete=self.queue.complete
        def verify_then_complete(*args):
            event=json.loads(target.read_text())
            self.assertEqual(event['result'],result)
            self.assertEqual(event['state'],'pending')
            self.assertEqual(target.stat().st_mode & 0o777,0o600)
            return complete(*args)
        with patch.object(self.queue,'complete',side_effect=verify_then_complete):
            self.command('finish',path,result_path)
        self.assertEqual(json.loads(target.read_text())['state'],'sent')
        self.assertEqual(self.completed_events(),1)
        self.assertEqual(len(self.posts),1)
        original=target.read_bytes()
        self.command('finish',path,result_path)
        self.assertEqual(target.read_bytes(),original)
        self.assertEqual(self.completed_events(),1)
        self.assertEqual(len(self.posts),1)
        self.assertEqual(self.queue.get_ticket(manifest['ticket_key'])['state'],'researched')

    def test_crash_after_local_completion_retries_delivery_without_duplicate_event(self):
        self.ticket(state='inbox');path,manifest=self.claim()
        event=self.event(path,manifest,{'summary':'Saved research'})
        self.set_stage.side_effect=RuntimeError('Simulated remote interruption')
        with self.assertRaises(RuntimeError):dispatch.flush(self.queue,self.config)
        self.assertEqual(self.completed_events(),1)
        self.assertEqual(json.loads(event.read_text())['state'],'pending')
        self.set_stage.side_effect=None
        dispatch.flush(self.queue,self.config)
        self.assertEqual(self.completed_events(),1)
        self.assertEqual(len(self.posts),1)
        self.assertEqual(json.loads(event.read_text())['state'],'sent')

    def test_existing_outcome_cannot_be_replaced_with_changed_result(self):
        self.ticket(state='inbox');path,manifest=self.claim()
        event=self.event(path,manifest,{'summary':'Original'})
        result_path=path.parent/'different.json';dispatch.write(result_path,{'summary':'Different'})
        original=event.read_bytes()
        with self.assertRaisesRegex(ValueError,'cannot be replaced'):
            self.command('finish',path,result_path)
        self.assertEqual(event.read_bytes(),original)
        self.assertEqual(self.completed_events(),0)
        self.set_stage.assert_not_called()
        self.assertEqual(self.api_calls,[])

    def test_secret_result_is_rejected_before_an_outbox_file_is_created(self):
        self.ticket(state='inbox');path,manifest=self.claim()
        result_path=path.parent/'result.json';dispatch.write(result_path,{'access_token':'fixture-only'})
        with self.assertRaisesRegex(DevelopmentQueueError,'Credentials'):
            self.command('finish',path,result_path)
        self.assertFalse((self.state/'outbox'/(manifest['run_id']+'.json')).exists())
        self.assertEqual(self.completed_events(),0)

    def test_fenced_late_result_is_quarantined_and_does_not_stop_other_outcomes(self):
        self.ticket(state='inbox');path,manifest=self.claim()
        self.queue.reconcile(manifest['run_id'],manifest['token'],'retry','Verified original worker stopped')
        stale=self.event(path,manifest,{'summary':'Late old result'})
        self.ticket(2,state='inbox');other_path,other=self.claim(2,worker='worker-two')
        valid=self.event(other_path,other,{'summary':'Valid result'})
        output=dispatch.flush(self.queue,self.config)
        self.assertEqual(json.loads(stale.read_text())['state'],'rejected')
        self.assertEqual(json.loads(valid.read_text())['state'],'sent')
        self.assertEqual(self.completed_events(),1)
        self.assertEqual(len(self.posts),1)
        self.assertEqual(self.set_stage.call_args.args[1],2)
        self.assertTrue(any(item['run_id']==manifest['run_id'] and item['state']=='rejected' for item in output))
        self.assertEqual(dispatch.flush(self.queue,self.config),[])

    def test_comment_deduplication_checks_later_pages(self):
        self.ticket(state='inbox');path,manifest=self.claim()
        self.event(path,manifest,{'summary':'Saved research'})
        marker='<!-- reel-agent-run:'+manifest['run_id']+' -->'
        def github(method,path,payload=None):
            self.assertEqual(method,'GET')
            if 'page=100&page=1' in path:return [{'body':'Older discussion'}]*100
            self.assertIn('page=100&page=2',path)
            return [{'body':'Already delivered '+marker}]
        with patch.object(dispatch,'gh_api',side_effect=github) as api:
            dispatch.flush(self.queue,self.config)
        self.assertEqual(api.call_count,2)
        self.assertEqual(self.completed_events(),1)

    def test_plan_respects_two_active_workers_and_one_implementation(self):
        self.ticket();implementation=self.queue.claim('owner/reel-studio#1','implementation','prior-implementer')
        self.queue.bind(implementation['run_id'],implementation['token'],'prior-worker')
        self.ticket(2);self.ticket(3,state='inbox');self.ticket(4,state='inbox')
        planned=dispatch.plan(self.queue,self.config)
        self.assertEqual(len(planned['claims']),1)
        self.assertEqual(planned['claims'][0]['stage'],'research')
        active=self.queue.status()['active_runs']
        self.assertEqual(len(active),2)
        self.assertEqual(sum(run['stage']=='implementation' for run in active),1)
        manifest=Path(planned['claims'][0]['manifest'])
        self.assertTrue(manifest.is_relative_to(self.state/'runs'))
        self.assertEqual(manifest.stat().st_mode & 0o777,0o600)
        self.assertEqual(dispatch.plan(self.queue,self.config)['claims'],[])

    def test_plan_leaves_sync_warning_tickets_unclaimed(self):
        first=self.ticket(state='inbox');self.ticket(2,state='inbox')
        self.sync.return_value=[{**first,'sync_warnings':['Reconcile a stale external transition']}]
        planned=dispatch.plan(self.queue,self.config)
        self.assertEqual([claim['ticket'] for claim in planned['claims']],['owner/reel-studio#2'])
        self.assertEqual(self.queue.get_ticket(first['ticket_key'])['runs'],[])

    def test_plan_reports_missing_provenance_without_claiming_and_indexes_resources(self):
        self.queue.upsert_ticket({'ticket_key':'owner/reel-studio#9','title':'Legacy unadopted',
            'state':'research','scope':'code','eligible':True,'revision':'a'*40,'metadata':{}})
        planned=dispatch.plan(self.queue,self.config)
        self.assertEqual(planned['claims'],[])
        self.assertIn('intake-agent receipt',planned['readiness_blockers'][0]['reason'])
        self.assertEqual(self.queue.status()['active_runs'],[])
        self.ticket(state='inbox')
        planned=dispatch.plan(self.queue,self.config)
        saved=json.loads(Path(planned['claims'][0]['manifest']).read_text())
        self.assertEqual(saved['role_policy']['version'],1)
        self.assertEqual(saved['resources']['intake_receipt']['agent_id'],'intake-worker')
        self.assertIn('resources/index.json',saved['resources']['references'])
        self.assertFalse(saved['resources']['local_availability']['resources/index.json'])
        self.assertIn('does not grant access',saved['resources']['tools'])

    def test_capability_check_never_opens_a_ledger_or_credentials(self):
        dispatch.store.reset_mock();dispatch.load_config.reset_mock()
        capabilities=self.command('capabilities')
        self.assertEqual(capabilities['role_policy_version'],1)
        self.assertEqual(capabilities['actual_worker_field'],'thread_id')
        dispatch.store.assert_not_called();dispatch.load_config.assert_not_called()
        self.assertEqual(self.api_calls,[])

    def test_intake_cli_records_actual_receipt_without_enrolling_manual_ticket(self):
        task=self.queue.upsert_ticket({'ticket_key':'owner/reel-studio#8','title':'Manual',
            'state':'research','scope':'code','eligible':False,'revision':'a'*40,'metadata':{'execution':'manual'}})['ticket']
        receipt={'version':1,'agent_id':'actual-intake-child','operation':'adopted',
                 'evidence_ref':'intake.json','resources_ref':'resources.json'}
        path=self.root/'intake.json';dispatch.write(path,receipt)
        result=self.command('intake',task['ticket_key'],path)
        self.assertEqual(result['receipt'],receipt)
        self.assertFalse(self.queue.get_ticket(task['ticket_key'])['eligible'])
        self.assertEqual(self.queue.get_ticket(task['ticket_key'])['runs'],[])

    def test_main_rejects_an_outside_manifest_before_git_or_completion(self):
        outside=self.root/'claim.json';dispatch.write(outside,{'run_id':'a'*32})
        with self.assertRaisesRegex(ValueError,'saved coordinator claim'):
            self.command('checkout',outside)
        self.assertEqual(self.api_calls,[])

    def test_initial_checkout_is_an_isolated_branch_without_live_data_copy(self):
        manifest={'stage':'implementation','ticket_key':'owner/reel-studio#5','run_id':'c'*32,'input_revision':'a'*64,'ticket':{'state':'ready'}}
        with patch.object(dispatch.subprocess,'run',return_value=SimpleNamespace(stdout='')) as git:
            saved=dispatch.prepare_checkout(manifest,self.config)
        target=self.root/'.worktrees'/('implementation-5-'+'c'*10)
        self.assertEqual(saved['workspace'],str(target))
        self.assertEqual(saved['branch'],'agent/issue-5-'+'c'*10)
        commands=[call.args[0] for call in git.call_args_list]
        self.assertEqual(commands[-1],['git','-C',str(self.root),'worktree','add','-b',saved['branch'],str(target),'origin/main'])
        self.assertFalse((target/'data').exists())
        self.assertEqual(self.api_calls,[])

    def checkout_manifest(self,stage='review'):
        return {'stage':stage,'ticket_key':'owner/reel-studio#5','run_id':'c'*32,'input_revision':self.head,
                'ticket':{'state':'changes_requested' if stage=='implementation' else 'code_review','runs':[
                    {'stage':'implementation','state':'completed','result':{'head_sha':self.head,'pr_url':'https://github.com/owner/reel-studio/pull/7'}}]}}

    def test_rework_and_review_checkout_use_verified_implementation_head(self):
        def git(command,**kwargs):
            return SimpleNamespace(stdout=self.head if command[-2:]==['rev-parse','FETCH_HEAD'] else '')
        for stage in ('implementation','review'):
            with self.subTest(stage=stage),patch.object(dispatch.subprocess,'run',side_effect=git) as run:
                saved=dispatch.prepare_checkout(self.checkout_manifest(stage),self.config)
                commands=[call.args[0] for call in run.call_args_list]
                self.assertIn(['git','-C',str(self.root),'fetch','origin','pull/7/head'],commands)
                self.assertEqual(commands[-1][-1],self.head)
                if stage=='review':self.assertIn('--detach',commands[-1]);self.assertIsNone(saved['branch'])
                else:self.assertIn('-b',commands[-1])

    def test_changed_or_cross_repository_pr_never_creates_checkout(self):
        for change in ('changed','other-repository'):
            manifest=self.checkout_manifest()
            if change=='changed':self.head='d'*40
            else:manifest['ticket']['runs'][0]['result']['pr_url']='https://github.com/another/repo/pull/7'
            with self.subTest(change=change),patch.object(dispatch.subprocess,'run',return_value=SimpleNamespace(stdout='')) as git:
                with self.assertRaises(DevelopmentQueueError):dispatch.prepare_checkout(manifest,self.config)
                self.assertFalse(any('worktree' in call.args[0] for call in git.call_args_list))

    def test_changed_remote_head_rejects_finish_before_local_transition(self):
        self.ticket();path,manifest=self.claim(stage='implementation')
        event=self.event(path,manifest,{'head_sha':'b'*40,'pr_url':'https://github.com/owner/reel-studio/pull/7'})
        self.head='d'*40
        output=dispatch.flush(self.queue,self.config)
        self.assertEqual(output[0]['state'],'rejected')
        self.assertEqual(json.loads(event.read_text())['state'],'rejected')
        self.assertEqual(self.queue.get_ticket(manifest['ticket_key'])['state'],'doing')
        self.assertEqual(self.completed_events(),0)
        self.set_stage.assert_not_called()
        self.assertEqual(self.posts,[])

    def test_review_verifies_remote_head_before_accepting_verdict(self):
        self.ticket()
        implemented=self.queue.claim('owner/reel-studio#1','implementation','implementer')
        self.queue.bind(implemented['run_id'],implemented['token'],'implementation-worker')
        self.queue.complete(implemented['run_id'],implemented['token'],worker_result({'head_sha':self.head,'pr_url':'https://github.com/owner/reel-studio/pull/7'}))
        path,manifest=self.claim(stage='review',worker='independent-reviewer')
        event=self.event(path,manifest,{'head_sha':self.head,'verdict':'approved'})
        self.head='d'*40
        dispatch.flush(self.queue,self.config)
        self.assertEqual(json.loads(event.read_text())['state'],'rejected')
        self.assertEqual(self.queue.get_ticket(manifest['ticket_key'])['state'],'code_review')
        self.assertEqual(self.completed_events(),1)
        self.set_stage.assert_not_called()

    def test_binding_publishes_doing_and_preserves_a_later_human_hold(self):
        ticket=self.ticket()
        run=self.queue.claim(ticket['ticket_key'],'implementation','implementer')
        path=self.state/'runs'/run['run_id']/'claim.json'
        dispatch.write(path,{**run,'ticket':ticket},private=True)
        issue={'state':'open','labels':[{'name':'stage:ready'}]}
        with patch.object(dispatch,'gh_api',return_value=issue):
            bound=dispatch.bind_worker(self.queue,self.config,path,'actual-worker')
        self.assertEqual(bound['state'],'running')
        self.assertEqual(bound['thread_id'],'actual-worker')
        self.assertEqual(bound['stage_sync']['state'],'synced')
        self.set_stage.assert_called_once_with(self.config,1,'doing')
        self.sync.assert_called_once_with(self.config,self.queue)
        saved=json.loads(path.read_text())
        self.assertFalse(saved['stage_sync_pending'])
        self.set_stage.reset_mock();self.sync.reset_mock()
        issue['labels']=[{'name':'stage:blocked'}]
        with patch.object(dispatch,'gh_api',return_value=issue):
            held=dispatch.bind_worker(self.queue,self.config,path,'actual-worker')
        self.assertEqual(held['stage_sync']['state'],'held')
        self.assertTrue(json.loads(path.read_text())['stage_sync_pending'])
        self.set_stage.assert_not_called();self.sync.assert_not_called()
        with self.assertRaisesRegex(DevelopmentQueueError,'another worker'):
            dispatch.bind_worker(self.queue,self.config,path,'different-worker')
        self.assertEqual(self.queue.status()['active_runs'][0]['thread_id'],'actual-worker')

    def test_binding_http_failure_leaves_same_worker_and_recoverable_stage_intent(self):
        ticket=self.ticket()
        run=self.queue.claim(ticket['ticket_key'],'implementation','implementer')
        path=self.state/'runs'/run['run_id']/'claim.json'
        dispatch.write(path,{**run,'ticket':ticket},private=True)
        def unavailable(*args):
            saved=json.loads(path.read_text())
            self.assertTrue(saved['stage_sync_pending'])
            self.assertEqual(saved['worker_id'],'actual-worker')
            self.assertEqual(self.queue.status()['active_runs'][0]['state'],'running')
            raise RuntimeError('Simulated HTTP interruption')
        with patch.object(dispatch,'gh_api',side_effect=unavailable):
            bound=dispatch.bind_worker(self.queue,self.config,path,'actual-worker')
        self.assertEqual(bound['stage_sync']['state'],'pending')
        self.assertEqual(self.queue.status()['active_runs'][0]['thread_id'],'actual-worker')
        self.assertTrue(json.loads(path.read_text())['stage_sync_pending'])
        self.set_stage.assert_not_called()
        issue={'state':'open','labels':[{'name':'stage:ready'}]}
        with patch.object(dispatch,'gh_api',return_value=issue):
            recovered=dispatch.flush_started(self.queue,self.config)
        self.assertEqual(recovered[0]['state'],'synced')
        self.assertFalse(json.loads(path.read_text())['stage_sync_pending'])
        self.assertEqual(len(self.queue.status()['active_runs']),1)
        self.set_stage.assert_called_once_with(self.config,1,'doing')

    def test_review_only_plan_does_not_claim_extra_research_or_implementation(self):
        self.ticket()
        implemented=self.queue.claim('owner/reel-studio#1','implementation','implementer')
        self.queue.bind(implemented['run_id'],implemented['token'],'implementation-worker')
        self.queue.complete(implemented['run_id'],implemented['token'],worker_result({'head_sha':self.head,'pr_url':'https://github.com/owner/reel-studio/pull/7'}))
        self.ticket(2,state='inbox');self.ticket(3)
        planned=self.command('plan','--stage','review','--limit','1')
        self.assertEqual([(item['ticket'],item['stage']) for item in planned['claims']],[('owner/reel-studio#1','review')])
        self.assertEqual(self.queue.get_ticket('owner/reel-studio#2')['runs'],[])
        self.assertFalse(any(r['state'] in ('running','dispatching','uncertain') for r in self.queue.get_ticket('owner/reel-studio#3')['runs']))


if __name__=='__main__':unittest.main()
