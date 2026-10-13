"""Antigen--binder pair metrics. H--L association is never binding score."""
import collections,json,math
from pathlib import Path


def aligned_rmsd(a,b):
    import numpy as np
    a=np.asarray(a,float);b=np.asarray(b,float)
    if a.shape!=b.shape or len(a)<3 or not np.isfinite(a).all() or not np.isfinite(b).all():raise ValueError('Invalid fixed region correspondence')
    a=a-a.mean(0);b=b-b.mean(0);u,_,v=np.linalg.svd(b.T@a);rot=u@np.diag([1,1,np.linalg.det(u@v)])@v
    return float(np.sqrt(np.mean(np.sum((b@rot-a)**2,axis=1))))

def interface_metrics(sequences,binder_chains,confidence,full):
    names=list(sequences);n=len(names);binder=set(binder_chains);antigen=set(names)-binder
    if not binder or not antigen or not binder<=set(names):raise ValueError('Explicit binder and antigen chain sets required')
    counts=collections.Counter(full['token_asym_id'])
    if counts!={i:len(sequences[name]) for i,name in enumerate(names)}:raise ValueError('Token/chain order differs from native request')
    pairs=confidence['chain_pair_iptm'];plddt=confidence['chain_plddt']
    if len(pairs)!=n or any(len(row)!=n for row in pairs) or len(plddt)!=n:raise ValueError('Confidence dimensions differ')
    if any(type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=1 for row in pairs for x in row):raise ValueError('Invalid chain pair ipTM units')
    if any(type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=1 for x in plddt):raise ValueError('Invalid chain pLDDT units')
    selected=[{'binder':b,'antigen':a,'iptm':float((pairs[names.index(b)][names.index(a)]+pairs[names.index(a)][names.index(b)])/2)} for b in sorted(binder) for a in sorted(antigen)]
    return {'antigen_binder_pair_iptm_mean':sum(x['iptm'] for x in selected)/len(selected),'pairs':selected,
            'binder_plddt_0_100':100*sum(plddt[names.index(b)]*len(sequences[b]) for b in binder)/sum(len(sequences[b]) for b in binder),'has_clash':confidence['has_clash']}

def evaluate(root,target,mpnn_version='v2',refold_version='v2',output_root=None,*,mpnn_dir=None,refold_dir=None,source_root=None):
    import gemmi
    root=Path(root);source_root=Path(source_root or root)
    mp=Path(mpnn_dir) if mpnn_dir else root/('mpnn-witness-'+mpnn_version)/target
    base=Path(refold_dir) if refold_dir else Path(output_root or root)/('refold-witness-'+refold_version)/target
    prep=json.loads((mp/'input.json').read_text());result=json.loads((base/'evaluation/result.json').read_text());seqs=result['sequences']
    request=json.loads((base/'evaluation/sequence-only.json').read_text());native={i:p['proteinChain']['sequence'] for p in request['sequences'] for i in p['proteinChain']['id']}
    if native!=seqs:raise ValueError('Native request mismatch')
    conf=json.loads(Path(result['confidence_paths'][0]).read_text());full=json.loads(Path(result['atom_confidence_path']).read_text())
    metrics=interface_metrics(seqs,prep['roles'],conf,full)
    pred=gemmi.read_structure(result['structure_path']);pc={c.name:c for c in pred[0]}
    for name,seq in seqs.items():
        observed=''.join(gemmi.find_tabulated_residue(r.name).one_letter_code for r in pc[name])
        if observed!=seq:raise ValueError('Independent structure sequence mismatch')
    mapping=json.loads((source_root/'annotation-v3'/target/'mapping.json').read_text())
    source=gemmi.read_structure(str(source_root/'sources'/mapping['pdb']/(mapping['pdb']+'.cif')))
    src={(r.subchain,r.label_seq):r for c in source[0] for r in c if r.label_seq is not None}
    fixed={}
    for ch,rows in prep['mapping'].items():
        a=[];b=[]
        for item in rows:
            if item['redesign']:continue
            orig=src[(prep.get('source_chain_map',{}).get(ch,ch),item['source_label_position'])]
            out=pc[ch][item['index']-1]
            if orig.name!=out.name:raise ValueError('Fixed sequence changed')
            a.append(list(orig['CA'][0].pos));b.append(list(out['CA'][0].pos))
        fixed[ch]=aligned_rmsd(a,b)
    metrics.update(target=target,scientific=False,fixed_ca_rmsd_by_chain=fixed,quality_rule_status='engineering-only; scientific protocol pending freeze',sequence_binding_verified=True)
    return metrics
if __name__=='__main__':
    import sys
    root=Path(sys.argv[1]);target=sys.argv[2];version='v3' if target=='EGFR' else 'v2'
    value=evaluate(root,target,version,version)
    out=root/('refold-witness-'+version)/target/'metrics.json'
    with out.open('x') as f:json.dump(value,f,indent=2)
    print(json.dumps(value))
