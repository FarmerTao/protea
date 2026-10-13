"""Real paired old/new inference executions; proposals cannot bypass binding."""
import argparse,asyncio,json,os,re,time
from contextvars import ContextVar
from pathlib import Path
import numpy as np
from .durable import PersistenceError
from .core import CATALOG,REFERENCE,Controller,DreamResponse,DesignDecision,feedback,proposal,resolve
# Load heavy native dependencies only when execution requires them; CPU tests
# exercise the actual adapter functions using explicitly labeled stand-ins.
def append(path,value):
    from .durable import append as durable_append
    return durable_append(path,value)

def seed_for(*args):
    from benchmarks.agent_bias_trigger.run import seed_for as native_seed
    return native_seed(*args)

def geometry(*args):
    from benchmarks.agent_structure_factorial.features import geometry as native_geometry
    return native_geometry(*args)

def select_positions(*args):
    from benchmarks.agent_structure_factorial.policy import select_positions as native_select
    return native_select(*args)

CALL_PHASE=ContextVar('h13_call_phase',default='design')

def recording_with_dream_effort(provider,budget,folder,identity):
    from .accounting import attach
    attach(provider,budget,folder,identity)

DREAM_PROMPT='''Review the entire saved episode and return recommendations and lessons. The episode contains PAIRED experiments, not provider calls: paired_experiment_count and provider_call_count are different counters. Cite only exact strings from legal_evidence_ids, never numeric indices or a provider-call count. Recommend at most two executable catalog actions to test. Include action_id, evidence_ids, expected_configuration copied exactly from that catalog action, optional comparison_action_id, and hypothesis (UNVERIFIED free text). The program computes actual changed axes; a6 is all_cdr/strength1/temperature.2, not contact_cdr. A comparison from a9 to a6 changes temperature, strength and scope. Do not represent these as one isolated axis. Actions with no prior observations are exploration hypotheses, not established rules. Lessons have action_id, evidence_ids, finding: service_incomplete if any cited reward missing; insufficient_evidence if fewer than two observed; mixed_signs if both positive and negative; otherwise positive_mean if mean>0 or nonpositive_mean. Cited lesson experiments must have that action_id. Findings are checked against actual observations, not invented. Use dream_memory.validation_failures to avoid repeating previous errors. Empty lists are valid. All results are admission-gated structural proxies, not chemistry or affinity. No tools.'''

REVIEW_PROMPT=DREAM_PROMPT+''' This is an evidence-only review opportunity. recommendations MUST be an empty list. Return at most four grounded lessons about actual same-action observations, including missing, insufficient, mixed and nonpositive evidence. Do not propose new actions or tests. The ordinary Design agent will choose actions freely from the catalog.'''

DESIGN_PROMPT='''Choose one inference action for PDL1 antibody design from the supplied catalog. Automatically loaded history.automatic_background_memory contains the current Skills, evidence reviews, errors and version. Use this advice with all actual facts and negative examples; it cannot change catalog executables. Use complete retrieved cases, cards, context and completed_current_experience. Use dream_memory.grounded_lessons and proposal_test_outcomes, including negative examples. A lesson finding describes only its cited subset; read all_action_statistics and all_observed_nonpositive_ids before treating it as action-wide evidence. unverified_hypotheses are exploratory ideas, not measured facts. Follow exact catalog configurations; free text cannot change the executor's scope/strength/temperature. Numerical advice is advisory; if locked_dream_test exists choose its exact action ID. Original is ProteinMPNN temperature .2/no bias. The executor samples original and changed parameters at matched seeds and performs real refolds. Contact cards and rewards are structural proxies, not affinity. Return ONLY action_id and reason. No skill_id, applied_learned_skill_ids, action, action_id_repeat, metadata, markdown or tools.'''

def model_identity(run):
    return 'PDL1-paired-design'  # Neither arm nor seed primes the model.

def model_view(run,controller,payload):
    ids=[x['pair_id'] for x in controller.history]
    current=payload.get('pair_id')
    if current and current not in ids:ids.append(current)
    aliases={pid:f'pair-{i+1:04d}' for i,pid in enumerate(ids)}
    aliases.update({p['proposal_id']:f"proposal-r{p['created_after_round']}-p{p['proposal_id'].rsplit(':p',1)[-1]}"
                    for p in controller.proposals})
    aliases[run['identity']]=model_identity(run)
    def transform(value):
        if isinstance(value,dict):return {k:('H19 frozen structural-proxy admission protocol; not affinity ground truth' if k=='quality_rule_status' else transform(v)) for k,v in value.items()}
        if isinstance(value,list):return [transform(v) for v in value]
        if isinstance(value,str):
            if value in aliases:return aliases[value]
            return value.replace(run['identity'],model_identity(run)).replace('dream_on','paired_arm').replace('dream_off','paired_arm').replace('combo_on','paired_arm').replace('combo_off','paired_arm').replace('native_dream','paired_arm').replace('native_review','paired_arm').replace('local_review','paired_arm')
        return value
    return transform(payload),{alias:source for source,alias in aliases.items() if source in ids}

def restore_evidence(raw,aliases):
    import copy
    restored=copy.deepcopy(raw)
    for group in ('recommendations','lessons'):
        for item in restored.get(group,[]):
            if isinstance(item,dict) and isinstance(item.get('evidence_ids'),list):
                item['evidence_ids']=[aliases.get(x,x) if isinstance(x,str) else x for x in item['evidence_ids']]
    return restored

def configure_sessions(provider,budget,folder,identity,model):
    from .session import TaskStructuredSession
    if (budget.output_limit,budget.call_limit,budget.per_call)!=(200000,72,8000):
        raise ValueError('New protocol retains the registered 200000/72/8000 shared budget')
    recording_with_dream_effort(provider,budget,folder,identity)
    return TaskStructuredSession(provider,model,folder)

def counters(controller,budget):
    snapshot=budget.snapshot()
    return {'paired_experiment_count':len(controller.history),
            'provider_call_count':snapshot['recorded_calls'],
            'remaining_model_budget':snapshot,
            'legal_evidence_ids':[x['pair_id'] for x in controller.history]}

def check_design(design,expected,selection):
    native=json.loads(Path(design['design_path']).read_text())
    fasta=Path(design['fasta_path']).read_text().splitlines()
    sample=re.search(r'^>T=([0-9.]+), sample=1,',fasta[2]) if len(fasta)==4 else None
    if sample is None or float(sample.group(1))!=expected['temperature']:
        raise ValueError('Native FASTA sampled temperature differs from bound action')
    if native['temperature']!=expected['temperature'] or native['strength']!=expected['strength']:
        raise ValueError('Native sampled inference parameters differ from bound action')
    if native['positions']!=selection:raise ValueError('Native selected bias sites differ')
    return {'temperature':native['temperature'],'strength':native['strength'],'positions':native['positions'],
            'native_fasta_temperature':float(sample.group(1)),
            'design_path':design['design_path'],'fasta_path':design['fasta_path'],'sampler_receipt_path':design['sampler_receipt_path']}

async def execute_pair(run,bank,backend,binding,ri,ci,folder):
    pair=binding['pair_id'];before=binding['before_configuration'];after=resolve(binding['action'],before)
    if after!=binding['after_configuration']:raise ValueError('Resolved after configuration changed')
    rows=[];recorded={};stage='backbone';selection=None;designs={};refold_seed=seed_for(run['seed'],'PDL1',ri,ci,'refold')
    append(folder/'action-bindings.jsonl',{**binding,'at':time.time(),'status':'accepted_before_execution'})
    def save(label,row):
        slot=(ri-1)*4+(ci-1)*2+(1 if label=='original' else 2)
        row.update(slot=slot,pair_id=pair,round=ri,label=label,action_id=binding['action_id'],
                   proposal_id=binding['proposal_id'],evidence_id=f'{run["identity"]}:slot{slot}')
        rows.append(row);recorded[label]=row;append(folder/'evaluation-slots.jsonl',row)
    try:
        generated,reused,entry=await bank.backbone(ri,ci,seed_for(run['seed'],'PDL1',ri,ci,'backbone'))
        backend.artifacts[generated['call_id']]=generated
        mpnn_seed=seed_for(run['seed'],'PDL1',ri,ci,'mpnn');stage='original_sampling_refold'
        original,scored,receipt=await bank.baseline(ri,ci,generated,before['temperature'],mpnn_seed,refold_seed)
        designs['original']=original
        original_parameters=check_design(original,before,[])
        append(folder/'bank-receipts.jsonl',{'pair_id':pair,'backbone_reused':reused,**receipt})
        if scored['status']=='completed':
            save('original',{'status':'completed','design':original,'result':scored['value'],
                              'metrics':json.loads(Path(scored['value']['metrics_path']).read_text()),
                              'actual_parameters':original_parameters})
        else:
            save('original',{'status':'failed','design':original,'failure_stage':'original_refold',
                              'error':scored['error'],'actual_parameters':original_parameters})
        prep=json.loads((Path(original['mpnn_input_path'])/'input.json').read_text());stage='selector'
        geom=geometry(prep['pdb_path'],prep)
        with np.load(original['probabilities_path']) as native:
            positions,selection=select_positions(after,prep,original['sequences'],native,geom)
        append(folder/'policy-selections.jsonl',{'pair_id':pair,'action_id':binding['action_id'],
                                                'proposal_id':binding['proposal_id'],**selection})
        stage='changed_sampling'
        changed=await backend.design_sequence(pair+':changed:mpnn',backbone_id=generated['call_id'],
                         temperature=after['temperature'],seed=mpnn_seed,positions=positions,strength=after['strength'])
        designs['changed']=changed;changed_parameters=check_design(changed,after,positions)
        with np.load(original['probabilities_path']) as left,np.load(changed['probabilities_path']) as right:
            if left['chain_order'].tolist()!=right['chain_order'].tolist():raise ValueError('Pair native chain order differs')
            prob=np.abs(left['probs'].astype(float)-right['probs'].astype(float))
            probability={'max_abs_delta':float(prob.max()),'l1_sum':float(prob.sum()),
                         'same_realized_sequence':original['sequences']==changed['sequences']}
        stage='changed_refold'
        result=await backend.refold_sequence(pair+':changed:refold',design_id=changed['call_id'],seed=refold_seed)
        save('changed',{'status':'completed','design':changed,'result':result,
                        'metrics':json.loads(Path(result['metrics_path']).read_text()),
                        'actual_parameters':changed_parameters,'probability_change':probability})
    except PersistenceError:
        raise
    except Exception as exc:
        for label in ('original','changed'):
            if label not in recorded:
                save(label,{'status':'failed','design':designs.get(label),'failure_stage':stage,
                            'error_type':type(exc).__name__,'error':str(exc)[:1500]})
    value=feedback(binding,recorded['original'],recorded['changed'])
    value.update(selection=selection,finished_at=time.time())
    append(folder/'feedback.jsonl',value)
    return value

def episode(history):
    output=[]
    for f in history:
        row={k:f[k] for k in ('pair_id','round','action_id','proposal_id','origin','action','original_utility','changed_utility','reward','reward_status')}
        for label in ('original','changed'):
            r=f[label];row[label]={k:r.get(k) for k in ('status','metrics','failure_stage','error','probability_change')}
            row[label]['sequences']=(r.get('design') or {}).get('sequences')
        output.append(row)
    return output

async def dream(run,folder,controller,ri,session,profile,budget,history,*,evidence_only=False):
    inp={'identity':model_identity(run),'target':'PDL1','round':ri,'model':'ProteinMPNN/solublempnn_v_48_020',
         'original_configuration':REFERENCE,'catalog':CATALOG,'episode':episode(controller.history),
         'common_memory':history,
         'empirical_action_statistics':controller.statistics(),'previous_proposals':controller.proposals,
         'proposal_test_outcomes':controller.validation(),'dream_memory':controller.memory(),**counters(controller,budget)}
    phase='review' if evidence_only else 'dream'
    inp['review_mode']='evidence_only' if evidence_only else 'recommendations_and_lessons'
    saved_episode=inp['episode']
    inp,aliases=model_view(run,controller,inp)
    append(folder/(phase+'-inputs.jsonl'),{'round':ri,'input':inp,'evidence_aliases':aliases})
    def validate(output):
        if evidence_only and output.recommendations:
            raise ValueError('Evidence-only review cannot create recommendations')
        proposal(restore_evidence(output.model_dump(),aliases),saved_episode,run['identity'],ri)
    token=CALL_PHASE.set(phase)
    try:
        if not budget.available():raise RuntimeError('Model budget unavailable')
        response=await session.run(profile,json.dumps(inp),output_validator=validate)
        bound=proposal(restore_evidence(response.model_dump(),aliases),saved_episode,run['identity'],ri)
        append(folder/(phase+'-proposals.jsonl'),{'round':ri,'raw':response.model_dump(),'bound':bound,'at':time.time()})
        for item in bound['validation_failures']:
            item['round']=ri
            append(folder/(phase+'-failures.jsonl'),{'round':ri,**item,'status':'item_rejected_no_retry'})
        controller.offer(bound)
    except PersistenceError:
        raise
    except Exception as exc:
        controller.record_failure(ri,exc,counters(controller,budget))
        append(folder/(phase+'-failures.jsonl'),{'round':ri,'error_type':type(exc).__name__,
                  'error':str(exc)[:1500],'status':'failed_not_hold'})
        raise
    finally:CALL_PHASE.reset(token)

def design_context(backend):
    from benchmarks.antibody_panel_h6.panel_agent_h6 import live_context
    return live_context(backend,'diffusion_cdr_generation',None)

async def design(run,folder,controller,binding,backend,history,session,profile,budget):
    inp={'identity':model_identity(run),'round':binding['round'],'pair_id':binding['pair_id'],'target':'PDL1',
         'context':design_context(backend),
         'current_source_sequences':backend.original_sequences,'history':history,
         'completed_current_experience':episode(controller.history),'catalog':CATALOG,
         'original_configuration':REFERENCE,'numerical_advice':binding,
         'locked_dream_test':binding if binding['origin'] in ('dream_planned_test','engineering_forced') else None,
         'dream_memory':controller.memory(),**counters(controller,budget)}
    inp,aliases=model_view(run,controller,inp)
    append(folder/'agent-inputs.jsonl',{'pair_id':binding['pair_id'],'input':inp,'evidence_aliases':aliases})
    try:
        if not budget.available():raise RuntimeError('Model budget unavailable')
        def validate(value):
            if inp['locked_dream_test'] and value.action_id!=binding['action_id']:
                raise ValueError('Locked proposal test cannot be replaced by another action')
        result=await session.run(profile,json.dumps(inp),output_validator=validate)
        actual=controller.bind_agent(binding,result.action_id)
        actual['agent_reason']=result.reason
        append(folder/'agent-decisions.jsonl',{'pair_id':binding['pair_id'],'response':result.model_dump(),
                 'bound_action':actual,'status':'completed'})
        return actual
    except PersistenceError:
        raise
    except Exception as exc:
        controller.record_failure(binding['round'],exc,{'kind':'design','pair_id':binding['pair_id']})
        append(folder/'agent-decisions.jsonl',{'pair_id':binding['pair_id'],'status':'failed_numeric_fallback',
                 'error_type':type(exc).__name__,'error':str(exc)[:1500],'bound_action':binding})
        return binding

async def execute(run):
    from .campaign import execute_prefix,execute_arm
    if run['kind']=='common_prefix':return await execute_prefix(run)
    return await execute_arm(run)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--registration',type=Path,required=True);a=p.parse_args()
    reg=json.loads(a.registration.read_text())
    if os.environ.get('PROTEA_LEASE_IDENTITY')!=reg['identity']:raise RuntimeError('Owned lease guard required')
    asyncio.run(execute(reg))
