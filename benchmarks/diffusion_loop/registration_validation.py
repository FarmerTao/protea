"""Mechanical fail-closed binding of scientific plans; no model or GPU calls."""
import hashlib
import json
from pathlib import Path

REQUIRED_SOURCES={'run.py','registration_validation.py','agent_loop.py','backends.py','model_worker.py','refold_backend.py','memory_adapter.py','tool_budget.py','artifact_validation.py','typed_dream.py'}

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def read_ref(ref):
    p=Path(ref['path'])
    if not p.is_absolute() or hashlib.sha256(p.read_bytes()).hexdigest()!=ref['sha256']:
        raise ValueError('Artifact hash mismatch')
    return json.loads(p.read_text())

def validate_static(plan):
    sources=plan.get('sources',{})
    if not REQUIRED_SOURCES <= {Path(p).name for p in sources}:
        raise ValueError('Required source set incomplete')
    for p,h in sources.items():
        if not Path(p).is_absolute() or hashlib.sha256(Path(p).read_bytes()).hexdigest()!=h:
            raise ValueError('Frozen source mismatch')
    for stage,n in (('generate_backbone',8),('design_sequence',16),('refold_sequence',16)):
        values=plan.get('tool_seeds',{}).get(stage,[])
        if len(values)!=n or any(type(v) is not int or not 0<=v<2**31 for v in values):
            raise ValueError('Invalid fixed seed slots: '+stage)
    if plan.get('resource_policy')!={'shared':True,'min_free_mib':24000}:raise ValueError('Explicit shared resource policy required')
    if plan.get('agent_steps')!=14 or plan.get('rounds')!=4:
        raise ValueError('Unregistered Agent budget')
    shared=read_ref(plan['shared_manifest'])
    if shared.get('identities')!=[f"protea-diffusion-loop-20261003-{a}" for a in ('none','text','full')]:
        raise ValueError('Shared identities mismatch')
    if plan['identity']!=f"protea-diffusion-loop-20261003-{plan['arm']}":
        raise ValueError('Arm identity mismatch')
    for k in ('history','population','backend','protocol','agent_model','tool_seeds','history_store'):
        if shared.get(k)!=plan.get(k):raise ValueError('Shared comparison mismatch: '+k)
    if shared.get('calibration_budget')!={'generate':4,'mpnn':8,'refold':8}:
        raise ValueError('Calibration budget mismatch')
    calibration=read_ref(shared['calibration_receipt'])
    if calibration.get('status')!='completed' or calibration.get('kind')!='real_gpu_calibration':
        raise ValueError('Actual calibration required')
    if calibration.get('budget')!=shared['calibration_budget'] or len(calibration.get('sequence_slots',[]))!=8:
        raise ValueError('Calibration slots must include failures')
    history=read_ref(plan['history']);population=read_ref(plan['population'])
    if not population:raise ValueError('No evaluated initial population')
    outcomes={x['attempt_id']:x for x in calibration['sequence_slots']}
    if len(outcomes)!=8 or any(x.get('status') not in ('completed','failed','not_attempted') for x in outcomes.values()):
        raise ValueError('Calibration unique slots/status required')
    for item in list(population.values())+history:
        if item.get('attempt_id') not in outcomes:raise ValueError('P0/H outside fixed calibration')
        row=outcomes[item['attempt_id']]
        if item.get('evaluation_manifest')!=row.get('evaluation_manifest'):
            raise ValueError('P0/H evaluation binding mismatch')
        if item in population.values():
            if row.get('status')!='completed':raise ValueError('P0 must be evaluated')
            for field in ('structure_path','structure_sha256','sequence','plddt_0_100','ca_rmsd','quality_pass'):
                if field not in row or item.get(field)!=row[field]:raise ValueError('P0 actual evaluated payload mismatch: '+field)
            if hashlib.sha256(Path(row['structure_path']).read_bytes()).hexdigest()!=row['structure_sha256']:
                raise ValueError('P0 structure mutated')
        if row.get('status')=='completed':read_ref(row['evaluation_manifest'])
    backend=read_ref(plan['backend'])
    expected=read_ref(plan['smoke_expected_manifest'])
    # Whole actual backend configuration is bound, including native evaluator,
    # image, checkpoint paths and model options. No stale smoke transplantation.
    if expected.get('runtime_backend_sha256')!=digest(backend):
        raise ValueError('Smoke backend binding mismatch')
    if expected.get('runtime_sources')!=sources:
        raise ValueError('Smoke source binding mismatch')
    if backend.get('smoke_expected_manifest')!=plan['smoke_expected_manifest']['path']:
        raise ValueError('Smoke manifest path mismatch')
    preflight=read_ref(plan['production_memory_preflight'])
    if (preflight.get('status'),preflight.get('algorithm'),preflight.get('transport'))!=('passed','procedure-v6','real_http'):
        raise ValueError('Actual production HTTP preflight required')
    binding=preflight.get('scientific_identities',{}).get(plan['identity'],{})
    if binding.get('scope')!=plan['expected_memory_scope'] or binding.get('protocol_hash')!=digest(plan['protocol']):
        raise ValueError('Scientific memory scope/protocol mismatch')
    if preflight.get('memory_url')!=plan['memory_url'] or preflight.get('service_sources_digest')!=plan['service_sources_digest']:
        raise ValueError('Memory endpoint/service source mismatch')
    response=read_ref(binding['response'])
    if response.get('scope')!=binding['scope'] or response.get('protocol_hash')!=binding['protocol_hash'] or response.get('task_id')!=plan['identity']:
        raise ValueError('Actual HTTP response binding mismatch')
    return history,population,backend
