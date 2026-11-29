"""Actual bound research prerequisites for control-plane tests, never live data."""
from copy import deepcopy


def intake(agent='intake-worker'):
    return {'version':1,'agent_id':agent,'operation':'created',
            'evidence_ref':'fixture/intake.json','resources_ref':'fixture/resources.json'}


def worker_result(result):
    return {'resource_usage':{'used':['fixture/issue','fixture/source'],
                             'unavailable':[],'limitations':['Fixture resources only']},
            'artifact':'fixture/research.md',**result}


def ready_ticket(queue, payload):
    """Advance a real independent research run before a fixture's Ready state."""
    payload=deepcopy(payload)
    payload.setdefault('metadata',{}).setdefault('intake_receipt',intake())
    desired=payload.get('state')
    key=payload['ticket_key']
    current=queue.get_ticket(key)
    dependencies_ready=all((queue.get_ticket(dep) or {}).get('state')=='done' for dep in payload.get('dependencies',[]))
    if desired=='ready' and not current and dependencies_ready:
        initial={**payload,'state':'research','eligible':True}
        queue.upsert_ticket(initial)
        run=queue.claim(key,'research','fixture-prerequisite')
        queue.bind(run['run_id'],run['token'],'research-prerequisite')
        queue.complete(run['run_id'],run['token'],worker_result({'summary':'Bounded fixture research'}))
    return queue.upsert_ticket(payload)['ticket']
