from pathlib import Path
ROOT=Path('/data/tyy/protea-structure-factorial-h12b-20261007')
RUNTIME=ROOT/'runtime-science-v1'
PY='/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python'
ARMS=('text','text_cards','local_text','local_cards','local_cards_dream')
SEEDS=(114,115,116)
GPUS=('GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596','GPU-4b61613d-f396-13c5-5b03-6e184232c536','GPU-6c8be731-9da3-9bec-7c19-f96f1fd36159')
ORDERS={114:ARMS,115:ARMS[2:]+ARMS[:2],116:ARMS[4:]+ARMS[:4]}
def validate(r,smoke=False):
    assert r['arm'] in ARMS and r['target']=='PDL1'
    assert r['completion_token_limit']==100000 and r['provider_call_limit']==36
    assert r['model']=='deepseek/deepseek-v4-flash' and r['sources']
    if smoke:
        assert r['kind']=='engineering_excluded' and (r['rounds'],r['comparisons_per_round'])==(1,1)
        assert '/engineering/' in r['output'] and r['seed']==902
    else:
        assert r['kind']=='h12b-structure-factorial' and r['status']=='frozen'
        assert r['seed'] in SEEDS and (r['rounds'],r['comparisons_per_round'])==(10,2)

WITNESS_ROOT=Path('/data/tyy/protea-structure-factorial-h12-20261007')
