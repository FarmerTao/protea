"""Frozen native bank behavior, with parent persistence failures propagated."""
import json,time
from benchmarks.agent_structure_factorial.bank import SharedBank as NativeBank,artifact_refs,verify
from .durable import PersistenceError
class SharedBank(NativeBank):
    async def obtain(self,key,operation):
        path=self.root/(key+'.json')
        if path.exists():return verify(json.loads(path.read_text())),True
        claim=self.root/(key+'.claim')
        if claim.exists():raise RuntimeError('Unfinished shared operation; no restart: '+key)
        with claim.open('x') as f:f.write(str(time.time()))
        try:
            value=await operation();entry={'status':'completed','value':value,'artifact_hashes':artifact_refs(value)}
        except PersistenceError:raise
        except Exception as exc:entry={'status':'failed','error_type':type(exc).__name__,'error':str(exc)[:1500],'artifact_hashes':{}}
        entry.update(key=key,created_at=time.time())
        with path.open('x') as f:json.dump(entry,f,indent=2)
        return verify(entry),False
