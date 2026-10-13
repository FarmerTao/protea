"""Matched H4 text/full client: one frozen case pool, different retrieval signals."""
from __future__ import annotations
import asyncio,copy,hashlib,json,pathlib
import gemmi
from benchmarks.antibody_panel.interface_roles import matching_interfaces
from benchmarks.antibody_panel.panel_memory import PanelMemory,append,MODEL,ENDPOINT
from benchmarks.antibody_panel.retrieval_h4 import select_history_cases
from protein_memory.protein import ESMEmbedder
from protein_memory.remote import RemoteMemoryStore
ROOT=pathlib.Path('/home/zkln/.opendde_harness/protea/antibody-panel-20261004')
MAN=ROOT/'H4-shared-history-v1/manifest.json'
INDEX=ROOT/'H4-index-v1/index.json'
INTERFACES=ROOT/'H4-interface-index-v1/index.json'
EXPECTED='9aa38157e271bbd173e63c05468ea1cc88fb2666ebb241aaaeff88e2c65ea1bc'
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def pair_view(path,a,b,out):
    model=gemmi.read_structure(str(path))
    if {a,b}-{c.name for c in model[0]}:raise ValueError('Reference structure lacks antigen/binder pair')
    pair=copy.deepcopy(model)
    for name in [c.name for c in pair[0] if c.name not in {a,b}]:pair[0].remove_chain(name)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(pair.make_mmcif_document().as_string())
    if {c.name for c in gemmi.read_structure(str(out))[0]}!={a,b}:raise ValueError('Reference interface readback changed')
    return sha(out)
class PanelMemoryH4(PanelMemory):
    def __init__(self,*,identity,arm,target,protocol,output,source_pdb,source_structure,query_roles,target_roles,scope='antibody-panel-science-H4-v1'):
        if arm not in {'strong_text','full_laya_dream'} or not identity or identity==arm:raise ValueError('Unique matched identity required')
        if sha(MAN)!=EXPECTED:raise ValueError('H4 manifest changed')
        manifest=json.loads(MAN.read_text());index=json.loads(INDEX.read_text())
        if index['manifest_sha256']!=EXPECTED or len(index['records'])!=25:raise ValueError('Incomplete common H4 index')
        self.identity,self.arm,self.target=identity,arm,target
        self.output=pathlib.Path(output);self.output.mkdir(parents=True,exist_ok=True)
        self.protocol=protocol;self.source_pdb=source_pdb;self.source_structure=pathlib.Path(source_structure)
        self.query_roles=query_roles;self.target_roles=target_roles
        self.cases=[c for c in manifest['cases'] if c['target']==target]
        self.records=[r for r in index['records'] if r['target']==target]
        if len(self.cases)!=5 or len(self.records)!=5:raise ValueError('Exactly five matched cases per target required')
        self.case_by_record={r['record_id']:next(c for c in self.cases if c['case_id']==r['case_id']) for r in self.records}
        self.conditions={'protocol':'antibody-panel-H4-v1','conditioning_context_sha256':self.cases[0]['conditioning_context_sha256']}
        if any(c['conditioning_context_sha256']!=self.conditions['conditioning_context_sha256'] for c in self.cases):raise ValueError('Mixed target contexts')
        self.history_store=RemoteMemoryStore(base_url=ENDPOINT,scope='antibody-panel-H4-v1',app_id='protein-design',agent_id='antibody-panel-H4-import-v1',timeout=240)
        if arm=='full_laya_dream':
            ii=json.loads(INTERFACES.read_text())
            if ii['history_manifest_sha256']!=EXPECTED or ii['new_outcomes']!=0:raise ValueError('H4 interface index mismatch')
            self.interface_rows=[r for r in ii['interfaces'] if r['target']==target]
            if not self.interface_rows:raise ValueError('No target interface view')
            self.interface_store=RemoteMemoryStore(base_url=ENDPOINT,scope='antibody-panel-H4-interface-v1',app_id='protein-design',agent_id='antibody-panel-H4-interface-import-v1',timeout=240)
            self.embedder=ESMEmbedder(str(MODEL),model_id=MODEL.name,device='cpu')
        else:
            self.interface_rows=[];self.interface_store=None;self.embedder=None
        self.store=RemoteMemoryStore(base_url=ENDPOINT,scope=scope,app_id='protein-design',agent_id=identity,timeout=360)
        self.protocol_hash=None;self.observed_ids=[];self.available_methods=[]
    async def recall(self,round_index,context,parameters,binder_sequence,*,structure_query_path=None):
        query=f'{self.target} {self.source_pdb} CDR constrained generation MPNN independent refold'
        text=await asyncio.to_thread(self.history_store.recall,query,mode='text',target=self.target,conditions=self.conditions,top_k=25)
        allowed=set(self.case_by_record)
        text=[x for x in text if x['id'] in allowed]
        if len({x['id'] for x in text})!=5:raise RuntimeError('Text recall did not return all five same-target cases')
        for x in text:
            if x['content']!=self.case_by_record[x['id']]['content']:raise RuntimeError('History text differs from frozen case')
        sequence_hits=[];structure_hits=[];native_sequence=[];native_structure=[]
        if self.arm=='full_laya_dream':
            embedding=await asyncio.to_thread(self.embedder.encode,binder_sequence)
            raw_seq=await asyncio.to_thread(self.history_store.recall,mode='sequence',target=self.target,conditions=self.conditions,sequence=binder_sequence,embedding=embedding,embedding_model=self.embedder.model_id,top_k=25)
            sequence_hits=[x for x in raw_seq if x['id'] in allowed]
            native_sequence=[{'record_id':x['id'],'cosine':x['score']} for x in sequence_hits]
            by_aux={r['auxiliary_record_id']:r for r in self.interface_rows}
            # Same source interface query is a declared condition. It does not imply lineage.
            queries={r['pair']:r for r in self.interface_rows}
            best_by_case={}
            reference_path=pathlib.Path(structure_query_path) if structure_query_path else self.source_structure
            if not reference_path.is_file():raise ValueError('Actual structure reference missing')
            reference_sha=sha(reference_path)
            dynamic=reference_path.resolve()!=self.source_structure.resolve()
            for pair,view in queries.items():
                if dynamic:
                    output=self.output/'native-query-views'/f'round-{round_index:02d}-{pair}.cif'
                    output_roles=view['case_roles']
                    antigen=next(c for c,role in output_roles.items() if role=='antigen')
                    binder=next(c for c,role in output_roles.items() if role=='binder')
                    view_sha=pair_view(reference_path,antigen,binder,output)
                    query_path=str(output);query_roles=output_roles
                else:
                    query_path=view['query_structure'];view_sha=sha(query_path);query_roles=view['query_roles']
                append(self.output/'memory-receipts.jsonl',{'stage':'structure_query','round':round_index,
                    'pair':pair,'reference_sha256':reference_sha,'query_sha256':view_sha,
                    'reference_only':context['mode']=='constrained_generation'})
                raw=await asyncio.to_thread(self.interface_store.recall,mode='structure',target=self.target,conditions=self.conditions,structure_path=query_path,top_k=50)
                for hit in raw:
                    row=by_aux.get(hit['id'])
                    if row is None or row['pair']!=pair:continue
                    admitted=matching_interfaces([hit],query_roles,row['case_roles'])
                    for match in admitted:
                        key=row['canonical_record_id']
                        entry={'record_id':key,'auxiliary_record_id':hit['id'],'score':match['score'],'query_chains':match['query_chains'],'target_chains':match['target_chains']}
                        if key not in best_by_case or entry['score']>best_by_case[key]['score']:best_by_case[key]=entry
            native_structure=sorted(best_by_case.values(),key=lambda x:(-x['score'],x['record_id']))
            structure_hits=[x['record_id'] for x in native_structure]
        selected=select_history_cases([{'record_id':rid,'content':case['content']} for rid,case in self.case_by_record.items()],text_ids=[x['id'] for x in text],sequence_ids=[x['id'] for x in sequence_hits],structure_ids=structure_hits,arm=self.arm)
        result={'history_record_ids':selected['record_ids'],'history_text':selected['facts'],'history_selection':selected,'native_sequence':native_sequence,'native_structure':native_structure,'methods':[]}
        self.available_methods=[]
        if self.arm=='full_laya_dream' and self.protocol_hash and self.observed_ids:
            try:
                advice=await asyncio.to_thread(self.store.evolve,'context_procedural_advice',task_id=self.identity,protocol_hash=self.protocol_hash,context=context,conditions=context['experimental_conditions'],parameters=parameters,max_bytes=2400)
                if advice.get('task_id')!=self.identity:raise ValueError('Advice task mismatch')
                self.available_methods=list(advice.get('items',[]));result['methods']=self.available_methods
                append(self.output/'memory-receipts.jsonl',{'stage':'context_advice','round':round_index,'reply':advice})
            except Exception as exc:
                append(self.output/'memory-receipts.jsonl',{'stage':'context_advice','round':round_index,'status':'failed','error_type':type(exc).__name__});result['advice_status']='failed'
        append(self.output/'memory-receipts.jsonl',{'stage':'recall','round':round_index,'identity':self.identity,'arm':self.arm,'result':result})
        return result
