"""Diffusion benchmark client for the production typed Dream lifecycle.

No benchmark Dream implementation: generation/family/version/publication and
applicability all execute through the formal memory service.
"""
import asyncio
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False)


class DiffusionMemory:
    def __init__(self,store,identity,arm,history,protocol,output,history_store,expected_scope=None):
        if arm not in {'none','text','full'} or not identity or identity==arm:
            raise ValueError('Unique scoped identity required')
        if store.identity.get('agent_id')!=identity:raise ValueError('Actual client scope identity mismatch')
        self.store,self.identity,self.arm=store,identity,arm
        self.expected_scope=expected_scope
        self.history=tuple(history);self.protocol=protocol;self.history_store=history_store
        self.by_id={x["record_id"]:x for x in history}
        if arm!="none" and history_store is None:raise ValueError("Native frozen-history retriever required")
        self.protocol_hash=hashlib.sha256(canonical(protocol).encode()).hexdigest()
        self.output=Path(output);self.output.mkdir(parents=True,exist_ok=True)
        self.history_sha=hashlib.sha256(canonical(history).encode()).hexdigest()
        if len({x['attempt_id'] for x in history})!=len(history):raise ValueError('Duplicate frozen history')
        self.observed={};self.record_ids=[];self.available=[]

    def receipt(self,stage,value):
        with (self.output/'memory-receipts.jsonl').open('a') as f:
            f.write(canonical({'identity':self.identity,'stage':stage,**value})+'\n')

    async def observe(self,round_index,experiences):
        for episode in experiences:
            ident=episode['attempt_id'];fingerprint=hashlib.sha256(canonical(episode).encode()).hexdigest()
            if ident in self.observed:
                if self.observed[ident]!=fingerprint:raise ValueError('Immutable evidence changed')
                continue
            result=await asyncio.to_thread(self.store.evolve,'observe_typed',task_id=self.identity,target='de-novo-monomer-100',conditions={'protocol':'diffusion-loop-v1'},protocol=self.protocol,episode=episode)
            record_id=result.get('id')
            if not record_id:raise ValueError('Production observation returned no record ID')
            self.observed[ident]=fingerprint;self.record_ids.append(record_id)
            self.receipt('observe',{'round':round_index,'attempt_id':ident,'record_id':record_id,'episode_sha256':fingerprint,'result':result})

    async def recall(self,round_index,population):
        if len(population)!=1:raise ValueError('Select exactly one current parent before recall')
        self.available=[]
        history=[];hits=[]
        if self.arm!='none':
            selected_parent=next(iter(population.values()))
            query='de novo monomer diffusion MPNN refold '+selected_parent.get('sequence','')
            hits=await asyncio.to_thread(self.history_store.recall,query,mode='text',top_k=50,target='de-novo-monomer-100')
            seen=set()
            for hit in hits:
                ident=hit['id']
                if ident in self.by_id and ident not in seen:
                    history.append(self.by_id[ident]);seen.add(ident)
            if self.history and not history:raise RuntimeError('Native retrieval returned no frozen H observations')
            history=history[:self.protocol['history_top_k']]
            self.receipt('native_history_retrieval',{'round':round_index,'query':query,'retrieved_ids':[x['id'] for x in hits],'provided_ids':[x['record_id'] for x in history]})
        result={'identity':self.identity,'history_sha256':self.history_sha,'history':history,'methods':[]}
        if self.arm=='full':
            parent=next(iter(population.values()))
            reply=await asyncio.to_thread(self.store.evolve,'typed_procedural_advice',task_id=self.identity,protocol_hash=self.protocol_hash,parent_sha256=parent['structure_sha256'],max_bytes=2400)
            if reply.get('task_id')!=self.identity or reply.get('protocol_hash')!=self.protocol_hash:
                raise RuntimeError('Production advice task/protocol binding mismatch')
            if self.expected_scope is not None and reply.get('scope')!=self.expected_scope:
                raise RuntimeError('Actual database scope differs from registered scope')
            self.available=list(reply.get('items',[]))
            result.update(methods=self.available,method_text=reply.get('text',''))
            self.receipt('applicability',{'round':round_index,'selected_parent':next(iter(population)),'reply':reply})
        self.receipt('offered',{'round':round_index,'method_ids':[x.get('skill_id') for x in self.available],'exposure':'full_text_in_recall_prompt','adoption':None})
        self.receipt('recall',{'round':round_index,**result})
        return result

    def skill_pool(self):
        # Only production-routed, currently eligible methods are visible.
        self.receipt('listed',{'method_ids':[x.get('skill_id') for x in self.available],'counts_toward_agent_steps':True})
        return self.available

    def load_skill(self,ident):
        for item in self.available:
            if item.get('skill_id')==ident:
                self.receipt('explicit_loaded',{'method_id':ident,'first_exposure':False,'adoption':None,'counts_toward_agent_steps':True})
                return item
        raise ValueError('Method not offered for this scope and selected parent')

    async def dream(self,round_index,offline=False):
        if self.arm!='full':raise ValueError('Dream disabled in this arm')
        try:
            reply=await asyncio.to_thread(self.store.evolve,'dream',task_id=self.identity,child_ids=list(self.record_ids),as_of=datetime.now(timezone.utc).isoformat(),algorithm='procedure-v6')
            self.receipt('dream',{'round':round_index,'offline':offline,'result':reply})
            return reply
        except Exception as exc:
            self.receipt('dream',{'round':round_index,'offline':offline,'status':'failed','error_type':type(exc).__name__})
            # Design budget continues; no retries and no fabricated hold.
            return {'status':'failed','error_type':type(exc).__name__}


def create_memory(base_url,identity,arm,history,protocol,output,history_store_config,expected_scope):
    from protein_memory.remote import RemoteMemoryStore
    store=RemoteMemoryStore(base_url=base_url,scope='diffusion-monomer-100',app_id='protein-design',agent_id=identity,timeout=360)
    history_store=RemoteMemoryStore(**history_store_config) if arm!="none" else None
    return DiffusionMemory(store,identity,arm,history,protocol,output,history_store,expected_scope)
