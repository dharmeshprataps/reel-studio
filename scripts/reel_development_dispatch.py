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
from clip_pipeline.development_board import DEFAULT_CONFIG, load_config, set_stage, sync, gh_api
from clip_pipeline.development_queue import DevelopmentQueue, DevelopmentQueueError, _safe_json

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


def plan(queue, config, limit=2):
    flush(queue,config)
    synchronized=sync(config,queue)
    warned_keys={item['ticket_key'] for item in synchronized if item.get('sync_warnings')}
    candidates=[]
    active=queue.status()['active_runs']
    active_keys={r['ticket_key'] for r in active}
    for ticket in queue.list_tickets():
        if not ticket['eligible'] or ticket['ticket_key'] in active_keys or ticket['ticket_key'] in warned_keys:
            continue
        stage={'inbox':'research','research':'research','ready':'implementation',
               'changes_requested':'implementation','code_review':'review'}.get(ticket['state'])
        if stage:
            candidates.append(({'review':0,'implementation':1,'research':2}[stage],ticket['metadata'].get('priority',3),ticket,stage))
    output=[]
    for _,_,ticket,stage in sorted(candidates,key=lambda x:(x[0],x[1],x[2]['ticket_key'])):
        if len(output)>=limit:
            break
        identifier=stage+'-'+uuid.uuid4().hex[:12]
        try:
            claim=queue.claim(ticket['ticket_key'],stage,identifier)
        except DevelopmentQueueError:
            continue  # Concurrency/dependency/rework guard leaves the ticket untouched.
        run_dir=STATE/'runs'/claim['run_id']
        details=queue.get_ticket(ticket['ticket_key'])
        manifest={**claim,'ticket':{**ticket,'runs':details['runs']},'source_root':str(ROOT),'result_path':str(run_dir/'result.json')}
        path=run_dir/'claim.json'; write(path,manifest,private=True)
        output.append({'run_id':claim['run_id'],'ticket':ticket['ticket_key'],'stage':stage,
                       'manifest':str(path),'agent_id':identifier})
    return {'claims':output,'queue':queue.status()}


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
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    s=p.add_subparsers(dest='action',required=True)
    s.add_parser('plan'); s.add_parser('flush'); s.add_parser('status')
    c=s.add_parser('checkout'); c.add_argument('manifest')
    c=s.add_parser('bind'); c.add_argument('manifest'); c.add_argument('worker_id')
    c=s.add_parser('finish'); c.add_argument('manifest'); c.add_argument('result')
    args=p.parse_args(); queue=store(); config=load_config()
    with locked():
        if args.action=='plan': result=plan(queue,config)
        elif args.action=='flush': result={'sent':flush(queue,config),'synced':len(sync(config,queue))}
        elif args.action=='status': result=queue.status()
        else:
            path=Path(args.manifest).resolve()
            if not path.is_relative_to(STATE/'runs') or path.name!='claim.json':
                raise ValueError('Require a saved coordinator claim manifest')
            manifest=json.loads(path.read_text())
            if args.action=='checkout':
                manifest=prepare_checkout(manifest,config); write(path,manifest,private=True)
                result={k:manifest[k] for k in ('run_id','workspace','branch','stage')}
            elif args.action=='bind':
                result=queue.bind(manifest['run_id'],manifest['token'],args.worker_id)
                manifest['worker_id']=args.worker_id; write(path,manifest,private=True)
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
