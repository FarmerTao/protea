"""H34 positional heavy-CDR representation and outcome-blind context hierarchy."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.protein"


import hashlib
import json
import math

REGIONS=('CDR1','CDR2','CDR3')
SCOPE='annotated_heavy_CDR1_CDR2_CDR3'
CLUSTER_THRESHOLDS=dict(cdr_identity=.90,interface_lddt=.90,min_interface_coverage=.80)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def positions_checked(positions, length):
    if (not isinstance(positions,list) or not positions or any(type(p) is not int or p<0 or p>=length for p in positions)
            or positions!=sorted(set(positions))):
        raise ValueError('CDR positions must be distinct, ordered, zero-based and within the modeled heavy chain')
    return positions


def mean_positions(hidden, positions):
    positions_checked(positions,len(hidden))
    width=len(hidden[0])
    if not width or any(len(row)!=width for row in hidden): raise ValueError('Ragged residue states')
    return [math.fsum(hidden[i][j] for i in positions)/len(positions) for j in range(width)]


class ScopedESM:
    """Same pinned CPU checkpoint; full-heavy-chain context, CDR-position pooling."""
    def __init__(self, full_chain_provider, cache):
        self.provider,self.cache=full_chain_provider,cache
        self.model_id=full_chain_provider.model_id.replace(':residue-mean:v1',':heavy-CDR1-CDR2-CDR3-position-mean:v1')
        if self.model_id==full_chain_provider.model_id:
            self.model_id+=':heavy-CDR1-CDR2-CDR3-position-mean:v1'

    def encode(self, sequence, mapping):
        if mapping.get('status')!='available' or mapping.get('scope')!=SCOPE:
            raise ValueError('Verified heavy CDR mapping is unavailable')
        positions=positions_checked(mapping['positions'],len(sequence))
        if mapping.get('sequence')!=sequence: raise ValueError('CDR mapping sequence binding mismatch')
        key=dict(model_id=self.model_id,sequence_sha256=hashlib.sha256(sequence.encode()).hexdigest(),positions=positions)
        def invoke():
            import torch
            from transformers import AutoModel,AutoTokenizer
            if len(sequence)>1022 or not sequence or any(x not in 'ACDEFGHIKLMNPQRSTVWY' for x in sequence):
                raise ValueError('Invalid or overlength canonical ESM heavy chain')
            provider=self.provider
            with provider._lock:
                if provider._model is None:
                    provider._tokenizer=AutoTokenizer.from_pretrained(provider.model_path,local_files_only=True)
                    model=AutoModel.from_pretrained(provider.model_path,local_files_only=True,add_pooling_layer=False)
                    if model.config.model_type!='esm': raise ValueError('Expected pinned ESM model')
                    provider._model=model.to('cpu').eval()
                batch=provider._tokenizer(sequence,return_tensors='pt',return_special_tokens_mask=True)
                mask=batch.pop('special_tokens_mask').eq(0)&batch['attention_mask'].bool()
                if int(mask.sum())!=len(sequence): raise ValueError('ESM token-to-residue binding mismatch')
                batch={k:v.to('cpu') for k,v in batch.items()}
                with torch.inference_mode():
                    residues=provider._model(**batch).last_hidden_state[0,mask[0].to('cpu')]
                    pooled=residues[positions].mean(dim=0).float().cpu().tolist()
                    full=residues.mean(dim=0).float().cpu().tolist()
            return dict(embedding=pooled,embedding_model=self.model_id,full_chain_embedding=full,
                        full_chain_embedding_model=provider.model_id,sequence_sha256=key['sequence_sha256'],
                        cdr_positions=positions,scope=SCOPE)
        return self.cache.call('cdr_embeddings',key,invoke)


def edit_distance(first, second):
    prior=list(range(len(second)+1))
    for i,a in enumerate(first,1):
        current=[i]
        for j,b in enumerate(second,1):
            current.append(min(current[-1]+1,prior[j]+1,prior[j-1]+int(a!=b)))
        prior=current
    return prior[-1]


def cdr_identity(first, second):
    if first.get('status')!='available' or second.get('status')!='available': return None
    a,b=first['region_sequences'],second['region_sequences']
    if any(not a.get(k) or not b.get(k) for k in REGIONS): return None
    return 1-sum(edit_distance(a[k],b[k]) for k in REGIONS)/sum(max(len(a[k]),len(b[k])) for k in REGIONS)


def cosine_distance(first,second):
    if not first or len(first)!=len(second) or any(not math.isfinite(x) for x in first+second):
        raise ValueError('Invalid comparable embedding')
    a,b=math.hypot(*first),math.hypot(*second)
    if not a or not b: raise ValueError('Zero embedding')
    return 1-max(-1.,min(1.,math.fsum((x/a)*(y/b) for x,y in zip(first,second))))


def quantile(values,q):
    values=sorted(values)
    if not values or not 0<=q<=1: raise ValueError('Invalid quantile')
    position=(len(values)-1)*q; low=math.floor(position); high=math.ceil(position)
    return values[low]+(values[high]-values[low])*(position-low)


def calibrate(records):
    """Freeze the 75th percentile of the ten unordered five-source CDR distances."""
    rows=sorted(records,key=lambda r:r['evidence_id'])
    if len(rows)!=5 or len({r['evidence_id'] for r in rows})!=5:
        raise ValueError('Calibration requires exactly five distinct registered public sources')
    if any(r.get('split')!='background' or 'action_support' in r or not r.get('source_receipts') or
           r.get('cdr_mapping',{}).get('status')!='available' for r in rows):
        raise ValueError('Calibration accepts source-only verified CDR representations without action outcomes')
    models={r.get('embedding_model') for r in rows}
    if len(models)!=1 or None in models: raise ValueError('Calibration embedding scope/checkpoint mismatch')
    pairs=[dict(first=a['evidence_id'],second=b['evidence_id'],distance=cosine_distance(a['embedding'],b['embedding']))
           for i,a in enumerate(rows) for b in rows[i+1:]]
    result=dict(schema='h34-source-cdr-calibration-v1',quantile=.75,quantile_method='linear_order_statistic_n_minus_one',
                pair_count=len(pairs),pairs=pairs,embedding_model=next(iter(models)),
                explore_min_embedding_distance=quantile([p['distance'] for p in pairs],.75),
                source_ids=[r['evidence_id'] for r in rows],
                source_binding_hash=digest([{k:r[k] for k in ('evidence_id','source_receipts','cdr_mapping','embedding_model','embedding')} for r in rows]),
                scope='distance relative to the five preregistered historical human-antigen sources',
                unseen_design_claim=False,biological_novelty_claim=False)
    result['calibration_sha256']=digest(result)
    return result


def cluster_contexts(records, compare_interface):
    """Transitive conservative union. Caller supplies only pre-cutoff eligible contexts."""
    rows=sorted(records,key=lambda r:r['evidence_id'])
    if len({r['evidence_id'] for r in rows})!=len(rows): raise ValueError('Duplicate clustering evidence ID')
    parents={r['hierarchy']['parent_id'] for r in rows}
    if len(parents)>1: raise ValueError('Context clustering is within exactly one parent')
    parent={r['evidence_id']:r['evidence_id'] for r in rows}
    def root(key):
        while parent[key]!=key: parent[key]=parent[parent[key]];key=parent[key]
        return key
    pairs=[]
    for i,first in enumerate(rows):
        for second in rows[i+1:]:
            identity=cdr_identity(first.get('cdr_mapping',{}),second.get('cdr_mapping',{}))
            interface=None
            if first['structure']['sha256']==second['structure']['sha256']: reason='exact_coordinate'
            elif identity==1.: reason='exact_mapped_CDR_sequence'
            else:
                interface=compare_interface(first,second)
                if identity is None or interface is None or interface.get('coverage',0)<CLUSTER_THRESHOLDS['min_interface_coverage']:
                    reason='unresolved_novelty_conservative_merge'
                elif identity>=CLUSTER_THRESHOLDS['cdr_identity'] and interface['score']>=CLUSTER_THRESHOLDS['interface_lddt']:
                    reason='joint_sequence_interface_near_duplicate'
                else: reason='distinct_under_registered_joint_rule'
            merged=reason!='distinct_under_registered_joint_rule'
            if merged:
                a,b=sorted((root(first['evidence_id']),root(second['evidence_id'])));parent[b]=a
            pairs.append(dict(first=first['evidence_id'],second=second['evidence_id'],cdr_identity=identity,
                              interface=interface,merged=merged,reason=reason))
    components={}
    for row in rows: components.setdefault(root(row['evidence_id']),[]).append(row['evidence_id'])
    groups={member:'context-cluster:'+digest(dict(parent_id=next(iter(parents)),members=members))
            for members in components.values() for member in members}
    result=dict(schema='h34-context-clusters-v1',parent_id=next(iter(parents)) if parents else None,
                thresholds=CLUSTER_THRESHOLDS,pairs=pairs,cluster_by_evidence=groups,
                group_by_evidence={r['evidence_id']:r['group_id'] for r in rows},
                input_hash=digest([{k:r.get(k) for k in ('evidence_id','group_id','context_id','structure','cdr_mapping','hierarchy')} for r in rows]))
    result['cluster_receipt_sha256']=digest(result)
    return result
