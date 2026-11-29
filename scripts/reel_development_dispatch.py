#!/usr/bin/env python3
"""Durable dispatch manifests and outcome outbox for the engineering coordinator.

This prepares work; only the Codex coordinator starts separate agents. It never
approves Reels, publishes media, merges code or deploys the running service.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import re
import subprocess
import sys
import uuid
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clip_pipeline.development_board import DEFAULT_CONFIG, load_config, set_stage, sync, gh_api, issue_stage
from clip_pipeline.development_queue import DevelopmentQueue, DevelopmentQueueError, ROLE_POLICY_VERSION, _safe_json

STATE = ROOT / 'data/development'


def write(path, value, private=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n')
    if private:
        temp.chmod(0o600)
    temp.replace(path)


@contextmanager
def locked():
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE/'coordinator.lock').open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


def store():
    return DevelopmentQueue(STATE/'queue.sqlite3')


def comment_recorded(config, number, marker):
    # The matching run may be later than GitHub's first 100 comments.
    for page in range(1, 101):
        comments = gh_api('GET', f'repos/{config["repository"]}/issues/{number}/comments?per_page=100&page={page}')
        if not isinstance(comments, list):
            raise RuntimeError('GitHub issue comments could not be verified')
        if any(marker in (comment.get('body') or '') for comment in comments):
            return True
        if len(comments) < 100:
            return False
    raise RuntimeError('Comment verification limit reached; reconcile before posting')


def verify_pr_head(config, result, revision):
    if not isinstance(revision,str) or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}',revision):
        raise DevelopmentQueueError('Require the exact registered implementation SHA')
    parsed=urlparse(result.get('pr_url') or result.get('pull_request_url') or '')
    match=re.fullmatch('/'+re.escape(config['repository'])+r'/pull/([1-9][0-9]*)/?',parsed.path)
    if (parsed.scheme!='https' or parsed.hostname!='github.com' or parsed.username or parsed.password
            or parsed.query or parsed.fragment or not match or result.get('head_sha')!=revision):
        raise DevelopmentQueueError('Require a registered pull request for this repository and revision')
    pr=gh_api('GET',f'repos/{config["repository"]}/pulls/{match[1]}')
    if (pr.get('head',{}).get('sha')!=revision
            or pr.get('base',{}).get('repo',{}).get('full_name',config['repository'])!=config['repository']):
        raise DevelopmentQueueError('Pull request head changed; reconcile the saved run')
    return match[1]


def latest_implementation(manifest):
    return next((r for r in reversed(manifest.get('ticket',{}).get('runs',[]))
                 if r['stage']=='implementation' and r['state']=='completed'),None)


def flush_started(queue, config):
    """Publish saved worker bindings without undoing a human's stage decision.

    A missing worker ID on a running claim also recovers a crash between the
    durable queue bind and its manifest update. Existing legacy bound manifests
    can be retried by binding the same worker again.
    """
    output=[]
    for path in sorted((STATE/'runs').glob('*/claim.json')):
        manifest=json.loads(path.read_text())
        if not manifest.get('stage_sync_pending') and (manifest.get('worker_id') or 'stage_sync_pending' in manifest):
            continue
        ticket=queue.get_ticket(manifest['ticket_key'])
        run=next((r for r in (ticket or {}).get('runs',[]) if r['run_id']==manifest['run_id']),None)
        if not run or run['state'] not in ('running','dispatching','uncertain'):
            manifest.update(stage_sync_pending=False,stage_sync={'state':'obsolete','reason':'The bound run is no longer active'})
            write(path,manifest,private=True)
            continue
        if run['state']!='running' or not run.get('thread_id'):
            continue
        if manifest.get('worker_id') and manifest['worker_id']!=run['thread_id']:
            manifest.update(stage_sync_pending=False,stage_sync={'state':'obsolete','reason':'Another worker owns the saved run'})
            write(path,manifest,private=True)
            continue
        desired={'research':'research','implementation':'doing','review':'code_review'}[run['stage']]
        manifest.update(worker_id=run['thread_id'],stage_sync_pending=True,
                        stage_sync={'state':'pending','stage':desired})
        write(path,manifest,private=True)
        number=int(manifest['ticket_key'].rsplit('#',1)[1])
        try:
            issue=gh_api('GET',f'repos/{config["repository"]}/issues/{number}')
            remote=issue_stage(issue)
            original=manifest.get('ticket',{}).get('state')
            if remote not in (original,desired) or issue['state'].lower()=='closed':
                manifest['stage_sync']={'state':'held','stage':desired,'observed_stage':remote,
                                        'reason':'External stage changed; reconcile without resetting the human decision'}
            else:
                if remote!=desired:
                    set_stage(config,number,desired)
                # Move the visible board after GitHub has the bound stage.
                # A board failure leaves this same fenced intent retryable.
                sync(config,queue)
                manifest.update(stage_sync_pending=False,stage_sync={'state':'synced','stage':desired})
        except (RuntimeError,OSError,subprocess.SubprocessError):
            manifest['stage_sync']={'state':'pending','stage':desired,
                                    'reason':'Start-stage publication failed; the existing worker remains bound'}
        write(path,manifest,private=True)
        output.append({'run_id':manifest['run_id'],'ticket':manifest['ticket_key'],**manifest['stage_sync']})
    return output


def bind_worker(queue, config, path, worker_id):
    """Bind first, then durably publish that same worker's visible stage."""
    path=Path(path).resolve()
    if not path.is_relative_to(STATE/'runs') or path.name!='claim.json':
        raise ValueError('Require a saved coordinator claim manifest')
    manifest=json.loads(path.read_text())
    result=queue.bind(manifest['run_id'],manifest['token'],worker_id)
    manifest.update(worker_id=worker_id,stage_sync_pending=True,
                    stage_sync={'state':'pending','stage':result['stage']})
    write(path,manifest,private=True)
    published=flush_started(queue,config)
    current=next((item for item in published if item['run_id']==manifest['run_id']),None)
    return {**result,'stage_sync':current or json.loads(path.read_text()).get('stage_sync')}


def flush(queue, config):
    output=[]
    for path in sorted((STATE/'outbox').glob('*.json')):
        event=json.loads(path.read_text())
        if event.get('state') in ('sent', 'rejected'):
            continue
        manifest=json.loads(Path(event['manifest']).read_text())
        # Replaying after a crash is idempotent; no second worker is started.
        try:
            if not isinstance(event['result'],dict):
                raise DevelopmentQueueError('Require worker result object')
            _safe_json(event['result'])
            if manifest['stage']=='implementation':
                verify_pr_head(config,event['result'],event['result'].get('head_sha'))
            elif manifest['stage']=='review':
                if event['result'].get('head_sha')!=manifest['input_revision']:
                    raise DevelopmentQueueError('Review outcome differs from its claimed revision')
                verify_pr_head(config,(latest_implementation(manifest) or {}).get('result') or {},manifest['input_revision'])
            queue.complete(manifest['run_id'],manifest['token'],event['result'])
        except DevelopmentQueueError as exc:
            # A late fenced worker must not poison every later queue check.
            # Preserve its immutable result for explicit reconciliation.
            event.update(state='rejected', rejection=str(exc))
            write(path,event,private=True)
            output.append({'run_id':manifest['run_id'],'state':'rejected','reason':str(exc)})
            continue
        except RuntimeError:
            # A transient remote read failure is not a completed review. Keep
            # the intent pending and allow unrelated outcomes to reconcile.
            output.append({'run_id':manifest['run_id'],'state':'pending','reason':'Current pull request head could not be verified'})
            continue
        ticket=queue.get_ticket(manifest['ticket_key'])
        number=int(ticket['ticket_key'].rsplit('#',1)[1])
        set_stage(config,number,ticket['state'])
        result=event['result']
        marker='<!-- reel-agent-run:'+manifest['run_id']+' -->'
        if not comment_recorded(config,number,marker):
            text='Agent **'+manifest['stage']+'** completed.\n\n'+result.get('summary','Saved result available in local engineering ledger.')
            for field in ('head_sha','pr_url','verdict','artifact'):
                if result.get(field):
                    text+='\n\n'+field+': '+str(result[field])
            text+='\n\nWorker: `'+str(manifest.get('worker_id','unbound'))+'`\n\n'+marker
            gh_api('POST',f'repos/{config["repository"]}/issues/{number}/comments',{'body':text})
        event['state']='sent'; write(path,event,private=True)
        output.append({'run_id':manifest['run_id'],'ticket':ticket['ticket_key'],'state':ticket['state']})
    return output


def resource_handoff(ticket, workspace=None):
    """Index existing resources without granting or inventing tool capabilities."""
    runs = ticket.get("runs", [])
    references = ["AGENTS.md", "docs/START_HERE.md", "docs/DEVELOPMENT_WORKFLOW.md",
                  "ops/development/COORDINATOR.md", "subprojects/engineering/BRIEF.md",
                  "docs/decisions/README.md", "resources/index.json", ".agents/skills/"]
    return {"version": 1, "source_root": str(ROOT), "workspace": workspace,
            "issue": ticket.get("github_url"), "scope": ticket.get("metadata", {}),
            "intake_receipt": ticket.get("intake_receipt"),
            "previous_stages": [{"run_id": r.get("run_id"), "stage": r.get("stage"),
                "worker_id": r.get("thread_id"), "state": r["state"],
                "result": r.get("result"), "role_policy": r.get("role_policy")} for r in runs],
            "references": references,
            "local_availability": {ref: (ROOT/ref).exists() for ref in references},
            "tools": "Inherit the available tools and discover relevant connectors/CLIs. Use existing authorized resources; record actual use, unavailable capability and limitations in resource_usage. A manifest does not grant access.",
            "public_research": "Use the approved local Firecrawl skill/service when external documentation is necessary; local source may suffice."}


def plan(queue, config, limit=2, stage=None):
    if type(limit) is not int or not 1<=limit<=2 or stage not in (None,'research','implementation','review'):
        raise ValueError('Require a worker limit of 1 or 2 and a valid optional stage')
    flush(queue,config)
    start_sync=flush_started(queue,config)
    synchronized=sync(config,queue)
    warned_keys={item['ticket_key'] for item in synchronized if item.get('sync_warnings')}
    candidates=[]
    active=queue.status()['active_runs']
    active_keys={r['ticket_key'] for r in active}
    for ticket in queue.list_tickets():
        if not ticket['eligible'] or ticket['ticket_key'] in active_keys or ticket['ticket_key'] in warned_keys:
            continue
        candidate_stage={'inbox':'research','research':'research','ready':'implementation',
                         'changes_requested':'implementation','code_review':'review'}.get(ticket['state'])
        if candidate_stage and (stage is None or candidate_stage==stage):
            candidates.append(({'review':0,'implementation':1,'research':2}[candidate_stage],ticket['metadata'].get('priority',3),ticket,candidate_stage))
    output=[]
    blockers=[]
    for _,_,ticket,stage in sorted(candidates,key=lambda x:(x[0],x[1],x[2]['ticket_key'])):
        if len(output)>=limit:
            break
        identifier=stage+'-'+uuid.uuid4().hex[:12]
        try:
            claim=queue.claim(ticket['ticket_key'],stage,identifier)
        except DevelopmentQueueError as exc:
            blockers.append({'ticket':ticket['ticket_key'],'stage':stage,'reason':str(exc)})
            continue  # The guard leaves existing state and claims untouched.
        run_dir=STATE/'runs'/claim['run_id']
        details=queue.get_ticket(ticket['ticket_key'])
        manifest={**claim,'ticket':details,'source_root':str(ROOT),'result_path':str(run_dir/'result.json'),
                  'resources':resource_handoff(details)}
        path=run_dir/'claim.json'; write(path,manifest,private=True)
        output.append({'run_id':claim['run_id'],'ticket':ticket['ticket_key'],'stage':stage,
                       'manifest':str(path),'agent_id':identifier})
    return {'claims':output,'queue':queue.status(),'start_sync':start_sync,'readiness_blockers':blockers}


def prepare_checkout(manifest, config=None):
    stage=manifest['stage']; number=manifest['ticket_key'].rsplit('#',1)[1]
    if stage not in ('research','implementation','review') or not re.fullmatch(r'[1-9][0-9]*',number):
        raise ValueError('Invalid saved worker identity')
    if not re.fullmatch(r'[0-9a-f]{32}',manifest['run_id']):
        raise ValueError('Invalid saved run identity')
    run=manifest['run_id'][:10]
    target=ROOT/'.worktrees'/f'{stage}-{number}-{run}'
    if target.resolve().parent != (ROOT/'.worktrees').absolute():
        raise ValueError('Worker checkout must stay inside the isolated worktree directory')
    branch=f'agent/issue-{number}-{run}'
    def git(*args):
        return subprocess.run(['git','-C',str(ROOT),*args],text=True,capture_output=True,check=True).stdout.strip()
    if not target.exists():
        git('fetch','origin','main')
        rework=stage=='implementation' and manifest.get('ticket',{}).get('state')=='changes_requested'
        if stage=='review' or rework:
            # A review or repair starts from the registered implementation,
            # rather than silently discarding its changes by using main.
            config=load_config() if config is None else config
            revision=manifest['input_revision']
            implementation=latest_implementation(manifest)
            result=(implementation or {}).get('result') or {}
            pull=verify_pr_head(config,result,revision)
            git('fetch','origin',f'pull/{pull}/head')
            if git('rev-parse','FETCH_HEAD')!=revision:
                raise ValueError('Fetched pull request head differs from the claimed revision')
            if stage=='review':
                git('worktree','add','--detach',str(target),revision)
            else:
                git('worktree','add','-b',branch,str(target),revision)
        else:
            git('worktree','add','-b',branch,str(target),'origin/main')
    manifest.update(workspace=str(target),branch=branch if stage!='review' else None)
    manifest['resources']=resource_handoff(manifest.get('ticket',{}),str(target))
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    s=p.add_subparsers(dest='action',required=True)
    c=s.add_parser('plan'); c.add_argument('--limit',type=int,choices=(1,2),default=2)
    c.add_argument('--stage',choices=('research','implementation','review'))
    s.add_parser('flush'); s.add_parser('status'); s.add_parser('capabilities')
    c=s.add_parser('intake'); c.add_argument('ticket_key'); c.add_argument('receipt')
    c=s.add_parser('checkout'); c.add_argument('manifest')
    c=s.add_parser('bind'); c.add_argument('manifest'); c.add_argument('worker_id')
    c=s.add_parser('finish'); c.add_argument('manifest'); c.add_argument('result')
    args=p.parse_args()
    if args.action=='capabilities':
        print(json.dumps({'role_policy_version':ROLE_POLICY_VERSION,'actual_worker_field':'thread_id',
            'intake_receipts':True,'requires_bound_scope_research':True,
            'resource_usage_receipts':True,'manual_ticket_veto':True,
            'legacy_active_recovery_preserved':True},indent=2))
        return
    queue=store(); config=load_config()
    with locked():
        if args.action=='plan': result=plan(queue,config,args.limit,args.stage)
        elif args.action=='flush': result={'sent':flush(queue,config),'starts':flush_started(queue,config),'synced':len(sync(config,queue))}
        elif args.action=='status': result=queue.status()
        elif args.action=='intake':
            result=queue.record_intake(args.ticket_key,json.loads(Path(args.receipt).read_text()))
        else:
            path=Path(args.manifest).resolve()
            if not path.is_relative_to(STATE/'runs') or path.name!='claim.json':
                raise ValueError('Require a saved coordinator claim manifest')
            manifest=json.loads(path.read_text())
            if args.action=='checkout':
                manifest=prepare_checkout(manifest,config); write(path,manifest,private=True)
                result={k:manifest[k] for k in ('run_id','workspace','branch','stage')}
            elif args.action=='bind':
                result=bind_worker(queue,config,path,args.worker_id)
            else:
                payload=json.loads(Path(args.result).read_text())
                if not isinstance(payload,dict):
                    raise ValueError('Require worker result object')
                _safe_json(payload)
                # Persist delivery intent before changing the local execution state.
                event={'state':'pending','manifest':str(path),'result':payload}
                outbox=STATE/'outbox'/(manifest['run_id']+'.json')
                if outbox.exists():
                    previous=json.loads(outbox.read_text())
                    if previous.get('manifest')!=str(path) or previous.get('result')!=payload:
                        raise ValueError('A saved outcome cannot be replaced with a different result')
                    if previous.get('state')=='rejected':
                        raise ValueError('This saved outcome requires explicit reconciliation')
                else:
                    write(outbox,event,private=True)
                delivered=flush(queue,config)
                if any(item['run_id']==manifest['run_id'] and item['state'] in ('rejected','pending') for item in delivered):
                    raise ValueError('Worker outcome is unaccepted; inspect the saved event')
                result={'sent':delivered,'synced':len(sync(config,queue))}
    print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__=='__main__':
    try:
        main()
    except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as exc:
        print(json.dumps({'error':type(exc).__name__,'detail':'Development operation stopped; inspect saved state before retrying dispatch.'}),file=sys.stderr)
        raise SystemExit(1)
