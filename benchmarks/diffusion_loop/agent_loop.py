"""Real Harness agent dispatch for registered diffusion tools.

A backend must implement generate_backbone/design_sequence/refold_sequence,
returning verified artifacts. This module does not pretend those backends exist.
"""
from __future__ import annotations
import json
import subprocess
import time
from pathlib import Path
from tool_budget import ToolBudget

TOOLS = ('generate_backbone', 'design_sequence', 'refold_sequence')


def append(path: Path, value: dict) -> None:
    with path.open('a') as stream:
        stream.write(json.dumps(value, ensure_ascii=False) + '\n')


class DiffusionTools:
    def __init__(self, backend, output: Path, seeds: dict[str, list[int]], arm: str, population: dict | None = None, memory=None):
        self.backend, self.output, self.seeds, self.arm = backend, output, seeds, arm
        self.budget = ToolBudget()
        self.round = 1
        self.selected_parent = None
        self.memory = memory
        self.population = dict(population or {})
        output.mkdir(parents=True, exist_ok=True)

    async def execute(self, name: str, arguments: dict) -> dict:
        if name not in TOOLS:
            raise ValueError('Unknown tool')
        allowed = {'generate_backbone': {'strategy', 'parent'}, 'design_sequence': {'parent', 'temperature'},
                   'refold_sequence': {'parent'}}[name]
        if set(arguments) - allowed:
            raise ValueError('Unregistered argument')
        index = sum(x['tool'] == name for x in self.budget.calls)
        per_round_limit = 2 if name == 'generate_backbone' else 4
        if sum(x['tool'] == name and x.get('round') == self.round for x in self.budget.calls) >= per_round_limit:
            raise ValueError('Round quota exhausted')
        parent = arguments.get('parent')
        if name == 'generate_backbone':
            if arguments.get('strategy') not in self.backend.allowed_strategies:
                raise ValueError('Unregistered generation strategy')
            if self.selected_parent is not None and parent != self.selected_parent:
                raise ValueError('Generation must use the parent selected for this round')
            if parent not in self.population:
                raise ValueError('Parent must exist in this arm population')
        if name == 'design_sequence':
            if arguments.get('temperature') not in (0.1, 0.2, 0.3):
                raise ValueError('Unregistered MPNN temperature')
            if sum(x['tool'] == name and x['parent'] == parent for x in self.budget.calls) >= 2:
                raise ValueError('Only two sequence attempts per backbone')
        if name == 'refold_sequence' and any(x['tool'] == name and x['parent'] == parent for x in self.budget.calls):
            raise ValueError('Refold retry prohibited')
        call_id = f'{self.arm}:{name}:{index:03d}'
        request = dict(arguments, seed=self.seeds[name][index], round=self.round)
        if name == 'generate_backbone':
            request['parent_structure'] = self.population[parent]['structure_path']
            request['parent_sha256'] = self.population[parent]['structure_sha256']
        self.budget.reserve(name, call_id, parent)
        self.budget.calls[-1]['round'] = self.round
        append(self.output/'tool-calls.jsonl', {'id': call_id, 'tool': name, 'arguments': request,
                                             'phase': 'started', 'time': time.time()})
        try:
            result = await getattr(self.backend, name)(call_id, request)
            if not isinstance(result, dict) or result.get('status') not in ('completed', 'failed'):
                raise ValueError('Backend must report explicit status')
            ok = result['status'] == 'completed'
            if ok and name == 'refold_sequence':
                if not result.get('structure_path') or not result.get('structure_sha256'):
                    raise ValueError('Verified refold artifact required for population')
                self.population[call_id] = dict(result)
            self.budget.finish(call_id, ok)
            append(self.output/'tool-calls.jsonl', {'id': call_id, 'phase': 'finished', 'time': time.time(), 'result': result})
            return dict(result, artifact_id=call_id)
        except Exception as exc:
            self.budget.fail_if_reserved(call_id, type(exc).__name__)
            if hasattr(self.backend,'record_failure'):
                self.backend.record_failure(call_id,name,request,type(exc).__name__)
            append(self.output/'tool-calls.jsonl', {'id': call_id, 'phase': 'failed', 'time': time.time(), 'error_type': type(exc).__name__})
            return {'status': 'failed', 'artifact_id': call_id, 'error_type': type(exc).__name__}

    def registry(self):
        from opendde_harness.plugin.protein_design.tools.agent import ProteinDesignToolRegistry, ToolDefinition
        properties = {
            'generate_backbone': {'parent': {'type': 'string', 'description': 'Select an evaluated parent ID from the current population'}, 'strategy': {'type': 'string', 'enum': list(self.backend.allowed_strategies)}},
            'design_sequence': {'parent': {'type': 'string'}, 'temperature': {'type': 'number', 'enum': [0.1, 0.2, 0.3]}},
            'refold_sequence': {'parent': {'type': 'string'}},
        }
        definitions = []
        for name in TOOLS:
            async def call(context, arguments, tool=name):
                return await self.execute(tool, arguments)
            definitions.append(ToolDefinition(name, f'Execute registered {name}; failed attempts consume budget.',
                {'type': 'object', 'properties': properties[name], 'required': list(properties[name]), 'additionalProperties': False}, call))
        if self.memory is not None and self.memory.arm=='full':
            async def pool(context, arguments):
                return {'methods':self.memory.skill_pool()}
            async def load(context, arguments):
                return self.memory.load_skill(arguments['id'])
            definitions.extend([ToolDefinition('list_memory_methods','List production-routed methods eligible for the selected parent.',{'type':'object','properties':{},'additionalProperties':False},pool),ToolDefinition('load_memory_method','Load an optional method by offered ID; never executes actions.',{'type':'object','properties':{'id':{'type':'string'}},'required':['id'],'additionalProperties':False},load)])
        return ProteinDesignToolRegistry(definitions)


def verify_smoke(path: Path, *, expected_manifest=None, scientific_python=None) -> None:
    if not expected_manifest or not scientific_python:
        raise RuntimeError('Frozen expected model/source/config manifest and scientific Python required')
    validator=Path(__file__).with_name('artifact_validation.py')
    reply=subprocess.run([str(scientific_python),str(validator),'smoke',str(path),str(expected_manifest)],capture_output=True,text=True,timeout=60,check=False)
    if reply.returncode:
        raise RuntimeError('Strict real GPU smoke validation failed')
    receipt=json.loads(reply.stdout)
    if receipt.get('status') != 'passed':
        raise RuntimeError('Strict smoke did not pass')


def decision_prompt(round_index, identity, tools, experiences, recalled, previous_reflection):
    return json.dumps({'round': round_index, 'identity': identity, 'population': tools.population,
                       'previous_reflection': previous_reflection, 'current_completed_attempts': experiences,
                       'attempt_budget': tools.budget.calls, 'memory': recalled})


def unobserved(experiences, observed):
    unique = {}
    for item in experiences:
        if item['attempt_id'] not in observed:
            unique[item['attempt_id']] = item
    return list(unique.values())


async def run_agent(provider, model: str, backend, memory, output: Path, seeds: dict, arm: str, *, identity: str, population: dict, smoke_receipt: Path) -> None:
    from pydantic import BaseModel
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile, AgentRole
    from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
    from opendde_harness.plugin.protein_design.tools.agent import ToolContext

    class ParentDecision(BaseModel):
        parent_id: str
        rationale: str

    class RoundDecision(BaseModel):
        rationale: str
        next_round_plan: str

    verify_smoke(smoke_receipt, expected_manifest=backend.config.get('smoke_expected_manifest'), scientific_python=backend.config.get('python'))
    if identity == arm or not identity or not population:
        raise RuntimeError('Unique run identity and initial evaluated population required')
    if (output/'run-status.json').exists():
        raise RuntimeError('Existing run must not be restarted')
    output.mkdir(parents=True, exist_ok=True)
    (output/'run-status.json').write_text(json.dumps({'status':'running', 'arm':arm}))
    tools = DiffusionTools(backend, output, seeds, identity, population, memory)
    active_tools=TOOLS+(('list_memory_methods','load_memory_method') if arm=='full' else ())
    profile = AgentProfile(AgentRole.DESIGN,
        'Design a100-residue nonfunctional de novo monomer using the registered generator, ProteinMPNN and independent refold tools. '
        'Choose generation strategy and MPNN temperature based on the evidence. Do not alter evaluation thresholds. '
        'Memory is advice you may reject. Use at most2 backbones,2 sequences each,1 independent refold per sequence per round. '
        'Finish the tool chain for each successful artifact. Report failed attempts; do not retry. Return your reasoning and next-round plan.',
        RoundDecision, (), active_tools, 14, tool_call_limits=tuple((name, 2 if name=='generate_backbone' else 4) for name in TOOLS))
    parent_profile = AgentProfile(AgentRole.DESIGN, 'Select exactly one evaluated parent from the supplied current population for the next round. Use measured quality and the previous reflection. Do not invent an ID. The same chosen parent conditions both backbone proposals this round.', ParentDecision, (), (), 1)
    session = OpenDDEHarnessStructuredSession(provider, model, tool_registry=tools.registry(), max_attempts=1)
    status = 'failed'
    previous_reflection = None
    observed = set()
    try:
        for round_index in range(1,5):
            tools.round = round_index
            selection_input=json.dumps({'identity':identity,'round':round_index,'population':tools.population,'previous_reflection':previous_reflection})
            selected=await session.run(parent_profile, selection_input, tool_context=ToolContext(metadata={'task_id':identity}))
            if selected.parent_id not in tools.population: raise ValueError('Agent selected unknown parent')
            tools.selected_parent=selected.parent_id
            append(output/'parent-decisions.jsonl',{'round':round_index,'input':selection_input,**selected.model_dump()})
            recalled = await memory.recall(round_index, {selected.parent_id:tools.population[selected.parent_id]})
            prompt = decision_prompt(round_index, identity, tools, backend.completed_experiences(), recalled, previous_reflection)
            append(output/'agent-inputs.jsonl', {'round':round_index, 'model':model, 'prompt':prompt})
            decision = await session.run(profile, prompt, tool_context=ToolContext(metadata={'task_id':identity}))
            append(output/'agent-decisions.jsonl', {'round':round_index, **decision.model_dump()})
            previous_reflection = decision.next_round_plan
            new_evidence = unobserved(backend.completed_experiences(), observed)
            await memory.observe(round_index, new_evidence)
            observed.update(x['attempt_id'] for x in new_evidence)
            if arm=='full' and round_index in (2,3,4):
                await memory.dream(round_index, offline=round_index==4)
        status = 'completed'
    finally:
        await session.close()
        settlement = tools.budget.finalize()
        (output/'budget-settlement.json').write_text(json.dumps(settlement))
        (output/'run-status.json').write_text(json.dumps({'status':status, 'arm':arm, 'identity':identity, 'calls':tools.budget.calls, 'settlement':settlement}))
