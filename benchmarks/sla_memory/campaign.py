"""H20 common raw-text prefix, then three private memory variants."""
import copy
import json
import time
from pathlib import Path
from .core import Controller, DreamResponse
from .plans import DesignDecision
from . import run as action_run


def _tuples(value):
    return tuple(_tuples(x) for x in value) if isinstance(value,list) else value


def controller_state(controller):
    return controller.checkpoint()

def restore_controller(state):
    return Controller.restore(state)


def restore_budget(snapshot):
    from benchmarks.agent_structure_factorial.budget import ModelBudget
    if (snapshot['output_limit'],snapshot['call_limit'],snapshot['per_call'])!=(200000,72,8000):
        raise ValueError('Prefix model budget differs')
    budget=ModelBudget(200000,72,8000)
    budget.calls=snapshot['recorded_calls']
    budget.completion_tokens=snapshot['completion_tokens']
    budget.conservative_error_tokens=snapshot['conservative_error_tokens']
    budget.blocked=snapshot['blocked']
    return budget


def prefix_checkpoint(controller,budget,history):
    controller.fork_common_prefix()  # Enforce the complete pre-intervention start.
    return {'schema':'complete-common-prefix-v1','controller':controller_state(controller),
            'model_budget':budget.snapshot(),'common_history':copy.deepcopy(history)}


def fork_checkpoint(checkpoint):
    if checkpoint['schema']!='complete-common-prefix-v1':raise ValueError('Unknown prefix schema')
    original=restore_controller(checkpoint['controller'])
    left,right=original.fork_common_prefix()
    return left,right


def native_components(reg,folder,root):
    from benchmarks.agent_bias_trigger.backend import BiasBackend
    from .bank import SharedBank
    from .backend import configure
    configure()
    backend=BiasBackend(target='PDL1',output=folder/'tools',gpu_uuid=reg['gpu_uuid'])
    from .launch import WORK
    bank_root=(WORK/'engineering'/reg['identity']/'shared-bank' if reg['identity'].startswith('h20-engineering-') else WORK/'shared-bank')/str(reg['seed'])
    bank=SharedBank(bank_root,BiasBackend(target='PDL1',output=bank_root/'tools',gpu_uuid=reg['gpu_uuid']))
    return backend,bank


def model_session(reg,folder,budget):
    from opendde_harness.cli._helpers import load_runtime_config,make_provider
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
    from .launch import ROOT
    runtime=load_runtime_config(str(ROOT/'private-runtime.json'),None)
    runtime.agents.defaults.model=reg['model']
    provider=make_provider(runtime)
    session=action_run.configure_sessions(provider,budget,folder,reg['identity'],reg['model'])
    design_profile=AgentProfile(AgentRole.DESIGN,action_run.DESIGN_PROMPT,DesignDecision,(),(),1,max_tokens=8000)
    prompt=action_run.DREAM_PROMPT if reg['arm']=='native_dream' else action_run.REVIEW_PROMPT
    dream_profile=AgentProfile(AgentRole.REFLECTION,prompt,DreamResponse,(),(),1,max_tokens=8000)
    return session,design_profile,dream_profile


async def paired_round(reg,ri,folder,controller,backend,bank,history,session,profile,budget):
    from .background import snapshot
    round_history=copy.deepcopy(history)
    if reg['kind']=='scientific':round_history['automatic_background_memory']=snapshot(folder,ri)
    for ci in (1,2):
        binding=controller.choose(ri,f'{reg["identity"]}:r{ri}:c{ci}')
        observed=await action_run.preobserve(reg,bank,ri,ci,folder)
        binding=await action_run.design(reg,folder,controller,binding,backend,round_history,session,profile,budget,observed)
        value=await action_run.execute_pair(reg,bank,backend,binding,ri,ci,folder,observed)
        controller.observe(value)
        if hasattr(bank,'pool'):
            action_run.append(folder/'lineage-events.jsonl',{'round':ri,'candidate':ci,**bank.observe(ri,ci,value['original'],value['changed'])})
        action_run.append(folder/'numeric-updates.jsonl',{'pair_id':binding['pair_id'],'reward':value['reward'],
                          'statistics':controller.statistics(),'proposal_tests':controller.validation()})


def progress(reg,ri,folder,controller,budget):
    value={'identity':reg['identity'],'round':ri,'pairs':len(controller.history),
           'scored':sum(x[label]['status']=='completed' for x in controller.history for label in ('original','changed')),
           'failed':sum(x[label]['status']=='failed' for x in controller.history for label in ('original','changed')),
           'proposals':len(controller.proposals),'proposal_tests':controller.validation(),
           'grounded_lessons':len(controller.lessons),'validation_failures':len(controller.failures),
           'model_budget':budget.snapshot(),'updated_at':time.time()}
    (folder/'progress.json').write_text(json.dumps(value,indent=2))


async def reflect(reg,ri,folder,controller,history,session,profile,budget):
    try:await action_run.dream(reg,folder,controller,ri,session,profile,budget,history,evidence_only=reg['arm']!='native_dream')
    except Exception:
        # dream() has recorded both the failure and future error feedback.
        # No service/schema repair or new scientific request is issued.
        pass


async def execute_prefix(reg):
    from .launch import ROOT,verify
    from benchmarks.agent_structure_factorial.features import prepare_history,history_for
    from benchmarks.agent_structure_factorial.bank import artifact_refs,verify as verify_bank
    from benchmarks.agent_structure_factorial.budget import ModelBudget
    verify(reg)
    folder=Path(reg['output']);folder.mkdir(parents=True,exist_ok=False)
    (folder/'registration.json').write_text(json.dumps(reg,indent=2))
    backend,bank=native_components(reg,folder,ROOT)
    controller=Controller(action_run.seed_for(reg['seed'],'PDL1',0,0,'action_selection'))
    budget=ModelBudget(200000,72,8000);session=None
    state={'identity':reg['identity'],'status':'running','started_at':time.time(),'shared_scientific_prefix':True}
    (folder/'run-status.json').write_text(json.dumps(state))
    try:
        async def prepare():
            from .launch import ROOT
            return json.loads((ROOT/'assets/h4-prepared.json').read_text())
        entry,reused=await bank.obtain('fixed-history',prepare)
        if entry['status']!='completed':raise RuntimeError('Fixed-source memory preparation failed: '+entry['error'])
        prepared=entry['value'];verify_bank({'artifact_hashes':prepared['artifact_hashes']})
        history=history_for(prepared,'text')
        (folder/'common-history.json').write_text(json.dumps({'history':history,'reused':reused,'rank_evidence':prepared['rank_evidence']},indent=2))
        session,design_profile,_=model_session(reg,folder,budget)
        for ri in (1,2):
            await paired_round(reg,ri,folder,controller,backend,bank,history,session,design_profile,budget)
            progress(reg,ri,folder,controller,budget)
        checkpoint=prefix_checkpoint(controller,budget,history)
        checkpoint['prepared_history']=prepared
        checkpoint['artifact_hashes']=artifact_refs(checkpoint)
        (folder/'prefix-checkpoint.json').write_text(json.dumps(checkpoint,indent=2))
        state['status']='completed'
    except Exception as exc:
        state.update(status='failed',error_type=type(exc).__name__,error=str(exc)[:1500]);raise
    finally:
        if locals().get('worker') is not None:
            (folder/'background/foreground.done').write_text(str(time.time()))
            try:await __import__('asyncio').to_thread(worker.wait,timeout=1800)
            except __import__('subprocess').TimeoutExpired:
                worker.terminate();worker.wait();state['background_timeout']=True
            state['background_exit_code']=worker.returncode
        if session:
            try:await session.close()
            except Exception as exc:state['close_error']=str(exc)
        state.update(finished_at=time.time(),pairs=len(controller.history),model_budget=budget.snapshot())
        (folder/'run-status.json').write_text(json.dumps(state,indent=2))
        verify(reg)


def import_prefix(reg,folder):
    from benchmarks.agent_structure_factorial.bank import verify as verify_bank
    source=Path(reg['prefix_output'])
    if json.loads((source/'run-status.json').read_text())['status']!='completed':raise ValueError('No completed prefix')
    checkpoint=json.loads((source/'prefix-checkpoint.json').read_text());verify_bank(checkpoint)
    fork_checkpoint(checkpoint)  # Enforce full four-pair prefix before any fork.
    controller=restore_controller(checkpoint['controller'])
    budget=restore_budget(checkpoint['model_budget'])
    receipt={'prefix_output':str(source),'checkpoint':str(source/'prefix-checkpoint.json'),
             'inherited_model_budget':budget.snapshot(),'logical_prefix_slots':8,
             'physical_prefix_reexecuted':False,'prefix_provider_calls_duplicated':False}
    (folder/'inherited-prefix-receipt.json').write_text(json.dumps(receipt,indent=2))
    for line in (source/'evaluation-slots.jsonl').read_text().splitlines():
        row=json.loads(line);row.update(prefix_reused=True,source_evidence_id=row['evidence_id'],
                                      evidence_id=f'{reg["identity"]}:slot{row["slot"]}')
        action_run.append(folder/'evaluation-slots.jsonl',row)
    for row in controller.history:action_run.append(folder/'feedback.jsonl',{**row,'prefix_reused':True})
    (folder/'common-history.json').write_text(json.dumps({'history':checkpoint['common_history'],'prefix_reused':True},indent=2))
    from benchmarks.agent_structure_factorial.features import history_for
    prepared=checkpoint['prepared_history']
    history=history_for(prepared,'local_cards')
    if True:
        history['evidence_applicability']={'target':'PDL1','source_context':'fixed constrained-generation source; NOT a consumed sequence parent','scope':'same frozen H4 five-case pool only','positive_and_negative_outcomes':'retained in whole selected cases','transfer_status':'historical proxy observations; new-result benefit UNVERIFIED','fixed_pool_record_ids':sorted(prepared['cases'])}
    if True:
        from benchmarks.multimodal_replay.integration import load_history
        from .launch import ROOT
        history=load_history(ROOT/'retrieval-inputs')
    (folder/'arm-history.json').write_text(json.dumps({'history':history,'arm':reg['arm'],'history_variant_only_after_shared_prefix':True},indent=2))
    return controller,budget,history


async def execute_arm(reg):
    from .launch import ROOT,verify
    verify(reg)
    folder=Path(reg['output']);folder.mkdir(parents=True,exist_ok=False)
    (folder/'registration.json').write_text(json.dumps(reg,indent=2))
    controller=None;budget=None;session=None;worker=None
    state={'identity':reg['identity'],'status':'running','started_at':time.time()}
    (folder/'run-status.json').write_text(json.dumps(state))
    try:
        controller,budget,history=import_prefix(reg,folder)
        backend,bank=native_components(reg,folder,ROOT)
        if reg.get('lineage_capacity',0):
            from .lineage import Pool,LocalBank
            from .local_backend import LocalBiasBackend
            pool=Pool([f[label] for f in controller.history for label in ('original','changed')],reg['lineage_capacity'])
            backend=LocalBiasBackend(target='PDL1',output=folder/'local-tools',gpu_uuid=reg['gpu_uuid'])
            bank=LocalBank(folder/'local-bank',backend,pool)
        session,design_profile,dream_profile=model_session(reg,folder,budget)
        from .background import start,submit
        if reg.get('background_mode')!='none':worker=start(reg,folder)
        progress(reg,2,folder,controller,budget)
        for ri in range(3,21):
            await paired_round(reg,ri,folder,controller,backend,bank,history,session,design_profile,budget)
            if reg.get('background_mode')!='none' and ri in (4,10,16):submit(reg,folder,controller,ri,history)
            progress(reg,ri,folder,controller,budget)
        state['status']='completed'
    except Exception as exc:
        state.update(status='failed',error_type=type(exc).__name__,error=str(exc)[:1500]);raise
    finally:
        if locals().get('worker') is not None:
            (folder/'background/foreground.done').write_text(str(time.time()))
            try:await __import__('asyncio').to_thread(worker.wait,timeout=1800)
            except __import__('subprocess').TimeoutExpired:
                worker.terminate();worker.wait();state['background_timeout']=True
            state['background_exit_code']=worker.returncode
        if session:
            try:await session.close()
            except Exception as exc:state['close_error']=str(exc)
        if controller:
            (folder/'controller-final.json').write_text(json.dumps(controller_state(controller),indent=2))
        state.update(finished_at=time.time(),pairs=len(controller.history) if controller else 0,
                     model_budget=budget.snapshot() if budget else None,
                     proposal_tests=controller.validation() if controller else [])
        (folder/'run-status.json').write_text(json.dumps(state,indent=2))
        verify(reg)
