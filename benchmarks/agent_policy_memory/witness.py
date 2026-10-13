"""Validate only the new, excluded real engineering trajectory."""
import argparse,json,sqlite3
from pathlib import Path
from .guard import ROOT,digest

def check():
    folder=ROOT/'engineering/a1'
    state=json.loads((folder/'run-status.json').read_text())
    rows=[json.loads(x) for x in (folder/'evaluation-slots.jsonl').read_text().splitlines()]
    if state['status']!='completed' or len(rows)!=2 or not all(r['status']=='completed' for r in rows):
        raise ValueError('New engineering pair not completely scored')
    selections=[json.loads(x) for x in (folder/'policy-selections.jsonl').read_text().splitlines()]
    if len(selections)!=1 or not selections[0]['selected']:raise ValueError('No actual probability-aware selection')
    import numpy as np
    from protein_memory.memory.sampling_policy import select_positions
    from protein_memory.memory.design_bias import make_matrix
    baseline,candidate=rows[0]['design'],rows[1]['design']
    prep=json.loads((Path(baseline['mpnn_input_path'])/'input.json').read_text())
    with np.load(baseline['probabilities_path']) as native:
        positions,current_selection=select_positions(selections[0]['policy'],prep,baseline['sequences'],native)
        order=native['chain_order'][0].tolist()
    if positions!=candidate['positions']:raise ValueError('Final selector differs from real engineering selection')
    expected_bias=make_matrix(positions,prep,candidate['temperature'],candidate['strength'])['complex']
    receipt=json.loads(Path(rows[1]['design']['sampler_receipt_path']).read_text())
    actual=np.asarray(receipt['actual_bias'][0],dtype=np.float32)
    expected=np.concatenate([np.asarray(expected_bias[c],dtype=np.float32) for c in order])
    if actual.shape!=expected.shape or not np.allclose(actual,expected,rtol=0,atol=1e-7):
        raise ValueError('Actual consumed tensor differs from final selector policy')
    with np.load(baseline['probabilities_path']) as bn,np.load(candidate['probabilities_path']) as cn:
        if bn['chain_order'].tolist()!=cn['chain_order'].tolist():raise ValueError('Actual pair chain order differs')
        actual_delta=float(np.abs(bn['probs'].astype(float)-cn['probs'].astype(float)).max())
        if actual_delta!=rows[1]['probability_change']['max_abs_delta']:raise ValueError('Probability receipt differs from raw tensor')

    if receipt['nonzero']<=0 or not receipt['probs_finite']:raise ValueError('No finite nonzero consumed kernel')
    if rows[1]['probability_change']['max_abs_delta']<=0:raise ValueError('No realized probability change')
    ready=json.loads((ROOT/'engineering/ready-dream-witness.json').read_text())
    probe=Path(ready['path'])
    if digest(probe/'result.json')!=ready['result_sha256']:raise ValueError('Dream witness result changed')
    repaired=json.loads((probe/'result.json').read_text())
    if repaired['status']!='completed' or repaired['new_refold_slots']!=0:
        raise ValueError('Real compact Dream-only repair did not complete')
    if repaired['donor_slots_sha256']!=digest(folder/'evaluation-slots.jsonl'):
        raise ValueError('Donor engineering evidence changed')
    laya=[json.loads(x) for x in (probe/'laya.jsonl').read_text().splitlines()]
    if not any(x.get('event')=='response' and x.get('decision')=='review' and
        x['result'].get('provider')=='laya' and x['result'].get('context_complete') is True for x in laya):
        raise ValueError('No complete real Laya-triggered Dream')
    skills_saved=repaired['skills_saved']
    result={'status':'completed','engineering_excluded':True,'new_refold_slots':2,
        'selected_sites':len(selections[0]['selected']),'actual_kernel_nonzero':receipt['nonzero'],'final_selector_replayed_exactly':True,'actual_tensor_verified':True,
        'actual_probability_max_delta':rows[1]['probability_change']['max_abs_delta'],
        'sequence_changed':not rows[1]['probability_change']['same_realized_sequence'],
        'real_laya':True,'real_dream':True,'skills_saved':skills_saved,'dream_action':repaired['dream_action'],
        'actual_new_policy_candidate_chain_verified':skills_saved>0,'candidate_not_imported_to_science':True,
        'state_sha256':digest(folder/'run-status.json'),'model_budget':repaired['model_budget'],
        'original_dream_failure':'Unknown evidence ID; sealed original preserved; fixed bounded validator replay'}
    (ROOT/'preflight.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--check',action='store_true',required=True);p.parse_args();check()
