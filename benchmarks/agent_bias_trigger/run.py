"""Prospective H10 trigger-activation pilot: Agent-chosen bias, matched within-round comparisons."""
import argparse
import dataclasses
import asyncio
import json
import time
from pathlib import Path
from .bias import (Proposal, RoundResult, PositionBias, Ledger, LEARN_PROMPT,
                   DESIGN_PROMPT, canonical, sha, validate_positions, check_proposal)
from .backend import BiasBackend
from benchmarks.antibody_panel.panel_memory import append
from benchmarks.antibody_panel.panel_memory_h4 import PanelMemoryH4
from benchmarks.antibody_panel_h6.panel_agent_h6 import live_context, native_query_sequence
from protein_memory.judgment import LayaJudgment


def seed_for(seed, target, round_index, comparison, stage):
    return int(sha([seed, target, round_index, comparison, stage])[:8], 16)


class Trial:
    def __init__(self, run, backend, folder):
        self.run, self.backend, self.folder = run, backend, Path(folder)
        self.identity = run['identity']
        self.context = live_context(backend, 'diffusion_cdr_generation', None)
        self.context_hash = sha(self.context)
        self.ledger = Ledger(self.folder/'memory.sqlite3', self.identity, self.context_hash)
        self.ledger.put('binding', {'identity': self.identity, 'arm': run['arm'], 'context': self.context})
        self.rows, self.skills = [], []
        self.version_counter = 0
        self.offered = None
        self.active = None
        self.dream_cursor = 0
        self.last_dream_action = None
        self.known_evidence = set()
        self.round, self.comparisons = 0, 0
        self.laya = LayaJudgment(base_url='http://127.0.0.1:8093', timeout=60)

    async def judge(self, point, state, choices=None):
        if point != 'bias_episode_review':
            raise ValueError('Laya only decides Dream invocation')
        from .trigger import pending_view, QUESTION, POLICY
        whole_episode, source = state
        view = pending_view(whole_episode)
        if view is None:
            boundary = {'round':self.round,'policy':POLICY,'status':'hold',
                        'reason':'no_new_observed_outcomes','source':source,
                        'pending':whole_episode['new_since_reflection']}
            append(self.folder/'trigger-prerequisites.jsonl',boundary)
            self.ledger.put('dream_trigger_boundary',boundary)
            return 'hold'
        request = {'point':point,'state':view,'questions':QUESTION,'source':source,
                   'policy':POLICY,'whole_episode':whole_episode}
        append(self.folder/'laya.jsonl', {'event':'request','round':self.round,**request})
        result = await asyncio.to_thread(self.laya.judge,point,view,QUESTION)
        if result.get('provider') != 'laya' or result.get('status') != 'completed' or result.get('context_complete') is not True:
            append(self.folder/'laya.jsonl',{'event':'response','round':self.round,'result':result})
            self.ledger.put('laya',{'request':request,'result':result})
            raise RuntimeError('Laya judgment_error (not hold): '+canonical({k:result.get(k) for k in ('status','error_code','http_status','fallback')}))
        answer = result.get('answers',{}).get('needs_dream',{})
        probability = answer.get('noul')
        if answer.get('type')!='noul' or type(probability) not in (int,float) or not 0<=probability<=1:
            raise RuntimeError('Missing or invalid Laya Boolean answer')
        # Fixed Boolean argmax, declared before the diagnostic calls. This
        # probability is not a calibrated estimate of downstream Skill benefit.
        choice = 'review' if probability>=.5 else 'hold'
        append(self.folder/'laya.jsonl',{'event':'response','round':self.round,'result':result,
                                      'decision':choice,'policy':POLICY})
        self.ledger.put('laya',{'request':request,'result':result,'decision':choice,'policy':POLICY})
        return choice

    def offer_candidate(self, known):
        self.offered = None
        if self.active is None: return
        current = self.active
        if (current['context_hash'] != self.context_hash or current['family'] != self.identity+':bias'
                or current['created_after_round'] >= self.round or current['status'] != 'candidate'):
            raise ValueError('Candidate scope/round/status mismatch')
        check_proposal(current['proposal'], self.backend.history_prep['mapping'], known)
        self.offered = current
        self.ledger.put('offer', {'round':self.round,'version':current['version'],'status':'candidate','optional':True})

    def save_row(self, row):
        self.rows.append(row)
        append(self.folder/'evaluation-slots.jsonl', row)
        self.ledger.put('observation', row)

    async def compare(self, args):
        if self.comparisons >= self.run['comparisons_per_round']:
            raise ValueError('Comparison budget exhausted')
        self.comparisons += 1
        ci = self.comparisons
        start = (self.round-1)*4+(ci-1)*2+1
        pair = f'{self.identity}:r{self.round}:c{ci}'
        append(self.folder/'tool-calls.jsonl', {'event': 'started', 'id': pair, 'arguments': args, 'at': time.time()})
        recorded = set()
        try:
            if set(args) != {'temperature', 'strength', 'positions', 'skill_version'}:
                raise ValueError('Unexpected tool argument')
            temp, strength = args['temperature'], args['strength']
            if temp not in (.1,.2,.3) or strength not in (0,.5,1):
                raise ValueError('Invalid temperature/strength')
            positions = args['positions']
            version = args['skill_version']
            if version is not None:
                if type(version) is not int or not self.offered or version != self.offered['version'] or positions:
                    raise ValueError('Skill version not offered or direct weights conflict')
                positions = self.offered['proposal']['positions']
            validate_positions(positions, self.backend.history_prep['mapping'])
            adoption = {'pair_id': pair, 'round': self.round, 'skill_version': version,
                        'positions': positions, 'strength': strength, 'temperature': temp,
                        'effective_nonzero': strength > 0 and any(w != 1 for p in positions for w in p['weights'].values())}
            self.ledger.put('adoption', adoption)
            append(self.folder/'bias-decisions.jsonl', adoption)
            generated = await self.backend.generate_backbone(pair+':backbone', steps=350,
                seed=seed_for(self.run['seed'], self.backend.target, self.round, ci, 'backbone'))
            outcomes = []
            for label, number in [('baseline',start), ('candidate',start+1)]:
                design = None
                try:
                    design = await self.backend.design_sequence(pair+':'+label+':mpnn',
                        backbone_id=generated['call_id'], temperature=temp,
                        seed=seed_for(self.run['seed'],self.backend.target,self.round,ci,'mpnn'),
                        positions=[] if label=='baseline' else positions,
                        strength=0 if label=='baseline' else strength)
                    result = await self.backend.refold_sequence(pair+':'+label+':refold',
                        design_id=design['call_id'],
                        seed=seed_for(self.run['seed'],self.backend.target,self.round,ci,'refold'))
                    metrics = json.loads(Path(result['metrics_path']).read_text())
                    row = {'slot':number,'evidence_id':f'{self.identity}:slot{number}',
                        'round':self.round,'pair_id':pair,'label':label,'status':'completed',
                        'context_hash':self.context_hash,'design':design,'result':result,'metrics':metrics,
                        'attempted_bias':adoption if label=='candidate' else {**adoption,'positions':[],'strength':0},
                        'skill_version':version if label=='candidate' else None}
                except Exception as exc:
                    row = {'slot':number,'evidence_id':f'{self.identity}:slot{number}',
                        'round':self.round,'pair_id':pair,'label':label,'status':'failed',
                        'context_hash':self.context_hash,'design':design,
                        'attempted_bias':adoption if label=='candidate' else {**adoption,'positions':[],'strength':0},
                        'error_type':type(exc).__name__,'error':str(exc)[:1500],
                        'failure_stage':'refold' if design else 'mpnn'}
                self.save_row(row);recorded.add(number)
                outcomes.append(self.compact(row))
            result = {'status':'completed','pair_id':pair,'outcomes':outcomes,
                      'note':'Paired realized samples, not independent evidence of biological causality.'}
        except Exception as exc:
            for label,number in [('baseline',start),('candidate',start+1)]:
                if number not in recorded:
                    self.save_row({'slot':number,'evidence_id':f'{self.identity}:slot{number}',
                        'round':self.round,'pair_id':pair,'label':label,'status':'failed',
                        'failure_stage':'arguments_or_backbone','error_type':type(exc).__name__,
                        'error':str(exc)[:1500],'context_hash':self.context_hash,'attempted_arguments':args})
            result = {'status':'failed','pair_id':pair,'error_type':type(exc).__name__,'error':str(exc)[:1000]}
        append(self.folder/'tool-calls.jsonl', {'event':'finished','id':pair,'result':result,'at':time.time()})
        return result

    @staticmethod
    def compact(row):
        d,m = row.get('design') or row.get('attempted_bias') or row.get('attempted_arguments') or {},row.get('metrics') or {}
        return {'evidence_id':row['evidence_id'],'pair_id':row.get('pair_id'),
            'label':row.get('label'),'parameters_consumed':row.get('design') is not None,'status':row['status'],'failure_stage':row.get('failure_stage'),
            'temperature':d.get('temperature'),'positions':d.get('positions'),
            'strength':d.get('strength'),'binder_sequences':d.get('sequences'),
            'pair_iptm':m.get('antigen_binder_pair_iptm_mean'),
            'original_antigen_admission':m.get('original_antigen_admission'),
            'cdr_changes':d.get('cdr_changes')}

    def close_round(self):
        seen = {r['slot'] for r in self.rows}
        limit = self.run['comparisons_per_round']*2
        for number in range((self.round-1)*4+1,(self.round-1)*4+limit+1):
            if number not in seen:
                self.save_row({'slot':number,'evidence_id':f'{self.identity}:slot{number}',
                    'round':self.round,'status':'not_attempted','context_hash':self.context_hash})

    def registry(self):
        from opendde_harness.plugin.protein_design.tools.agent import ProteinDesignToolRegistry, ToolDefinition
        props = {'temperature':{'type':'number','enum':[.1,.2,.3]},
                 'strength':{'type':'number','enum':[0,.5,1]},
                 'positions':{'type':'array','maxItems':3,'items':PositionBias.model_json_schema()},
                 'skill_version':{'type':['integer','null']}}
        async def call(context,arguments):
            return await self.compare(arguments)
        return ProteinDesignToolRegistry([ToolDefinition('compare_bias',
            'One real conditioned BoltzGen backbone, matched baseline/candidate MPNN and two refolds; consumes two slots.',
            {'type':'object','properties':props,'required':list(props),'additionalProperties':False},call)])

    async def dream(self, session, profile, known, history):
        facts = [self.compact(r) for r in self.rows]
        from .episode import build_episode
        episode = build_episode(self.rows, self.round, self.dream_cursor, self.skills, self.last_dream_action)
        choice = await self.judge('bias_episode_review',episode)
        if choice != 'review':
            self.ledger.put('dream',{'round':self.round,'status':choice,'review':choice});return
        inp = {'context_hash':self.context_hash,'target':self.backend.target,
               'editable_positions':{c:sorted(p) for c,p in self.backend.cdr_positions.items()},
               'known_evidence_ids':known,'historical_memory':history,
               'comparisons':facts,'whole_episode':episode[0], 'active_skill':self.active,'version_history':self.skills}
        append(self.folder/'dream-inputs.jsonl',{'round':self.round,'input':inp})
        from opendde_harness.plugin.protein_design.tools.agent import ToolContext
        proposal = await session.run(profile,canonical(inp),tool_context=ToolContext(metadata={'task_id':self.identity}))
        raw=proposal.model_dump()
        append(self.folder/'dream-outputs.jsonl',{'round':self.round,'proposal':raw})
        p=check_proposal(raw,self.backend.history_prep['mapping'],known)
        if p['action'] in ('revise','retain','suspend') and self.active is None:
            raise ValueError('No active Skill to revise, retain or suspend')
        self.ledger.put('dream',{'round':self.round,'status':'completed','proposal':p})
        if p['action'] in ('propose','revise'):
            self.version_counter += 1
            version={'family':self.identity+':bias','version':self.version_counter,
                     'status':'candidate','context_hash':self.context_hash,'created_after_round':self.round,
                     'proposal':p,'replaces':self.skills[-1]['version'] if self.skills else None}
            self.skills.append(version);self.active=version;self.ledger.put('skill',version)
        elif p['action']=='suspend':
            self.ledger.put('suspend',{'round':self.round,'version':self.skills[-1]['version'] if self.skills else None})
            self.active=None
        self.dream_cursor=len(self.rows)
        self.last_dream_action=p['action']


def loggable(value):
    if dataclasses.is_dataclass(value):return loggable(dataclasses.asdict(value))
    if hasattr(value,'model_dump'):return loggable(value.model_dump())
    if isinstance(value,dict):return {str(k):loggable(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [loggable(v) for v in value]
    if value is None or isinstance(value,(str,int,float,bool)):return value
    raise TypeError('Unrecordable provider field: '+type(value).__name__)

async def execute(run, output, config, smoke=False):
    from opendde_harness.cli._helpers import load_runtime_config, make_provider
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile, AgentRole
    from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
    from opendde_harness.plugin.protein_design.tools.agent import ToolContext
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    (output/'registration.json').write_text(json.dumps(run,indent=2))
    runtime=load_runtime_config(str(config),None);runtime.agents.defaults.model=run['model']
    provider=make_provider(runtime);original=provider.chat_with_retry
    async def recorded(*args,**kwargs):
        append(output/'provider-inputs.jsonl',{'at':time.time(),'identity':run['identity'],'args':loggable(args),'kwargs':loggable(kwargs)})
        response=await original(*args,**kwargs)
        append(output/'provider-outputs.jsonl',{'at':time.time(),'identity':run['identity'],
            'response':loggable(response) if dataclasses.is_dataclass(response) or hasattr(response,'model_dump') else loggable(vars(response))})
        return response
    provider.chat_with_retry=recorded
    backend=BiasBackend(target=run['target'],output=output/'tools',gpu_uuid=run['gpu_uuid'])
    trial=Trial(run,backend,output)
    memory=PanelMemoryH4(identity=run['identity'],arm='strong_text' if run['arm']=='strong_text' else 'full_laya_dream',
        target=run['target'],protocol={},output=output/'retrieval',source_pdb=backend.pdb,
        source_structure=backend.cropped_path,query_roles={},target_roles={},scope=run['identity'])
    if memory.interface_store is not None:
        from protein_memory.adapters.structure_staging import StagedStructureStore
        memory.interface_store=StagedStructureStore(memory.interface_store,
            '/home/zkln/.opendde_harness/protea/antibody-panel-20261004/query-staging/'+run['identity'],
            output/'structure-staging.jsonl')
    session=OpenDDEHarnessStructuredSession(provider,run['model'],tool_registry=trial.registry(),max_attempts=1)
    # One bounded JSON/schema correction for Dream only; no tool execution on this session.
    dream_session=OpenDDEHarnessStructuredSession(provider,run['model'],max_attempts=2)
    design=AgentProfile(AgentRole.DESIGN,DESIGN_PROMPT + (
        ' ENGINEERING SMOKE: call compare_bias exactly once. Select ONE editable position and ONE amino acid with weight EXACTLY 2.0 (not 1.0), strength EXACTLY 0.5. You choose the position and amino acid. This nonzero-kernel test is excluded from science and must not be described as learned benefit.' if smoke else ''),
        RoundResult,(),('compare_bias',),5,max_tokens=10000,tool_errors_are_fatal=False,
        tool_call_limits=(('compare_bias',run['comparisons_per_round']),))
    dream=AgentProfile(AgentRole.REFLECTION,LEARN_PROMPT,Proposal,(),(),1,max_tokens=13000)
    state={'status':'running','identity':run['identity'],'started_at':time.time()}
    (output/'run-status.json').write_text(json.dumps(state))
    prior=None
    try:
        for ri in range(1,run['rounds']+1):
            trial.round,trial.comparisons=ri,0
            _,sequence=native_query_sequence(backend,backend.original_sequences)
            history=await memory.recall(ri,trial.context,{'operation':'diffusion_cdr_generation'},sequence,
                structure_query_path=backend.cropped_path)
            trial.ledger.put('retrieval',{'round':ri,'history':history})
            trial.known_evidence.update(history['history_record_ids'])
            trial.known_evidence.update(r['evidence_id'] for r in trial.rows)
            trial.offer_candidate(trial.known_evidence)
            inp={'identity':run['identity'],'round':ri,'target':run['target'],
                 'context':trial.context,'editable_positions':{c:sorted(x) for c,x in backend.cdr_positions.items()},
                 'current_source_sequences':backend.original_sequences,'history':history,
                 'completed_current_experience':[trial.compact(x) for x in trial.rows],
                 'optional_skill':trial.offered,'previous_reflection':prior,
                 'comparisons_remaining':run['comparisons_per_round']}
            append(output/'agent-inputs.jsonl',{'round':ri,'input':inp})
            try:
                response=await session.run(design,canonical(inp),tool_context=ToolContext(metadata={'task_id':run['identity']}))
                prior=response.reflection
                append(output/'agent-decisions.jsonl',{'round':ri,'response':response.model_dump()})
            except Exception as exc:
                append(output/'agent-decisions.jsonl',{'round':ri,'status':'failed','error_type':type(exc).__name__,'error':str(exc)[:1500]})
            trial.close_round()
            if run['arm']=='full_protein' and (ri in (2,5,8,10) or smoke):
                try:
                    known=sorted(trial.known_evidence | {x['evidence_id'] for x in trial.rows})
                    await trial.dream(dream_session,dream,known,history)
                except Exception as exc:
                    trial.ledger.put('dream',{'round':ri,'status':'failed','error_type':type(exc).__name__,'error':str(exc)[:1500]})
            (output/'progress.json').write_text(json.dumps({'identity':run['identity'],'round':ri,
                'slots':len(trial.rows),'completed':sum(x['status']=='completed' for x in trial.rows),
                'skill_versions':len(trial.ledger.read('skill')),'updated_at':time.time()}))
        state['status']='completed'
    except Exception as exc:
        state.update(status='failed',error_type=type(exc).__name__,error=str(exc)[:1500])
        raise
    finally:
        try:
            await dream_session.close()
            await session.close()
        except Exception as exc:
            state['close_error']=type(exc).__name__
        state.update(finished_at=time.time(),attempted_slots=len(trial.rows),skill_versions=len(trial.ledger.read('skill')))
        expected=run['rounds']*run['comparisons_per_round']*2
        seen={x['slot'] for x in trial.rows}
        for i in range(1,expected+1):
            if i not in seen:
                trial.save_row({'slot':i,'evidence_id':f'{run["identity"]}:slot{i}',
                    'status':'not_attempted','context_hash':trial.context_hash,'origin':'terminal_budget_remainder'})
        state['slots']=len(trial.rows)
        (output/'run-status.json').write_text(json.dumps(state,indent=2))
        trial.ledger.db.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--registration',type=Path,required=True)
    p.add_argument('--config',type=Path,required=True);p.add_argument('--smoke',action='store_true')
    a=p.parse_args();r=json.loads(a.registration.read_text())
    from .guard import verify, validate_registration
    validate_registration(r,a.smoke);verify(r)
    import os
    if os.environ.get('PROTEA_LEASE_IDENTITY')!=r['identity']:
        raise RuntimeError('Run through the GPU lease guard')
    asyncio.run(execute(r,r['output'],a.config,a.smoke))
