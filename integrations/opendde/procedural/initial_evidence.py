"""Record the already completed initial Fold before the first design decision."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace


class InitialEvidenceSession:
    def __init__(self, original, *, memory, workflow, task, ledger):
        self.original = original
        self.memory = memory
        self.workflow = workflow
        self.task = Path(task)
        self.ledger = Path(ledger)
        self.prepared = False

    async def run(self, profile, prompt, **kwargs):
        if str(profile.role) == 'design' and not self.prepared:
            meta = kwargs['tool_context'].metadata
            if meta.get('task_id') != self.task.name or meta.get('cycle') != 0:
                raise ValueError('Initial evidence must precede first decision of this task')
            history = json.loads((self.task/'search_history.json').read_text())
            ledger = json.loads(self.ledger.read_text())
            if len(history) != 1 or len(ledger) != 1:
                raise ValueError('Expected exactly the completed initial Fold')
            parent, fold = history[0], ledger[0]
            sha = hashlib.sha256(parent['sequence'].encode()).hexdigest()
            if (parent['cycle'] != -1 or fold['index'] != 0 or fold['status'] != 'completed'
                    or fold['candidate_id'] != parent['candidate_id']
                    or meta['parent']['candidate_id'] != parent['candidate_id']
                    or meta['parent']['sequence'] != parent['sequence']
                    or fold['requested_sequence_sha256'] != sha
                    or fold['evaluated_sequence_sha256'] != sha
                    or fold['loss'] != parent['objective']):
                raise ValueError('Initial Fold identity or score mismatch')
            # The existing bridge observes parent first and deduplicates this same
            # candidate by ID. This introduces no new candidate, Fold, or gain.
            existing = SimpleNamespace(model_dump=lambda **unused: dict(parent))
            await self.memory.record_cycle(task_id=self.task.name, cycle=-1,
                config=self.workflow, parent=parent, candidates=[existing], skill_id=None)
            if not (self.task/'protea-evaluation.json').exists():
                raise ValueError('Initial observation bridge did not create evaluation protocol')
            self.prepared = True
        return await self.original.run(profile, prompt, **kwargs)
