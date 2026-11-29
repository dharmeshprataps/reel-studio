"""Outbound-only GitHub/Vikunja development bridge, separate from media publishing."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .instagram_secrets import MacKeychain
from .development_queue import validate_intake_receipt

STAGES = ('inbox', 'research', 'researched', 'ready', 'doing', 'code_review',
          'changes_requested', 'awaiting_merge', 'done', 'blocked')
TITLES = dict(zip(STAGES, ('Inbox', 'Research', 'Researched', 'Ready', 'Doing',
                         'Code review', 'Changes requested', 'Awaiting merge', 'Done', 'Blocked')))
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / 'data/development/config.json'


def keychain(root=ROOT):
    keys = MacKeychain(Path(root) / 'data/development/queue.sqlite3')
    keys.service = keys.service.replace('Instagram', 'Development')
    return keys


def validate_config(value):
    if not isinstance(value, dict):
        raise ValueError('Require development configuration')
    if not isinstance(value.get('board_url'), str):
        raise ValueError('Require development board URL')
    parsed = urlparse(value['board_url'])
    if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost')
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in ('', '/')):
        raise ValueError('Development board must use a credential-free loopback root URL')
    try:
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError()
    except ValueError:
        raise ValueError('Invalid development board port') from None
    if not isinstance(value.get('repository'), str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', value['repository']):
        raise ValueError('Require owner/repository')
    return value


def load_config(path=DEFAULT_CONFIG):
    return validate_config(json.loads(Path(path).read_text()))


class NoBoardRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A redirect must never carry local credentials or a bearer to another service.
        return None


class Board:
    def __init__(self, config, keys=None):
        self.config = validate_config(config)
        self.opener = build_opener(NoBoardRedirect())
        self.keys = keys or keychain()
        self.token = None

    def request(self, method, path, payload=None, auth=True):
        if not isinstance(path, str) or not path.startswith('/') or path.startswith('//') or '\\' in path:
            raise ValueError('Require a local board API path')
        if auth and self.token is None:
            password = self.keys.get('board_password')
            if not password:
                raise ValueError('Development board credentials are not in Keychain')
            self.token = self.request('POST', '/login', {
                'username': self.config.get('board_username', 'dharmesh'), 'password': password}, auth=False)['token']
        headers = {'Accept': 'application/json', 'Content-Type': 'application/json'}
        if auth:
            headers['Authorization'] = 'Bearer ' + self.token
        req = Request(self.config['board_url'].rstrip('/') + '/api/v2' + path,
                      data=None if payload is None else json.dumps(payload).encode(), method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=20) as response:
                raw = response.read()
            return json.loads(raw) if raw else None
        except HTTPError as exc:
            if exc.code == 304 and method in {'PATCH', 'PUT'}:
                # Vikunja returns 304 when a normalized update is already applied.
                # Treat only these idempotent mutations as a successful no-op.
                return None
            # Provider bodies can include request details. Do not echo them or credentials.
            raise RuntimeError(f'Board {method} {path.split("?")[0]} returned HTTP {exc.code}') from None

    def list(self, path):
        result, page = [], 1
        while True:
            data = self.request('GET', path + ('&' if '?' in path else '?') + f'page={page}&per_page=100')
            result.extend(data.get('items') or [])
            if page >= data.get('total_pages', 1):
                return result
            page += 1

    def ensure_project(self):
        found = [p for p in self.list('/projects') if p['identifier'] == 'REEL']
        project = found[0] if found else self.request('POST', '/projects?format=markdown', {
            'title': 'Reel Studio — Engineering', 'identifier': 'REEL', 'hex_color': '7058d8',
            'description': 'Development queue for ' + self.config['repository'] +
            '. GitHub issues hold scope and acceptance criteria. Agent runs use a separate local ledger. No automatic merge or deployment.'})
        pid = project['id']
        views = self.list(f'/projects/{pid}/views')
        view = next(v for v in views if v['view_kind'] == 'kanban')
        vid = view['id']
        buckets = self.list(f'/projects/{pid}/views/{vid}/buckets')
        by_title = {b['title']: b for b in buckets}
        ids = {}
        for index, stage in enumerate(STAGES):
            title = TITLES[stage]
            bucket = by_title.get(title)
            backlog = next((b for b in buckets if b['title'] in ('Backlog', 'To-Do')), None)
            if bucket is None and index == 0 and backlog:
                bucket = self.request('PUT', f'/projects/{pid}/views/{vid}/buckets/{backlog["id"]}',
                                      {'title': title, 'position': 1}) or backlog
            if bucket is None:
                bucket = self.request('POST', f'/projects/{pid}/views/{vid}/buckets',
                                      {'title': title, 'position': index + 1, 'limit': 1 if stage == 'doing' else 0})
            else:
                bucket = self.request('PUT', f'/projects/{pid}/views/{vid}/buckets/{bucket["id"]}',
                                      {'title': title, 'position': index + 1, 'limit': 1 if stage == 'doing' else 0}) or bucket
            ids[stage] = bucket['id']
        # Preserve all other declared view settings.
        writable = {k: view[k] for k in ('title', 'view_kind', 'bucket_configuration_mode', 'position', 'filter', 'bucket_configuration') if k in view}
        writable.update(default_bucket_id=ids['inbox'], done_bucket_id=ids['done'])
        self.request('PUT', f'/projects/{pid}/views/{vid}', writable)
        self.config.update(project_id=pid, view_id=vid, buckets=ids,
                           board_project_url=self.config['board_url'].rstrip('/') + f'/projects/{pid}/{vid}')
        return self.config

    def move(self, task_id, stage):
        c = self.config
        return self.request('PUT', f'/projects/{c["project_id"]}/views/{c["view_id"]}/buckets/{c["buckets"][stage]}/tasks', {'task_id': task_id})


def gh(args, payload=None):
    completed = subprocess.run(['gh', *args], input=None if payload is None else json.dumps(payload),
                               text=True, capture_output=True, timeout=90)
    if completed.returncode:
        raise RuntimeError('GitHub operation failed; inspect authentication and repository access')
    return json.loads(completed.stdout) if completed.stdout.strip() else None


def gh_api(method, path, payload=None):
    args = ['api', '--method', method, path]
    if payload is not None:
        args += ['--input', '-']
    return gh(args, payload)


def issue_stage(issue):
    values = [label['name'][6:] for label in issue['labels'] if label['name'].startswith('stage:')]
    if issue['state'].lower() == 'closed':
        return 'done'
    if len(values) > 1:
        return 'blocked'
    return values[0] if values and values[0] in STAGES else 'inbox'


def contract_from_body(body):
    match = re.search(r'<!-- reel-studio-contract:\s*(\{.*?\})\s*-->', body or '', re.S)
    if not match:
        return {}
    try:
        value = json.loads(match[1])
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def render_issue(ticket):
    contract = {k: ticket.get(k) for k in ('key', 'area', 'kind', 'priority', 'acceptance', 'allowed_paths', 'checks', 'dependencies', 'scope', 'risk', 'execution', 'intake_receipt')}
    parts = [ticket['problem'], '## Acceptance criteria', *['- [ ] ' + x for x in ticket['acceptance']],
             '## Scope', ticket['scope'], 'Allowed paths: ' + ', '.join(ticket['allowed_paths']),
             '## Validation', *['- `' + x + '`' for x in ticket['checks']],
             '## Operational boundary', 'Source changes only. No live database, credentials, account, publisher, media approval, schedule, merge or deployment changes.',
             '<!-- reel-ticket:' + ticket['key'] + ' -->',
             '<!-- reel-studio-contract: ' + json.dumps(contract, ensure_ascii=False) + ' -->']
    return '\n\n'.join(parts)


def ensure_labels(config, tickets):
    repo = config['repository']
    existing = {x['name'] for x in gh(['label', 'list', '--repo', repo, '--limit', '1000', '--json', 'name'])}
    names = {'agent:eligible', 'agent:research', 'execution:manual'} | {'stage:' + x for x in STAGES}
    names |= {'area:' + x['area'] for x in tickets} | {'kind:' + x['kind'] for x in tickets}
    names |= {'priority:' + str(x['priority']) for x in tickets}
    for name in sorted(names - existing):
        gh_api('POST', f'repos/{repo}/labels', {'name': name, 'color': '7058D8', 'description': 'Reel Studio development workflow'})


def issues(config):
    return gh(['issue', 'list', '--repo', config['repository'], '--state', 'all', '--limit', '1000',
               '--json', 'number,title,body,labels,state,url,updatedAt'])


def seed(config, tickets):
    ensure_labels(config, tickets)
    saved = issues(config)
    created = []
    for ticket in tickets:
        marker = '<!-- reel-ticket:' + ticket['key'] + ' -->'
        found = next((x for x in saved if marker in (x['body'] or '')), None)
        if found:
            continue  # Existing management decisions always win over an old seed.
        validate_intake_receipt(ticket.get('intake_receipt'))
        manual = ticket.get('execution') == 'manual'
        labels = ['stage:' + ticket['state'], 'area:' + ticket['area'], 'kind:' + ticket['kind'], 'priority:' + str(ticket['priority'])]
        if manual:
            labels.append('execution:manual')
        if ticket.get('agent_eligible') and not manual:
            labels.append('agent:eligible')
        if ticket['state'] == 'research' and not manual:
            labels.append('agent:research')
        item = gh_api('POST', f'repos/{config["repository"]}/issues', {'title': ticket['title'], 'body': render_issue(ticket), 'labels': labels})
        saved.append({'body': render_issue(ticket)})
        created.append({'number': item['number'], 'url': item['html_url'], 'key': ticket['key']})
    return created


def _latest_implementation(previous):
    return next((r for r in reversed(previous.get('runs', []))
                 if r['stage'] == 'implementation' and r['state'] == 'completed'), None)


def _pr_head(config, implementation):
    result = implementation.get('result') or {}
    pr_url = result.get('pr_url') or result.get('pull_request_url')
    if not isinstance(pr_url, str) or not pr_url:
        return None, 'Completed implementation has no registered pull request URL; manual reconciliation is required.'
    parsed = urlparse(pr_url)
    match = re.fullmatch(r'/' + re.escape(config['repository']) + r'/pull/(\d+)/?', parsed.path)
    if (parsed.scheme != 'https' or parsed.hostname != 'github.com' or parsed.username or parsed.password
            or parsed.query or parsed.fragment or not match):
        return None, 'Registered pull request does not belong to the configured repository.'
    try:
        pr = gh_api('GET', f'repos/{config["repository"]}/pulls/{int(match[1])}')
        sha = pr.get('head', {}).get('sha')
        base_repo = pr.get('base', {}).get('repo', {}).get('full_name')
        if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', sha) or (base_repo and base_repo != config['repository']):
            return None, 'Pull request head could not be verified for the configured repository.'
        return sha, None
    except (RuntimeError, ValueError, TypeError, AttributeError):
        return None, 'Pull request head could not be fetched; no new worker may use this unverified revision.'


def sync(config, queue=None):
    """Mirror GitHub stage labels without resetting completed local execution.

    The coordinator publishes durable outcome intents before this sync. If that
    publication is interrupted, local completed transitions remain intact and a
    warning is returned until the coordinator reconciles the external labels.
    """
    board = Board(config)
    pid = config['project_id']
    tasks = board.list(f'/projects/{pid}/tasks?format=markdown&expand=buckets')
    by_number = {}
    for task in tasks:
        match = re.match(r'^\[GH-(\d+)\]', task['title'])
        if match:
            by_number[int(match[1])] = task
    saved_issues = issues(config)
    external_keys = {contract_from_body(i['body']).get('key'): config['repository'] + '#' + str(i['number'])
                     for i in saved_issues if contract_from_body(i['body']).get('key')}
    output = []
    for issue in saved_issues:
        stage = issue_stage(issue)
        number = issue['number']
        contract = contract_from_body(issue['body'])
        if 'acceptance' not in contract:
            section = re.search(r'(?:^|\n)## Acceptance criteria\s*\n(.*?)(?=\n## |\Z)', issue['body'] or '', re.S)
            contract['acceptance'] = re.findall(r'^-\s+\[[ xX]\]\s+(.+)$', section[1], re.M) if section else []
        title = f'[GH-{number}] {issue["title"]}'
        body = f'GitHub: {issue["url"]}\n\nStage: **{TITLES[stage]}**\n\n' + (issue['body'] or '')
        task = by_number.get(number)
        if task is None:
            task = board.request('POST', f'/projects/{pid}/tasks?format=markdown',
                                 {'title': title, 'description': body, 'priority': int(contract.get('priority') or 1)})
            by_number[number] = task
        elif task['title'] != title or task.get('description') != body:
            board.request('PATCH', f'/tasks/{task["id"]}?format=markdown', {'title': title, 'description': body})
        bucket_ids = [b['id'] for b in task.get('buckets') or []]
        if config['buckets'][stage] not in bucket_ids:
            board.move(task['id'], stage)
        key = config['repository'] + '#' + str(number)
        labels = {x['name'] for x in issue['labels']}
        previous = queue.get_ticket(key) if queue else None
        revision = hashlib.sha256(json.dumps({'body': issue['body'], 'title': issue['title']},sort_keys=True).encode()).hexdigest()
        implementation = _latest_implementation(previous) if previous else None
        if previous and (implementation or stage in ('doing', 'code_review', 'changes_requested', 'awaiting_merge')):
            revision = previous['revision']
        scope_body = re.sub(r'<!-- reel-studio-contract:.*?-->', '', issue['body'] or '', flags=re.S)
        scope_fields = {k: contract.get(k) for k in ('acceptance','allowed_paths','checks','scope','dependencies','risk')}
        contract['issue_scope_revision'] = hashlib.sha256(json.dumps({'title':issue['title'],'body':scope_body,'contract':scope_fields},sort_keys=True).encode()).hexdigest()
        manual = 'execution:manual' in labels or contract.get('execution') == 'manual'
        if manual:
            contract['execution'] = 'manual'
        contract['issue_body_sha256'] = hashlib.sha256((issue['body'] or '').encode()).hexdigest()
        contract['priority'] = int(contract.get('priority') or 1)
        dependencies = [external_keys.get(d, d) for d in contract.get('dependencies') or []]
        record = {'ticket_key': key, 'github_url': issue['url'], 'board_id': str(task['id']),
                  'title': issue['title'], 'state': stage, 'scope': 'code',
                  'eligible': not manual and bool(contract.get('key')) and ('agent:eligible' in labels or (stage in ('inbox','research') and 'agent:research' in labels)),
                  'revision': revision, 'dependencies': dependencies, 'metadata': contract}
        warnings = []
        active = previous and any(r['state'] in ('dispatching','running','uncertain') for r in previous['runs'])
        completed = previous and any(r['state'] == 'completed' for r in previous['runs'])
        if previous and (active or (completed and stage != previous['state'] and stage != 'done')):
            record = {k: v for k, v in previous.items() if k != 'runs'}
            if active:
                warnings.append('An active run owns execution state; external synchronization did not reset it.')
            else:
                warnings.append('Completed local transition awaits explicit external reconciliation; stale stage labels did not reset it.')
        if stage == 'blocked':
            warnings.append('GitHub has a blocked or ambiguous stage; no new worker may dispatch.')
            if not active:
                record.update(state='blocked', eligible=False)
        if implementation and previous['state'] != 'done':
            observed_sha, warning = _pr_head(config, implementation)
            if warning or observed_sha != previous['revision']:
                warnings.append(warning or 'Pull request head changed after the registered implementation/review; reconcile before another worker or merge.')
                if not active:
                    record.update(state='blocked', eligible=False)
                    record['metadata'] = {**record['metadata'], 'stale_review': True,
                                          'observed_pr_head_sha': observed_sha,
                                          'registered_revision': previous['revision']}
            elif record.get('metadata', {}).get('stale_review'):
                # A hold is a managed decision, not automatically cleared by later polling.
                warnings.append('The saved stale-review hold requires explicit reconciliation.')
        if manual:
            record['eligible'] = False
            record['metadata'] = {**record['metadata'], 'execution': 'manual'}
        if queue and not active:
            queue.upsert_ticket(record)
        if warnings:
            record['sync_warnings'] = warnings
        output.append(record)
    return output


def set_stage(config, number, stage):
    if stage not in STAGES or type(number) is not int or number < 1:
        raise ValueError('Invalid issue/stage')
    path = f'repos/{config["repository"]}/issues/{number}'
    issue = gh_api('GET', path)
    current = [x['name'] for x in issue['labels'] if not x['name'].startswith('stage:')]
    # Replace labels atomically so a transient pair of stage labels cannot dispatch two workers.
    gh_api('PUT', path + '/labels', {'labels': current + ['stage:' + stage]})
    return {'number': number, 'stage': stage}
