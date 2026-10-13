"""Persistent, independently locked Dream and interface/text consolidation lanes.

A thread heartbeat supplies real Agent responses. No daemon, model API or native
protein computation is launched here. Each tick does bounded scheduling work.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.h34"


import argparse
from contextlib import contextmanager
import copy
import fcntl
import json
from pathlib import Path
import uuid

from .h34b_distill import checked, normalize, sha
from .h34b_iterative import durable
from protein_memory.memory.two_path_distillation import (
    cluster_interfaces, make_requests, read, replay_skill, validate_responses, write_new,
)
from protein_memory.memory.iterative_distillation import (
    advance_loop, executable_key, loop_request, resume_loop, start_loop, validate_proposal,
)

LANES = ('dream', 'consolidation')


def replace_json(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)+'\n')
    temp.replace(path)


@contextmanager
def locked(path, *, blocking=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def snapshot(service, epoch):
    folder = service/'snapshots'/f'{epoch:06d}'
    return read(folder/'DISCOVERY.json'), read(folder/'VALIDATION.json'), read(folder/'CLUSTERS.json')


def scan(service):
    """Only the configured source's registered, completed training panel receipts."""
    config, old = read(service/'CONFIG.json'), read(service/'INDEX.json')
    # A committed snapshot may survive an interruption before INDEX publication.
    committed = service/'snapshots'/f'{old["epoch"]+1:06d}'
    if committed.exists():
        old = read(committed/'INDEX.json')
        replace_json(service/'INDEX.json', old)
    root = Path(config['source_root'])
    registration = read(root/'native-registration.json')
    training = {r['id']:r for r in registration['inputs'] if r['split']=='training'}
    phase = read(root/'scheduler-shared07-v1/training/phase-result.json')
    completed = {r['input_id']:r['panel'] for r in phase['completed_inputs']}
    sources = {i:r for i,r in completed.items() if i in training and i not in config['excluded_audit_ids']}
    for identity, receipt in old['sources'].items():
        if identity not in sources or sources[identity] != receipt:
            raise ValueError('Previously accepted sealed training source changed: '+identity)
    new_ids = sorted(set(sources)-set(old['sources']))
    if not new_ids:
        return old
    discovery, validation, _ = snapshot(service, old['epoch'])
    for identity in new_ids:
        panel = checked(sources[identity])
        if panel['input'] != training[identity]:
            raise ValueError('Registered input changed: '+identity)
        row = normalize(panel,sources[identity])
        (validation if identity in config['validation_ids'] else discovery).append(row)
    discovery.sort(key=lambda r:r['id']); validation.sort(key=lambda r:r['id'])
    epoch=old['epoch']+1
    folder=service/'snapshots'/f'.staging-{uuid.uuid4().hex}'
    durable(folder/'DISCOVERY.json',discovery)
    durable(folder/'VALIDATION.json',validation)
    durable(folder/'CLUSTERS.json',cluster_interfaces(discovery))
    index=dict(epoch=epoch,sources=sources,discovery_ids=[r['id'] for r in discovery],validation_ids=[r['id'] for r in validation])
    durable(folder/'INDEX.json',index)
    folder.rename(service/'snapshots'/f'{epoch:06d}')
    replace_json(service/'INDEX.json',index)
    return index


def initialize(service, bootstrap):
    if service.exists():
        raise ValueError('Use a fresh continuous service directory')
    meta=read(bootstrap/'PREPARED.json')
    d=read(bootstrap/'DISCOVERY.json'); v=read(bootstrap/'VALIDATION_INPUTS.json')
    c=read(bootstrap/'INTERFACE_CLUSTERS.json')
    # Deliberately do not read AUDIT, FINAL_SKILLS, REPORT or any round5 panel.
    states=list(bootstrap.glob('state-*.json'))
    state=read(max(states,key=lambda p:int(p.stem.split('-')[1])))
    state=copy.deepcopy(state)
    state.update(max_rounds=None,status='awaiting_agent')
    write_new(service/'CONFIG.json',dict(schema='continuous-skills-v1',source_root=meta['source_root'],
        validation_ids=meta['partitions']['validation'],excluded_audit_ids=meta['partitions']['audit'],
        catalog=meta['catalog'],bootstrap=str(bootstrap),activation='one explicit continuation; then evidence-triggered wake',
        new_native_calls=0,original_heldout_used=False,automatic_audit=False))
    folder=service/'snapshots/000001'
    write_new(folder/'DISCOVERY.json',d); write_new(folder/'VALIDATION.json',v); write_new(folder/'CLUSTERS.json',c)
    sources={r['id']:r['source_receipt'] for r in [*d,*v]}
    write_new(service/'INDEX.json',dict(epoch=1,sources=sources,discovery_ids=[r['id'] for r in d],validation_ids=[r['id'] for r in v]))
    evidence_ids=sorted(sources)
    write_new(service/'dream/state.json',dict(status='idle',generation=0,pending=None,loop=state,
        evidence_ids=evidence_ids,history=[]))
    consolidation=read(bootstrap/'CONSOLIDATION_FROZEN.json')['skills']
    feedback=read(bootstrap/'CONSOLIDATION_DEVELOPMENT.json')['results']
    write_new(service/'consolidation/state.json',dict(status='waiting_for_evidence',generation=0,pending=None,
        processed_ids=[r['id'] for r in d],history=[dict(seed=True,skills=consolidation,results=feedback)]))
    return tick(service)


def create_request(service, lane, state, index):
    generation=state['generation']+1
    folder=service/lane/f'request-{generation:06d}'
    if (folder/'request.json').exists():
        prior=read(folder/'request.json')
        epoch=prior['continuous_mode']['snapshot_epoch']
        d,v,_=snapshot(service,epoch)
        state.update(status='awaiting_agent',generation=generation,
            pending=dict(folder=str(folder),epoch=epoch,
                id_prefix=prior['contract']['required_id_prefix'],
                discovery_ids=[r['id'] for r in d],evidence_ids=sorted(r['id'] for r in [*d,*v])))
        replace_json(service/lane/'state.json',state)
        return
    config=read(service/'CONFIG.json')
    d,v,c=snapshot(service,index['epoch'])
    generation=state['generation']+1
    prefix=f'{lane}-e{generation:06d}-'
    if lane=='dream':
        request=loop_request(state['loop'],d,v,c,config['catalog'],discovery_rounds=None,validation_rounds=None)
    else:
        request=make_requests(d,c,config['catalog'],discovery_rounds=None)['consolidation']
        request['previous_consolidation']=state['history']
        request['task'] += (' This is a new discovery snapshot. Preserve adverse evidence. '
            'Do not repeat the same ranking as a novel discovery just because its ID changes. '
            'Same-parent counterexamples are allowed; positive evidence belongs to its text group. '
            'Future applicability is the entire parent interface group plus explicit numeric predicates, '
            'not a future outcome-dependent text classification.')
    request['contract']['backtest']='Reusable development training records; no audit supplied or automatically executed'
    request['contract']['required_id_prefix']=prefix
    request['continuous_mode']=dict(lane=lane,snapshot_epoch=index['epoch'],no_total_round_cap=True,
        audit_excluded=True,independent_validation=False)
    staging=service/lane/f'.request-{uuid.uuid4().hex}'
    durable(staging/'request.json',request)
    staging.rename(folder)
    state.update(status='awaiting_agent',generation=generation,
        pending=dict(folder=str(folder),epoch=index['epoch'],id_prefix=prefix,
                     discovery_ids=index['discovery_ids'],evidence_ids=sorted(index['sources'])))
    replace_json(service/lane/'state.json',state)


def _submit(service,lane,state):
    if not state['pending']:
        return
    pending=state['pending']; folder=Path(pending['folder'])
    if not (folder/'response.json').exists():
        return
    raw=(folder/'response.json').read_text()
    d,v,c=snapshot(service,pending['epoch'])
    try:
        response=json.loads(raw)
        if lane=='dream':
            skills=validate_proposal(state['loop'],response,d,v,discovery_rounds=None,validation_rounds=None)
        else:
            skills=validate_responses(response,dict(skills=[]),d,c)
        if any(not s['id'].startswith(pending['id_prefix']) for s in skills):
            raise ValueError('Skill IDs require lane/generation prefix '+pending['id_prefix'])
    except (ValueError,TypeError,KeyError) as error:
        rejection=folder/'rejections'
        write_new(rejection/f'{len(list(rejection.glob("*.json")))+1:03d}.json',
                  dict(response_raw=raw,error=str(error),unrevealed_outcomes_read=False))
        raise
    durable(folder/'SUBMITTED.json',dict(response=response,request_sha256=sha(folder/'request.json')))
    if lane=='dream':
        next_loop,feedback=advance_loop(state['loop'],response,d,v,c,discovery_rounds=None,validation_rounds=None)
        state['loop']=next_loop
        state['evidence_ids']=pending['evidence_ids']
        state['status']='waiting_for_evidence' if next_loop['status']=='waiting_for_evidence' else 'idle'
    else:
        def scope_key(s, clusters):
            group=next(g for g in clusters['clusters'] if g['id']==s['interface_cluster_id'])
            return (tuple(sorted(group['trajectory_ids'])), executable_key(s))
        seen={scope_key(s,snapshot(service,h.get('epoch',1))[2])
              for h in state['history'] for s in h['skills']}
        results=[replay_skill(s,v,d,c,replay_rounds=None) for s in skills]
        # Repeated behavior is a refreshed evidence record, never a new discovery.
        feedback=dict(results=results,novel_rule_ids=[s['id'] for s in skills if scope_key(s,c) not in seen],
                      evaluation_scope='adaptive_development',independent_validation=False)
        state['processed_ids']=pending['discovery_ids']
        state['status']='waiting_for_evidence'
    durable(folder/'feedback.json',feedback)
    state['history'].append(dict(generation=state['generation'],epoch=pending['epoch'],
                                skills=skills,results=feedback['results'],folder=str(folder)))
    state['pending']=None
    replace_json(service/lane/'state.json',state)


def submit(service,lane):
    with locked(service/lane/'lane.lock'):
        state=read(service/lane/'state.json')
        _submit(service,lane,state)
    return status(service)


def tick(service):
    with locked(service/'tick.lock'):
        index=scan(service)
        for lane in LANES:
            with locked(service/lane/'lane.lock', blocking=False) as acquired:
                if not acquired:
                    continue
                state=read(service/lane/'state.json')
                # A slow or absent response in the other lane never blocks this lane.
                if state['pending']:
                    continue
                if lane=='dream':
                    if state['loop']['status']=='waiting_for_evidence':
                        if state['evidence_ids']==sorted(index['sources']):
                            continue
                        state['loop']=resume_loop(state['loop'])
                    create_request(service,lane,state,index)
                elif state['processed_ids']!=index['discovery_ids']:
                    create_request(service,lane,state,index)
    return status(service)


def status(service):
    result=dict(service=str(service),continuous=True,new_native_calls=0,automatic_audit=False,lanes={})
    for lane in LANES:
        state=read(service/lane/'state.json')
        pending=state['pending']
        result['lanes'][lane]=dict(status=state['status'],generation=state['generation'],
            completed_generations=len([h for h in state['history'] if not h.get('seed')]),
            request=str(Path(pending['folder'])/'request.json') if pending else None,
            response_ready=(Path(pending['folder'])/'response.json').exists() if pending else False,
            total_dream_rounds=state['loop']['round'] if lane=='dream' else None)
    return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument('command',choices=['init','tick','submit','status'])
    p.add_argument('--service',type=Path,required=True)
    p.add_argument('--bootstrap',type=Path)
    p.add_argument('--lane',choices=LANES)
    a=p.parse_args()
    if a.command=='init':
        if a.bootstrap is None:p.error('init needs --bootstrap')
        result=initialize(a.service,a.bootstrap)
    elif a.command=='tick':result=tick(a.service)
    elif a.command=='submit':
        if a.lane is None:p.error('submit needs --lane')
        result=submit(a.service,a.lane)
    else:result=status(a.service)
    print(json.dumps(result,ensure_ascii=False))


if __name__ == "__main__":
    main()
