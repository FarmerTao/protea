"""Register H34b independently of its permanently closed H34 predecessor."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.discovery"


import argparse
import copy
from pathlib import Path
import re

from ..protein.infrastructure import native
from .experiment import configuration
from .scheduler import THREAD_VARS, native_counts, verify_study

WARM_PYTHON='/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python'
PREVIOUS_ROOT='/data/tyy/protea-h33-live-20261012'
PREDECESSOR_ROOT='/data/tyy/protea-h34-20261012'
SUCCESSOR_ROOT='/data/tyy/protea-h34b-20261012'
PRIOR_COUNTS={'backbone':2,'mpnn':0,'fold':0}
CUMULATIVE_CAPS={'backbone':42,'mpnn':400,'fold':400}


def predecessor(root):
    """Verify the closed predecessor and return immutable provenance, never memory."""
    root=Path(root).resolve(); previous=Path(PREDECESSOR_ROOT).resolve()
    receipt=native.ref(root/'PREDECESSOR.json')
    value=native.read(receipt['path'])
    if (value.get('study_id')!='H34' or Path(value.get('root','')).resolve()!=previous
            or root==previous):
        raise ValueError('H34b requires the distinct original H34 predecessor')
    sources=[receipt]
    def bound(item, expected=None):
        path=Path(item['path']).resolve()
        if not path.is_relative_to(previous) or (expected is not None and path!=previous/expected):
            raise ValueError('Predecessor receipt outside its original location')
        result=native.read(native.verify(item)); sources.append(item)
        return result
    audit=bound(value['terminal_audit'],'TERMINAL_FAILURE_AUDIT.json')
    if (audit.get('schema') not in ('protein-memory-terminal-failure-audit-v2', 'h34-terminal-failure-audit-v1') or audit.get('study_status')!='incomplete'
            or audit.get('scientific_retry') is not False or audit.get('controller_identity_live') is not False
            or audit.get('efficacy_established') is not False
            or any(audit.get(k)!=[] for k in ('source_files_changed','seen_groups','completed_inputs'))
            or audit.get('reservations')!=PRIOR_COUNTS):
        raise ValueError('Predecessor audit does not establish the closed pre-inference failure')
    cleanups=audit.get('owned_cleanup',[]); leases=audit.get('leases',[])
    if (len(cleanups)!=2 or any(c.get('complete') is not True or c.get('errors')!=[]
            or c.get('container_count')!=0 for c in cleanups)
            or len(leases)!=2 or len({l.get('gpu_uuid') for l in leases})!=2
            or any(l.get('lock_available_at_audit') is not True or not l.get('gpu_uuid') for l in leases)):
        raise ValueError('Predecessor resources were not completely released')
    campaign=bound(audit['campaign'],'campaign/terminal.json')
    phase=bound(audit['phase'],'scheduler/training/phase-result.json')
    if (campaign.get('schema') not in ('protein-memory-campaign-terminal-v2', 'h34-campaign-terminal-v1') or campaign.get('status')!='incomplete'
            or campaign.get('scientific_reruns') is not False
            or phase.get('schema') not in ('protein-memory-scheduler-status-v2', 'h34-scheduler-status-v1') or phase.get('status')!='infrastructure_failure'
            or phase.get('phase')!='training' or phase.get('all_resources_released') is not True
            or phase.get('leases_closed') is not True or phase.get('manual_action_required') is not False
            or any(phase.get(k)!=[] for k in ('active_inputs','completed_inputs','cleanup_errors','gpu_quarantines'))
            or phase.get('native_counts')!=PRIOR_COUNTS or phase.get('phase_native_counts')!=PRIOR_COUNTS
            or phase.get('counts_are_charged_reservations') is not True):
        raise ValueError('Predecessor terminal receipts do not establish complete cleanup')
    launches=audit.get('generator_launches',[])
    if len(launches)!=2:
        raise ValueError('Exactly two failed predecessor generator launches required')
    for launch in launches:
        execution=bound(launch['receipt'])
        if (execution!=launch['execution'] or execution.get('status')!='failed'
                or type(execution.get('exit_code')) is not int or execution['exit_code']==0):
            raise ValueError('Predecessor generator failure receipt differs')
    if (previous/'seen').exists() and any((previous/'seen').iterdir()):
        raise ValueError('Predecessor acquired new seen groups after its audit')
    prior_registration=native.ref(previous/'native-registration.json')
    prior=bound(prior_registration,'native-registration.json')
    old_seeds={s['seed'] for s in prior['inputs']}
    if (prior.get('root')!=str(previous) or len(old_seeds)!=40
            or old_seeds.intersection(s['seed'] for s in native.study_inputs())):
        raise ValueError('Successor seeds are not disjoint from the original registered schedule')
    ledger=native.ref(previous/'native-reservations.jsonl'); sources.append(ledger)
    if native_counts(previous,prior,'training')['native_counts']!=PRIOR_COUNTS:
        raise ValueError('Predecessor charged reservations changed after its audit')
    original_experiment=bound(native.ref(previous/'EXPERIMENT.json'),'EXPERIMENT.json')
    sources.extend(original_experiment['sources'])
    sources.extend(prior['source_manifest']['source_files'])
    for source in sources: native.verify(source)
    unique={}
    for source in sources:
        if source['path'] in unique and unique[source['path']]['sha256']!=source['sha256']:
            raise ValueError('Conflicting predecessor source receipts')
        unique[source['path']]=source
    metadata=dict(predecessor=receipt,prior_charged_counts=dict(PRIOR_COUNTS),
                  cumulative_caps=dict(CUMULATIVE_CAPS))
    return metadata,list(unique.values())


def fresh_state(root, features):
    root=Path(root).resolve()
    names=('native-registration.json','native-reservations.jsonl','sealed-native','seen','learning',
           'learning-claim.json','FROZEN_LEARNING.json','storage','campaign','campaign-launch.claim.json','scheduler')
    if any((root/name).exists() for name in names):
        raise ValueError('H34b requires empty scientific state before registration')
    cache=Path(features['cache_root']).resolve()
    if cache==root or not cache.is_relative_to(root):
        raise ValueError('H34b feature cache must belong exclusively to the new root')
    if cache.exists() and any(cache.iterdir()):
        raise ValueError('H34b feature cache must start empty')


def register(root, runtime, gpu_uuids, host):
    root,runtime=Path(root).resolve(),Path(runtime).resolve()
    if root!=Path(SUCCESSOR_ROOT).resolve() or not runtime.is_relative_to(root):
        raise ValueError('Exact H34b server root and its own runtime required')
    if len(gpu_uuids)!=2 or len(set(gpu_uuids))!=2:
        raise ValueError('Exactly two prospective GPU UUIDs required')
    if host not in {'zkln-'+str(i).zfill(2) for i in range(1,10)}:
        raise ValueError('Host outside authorized server inventory')
    if (root/'native-registration.json').exists():
        raise FileExistsError('Native registration already exists')
    code=native.read(runtime/'CODE_MANIFEST.json')
    for receipt in code['files']: native.verify(receipt)
    ancestry,prior_sources=predecessor(root)
    features=copy.deepcopy(native.read(root/'CDR_CALIBRATION_CONFIG_v3.json')['runtime'])
    fresh_state(root,features)
    previous=Path(PREVIOUS_ROOT)
    excluded=native.read(previous/'excluded-groups.json')
    seen=sorted(p for p in (previous/'seen').iterdir() if re.fullmatch('[0-9a-f]{64}',p.name))
    union=sorted(set(excluded)|{p.name for p in seen})
    native.exclusive(root/'excluded-groups.json',union)
    native.exclusive(root/'exclusion-provenance.json',dict(previous=native.ref(previous/'excluded-groups.json'),
        newly_seen_receipts=[native.ref(p) for p in seen],prior_count=len(excluded),newly_seen_count=len(seen),
        total_excluded=len(union),outcome_values_imported=False))
    config=dict(root=str(root),source_manifest=native.ref(root/'source-manifest.json'),
        excluded_groups=native.ref(root/'excluded-groups.json'),gpu_uuids=gpu_uuids,
        inputs=native.study_inputs(),limits=native.STUDY_LIMITS,**ancestry)
    native.exclusive(root/'NATIVE_REGISTRATION_CONFIG.json',config)
    reg=native.register(config)
    registration=native.ref(root/'native-registration.json')
    features.update(representation_scope='heavy_cdr_v1',
                    cdr_calibration=native.ref(root/'engineering/cdr-calibration-v3/cdr-calibration.json'))
    native.exclusive(root/'FEATURES.json',features)
    witnessed=native.read(root/'STORAGE_WITNESS_CONFIG_v3.json')
    native.exclusive(root/'STORAGE.json',dict(root=str(root/'storage'),foldcomp=witnessed['foldcomp'],foldseek=witnessed['foldseek']))
    sources=[*code['files'],native.ref(runtime/'CODE_MANIFEST.json'),*prior_sources]
    environment={k:'1' for k in THREAD_VARS}
    environment.update(PYTHONPATH=':'.join(reg['source_manifest']['runtime_paths']),
        MKL_THREADING_LAYER='GNU',TMPDIR=str(root/'scratch'),PYTHONDONTWRITEBYTECODE='1',
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',WANDB_MODE='disabled')
    study=dict(root=str(root),python=WARM_PYTHON,native_registration=registration,sources=sources,
        gpu_uuids=gpu_uuids,host=host,lease_root='/data/tyy/protea-diffusion-loop-20261003/leases',
        worker_timeout_seconds=7200,lease_wait_seconds=21600,native_environment=environment)
    verify_study(study,'training')
    native.exclusive(root/'SCHEDULER.json',study)
    experiment=dict(schema='protein-memory-experiment-v3',root=str(root),sources=sources,native_registration=registration,
        scheduler=native.ref(root/'SCHEDULER.json'),features=native.ref(root/'FEATURES.json'),
        storage=native.ref(root/'STORAGE.json'),provider_calls=0,host=host,
        statistical_status='descriptive_method_development',alpha_spent=0,
        simultaneous_gpus=2,rounds=5,steps=8,lineages=2,**ancestry)
    path=root/'EXPERIMENT.json'
    native.exclusive(path,experiment)
    configuration(path)
    return dict(config=native.ref(path),limits=reg['limits'],input_count=len(reg['inputs']),
                excluded_groups=len(union),scientific_calls=0,status='registered_not_launched')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',required=True);parser.add_argument('--runtime',required=True)
    parser.add_argument('--gpu-uuids',nargs=2,required=True);parser.add_argument('--host',required=True)
    args=parser.parse_args()
    print(native.canonical(register(args.root,args.runtime,args.gpu_uuids,args.host)))
