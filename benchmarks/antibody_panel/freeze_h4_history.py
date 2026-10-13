"""Freeze five H1 and twenty audited H3 records as one shared, immutable pool."""
from __future__ import annotations
import hashlib,json,pathlib,time,os
ROOT=pathlib.Path('/home/zkln/.opendde_harness/protea/antibody-panel-20261004')
H1=ROOT/'history-freeze-v1/manifest.json'
H3=ROOT/'h3-history-runtime-fixed-v1'
OUT=ROOT/'H4-shared-history-v1'
H1_SHA='b9400b24afa0fcab80bd731e31cafad98557fbeebd11dff2ab25e7f92639c507'
PLAN_SHA='e6e7ebdbc3ade7025bcda670afc48aaa611c2d7c3953b0313178ff74150a44db'
TARGETS=['PDL1','HER2','EGFR','IL7RA','TNF']
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(pathlib.Path(p).read_text())
def ref(p):p=pathlib.Path(p);return {'path':str(p),'sha256':sha(p)}
def fact(row):
    d={k:row[k] for k in ('target','case_id','operation','parameters','quality_pass','score','status','conditioning_context_sha256')}
    d['result_sequences']=row['sequences'];d['fixed_ca_rmsd_by_chain']=row['metrics'].get('fixed_ca_rmsd_by_chain')
    d['limitation']='Predicted complex quality only; no measured binding or causal design effect.'
    return json.dumps(d,sort_keys=True,separators=(',',':'))
def main():
    if OUT.exists():raise RuntimeError('H4 freeze already exists; never overwrite')
    assert sha(H1)==H1_SHA and sha(H3/'plan.json')==PLAN_SHA
    h1=read(H1);plan=read(H3/'plan.json');cases=[]
    plan_by={x['target']:x for x in plan['targets']}
    assert set(plan_by)==set(TARGETS)
    h1_by={x['target']:x for x in h1['records']};assert set(h1_by)==set(TARGETS)
    for target in TARGETS:
        source=h1_by[target];r=read(source['files']['refold_result']['path']);m=source['metrics']
        assert sha(source['files']['refold_result']['path'])==source['files']['refold_result']['sha256']
        assert sha(r['structure_path'])==r['structure_sha256']
        inp=read(source['files']['mpnn_input']['path']);heavy=[c for c,role in inp['roles'].items() if role=='H'];assert len(heavy)==1
        context=hashlib.sha256(json.dumps({'source_structure_sha256':plan_by[target]['source_structure_sha256'],'cdr_mapping':inp['mapping'],'roles':inp['roles']},sort_keys=True).encode()).hexdigest()
        case={'case_id':f'H4-{target}-H1','target':target,'source':'H1','operation':'constrained_de_novo_diffusion','parameters':{'sampling_steps':'H1_source_recorded','generator_seed':source['generator_seed'],'mpnn_seed':source['mpnn_seed'],'refold_seed':source['refold_seed']},'status':'completed','score':m['antigen_binder_pair_iptm_mean'],'quality_pass':bool(m['sequence_binding_verified'] and m['has_clash'] is False and 70<=m['binder_plddt_0_100']<=100),'metrics':m,'sequences':r['sequences'],'heavy_chain':heavy[0],'structure':ref(r['structure_path']),'result':ref(source['files']['refold_result']['path']),'conditioning_context_sha256':context,'consumed_parent':None}
        case['content']=fact(case);case['content_sha256']=hashlib.sha256(case['content'].encode()).hexdigest();cases.append(case)
        d=H3/('h3-history-runtime-fixed-v1-'+target);st=read(d/'status.json')
        assert st['status']=='completed' and st['attempted']==4 and st['failed_attempts']==0 and not pathlib.Path('/proc',str(st['pid'])).exists()
        rows=[json.loads(x) for x in (d/'attempts.jsonl').read_text().splitlines()];assert len(rows)==4
        for i,row in enumerate(rows):
            assert row['status']=='completed' and row['target']==target
            z=row['result'];metrics=read(z['metrics_path']);assert z['sequences']==read(z['design_path'])['sequences']
            for key,path in [('design_sha256','design_path'),('metrics_sha256','metrics_path'),('structure_sha256','structure_path'),('evaluation_request_sha256','evaluation_request')]:assert sha(z[path])==z[key]
            assert metrics['target']==target and metrics['sequence_binding_verified'] is True and z['score']==metrics['antigen_binder_pair_iptm_mean']
            assert z['quality_pass']==bool(metrics['has_clash'] is False and 70<=metrics['binder_plddt_0_100']<=100 and 0<=z['score']<=1)
            if i<2:assert row['consumed_parent'] is None and row['operation']=='constrained_de_novo_diffusion';consumed=None
            else:assert row['operation']=='source_CDR_single_edit' and read(z['design_path'])['parent_id']=='source';consumed='source'
            case={'case_id':f'H4-{target}-{row["attempt"]}','target':target,'source':'H3','operation':row['operation'],'parameters':row['parameters'],'status':'completed','score':z['score'],'quality_pass':z['quality_pass'],'metrics':metrics,'sequences':z['sequences'],'heavy_chain':heavy[0],'structure':ref(z['structure_path']),'result':ref(z['design_path']),'evaluation_request':ref(z['evaluation_request']),'conditioning_context_sha256':context,'consumed_parent':consumed}
            case['content']=fact(case);case['content_sha256']=hashlib.sha256(case['content'].encode()).hexdigest();cases.append(case)
    assert len(cases)==25 and all(sum(x['target']==t for x in cases)==5 for t in TARGETS)
    manifest={'status':'frozen','kind':'antibody-H4-shared-history-v1','created_at':time.time(),'scientific_cohort':False,'common_to_both_arms':True,'source_H1_sha256':H1_SHA,'source_H3_plan_sha256':PLAN_SHA,'source_H3_registration_sha256':'838643b38c21e5076c874911ece320d9c3a843c82205c01d780c8913ef645b14','historical_refolds':25,'H2_failed_excluded':True,'cases':cases}
    OUT.mkdir(parents=True,exist_ok=False)
    p=OUT/'manifest.json';p.write_text(json.dumps(manifest,sort_keys=True,indent=2)+'\n')
    (OUT/'status.json').write_text(json.dumps({'manifest_sha256':sha(p),'cases':25,'targets':5,'source_H1_records':5,'source_H3_records':20},indent=2)+'\n')
    print(json.dumps({'manifest_sha256':sha(p),'cases':25,'targets':5,'max_case_bytes':max(len(x['content'].encode()) for x in cases)},sort_keys=True))
if __name__=='__main__':main()
