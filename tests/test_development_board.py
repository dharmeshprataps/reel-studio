"""Board/GitHub synchronization checks with fake APIs and disposable ledgers."""
from copy import deepcopy
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request

from clip_pipeline.development_board import Board, NoBoardRedirect, STAGES, contract_from_body, issue_stage, load_config, render_issue, seed, sync
from clip_pipeline.development_queue import DevelopmentQueue
from test_development_fixtures import ready_ticket, worker_result, intake


class FakeBoard:
    tasks = []
    mutations = []

    def __init__(self, config, keys=None): self.config = config
    def list(self, path): return deepcopy(self.tasks)
    def request(self, method, path, payload=None, auth=True):
        self.mutations.append((method,path,deepcopy(payload)))
        if method == 'POST':
            task = {'id':len(self.tasks)+100, **deepcopy(payload), 'buckets':[]}
            self.tasks.append(task); return deepcopy(task)
        if method == 'PATCH':
            number=int(path.split('/')[2].split('?')[0]);task=next(t for t in self.tasks if t['id']==number)
            task.update(payload);return deepcopy(task)
        return {}
    def move(self, task_id, stage):
        task=next(t for t in self.tasks if t['id']==task_id)
        task['buckets']=[{'id':self.config['buckets'][stage]}]
        self.mutations.append(('MOVE',task_id,stage))


class DevelopmentBoardTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.queue=DevelopmentQueue(self.root/'queue.sqlite3')
        self.config={'board_url':'http://127.0.0.1:8880','repository':'owner/reel-studio','project_id':1,'view_id':2,'buckets':dict(zip(STAGES,range(1,len(STAGES)+1)))}
        self.ticket={'key':'RS-001','title':'A bounded source correction','area':'project-hub','kind':'documentation','priority':2,'state':'ready','agent_eligible':True,'problem':'Stale capability statement','acceptance':['Correct the statement'],'allowed_paths':['README.md'],'checks':['Inspect diff'],'dependencies':[],'scope':'A descriptive bounded scope, not the machine enum.','risk':'low','intake_receipt':intake()}
        self.issue=self.make_issue(1,self.ticket)
        FakeBoard.tasks=[];FakeBoard.mutations=[]

    def make_issue(self,number,ticket):
        labels=['stage:'+ticket['state'],'agent:eligible']
        return {'number':number,'title':ticket['title'],'body':render_issue(ticket),'labels':[{'name':x} for x in labels], 'state':'OPEN','url':f'https://github.com/owner/reel-studio/issues/{number}','updatedAt':'2026-11-29T00:00:00Z'}

    def sync(self,issues=None,sha='b'*40):
        pr={'number':7,'head':{'sha':sha},'base':{'repo':{'full_name':'owner/reel-studio'}}}
        with patch('clip_pipeline.development_board.Board',FakeBoard), patch('clip_pipeline.development_board.issues',return_value=issues or [self.issue]), patch('clip_pipeline.development_board.gh_api',return_value=pr):
            return sync(self.config,self.queue)

    def finish_implementation(self):
        self.sync();key='owner/reel-studio#1'
        task=self.queue.get_ticket(key)
        if not task['runs']:
            self.queue.upsert_ticket({**task,'state':'research','eligible':True})
            research=self.queue.claim(key,'research','fixture-prerequisite');self.queue.bind(research['run_id'],research['token'],'research-prerequisite')
            self.queue.complete(research['run_id'],research['token'],worker_result({}))
            self.queue.upsert_ticket({**task,'state':'ready','eligible':True})
        run=self.queue.claim(key,'implementation','implementer')
        self.queue.bind(run['run_id'],run['token'],'implementation-thread')
        self.queue.complete(run['run_id'],run['token'],worker_result({'head_sha':'b'*40,'pr_url':'https://github.com/owner/reel-studio/pull/7'}))
        return run

    def test_seed_idempotent_and_duplicate_batch_does_not_reopen_managed_issue(self):
        saved=[];calls=[]
        def create(method,path,payload):
            calls.append((method,path,payload));n=len(saved)+1
            saved.append({'number':n,'body':payload['body'],'state':'closed','labels':[{'name':'stage:done'}]})
            return {'number':n,'html_url':f'https://github.com/owner/reel-studio/issues/{n}'}
        with patch('clip_pipeline.development_board.ensure_labels'),patch('clip_pipeline.development_board.issues',side_effect=lambda _:deepcopy(saved)),patch('clip_pipeline.development_board.gh_api',side_effect=create):
            first=seed(self.config,[self.ticket,self.ticket]);second=seed(self.config,[self.ticket])
        self.assertEqual(len(first),1);self.assertEqual(second,[]);self.assertEqual(len(calls),1)
        self.assertEqual(saved[0]['state'],'closed')

    def test_seed_requires_creator_receipt_before_creating_a_new_issue(self):
        ticket={**self.ticket};ticket.pop('intake_receipt')
        with patch('clip_pipeline.development_board.ensure_labels'),patch('clip_pipeline.development_board.issues',return_value=[]),patch('clip_pipeline.development_board.gh_api') as api:
            with self.assertRaisesRegex(ValueError,'intake-agent receipt'):
                seed(self.config,[ticket])
        api.assert_not_called()

    def test_manual_seeding_and_sync_veto_stray_automatic_labels(self):
        ticket={**self.ticket,'state':'research','execution':'manual'}
        with patch('clip_pipeline.development_board.ensure_labels'),patch('clip_pipeline.development_board.issues',return_value=[]),patch('clip_pipeline.development_board.gh_api',return_value={'number':1,'html_url':self.issue['url']}) as api:
            seed(self.config,[ticket])
        labels=api.call_args.args[2]['labels']
        self.assertIn('execution:manual',labels)
        self.assertNotIn('agent:eligible',labels);self.assertNotIn('agent:research',labels)
        for manual in ('contract','label'):
            issue=self.make_issue(1,ticket if manual=='contract' else self.ticket)
            issue['labels'] += [{'name':'agent:research'}]+([{'name':'execution:manual'}] if manual=='label' else [])
            record=self.sync([issue])[0]
            self.assertFalse(record['eligible'])
            self.assertFalse(self.queue.get_ticket(record['ticket_key'])['eligible'])
            self.assertEqual(record['metadata']['execution'],'manual')

    def test_stage_parsing_rejects_multiple_labels(self):
        issue=deepcopy(self.issue)
        self.assertEqual(issue_stage(issue),'ready')
        issue['labels'].append({'name':'stage:doing'});self.assertEqual(issue_stage(issue),'blocked')
        issue['state']='CLOSED';self.assertEqual(issue_stage(issue),'done')
        issue['state']='OPEN';issue['labels']=[{'name':'stage:not-a-stage'}]
        self.assertEqual(issue_stage(issue),'inbox')

    def test_board_credentials_can_only_target_loopback_root(self):
        keys=Mock()
        for url in ['https://example.com','http://192.168.1.1:8880','http://127.0.0.1.evil:8880','http://user:pass@127.0.0.1:8880','http://127.0.0.1:8880/?redirect=evil','http://127.0.0.1:8880/#fragment','http://127.0.0.1:8880/proxy']:
            with self.subTest(url=url):
                config={**self.config,'board_url':url}
                with self.assertRaises(ValueError):Board(config,keys=keys)
                path=self.root/'config.json';path.write_text(json.dumps(config))
                with self.assertRaises(ValueError):load_config(path)
        keys.get.assert_not_called()
        self.assertIsNotNone(Board(self.config,keys=keys))

    def test_bearer_redirect_is_not_followed_and_error_is_sanitized(self):
        handler=NoBoardRedirect()
        req=Request('http://127.0.0.1:8880/api/v2/tasks',headers={'Authorization':'Bearer do-not-disclose'})
        self.assertIsNone(handler.redirect_request(req,None,302,'Found',{},'https://example.com/collect'))
        board=Board(self.config,keys=Mock());board.token='do-not-disclose'
        board.opener=Mock();board.opener.open.side_effect=HTTPError(req.full_url,302,'Found',{},io.BytesIO(b'do-not-disclose private body'))
        with self.assertRaises(RuntimeError) as caught:board.request('GET','/tasks')
        self.assertNotIn('do-not-disclose',str(caught.exception));self.assertIn('HTTP 302',str(caught.exception))
        self.assertEqual(board.opener.open.call_count,1)

    def test_not_modified_is_a_noop_only_for_idempotent_updates(self):
        board=Board(self.config,keys=Mock());board.token='private-test-token'
        board.opener=Mock()
        for method in ('PUT','PATCH','POST','GET'):
            board.opener.open.side_effect=HTTPError('http://127.0.0.1:8880/api/v2/tasks/1',304,'Not Modified',{},io.BytesIO(b'private response'))
            if method in ('PUT','PATCH'):
                self.assertIsNone(board.request(method,'/tasks/1',{'title':'unchanged'}))
            else:
                with self.assertRaisesRegex(RuntimeError,'HTTP 304'):
                    board.request(method,'/tasks/1',{'title':'unchanged'})

    def test_existing_project_bootstrap_retains_ids_for_noop_updates(self):
        board=Board(self.config,keys=Mock())
        project={'id':1,'identifier':'REEL'}
        view={'id':2,'view_kind':'kanban','title':'Kanban','bucket_configuration_mode':'manual'}
        from clip_pipeline.development_board import TITLES
        buckets=[{'id':index+1,'title':TITLES[stage],'count':0} for index,stage in enumerate(STAGES)]
        board.list=Mock(side_effect=[[project],[view],buckets]);board.request=Mock(return_value=None)
        result=board.ensure_project()
        self.assertEqual(result['buckets'],dict(zip(STAGES,range(1,len(STAGES)+1))))
        self.assertEqual(len([c for c in board.request.call_args_list if c.args[0]=='POST']),0)

    def test_repeated_sync_creates_one_card_and_preserves_descriptive_scope(self):
        first=self.sync();second=self.sync()
        self.assertEqual(len(FakeBoard.tasks),1)
        self.assertEqual(first,second)
        self.assertEqual(second[0]['scope'],'code')
        self.assertEqual(second[0]['metadata']['scope'],self.ticket['scope'])

    def test_multiple_stage_labels_leave_ticket_undispatchable(self):
        issue=deepcopy(self.issue);issue['labels'].append({'name':'stage:research'})
        record=self.sync([issue])[0]
        self.assertEqual(record['state'],'blocked')
        with self.assertRaises(ValueError):self.queue.claim(record['ticket_key'],'implementation','agent')

    def test_sync_cannot_reset_active_claim_from_stale_labels(self):
        self.sync();task=self.queue.get_ticket('owner/reel-studio#1')
        self.queue.upsert_ticket({**task,'state':'research'});research=self.queue.claim(task['ticket_key'],'research','fixture-prerequisite')
        self.queue.bind(research['run_id'],research['token'],'research-prerequisite');self.queue.complete(research['run_id'],research['token'],worker_result({}))
        self.queue.upsert_ticket({**task,'state':'ready','eligible':True});run=self.queue.claim('owner/reel-studio#1','implementation','implementer')
        self.queue.bind(run['run_id'],run['token'],'implementation-thread')
        issue=deepcopy(self.issue);issue['title']='Changed after claim';issue['labels']=[{'name':'stage:inbox'}]
        record=self.sync([issue])[0];ticket=self.queue.get_ticket('owner/reel-studio#1')
        self.assertEqual(ticket['state'],'doing');self.assertEqual(ticket['revision'],run['input_revision'])
        self.assertEqual(record['state'],'doing');self.assertTrue(record['sync_warnings'])
        self.assertTrue(any(r['state']=='running' and r['run_id']==run['run_id'] for r in ticket['runs']))

    def test_stale_github_label_cannot_reset_completed_local_transition(self):
        self.finish_implementation()
        record=self.sync()[0] # GitHub still says ready; outbox has not flushed.
        self.assertEqual(record['state'],'code_review');self.assertEqual(record['revision'],'b'*40)
        self.assertTrue(record['sync_warnings'])
        self.assertEqual(self.queue.get_ticket(record['ticket_key'])['state'],'code_review')

    def test_stale_label_cannot_resurrect_review_after_approval(self):
        self.finish_implementation();key='owner/reel-studio#1'
        run=self.queue.claim(key,'review','reviewer');self.queue.bind(run['run_id'],run['token'],'review-thread')
        self.queue.complete(run['run_id'],run['token'],worker_result({'head_sha':'b'*40,'verdict':'approved'}))
        issue=deepcopy(self.issue);issue['labels']=[{'name':'stage:code_review'},{'name':'agent:eligible'}]
        record=self.sync([issue])[0]
        self.assertEqual(record['state'],'awaiting_merge');self.assertEqual(record['revision'],'b'*40)

    def test_conflicting_labels_after_implementation_still_block_review(self):
        self.finish_implementation()
        issue=deepcopy(self.issue);issue['labels']=[{'name':'stage:code_review'},{'name':'stage:ready'},{'name':'agent:eligible'}]
        record=self.sync([issue])[0]
        self.assertEqual(record['state'],'blocked');self.assertFalse(record['eligible'])
        with self.assertRaises(ValueError):self.queue.claim('owner/reel-studio#1','review','reviewer')

    def test_remote_pr_head_change_blocks_without_rebinding_recorded_revision(self):
        self.finish_implementation();record=self.sync(sha='c'*40)[0]
        ticket=self.queue.get_ticket('owner/reel-studio#1')
        self.assertEqual(ticket['state'],'blocked');self.assertFalse(ticket['eligible'])
        self.assertEqual(ticket['revision'],'b'*40);self.assertEqual(record['metadata']['observed_pr_head_sha'],'c'*40)
        self.assertTrue(record['metadata']['stale_review']);self.assertTrue(record['sync_warnings'])

    def test_remote_pr_change_during_active_review_does_not_reclaim_it(self):
        self.finish_implementation();run=self.queue.claim('owner/reel-studio#1','review','reviewer')
        self.queue.bind(run['run_id'],run['token'],'review-thread')
        record=self.sync(sha='c'*40)[0]
        ticket=self.queue.get_ticket('owner/reel-studio#1')
        self.assertEqual(ticket['state'],'code_review');self.assertEqual(ticket['revision'],'b'*40)
        self.assertEqual(ticket['runs'][-1]['state'],'running');self.assertTrue(record['sync_warnings'])

    def test_dependencies_resolve_stable_seed_keys_to_actual_issues(self):
        dependent=deepcopy(self.ticket);dependent.update(key='RS-002',dependencies=['RS-001'],title='Depends on first')
        records=self.sync([self.issue,self.make_issue(8,dependent)])
        self.assertEqual(records[1]['dependencies'],['owner/reel-studio#1'])

    def test_old_contract_recovers_actual_acceptance_without_rewriting_issue(self):
        contract=contract_from_body(self.issue['body']);self.assertEqual(contract['acceptance'],self.ticket['acceptance'])
        del contract['acceptance']
        body=self.issue['body']
        start=body.index('<!-- reel-studio-contract:')
        body=body[:start]+'<!-- reel-studio-contract: '+json.dumps(contract)+' -->'
        issue={**self.issue,'body':body}
        record=self.sync([issue])[0]
        self.assertEqual(record['metadata']['acceptance'],self.ticket['acceptance'])
        self.assertEqual(issue['body'],body)

    def test_malformed_or_missing_contract_is_not_eligible(self):
        issue=deepcopy(self.issue);issue['body']='<!-- reel-studio-contract: {broken} -->'
        self.assertEqual(contract_from_body(issue['body']),{})
        self.assertFalse(self.sync([issue])[0]['eligible'])


if __name__=='__main__':unittest.main()
