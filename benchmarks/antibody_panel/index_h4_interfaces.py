"""Role-specific Foldseek views for the same immutable H4 canonical cases."""
from __future__ import annotations
import copy,hashlib,json,pathlib
import gemmi
from protein_memory.remote import RemoteMemoryStore
ROOT=pathlib.Path('/home/zkln/.opendde_harness/protea/antibody-panel-20261004')
SOURCE=pathlib.Path('/data/tyy/protea-antibody-panel-20261003')
MAN=ROOT/'H4-shared-history-v1/manifest.json';EXPECTED='9aa38157e271bbd173e63c05468ea1cc88fb2666ebb241aaaeff88e2c65ea1bc'
INDEX=ROOT/'H4-index-v1/index.json';OUT=ROOT/'H4-interface-index-v1'
STORE=RemoteMemoryStore(base_url='http://127.0.0.1:18827',scope='antibody-panel-H4-interface-v1',app_id='protein-design',agent_id='antibody-panel-H4-interface-import-v1',timeout=240)
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def pair_view(path,a,b,out):
    structure=gemmi.read_structure(str(path));assert {a,b}<={c.name for c in structure[0]}
    pair=copy.deepcopy(structure)
    for name in [c.name for c in pair[0] if c.name not in {a,b}]:pair[0].remove_chain(name)
    assert {c.name for c in pair[0]}=={a,b}
    out.write_text(pair.make_mmcif_document().as_string())
    assert {c.name for c in gemmi.read_structure(str(out))[0]}=={a,b}
    return sha(out)
def main():
    assert sha(MAN)==EXPECTED
    m=json.loads(MAN.read_text());idx=json.loads(INDEX.read_text());assert idx['manifest_sha256']==EXPECTED
    by_case={r['case_id']:r['record_id'] for r in idx['records']};assert len(by_case)==25
    if OUT.exists():raise RuntimeError('H4 interface index already exists; never duplicate')
    OUT.mkdir(parents=True)
    rows=[]
    for target in ['PDL1','HER2','EGFR','IL7RA','TNF']:
        annotation=json.loads((SOURCE/'annotation-v3'/target/'mapping.json').read_text())
        prep=json.loads((ROOT/'mpnn-cropped-v1'/target/'input.json').read_text())
        source_path=ROOT/'cropped-source-v3'/target/(annotation['pdb']+'.cif')
        inverse={source_label:out_chain for out_chain,source_label in prep.get('source_chain_map',{c:c for c in prep['sequences']}).items()}
        antigens=[c['auth_id'] for c in annotation['chains'] if c['auth_id'] not in annotation['antibody_mapping']]
        binders=list(annotation['antibody_mapping'])
        base=OUT/target;base.mkdir()
        for case in [x for x in m['cases'] if x['target']==target]:
            assert sha(case['structure']['path'])==case['structure']['sha256']
            cdir=base/case['case_id'];cdir.mkdir()
            for antigen in antigens:
                antigen_label=next(x['label_ids'][0] for x in annotation['chains'] if x['auth_id']==antigen)
                out_antigen=inverse[antigen_label]
                for binder in binders:
                    binder_label=next(x['label_ids'][0] for x in annotation['chains'] if x['auth_id']==binder)
                    out_binder=inverse[binder_label]
                    assert out_binder in prep['roles']
                    pair=f'{antigen}-{binder}';query=cdir/f'query-{pair}.cif';view=cdir/f'case-{pair}.cif'
                    qsha=pair_view(source_path,antigen,binder,query)
                    vsha=pair_view(pathlib.Path(case['structure']['path']),out_antigen,out_binder,view)
                    rec=STORE.remember('Representation-only antigen-binder interface view of '+by_case[case['case_id']],target=target,conditions={'protocol':'antibody-panel-H4-v1','conditioning_context_sha256':case['conditioning_context_sha256']},structure_path=str(view),metadata={'canonical_case_id':by_case[case['case_id']],'history_manifest_sha256':EXPECTED,'roles':{out_antigen:'antigen',out_binder:'binder'},'scientific':False})
                    assert rec['id']
                    row={'target':target,'case_id':case['case_id'],'canonical_record_id':by_case[case['case_id']],'auxiliary_record_id':rec['id'],'pair':pair,'query_structure':str(query),'query_sha256':qsha,'case_structure':str(view),'case_sha256':vsha,'query_roles':{antigen:'antigen',binder:'binder'},'case_roles':{out_antigen:'antigen',out_binder:'binder'}}
                    rows.append(row)
                    (cdir/f'index-{pair}.json').write_text(json.dumps(row,indent=2)+'\n')
                    print(json.dumps({'target':target,'case_id':case['case_id'],'pair':pair,'auxiliary_record_id':rec['id']}),flush=True)
    (OUT/'index.json').write_text(json.dumps({'history_manifest_sha256':EXPECTED,'new_outcomes':0,'interfaces':rows},indent=2)+'\n')
    print(json.dumps({'status':'complete','views':len(rows),'index_sha256':sha(OUT/'index.json')}),flush=True)
if __name__=='__main__':main()
