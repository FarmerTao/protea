"""Deterministic bounded outcome summary baseline for a smoke test, not learned memory."""
import json
from pathlib import Path
from opendde_harness.memory_engine.backend import Memory
from protea.integrations.harness import HarnessBackend

class SummaryBackend(HarnessBackend):
    def __init__(self, ctx):
        super().__init__(ctx)
        self.path = Path(self.settings['benchmark_summary_path'])
    async def start(self): pass
    async def stop(self): pass
    async def store(self, session_id, messages, *, metadata=None):
        outcomes=[]
        for m in messages:
            if m.get('role')!='tool': continue
            try: o=json.loads(m['content'])
            except (ValueError,TypeError):continue
            # Bounded chronological evidence, without semantic search or extracted skills.
            outcomes.append({k:v for k,v in o.items() if k in ['identity','lesson','quality','action','key_insight','selected_skill_id','candidates','best_candidate']})
        old=json.loads(self.path.read_text()) if self.path.exists() else []
        old.append(dict(session=session_id,cycle=(metadata or {}).get('cycle'),outcomes=outcomes))
        self.path.write_text(json.dumps(old[-3:],default=str))
        return True
    async def recall_scoped(self,query,**kwargs):
        if not self.path.exists():return []
        text='Chronological prior outcomes (deterministic summary; may be truncated):\n'+self.path.read_text()[:10000]
        return [Memory(text=text,score=1.0,metadata={'type':'case','id':'chronological-summary'})]
    async def recall(self,query,**kwargs):return await self.recall_scoped(query,**kwargs)
    async def memory_profile(self,**kwargs):return {}
    async def finalize_session(self,*args,**kwargs):return {'status':'no_pending_tail'}
    async def checkpoint_distillation(self,**kwargs):return None
    async def record_task_distillation(self,**kwargs):return None

def make_backend(ctx):return SummaryBackend(ctx)
