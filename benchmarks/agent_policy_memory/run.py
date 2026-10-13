"""H11: shared probability-aware tool, typed facts, optional private policy memory."""
import argparse,asyncio,dataclasses,json,time
from pathlib import Path
import numpy as np
from protein_memory.memory.sampling_policy import (SamplingPolicy,Proposal,RoundResult,
    check_proposal,select_positions,pair_facts,retrieval_reference,canonical,sha,make_proposal_validator)
from benchmarks.agent_bias_trigger.run import Trial as BaseTrial,seed_for,loggable
from benchmarks.agent_bias_trigger.backend import BiasBackend
from benchmarks.antibody_panel.panel_memory import append
from benchmarks.antibody_panel.panel_memory_h4 import PanelMemoryH4
from benchmarks.antibody_panel_h6.panel_agent_h6 import native_query_sequence
from .budget import ModelBudget,BudgetExceeded,ProviderUsageError,ProviderOutputTruncated
from .prompts import DESIGN_PROMPT,LEARN_PROMPT

class Trial(BaseTrial):
    def offer_candidate(self, known):
        self.offered=None
        if self.active is None:return
        c=self.active
        if (c['context_hash']!=self.context_hash or c['family']!=self.identity+':policy'
                or c['created_after_round']>=self.round or c['status']!='candidate'):
            raise ValueError('Candidate scope/round/status mismatch')
        check_proposal(c['proposal'],known)
        self.offered=c
        self.ledger.put('offer',{'round':self.round,'version':c['version'],'optional':True,'status':'candidate'})

    def resolve_policy(self,args):
        if set(args)!={'mode','temperature','strength','skill_version'}:raise ValueError('Unexpected tool fields')
        p=SamplingPolicy.model_validate({k:args[k] for k in ('mode','temperature','strength')}).model_dump()
        version=args['skill_version']
        if version is not None:
            if type(version) is not int or not self.offered or version!=self.offered['version']:
                raise ValueError('Candidate version not offered')
            if p!=self.offered['proposal']['policy']:raise ValueError('Candidate policy arguments differ from exact stored policy')
        return p,version

    async def compare(self,args):
        if self.comparisons>=self.run['comparisons_per_round']:raise ValueError('Comparison quota exhausted')
        self.comparisons+=1;ci=self.comparisons
        start=(self.round-1)*4+(ci-1)*2+1;pair=f'{self.identity}:r{self.round}:c{ci}'
        append(self.folder/'tool-calls.jsonl',{'event':'started','id':pair,'arguments':args,'at':time.time()})
        recorded=set();designs={};adoption={};stage='arguments'
        try:
            policy,version=self.resolve_policy(args)
            adoption={'pair_id':pair,'round':self.round,'skill_version':version,'policy':policy,
                      'temperature':policy['temperature'],'strength':policy['strength']}
            self.ledger.put('adoption',adoption)
            stage='backbone'
            generated=await self.backend.generate_backbone(pair+':backbone',steps=350,
                seed=seed_for(self.run['seed'],self.backend.target,self.round,ci,'backbone'))
            seed=seed_for(self.run['seed'],self.backend.target,self.round,ci,'mpnn')
            stage='baseline_mpnn'
            baseline=await self.backend.design_sequence(pair+':baseline:mpnn',backbone_id=generated['call_id'],
                temperature=policy['temperature'],seed=seed,positions=[],strength=0)
            designs['baseline']=baseline
            prep=json.loads((Path(baseline['mpnn_input_path'])/'input.json').read_text())
            stage='selector'
            with np.load(baseline['probabilities_path']) as native:
                positions,selection=select_positions(policy,prep,baseline['sequences'],native)
            selection.update(pair_id=pair,baseline_probabilities_path=baseline['probabilities_path'],
                baseline_probabilities_sha256=baseline['probabilities_sha256'],skill_version=version)
            append(self.folder/'policy-selections.jsonl',selection)
            self.ledger.put('policy_selection',selection)
            adoption.update(positions=positions,effective_nonzero=bool(positions) and policy['strength']>0)
            append(self.folder/'bias-decisions.jsonl',adoption)
            # No refold score exists when positions are chosen.
            stage='candidate_mpnn'
            candidate_error=None
            try:
                candidate=await self.backend.design_sequence(pair+':candidate:mpnn',backbone_id=generated['call_id'],
                    temperature=policy['temperature'],seed=seed,positions=positions,strength=policy['strength'])
                designs['candidate']=candidate
            except Exception as exc:candidate_error=exc
            probability_change=None
            if 'candidate' in designs:
                with np.load(baseline['probabilities_path']) as bn,np.load(designs['candidate']['probabilities_path']) as cn:
                    if bn['chain_order'].tolist()!=cn['chain_order'].tolist():raise ValueError('Pair native chain order differs')
                    delta=np.abs(bn['probs'].astype(float)-cn['probs'].astype(float))
                    probability_change={'max_abs_delta':float(delta.max()),'l1_sum':float(delta.sum()),
                        'same_realized_sequence':baseline['sequences']==designs['candidate']['sequences']}
            outcomes=[]
            for label,number in [('baseline',start),('candidate',start+1)]:
                design=designs.get(label)
                row={'slot':number,'evidence_id':f'{self.identity}:slot{number}',
                     'round':self.round,'pair_id':pair,'label':label,'context_hash':self.context_hash,
                     'design':design,'attempted_bias':adoption if label=='candidate' else {**adoption,'positions':[],'strength':0},
                     'skill_version':version if label=='candidate' else None}
                try:
                    if design is None:raise candidate_error or RuntimeError('No completed MPNN sample')
                    result=await self.backend.refold_sequence(pair+':'+label+':refold',design_id=design['call_id'],
                        seed=seed_for(self.run['seed'],self.backend.target,self.round,ci,'refold'))
                    row.update(status='completed',result=result,metrics=json.loads(Path(result['metrics_path']).read_text()))
                except Exception as exc:
                    row.update(status='failed',error_type=type(exc).__name__,error=str(exc)[:1500],
                        failure_stage='refold' if design else 'candidate_mpnn')
                if label=='candidate':row['probability_change']=probability_change
                self.save_row(row);recorded.add(number);outcomes.append(self.compact(row))
            facts=pair_facts(self.rows)[-1]
            append(self.folder/'pair-facts.jsonl',facts)
            result={'status':'completed','pair_id':pair,'outcomes':outcomes,'exact_pair_facts':facts,
                    'selection':selection,'note':'Matched realized samples; proxy differences do not establish biological benefit.'}
        except Exception as exc:
            for label,number in [('baseline',start),('candidate',start+1)]:
                if number not in recorded:
                    self.save_row({'slot':number,'evidence_id':f'{self.identity}:slot{number}',
                        'round':self.round,'pair_id':pair,'label':label,'status':'failed','design':designs.get(label),
                        'failure_stage':stage,'error_type':type(exc).__name__,'error':str(exc)[:1500],
                        'context_hash':self.context_hash,'attempted_arguments':args,'attempted_bias':adoption})
            result={'status':'failed','pair_id':pair,'failure_stage':stage,'error_type':type(exc).__name__,'error':str(exc)[:1000]}
        append(self.folder/'tool-calls.jsonl',{'event':'finished','id':pair,'result':result,'at':time.time()})
        return result

    def registry(self):
        from opendde_harness.plugin.protein_design.tools.agent import ProteinDesignToolRegistry,ToolDefinition
        props=dict(SamplingPolicy.model_json_schema()['properties'])
        props['skill_version']={'type':['integer','null']}
        async def call(context,arguments):return await self.compare(arguments)
        return ProteinDesignToolRegistry([ToolDefinition('compare_policy',
            'One real conditioned backbone, matched baseline and probability-aware MPNN, two independent sequence-only complex refolds. Two slots.',
            {'type':'object','properties':props,'required':list(props),'additionalProperties':False},call)])

    async def dream(self,session,profile,known,history,locked_proposal=None):
        from .episode import build_episode
        episode=build_episode(self.rows,self.round,self.dream_cursor,self.skills,self.last_dream_action)
        choice=await self.judge('bias_episode_review',episode)
        if choice!='review':self.ledger.put('dream',{'round':self.round,'status':choice});return
        inp={'context_hash':self.context_hash,'target':self.backend.target,'known_evidence_ids':known,
            'historical_memory':history,'pair_facts':pair_facts(self.rows),'whole_episode':episode[0],
            'active_skill':self.active,'version_history':self.skills}
        if locked_proposal is not None:
            if self.run['kind']!='engineering_excluded':raise ValueError('Format-only repair is engineering-only')
            inp['format_only_repair']={'original_proposal':locked_proposal,
                'instruction':'Copy action, policy, hypothesis, expected_result and contradiction EXACTLY. Fix invalid IDs only, using known_evidence_ids. Do not run new scientific inference.'}
        append(self.folder/'dream-inputs.jsonl',{'round':self.round,'input':inp})
        from opendde_harness.plugin.protein_design.tools.agent import ToolContext
        validate_output=make_proposal_validator(known,self.active is not None,locked_proposal)
        result=await session.run(profile,canonical(inp),tool_context=ToolContext(metadata={'task_id':self.identity}),
            output_validator=validate_output)
        p=check_proposal(result.model_dump(),known)
        append(self.folder/'dream-outputs.jsonl',{'round':self.round,'proposal':p})
        if p['action'] in ('retain','revise','suspend') and self.active is None:raise ValueError('No active candidate')
        self.ledger.put('dream',{'round':self.round,'status':'completed','proposal':p})
        if p['action'] in ('propose','revise'):
            self.version_counter+=1
            version={'family':self.identity+':policy','version':self.version_counter,'status':'candidate',
                'context_hash':self.context_hash,'created_after_round':self.round,'proposal':p,
                'replaces':self.active['version'] if self.active else None,'validation':'unvalidated'}
            self.skills.append(version);self.active=version;self.ledger.put('skill',version)
        elif p['action']=='suspend':
            self.ledger.put('suspend',{'round':self.round,'version':self.active['version']});self.active=None
        self.dream_cursor=len(self.rows);self.last_dream_action=p['action']

def attach_recording(provider,budget,output,identity):
    original=provider.chat_with_retry
    async def recorded(*args,**kwargs):
        cap=budget.reserve(kwargs['max_tokens']);kwargs['max_tokens']=cap
        append(output/'provider-inputs.jsonl',{'at':time.time(),'identity':identity,
            'args':loggable(args),'kwargs':loggable(kwargs),'budget':budget.snapshot()})
        try:
            response=await original(*args,**kwargs)
            raw=loggable(response) if dataclasses.is_dataclass(response) or hasattr(response,'model_dump') else loggable(vars(response))
            append(output/'provider-outputs.jsonl',{'at':time.time(),'identity':identity,'response':raw})
            if raw.get('finish_reason')=='error':
                budget.consume_error(raw.get('usage'),cap)
                raise RuntimeError('Provider error '+str(raw.get('error_classification'))+': '+str(raw.get('content'))[:1000])
            budget.consume(raw.get('usage'),cap)
            if raw.get('finish_reason')=='length' or raw.get('truncated'):
                raise ProviderOutputTruncated('Recorded truncated output; no token-expansion retry')
            return response
        finally:append(output/'model-budget.jsonl',{'at':time.time(),**budget.snapshot()})
    provider.chat_with_retry=recorded

async def execute(run,output,config,smoke=False):
    from opendde_harness.cli._helpers import load_runtime_config,make_provider
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
    from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
    from opendde_harness.plugin.protein_design.tools.agent import ToolContext
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    (output/'registration.json').write_text(json.dumps(run,indent=2))
    runtime=load_runtime_config(str(config),None);runtime.agents.defaults.model=run['model']
    provider=make_provider(runtime)
    budget=ModelBudget(run['completion_token_limit'],run['provider_call_limit'],8000)
    attach_recording(provider,budget,output,run['identity'])
    backend=BiasBackend(target=run['target'],output=output/'tools',gpu_uuid=run['gpu_uuid'])
    trial=Trial(run,backend,output)
    memory=PanelMemoryH4(identity=run['identity'],arm='strong_text' if run['arm']=='strong_text' else 'full_laya_dream',
        target=run['target'],protocol={},output=output/'retrieval',source_pdb=backend.pdb,
        source_structure=backend.cropped_path,query_roles={},target_roles={},scope=run['identity'])
    if memory.interface_store is not None:
        from protein_memory.adapters.structure_staging import StagedStructureStore
        memory.interface_store=StagedStructureStore(memory.interface_store,
            '/home/zkln/.opendde_harness/protea/antibody-panel-20261004/query-staging/'+run['identity'],output/'structure-staging.jsonl')
    session=OpenDDEHarnessStructuredSession(provider,run['model'],tool_registry=trial.registry(),max_attempts=1)
    dream_session=OpenDDEHarnessStructuredSession(provider,run['model'],max_attempts=2)
    extra=' ENGINEERING EXCLUDED: call compare_policy exactly once, mode=plausible_alternative, temperature=.3, strength=1. This tests real kernel wiring, not learned benefit.' if smoke else ''
    design=AgentProfile(AgentRole.DESIGN,DESIGN_PROMPT+extra,RoundResult,(),('compare_policy',),5,
        max_tokens=8000,tool_errors_are_fatal=False,tool_call_limits=(('compare_policy',run['comparisons_per_round']),))
    dream=AgentProfile(AgentRole.REFLECTION,LEARN_PROMPT,Proposal,(),(),1,max_tokens=8000)
    state={'status':'running','identity':run['identity'],'started_at':time.time()}
    (output/'run-status.json').write_text(json.dumps(state));prior=None
    try:
        for ri in range(1,run['rounds']+1):
            trial.round,trial.comparisons=ri,0
            if not budget.available():
                state['model_budget_exhausted']=True;break
            reference=retrieval_reference(trial.rows,backend)
            _,sequence=native_query_sequence(backend,reference['sequences'])
            history=await memory.recall(ri,trial.context,{'operation':'diffusion_cdr_generation'},sequence,
                structure_query_path=reference['structure_path'])
            history['query_reference']={'id':reference['id'],'structure_path':reference['structure_path'],'not_generation_parent':True}
            trial.ledger.put('retrieval',{'round':ri,'history':history})
            trial.known_evidence.update(history['history_record_ids']);trial.known_evidence.update(r['evidence_id'] for r in trial.rows)
            trial.offer_candidate(trial.known_evidence)
            inp={'identity':run['identity'],'round':ri,'target':run['target'],'context':trial.context,
                 'current_source_sequences':backend.original_sequences,'history':history,
                 'completed_current_experience':[trial.compact(x) for x in trial.rows],
                 'pair_facts':pair_facts(trial.rows),'optional_skill':trial.offered,
                 'previous_reflection':prior,'comparisons_remaining':run['comparisons_per_round'],
                 'remaining_model_budget':budget.snapshot()}
            append(output/'agent-inputs.jsonl',{'round':ri,'input':inp})
            try:
                response=await session.run(design,canonical(inp),tool_context=ToolContext(metadata={'task_id':run['identity']}))
                prior=response.reflection
                append(output/'agent-decisions.jsonl',{'round':ri,'response':response.model_dump()})
            except Exception as exc:
                append(output/'agent-decisions.jsonl',{'round':ri,'status':'failed','error_type':type(exc).__name__,'error':str(exc)[:1500]})
                if isinstance(exc,(BudgetExceeded,ProviderUsageError)):state['model_budget_exhausted']=True
            trial.close_round()
            opportunity=run['arm']=='typed_dream' and (ri in (2,5,8) or smoke)
            if opportunity and not budget.available():
                trial.ledger.put('dream',{'round':ri,'status':'not_invoked_model_budget_exhausted'})
            if opportunity and budget.available():
                try:await trial.dream(dream_session,dream,sorted(trial.known_evidence|{x['evidence_id'] for x in trial.rows}),history)
                except Exception as exc:trial.ledger.put('dream',{'round':ri,'status':'failed','error_type':type(exc).__name__,'error':str(exc)[:1500]})
            (output/'progress.json').write_text(json.dumps({'identity':run['identity'],'round':ri,'slots':len(trial.rows),
                'completed':sum(x['status']=='completed' for x in trial.rows),'skill_versions':len(trial.skills),
                'model_budget':budget.snapshot(),'updated_at':time.time()}))
        state['status']='completed'
    except Exception as exc:
        state.update(status='failed',error_type=type(exc).__name__,error=str(exc)[:1500]);raise
    finally:
        try:await dream_session.close();await session.close()
        except Exception as exc:state['close_error']=type(exc).__name__
        state.update(finished_at=time.time(),attempted_slots=len(trial.rows),skill_versions=len(trial.skills),model_budget=budget.snapshot())
        expected=run['rounds']*run['comparisons_per_round']*2;seen={r['slot'] for r in trial.rows}
        for i in range(1,expected+1):
            if i not in seen:trial.save_row({'slot':i,'evidence_id':f'{run["identity"]}:slot{i}',
                'status':'not_attempted','context_hash':trial.context_hash,'origin':'terminal_budget_remainder'})
        state['slots']=len(trial.rows);(output/'run-status.json').write_text(json.dumps(state,indent=2));trial.ledger.db.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--registration',type=Path,required=True);p.add_argument('--config',type=Path,required=True);p.add_argument('--smoke',action='store_true')
    a=p.parse_args();r=json.loads(a.registration.read_text())
    from .guard import validate_registration,verify
    validate_registration(r,a.smoke);verify(r)
    import os
    if os.environ.get('PROTEA_LEASE_IDENTITY')!=r['identity']:raise RuntimeError('Use owned GPU lease guard')
    asyncio.run(execute(r,r['output'],a.config,a.smoke))
