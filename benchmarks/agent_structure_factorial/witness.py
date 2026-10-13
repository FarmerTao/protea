"""Read actual excluded witness; CPU fixtures cannot satisfy this gate."""
import json
from pathlib import Path
import numpy as np
from .config import ROOT,WITNESS_ROOT
from .bank import verify,digest
def check():
    folder=WITNESS_ROOT/'engineering/h12-engineering-a1'
    state=json.loads((folder/'run-status.json').read_text())
    assert state['status']=='completed' and state['worker_exit_code']==0
    rows=[json.loads(x) for x in (folder/'evaluation-slots.jsonl').read_text().splitlines()]
    assert len(rows)==2 and all(x['status']=='completed' for x in rows)
    b,c=rows;assert b['design']['backbone_id']==c['design']['backbone_id']
    assert b['design']['seed']==c['design']['seed'] and b['design']['temperature']==c['design']['temperature']
    assert c['attempted_bias']['effective_nonzero'] and c['design']['positions']
    receipt=json.loads(Path(c['design']['sampler_receipt_path']).read_text())
    assert np.count_nonzero(receipt['actual_bias'])>0 and receipt['probs_finite']
    assert c['probability_change']['max_abs_delta']>0
    from .features import geometry
    from .policy import select_positions
    prep=json.loads((Path(b['design']['mpnn_input_path'])/'input.json').read_text())
    g=geometry(prep['pdb_path'],prep)
    with np.load(b['design']['probabilities_path']) as native:
        selected,_=select_positions(c['attempted_bias']['policy'],prep,b['design']['sequences'],native,g)
    assert selected==c['design']['positions']
    decisions=[json.loads(x) for x in (folder/'agent-decisions.jsonl').read_text().splitlines()]
    if not decisions[0].get('response'):
        schema=json.loads((WITNESS_ROOT/'engineering/schema-a2/result.json').read_text())
        assert schema['status']=='passed' and schema['new_folds']==0 and schema['new_tool_calls']==0
        from .policy import RoundResult
        RoundResult.model_validate(schema['response'])
        assert schema['budget']['budget_debit_tokens']<=100000 and schema['budget']['recorded_calls']<=36
    assert (folder/'provider-outputs.jsonl').is_file()
    for p in (WITNESS_ROOT/'shared-bank/902').glob('*.json'):verify(json.loads(p.read_text()))
    import asyncio
    from .bank import SharedBank
    bank=SharedBank(WITNESS_ROOT/'shared-bank/902',None)
    async def must_not_execute():raise AssertionError('Cache reuse ran a model')
    for p in bank.root.glob('*.json'):
        entry,reused=asyncio.run(bank.obtain(p.stem,must_not_execute));assert reused
    history=json.loads((WITNESS_ROOT/'shared-bank/902/fixed-history.json').read_text())['value']
    verify({'artifact_hashes':history['artifact_hashes']})
    from .features import history_for
    from .config import ARMS
    for arm in ARMS:history_for(history,arm)
    assert (folder/'laya.jsonl').exists()
    # A real hold is valid; a failed model/service call is never a hold.
    import sqlite3
    with sqlite3.connect('file:'+str(folder/'memory.sqlite3')+'?mode=ro',uri=True) as db:
        dreams=[json.loads(x[0]) for x in db.execute("SELECT payload FROM events WHERE kind='dream'")]
    assert dreams and all(x['status'] in ('completed','hold') for x in dreams)
    return {'status':'passed','real_refolds_excluded':2,'sequence_changed':b['design']['sequences']!=c['design']['sequences'],
        'probability_change':c['probability_change'],'dream':dreams}
if __name__=='__main__':print(json.dumps(check(),indent=2))
