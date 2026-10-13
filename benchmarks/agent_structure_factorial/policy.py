"""Small executable sampling policies, distinct from immutable observed facts."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from protein_memory.memory.design_bias import canonical, sha, Ledger

class SamplingPolicy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['none', 'plausible_alternative']
    temperature: Literal[0.1, 0.2, 0.3]
    strength: Literal[0, 0.5, 1]
    site_scope: Literal['all_cdr','contact_cdr','noncontact_cdr']

    @field_validator('temperature','strength',mode='before')
    @classmethod
    def numeric(cls,value):
        if type(value) not in (int,float):raise ValueError('Policy numbers must be actual numeric values')
        return value

class QualityExpectation(BaseModel):
    model_config=ConfigDict(extra='forbid')
    test_pairs: Literal[2,3]
    min_mean_delta: float=Field(gt=0,le=1)
    min_admitted_candidates: int=Field(ge=1,le=3)

class Proposal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['propose','revise','retain','suspend','hold']
    policy: SamplingPolicy | None
    quality_expectation: QualityExpectation | None
    hypothesis: str = Field(max_length=400)
    expected_result: str = Field(max_length=240)
    contradiction: str = Field(max_length=240)
    supporting_ids: list[str] = Field(max_length=40)
    counterexample_ids: list[str] = Field(max_length=40)

class RoundResult(BaseModel):
    model_config = ConfigDict(extra='forbid')
    next_policy: SamplingPolicy | None
    reason: Literal['explore_temperature','focus_contact_cdr','focus_noncontact_cdr','retain_policy','avoid_refuted_policy','insufficient_evidence','round_quota_complete']
    evidence_ids: list[str] = Field(max_length=4)

def check_proposal(value, known):
    p = Proposal.model_validate(value).model_dump()
    if (set(p['supporting_ids']) | set(p['counterexample_ids'])) - set(known):
        raise ValueError('Unknown evidence ID')
    if (p['action'] in ('propose','revise')) != (p['policy'] is not None):
        raise ValueError('Only propose/revise carry a new executable policy')
    if (p['action'] in ('propose','revise')) != (p['quality_expectation'] is not None):
        raise ValueError('New policy must predict paired quality on multiple backbones')
    if p['quality_expectation'] and p['quality_expectation']['min_admitted_candidates']>p['quality_expectation']['test_pairs']:
        raise ValueError('Impossible admission expectation')
    return p

ALPHABET='ACDEFGHIKLMNPQRSTVWYX'
MIN_ALTERNATIVE_PROBABILITY=.05
MAX_SITES=3

def select_positions(policy, prep, sequences, native, geometry=None):
    """Use the baseline decoding prefix; never read evaluator outcomes."""
    import numpy as np
    policy=SamplingPolicy.model_validate(policy).model_dump()
    if geometry is None or geometry['coverage']<.9:raise ValueError('Required local geometry unavailable')
    scope=policy['site_scope']
    by_site={(s['chain'],s['position']):s for s in geometry['sites']}
    order=list(native['chain_order'][0])
    if sorted(order)!=sorted(prep['sequences']) or len(set(order))!=len(order):
        raise ValueError('Native chain order differs from prepared chains')
    lengths=[len(prep['sequences'][c]) for c in order]
    probs=np.asarray(native['probs'])
    sample=np.asarray(native['S'])
    if probs.shape!=(1,sum(lengths),21) or sample.shape!=(1,sum(lengths)):
        raise ValueError('Unexpected native sample shape')
    if not np.isfinite(probs).all() or (probs<0).any():raise ValueError('Invalid native probabilities')
    rows=[];offset=0
    for chain,length in zip(order,lengths):
        actual=''.join(ALPHABET[int(x)] for x in sample[0,offset:offset+length])
        if actual!=sequences[chain]:raise ValueError('Native sample does not match baseline sequence')
        for item in prep['mapping'][chain]:
            if not item['redesign']:continue
            local=by_site.get((chain,item['index']))
            if local is None:continue
            if scope=='contact_cdr' and not local['contact']:continue
            if scope=='noncontact_cdr' and local['contact']:continue
            i=item['index']-1;global_i=offset+i
            if not native['mask'][0,global_i]:raise ValueError('Editable site masked out in native sample')
            p=probs[0,global_i].astype(float)
            if abs(p.sum()-1)>1e-5:raise ValueError('Editable probabilities not normalized')
            old=sequences[chain][i];allowed=[j for j in range(20) if ALPHABET[j]!=old]
            alt=max(allowed,key=lambda j:(p[j],-j))
            if p[alt]<MIN_ALTERNATIVE_PROBABILITY:continue
            weights={old:.5,ALPHABET[alt]:2.}
            q=p.copy()
            for aa,w in weights.items():q[ALPHABET.index(aa)]*=w**policy['strength']
            q/=q.sum()
            rows.append({'chain':chain,'position':i+1,'weights':weights,
                         'baseline_sample':old,'alternative':ALPHABET[alt],
                         'baseline_old_probability':float(p[ALPHABET.index(old)]),
                         'baseline_alternative_probability':float(p[alt]),
                         'estimated_alternative_probability':float(q[alt]),
                         'estimated_local_tv':float(abs(p-q).sum()/2)})
        offset+=length
    active=policy['mode']=='plausible_alternative' and policy['strength']>0
    selected=sorted(rows,key=lambda r:(-r['estimated_local_tv'],r['chain'],r['position']))[:MAX_SITES] if active else []
    positions=[{k:r[k] for k in ('chain','position','weights')} for r in selected]
    return positions,{'policy':policy,'eligible_sites':len(rows),'selected':selected,'site_scope':scope,'geometry_sha256':geometry['structure_sha256'],
                      'selection_status':'selected' if selected else 'no_bias',
                      'interpretation':'Local reweighting estimate at baseline prefix; not full-sequence prediction.'}

def pair_facts(rows):
    """Facts come from saved artifacts, not the Agent's prose."""
    groups={}
    for r in rows:
        if r.get('pair_id'):groups.setdefault(r['pair_id'],{})[r['label']]=r
    output=[]
    for key,g in groups.items():
        b,c=g.get('baseline',{}),g.get('candidate',{})
        bs=(b.get('design') or {}).get('sequences');cs=(c.get('design') or {}).get('sequences')
        changes=None
        if bs and cs:
            if set(bs)!=set(cs) or any(len(bs[ch])!=len(cs[ch]) for ch in bs):raise ValueError('Pair sequence shape differs')
            changes=[{'chain':ch,'position':i+1,'from':a,'to':z} for ch in sorted(bs)
                     for i,(a,z) in enumerate(zip(bs[ch],cs[ch])) if a!=z]
        def facts(r):
            m=r.get('metrics') or {}
            return {'id':r.get('evidence_id'),'status':r.get('status','missing'),
                    'pair_iptm':m.get('antigen_binder_pair_iptm_mean'),
                    'admission':m.get('original_antigen_admission'),
                    'failure_stage':r.get('failure_stage')}
        output.append({'pair_id':key,'round':b.get('round',c.get('round')),
                       'baseline':facts(b),'candidate':facts(c),'actual_sequence_changes':changes,
                       'policy':(c.get('attempted_bias') or {}).get('policy'),
                       'skill_version':c.get('skill_version'),
                       'probability_change':c.get('probability_change')})
    return output

def retrieval_reference(rows, backend):
    admitted=[r for r in rows if r.get('status')=='completed' and
              (r.get('metrics') or {}).get('original_antigen_admission',{}).get('admitted')]
    if not admitted:return {'id':'source','sequences':backend.original_sequences,'structure_path':str(backend.cropped_path)}
    best=max(admitted,key=lambda r:(r['metrics']['antigen_binder_pair_iptm_mean'],r['evidence_id']))
    return {'id':best['evidence_id'],'sequences':best['design']['sequences'],
            'structure_path':best['result']['structure_path']}


def make_proposal_validator(known, has_active, locked=None):
    """Preserve a schema-valid scientific decision during format/ID correction."""
    fields=('action','policy','quality_expectation','hypothesis','expected_result','contradiction')
    first=None if locked is None else {k:locked[k] for k in fields}
    def validate(value):
        nonlocal first
        raw=value.model_dump()
        decision={k:raw[k] for k in fields}
        if first is None:first=decision
        elif decision!=first:raise ValueError('Correction must preserve all initial scientific decision fields exactly')
        p=check_proposal(raw,known)
        if p['action'] in ('retain','revise','suspend') and not has_active:
            raise ValueError('No active candidate; choose propose or hold')
    return validate
