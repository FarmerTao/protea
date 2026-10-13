"""One bounded whole-trajectory view; all raw pairs stay available to Dream."""
from collections import Counter
from .bias import canonical, sha

CHOICES = {
    'review': 'This multi-round experience has a change, repeated problem or unresolved observation worth explaining. A useful Skill is not required.',
    'hold': 'No new experience worth explaining beyond the last completed reflection.',
    'uncertain': 'Cannot yet decide reflection value; accumulate this experience for the next opportunity.',
}

def build_episode(rows, round_index, cursor, skills, last_action):
    if not 0 <= cursor <= len(rows) <= 40 or not 1 <= round_index <= 10:
        raise ValueError('Unregistered episode bounds')
    groups = {}
    for r in rows:
        if r.get('pair_id'): groups.setdefault(r['pair_id'], []).append(r)
    pairs = []
    params = []
    reasons = Counter()
    stages = Counter()
    for pair, facts in groups.items():
        labels = {r.get('label'): r for r in facts}
        base, candidate = labels.get('baseline', {}), labels.get('candidate', {})
        bseq = (base.get('design') or {}).get('sequences')
        cseq = (candidate.get('design') or {}).get('sequences')
        equality = None if not bseq or not cseq else bseq == cseq
        arg = candidate.get('attempted_bias') or candidate.get('attempted_arguments') or {}
        signature = sha({k: arg.get(k) for k in ('temperature','strength','positions','skill_version')})
        params.append(signature)
        nonzero = arg.get('effective_nonzero')
        if nonzero is None:
            nonzero = (arg.get('strength') or 0) > 0 and any(w != 1 for p in (arg.get('positions') or []) for w in p.get('weights', {}).values())
        values = []
        for r in (base, candidate):
            m = r.get('metrics') or {}
            gate = m.get('original_antigen_admission') or {}
            score = m.get('antigen_binder_pair_iptm_mean')
            values.append([r.get('status','missing'), None if score is None else round(score,5), gate.get('admitted')])
            if gate.get('reason'): reasons[gate['reason']] += 1
            if r.get('failure_stage'): stages[r['failure_stage']] += 1
        # Every pair appears once. Alias -> exact evidence IDs in source below.
        pairs.append([candidate.get('round',base.get('round')), values, equality, bool(nonzero)])
    rounds = []
    for ri in range(1, round_index + 1):
        rs = [r for r in rows if r.get('round') == ri]
        ps = [p for p in pairs if p[0] == ri]
        admitted = [r['metrics']['antigen_binder_pair_iptm_mean'] for r in rs
                    if (r.get('metrics') or {}).get('original_antigen_admission', {}).get('admitted')]
        rounds.append([ri, sum(r['status']=='completed' for r in rs),sum(r['status']=='failed' for r in rs),
                       sum(r['status']=='not_attempted' for r in rs), len(admitted),
                       sum(p[2] is True for p in ps),sum(p[2] is False for p in ps),sum(p[2] is None for p in ps),
                       sum(p[3] for p in ps),round(max(admitted),5) if admitted else None])
    new = rows[cursor:]
    new_ids = {r['evidence_id'] for r in new}
    new_settings, prior_settings = set(), set()
    for facts, signature in zip(groups.values(), params):
        bucket = new_settings if any(r['evidence_id'] in new_ids for r in facts) else prior_settings
        bucket.add(signature)
    view = {
        'task':'Decide whether the complete experience is worth Dream reflection; do not predict Skill benefit.',
        'round_columns':'round,scored,failed,unused,admitted,same_seq,different_seq,unknown_seq,nonzero_requests,best_admitted_score',
        'all_rounds':rounds,
        'new_since_reflection':{'from_round':min((r.get('round',0) for r in new),default=None),'slots':len(new),
                                'scored':sum(r['status']=='completed' for r in new),
                                'failed':sum(r['status']=='failed' for r in new),
                                'unused':sum(r['status']=='not_attempted' for r in new),
                                'admitted':sum(bool((r.get('metrics') or {}).get('original_antigen_admission',{}).get('admitted')) for r in new),
                                'new_parameter_settings':len(new_settings-prior_settings)},
        'last_dream_action':last_action,'candidate_versions':len(skills),
        'parameter_settings':len(set(params)), 'parameter_changes':sum(a!=b for a,b in zip(params,params[1:])),
        'admission_reasons':dict(reasons),'failure_stages':dict(stages),
        'unresolved':{'nonzero_same_sequence_pairs':sum(p[3] and p[2] is True for p in pairs),
                      'nonzero_different_sequence_pairs':sum(p[3] and p[2] is False for p in pairs),
                      'unknown_pairs':sum(p[2] is None for p in pairs)},
        'note':'All rounds included. Requests are not consumption. Same sequence does not disprove probability bias. Scores are uncalibrated proxies.',
    }
    if len(canonical(view).encode()) > 2400: raise ValueError('Whole episode exceeds budget; no truncation')
    source={'raw_rows_sha256':sha(rows),'raw_rows_count':len(rows),
            'round_evidence_ids':{str(ri):[r['evidence_id'] for r in rows if r.get('round')==ri] for ri in range(1,round_index+1)},
            'pair_details':pairs,'cursor':cursor}
    return view, source
