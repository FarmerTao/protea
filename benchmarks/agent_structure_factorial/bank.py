"""Lazy shared real artifacts. Failures are cached, never retried."""
import hashlib,json,time
from pathlib import Path
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def artifact_refs(value):
    refs={}
    def walk(x):
        if isinstance(x,dict):
            for k,v in x.items():
                if k.endswith('_path') and isinstance(v,str) and Path(v).is_file():refs[v]=digest(v)
                elif k=='mpnn_input_path' and isinstance(v,str):
                    for n in ('input.json','complex.pdb','fixed.json'):
                        p=Path(v)/n
                        if p.is_file():refs[str(p)]=digest(p)
                walk(v)
        elif isinstance(x,list):
            for v in x:walk(v)
    walk(value);return refs
def verify(entry):
    for p,h in entry['artifact_hashes'].items():
        if digest(p)!=h:raise ValueError('Shared artifact changed: '+p)
    return entry
class SharedBank:
    def __init__(self,root,backend):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True);self.backend=backend
    async def obtain(self,key,operation):
        path=self.root/(key+'.json')
        if path.exists():return verify(json.loads(path.read_text())),True
        # An interrupted claimed operation is an explicit failure, never rerun.
        claim=self.root/(key+'.claim')
        if claim.exists():raise RuntimeError('Unfinished shared operation; no restart: '+key)
        with claim.open('x') as f:f.write(str(time.time()))
        try:value=await operation();entry={'status':'completed','value':value,'artifact_hashes':artifact_refs(value)}
        except Exception as exc:entry={'status':'failed','error_type':type(exc).__name__,'error':str(exc)[:1500],'artifact_hashes':{}}
        entry.update(key=key,created_at=time.time())
        with path.open('x') as f:json.dump(entry,f,indent=2)
        return verify(entry),False
    async def backbone(self,ri,ci,seed):
        key=f'r{ri}-c{ci}-backbone'
        entry,reused=await self.obtain(key,lambda:self.backend.generate_backbone('shared:'+key,steps=350,seed=seed))
        if entry['status']!='completed':raise RuntimeError('Cached backbone failure: '+entry['error'])
        value=entry['value'];self.backend.artifacts[value['call_id']]=value
        return value,reused,entry
    async def baseline(self,ri,ci,backbone,temp,seed,refold_seed):
        key=f'r{ri}-c{ci}-t{temp}-baseline'
        self.backend.artifacts[backbone['call_id']]=backbone
        async def sample():
            return await self.backend.design_sequence('shared:'+key,backbone_id=backbone['call_id'],temperature=temp,seed=seed,positions=[],strength=0)
        entry,reused=await self.obtain(key,sample)
        if entry['status']!='completed':raise RuntimeError('Cached baseline sampling failure: '+entry['error'])
        design=entry['value'];self.backend.artifacts[design['call_id']]=design
        async def fold():return await self.backend.refold_sequence('shared:'+key+':refold',design_id=design['call_id'],seed=refold_seed)
        scored,fold_reused=await self.obtain(key+'-refold',fold)
        return design,scored,{'backbone':backbone['structure_sha256'],'baseline':digest(self.root/(key+'.json')),
            'refold':digest(self.root/(key+'-refold.json')),'baseline_reused':reused,'refold_reused':fold_reused,
            'manifest_paths':[str(self.root/(key+'.json')),str(self.root/(key+'-refold.json'))]}
