"""One-time H4 text + native sequence index over the same 25 frozen cases."""
from __future__ import annotations
import hashlib,json,pathlib,time
from protein_memory.protein import ESMEmbedder
from protein_memory.remote import RemoteMemoryStore
ROOT=pathlib.Path('/home/zkln/.opendde_harness/protea/antibody-panel-20261004')
MAN=ROOT/'H4-shared-history-v1/manifest.json'
EXPECTED='9aa38157e271bbd173e63c05468ea1cc88fb2666ebb241aaaeff88e2c65ea1bc'
OUT=ROOT/'H4-index-v1'
MODEL=pathlib.Path('/data/tyy/cache/models--facebook--esm2_t12_35M_UR50D/snapshots/6fbf070e65b0b7291e7bbcd451118c216cff79d8')
STORE=RemoteMemoryStore(base_url='http://127.0.0.1:18827',scope='antibody-panel-H4-v1',app_id='protein-design',agent_id='antibody-panel-H4-import-v1',timeout=240)
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def main():
    assert sha(MAN)==EXPECTED
    m=json.loads(MAN.read_text());cases=m['cases'];assert m['common_to_both_arms'] and len(cases)==25
    assert len({c['case_id'] for c in cases})==25
    if OUT.exists():raise RuntimeError('H4 index identity exists; never reindex')
    OUT.mkdir(parents=True)
    emb=ESMEmbedder(str(MODEL),model_id=MODEL.name,device='cpu')
    rows=[]
    for case in cases:
        for name in ('structure','result'):
            assert sha(case[name]['path'])==case[name]['sha256'],(case['case_id'],name)
        assert hashlib.sha256(case['content'].encode()).hexdigest()==case['content_sha256']
        seq=case['sequences'][case['heavy_chain']]
        vector=emb.encode(seq)
        rec=STORE.remember(case['content'],target=case['target'],conditions={'protocol':'antibody-panel-H4-v1','conditioning_context_sha256':case['conditioning_context_sha256']},sequence=seq,embedding=vector,embedding_model=emb.model_id,structure_path=case['structure']['path'],metadata={'canonical_case_id':case['case_id'],'history_manifest_sha256':EXPECTED,'scientific':False})
        rid=rec['id'];assert rid
        row={'case_id':case['case_id'],'target':case['target'],'record_id':rid,'heavy_sequence_sha256':hashlib.sha256(seq.encode()).hexdigest(),'content_sha256':case['content_sha256'],'structure_sha256':case['structure']['sha256'],'embedding_dimensions':len(vector),'model_id':emb.model_id,'indexed_at':time.time()}
        rows.append(row);(OUT/(case['case_id']+'.json')).write_text(json.dumps(row,indent=2)+'\n')
        print(json.dumps({'case_id':case['case_id'],'target':case['target'],'record_id':rid}),flush=True)
    assert len(rows)==25
    (OUT/'index.json').write_text(json.dumps({'manifest_sha256':EXPECTED,'scope':'antibody-panel-H4-v1','records':rows},indent=2)+'\n')
    print(json.dumps({'status':'complete','records':25,'index_sha256':sha(OUT/'index.json')}),flush=True)
if __name__=='__main__':main()
