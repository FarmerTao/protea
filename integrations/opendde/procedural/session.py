"""Online procedural Dream: advisory inputs, unchanged Agent outputs."""
import asyncio
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str)+'\n')
    temp.replace(path)


class ProceduralSession:
    def __init__(self, original, *, store, task, directory, enabled=True, cutoffs=(10,), terminal_cutoff=20, algorithm="template-v2"):
        self.original, self.store = original, store
        self.task, self.directory = Path(task), Path(directory)
        if algorithm not in {"template-v2", "procedure-v3", "procedure-v4", "procedure-v5"}:
            raise ValueError("Unknown Dream algorithm")
        self.algorithm = algorithm
        self.last_review = 0
        self.enabled = enabled
        self.cutoffs = tuple(cutoffs)
        self.terminal_cutoff = terminal_cutoff
        self.jobs = {}
        self.ready = set()

    def journal(self):
        return [json.loads(line) for line in (self.task/'protea-evolution.jsonl').read_text().splitlines() if line.strip()]

    async def dream(self, cutoff):
        folder = self.directory/f'dream-{cutoff:03d}'
        save(folder/'status.json', {'status':'running','cutoff':cutoff})
        try:
            history = json.loads((self.task/'search_history.json').read_text())
            start = 0 if self.algorithm in {'procedure-v3', 'procedure-v4', 'procedure-v5'} else max(0, cutoff-15)
            rows = [r for r in history if start <= r['cycle'] < cutoff]
            if {r['cycle'] for r in rows} != set(range(start, cutoff)):
                raise ValueError('Dream requires every completed round in its fixed window')
            journal = {r['candidate_id']:r['record_id'] for r in self.journal() if r.get('record_id')}
            request = dict(task_id=self.task.name, child_ids=[journal[r['candidate_id']] for r in rows],
                           as_of=datetime.now(timezone.utc).isoformat())
            if self.algorithm != 'template-v2':
                request['algorithm'] = self.algorithm
            save(folder/'request.json', request)
            save(folder/'status.json', {'status':'running','cutoff':cutoff})
            result = await asyncio.to_thread(self.store.evolve, 'dream', **request)
            save(folder/'result.json', result)
            if result.get('status') == 'completed':
                self.ready.add(cutoff)
            save(folder/'status.json', {'status':result.get('status', 'failed'),'cutoff':cutoff,
                 'completed_at':datetime.now(timezone.utc).isoformat(),'skills':len(result.get('skills',[]))})
        except Exception as exc:
            save(folder/'status.json', {'status':'failed','cutoff':cutoff,'error_type':type(exc).__name__,'error_detail':__import__('protein_memory.memory.procedure_skills',fromlist=['error_receipt']).error_receipt(exc)})
            # A failed Dream stays failed. No resampling, fake skills or changed Agent action.

    async def run(self, profile, prompt, **kwargs):
        if str(profile.role) != 'design':
            return await self.original.run(profile, prompt, **kwargs)
        meta = kwargs['tool_context'].metadata
        cycle, parent = meta['cycle'], meta['parent']
        if meta['task_id'] != self.task.name:
            raise ValueError('Cross-task decision')
        if self.enabled and self.algorithm in {'procedure-v4', 'procedure-v5'}:
            from protein_memory.memory.dream_schedule import review_event
            history = json.loads((self.task/'search_history.json').read_text())
            event = review_event(history, cycle, last_review=self.last_review,
                                 attempts=len(self.jobs), pending=any(not j.done() for j in self.jobs.values()))
            if event:
                self.last_review = cycle
                with (self.directory/'dream-triggers.jsonl').open('a') as f:
                    f.write(json.dumps(event)+'\n')
                self.jobs[cycle] = asyncio.create_task(self.dream(cycle))
        elif self.enabled:
            for cutoff in self.cutoffs:
                if cycle >= cutoff and cutoff not in self.jobs:
                    self.jobs[cutoff] = asyncio.create_task(self.dream(cutoff))
        # Snapshot completion before making this decision; late Dream is future-only.
        ready = sorted(self.ready)
        journal = {r['candidate_id']:r['record_id'] for r in self.journal() if r.get('record_id')}
        parent_id = journal[parent['candidate_id']]
        advice = {'items':[], 'text':'', 'bytes':0}
        if ready:
            advice = await asyncio.to_thread(self.store.evolve, 'procedural_advice',
                parent_id=parent_id, intervention='adjust_loop', max_bytes=12000)
        text = advice['text']
        actual = prompt + ('\n\nOptional Dream operation suggestions (unvalidated; you may reject):\n'+text if text else '')
        event = {'at':datetime.now(timezone.utc).isoformat(),'cycle':cycle,'parent_id':parent_id,
                 'ready_cutoffs':ready,'skill_ids':[r['skill_id'] for r in advice['items']],
                 'text':text,'bytes':len(text.encode()),'text_sha256':hashlib.sha256(text.encode()).hexdigest(),
                 'prompt_sha256':hashlib.sha256(actual.encode()).hexdigest()}
        with (self.directory/'procedural-offers.jsonl').open('a') as f:f.write(json.dumps(event)+'\n')
        result = await self.original.run(profile, actual, **kwargs)
        body = result.model_dump(mode='json') if hasattr(result,'model_dump') else result
        encoded = json.dumps(body,default=str)
        with (self.directory/'procedural-decisions.jsonl').open('a') as f:
            f.write(json.dumps({'cycle':cycle,'offered_ids':event['skill_ids'],
                'mentioned_ids':[i for i in event['skill_ids'] if i in encoded],
                'output_unmodified':True})+'\n')
        return result

    async def finish(self, completed):
        if self.jobs:
            await asyncio.gather(*self.jobs.values())
        if completed and self.enabled:
            await self.dream(self.terminal_cutoff)
