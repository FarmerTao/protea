"""Read-only constraint audit and deterministic CDR-only MPNN inputs."""
import json,hashlib,sys
from pathlib import Path
import gemmi,numpy as np
ROOT=Path('/data/tyy/protea-antibody-panel-20261003')
reports=[]
for target in (sys.argv[1:] or ['PDL1','HER2','EGFR','IL7RA','TNF']):
 m=json.loads((ROOT/'annotation-v3'/target/'mapping.json').read_text())
 source=ROOT/'sources'/m['pdb']/(m['pdb']+'.cif')
 ss=gemmi.read_structure(str(source))
 # Source auth chain with label numbering; output uses label chain IDs.
 src={}
 for ch in ss[0]:
  for r in ch:
   if r.label_seq is not None and r.find_atom('CA','*') is not None:
    src[(r.subchain,r.label_seq)]=r
 inp=ROOT/'configure-v2'/target/'configured/intermediate_designs/cdr-complex.cif'
 st=gemmi.read_structure(str(inp));designed={};roles={}
 for auth,a in m['antibody_mapping'].items():
  label=next(x['label_ids'][0] for x in m['chains'] if x['auth_id']==auth)
  designed[label]=set(i for k,v in a['regions'].items() if k.startswith('CDR') for i in v)
  roles[label]=a['role']
 source_labels={label for item in m['chains'] for label in item['label_ids']};chain_map={}
 for ch in st[0]:
  if ch.name in source_labels:chain_map[ch.name]=ch.name;continue
  candidates=[]
  for label in source_labels:
   if label not in designed:continue
   if all((label,r.label_seq) in src and (r.label_seq in designed[label] or r.name==src[(label,r.label_seq)].name) for r in ch):
    candidates.append(label)
  if len(candidates)!=1:raise ValueError('Ambiguous output/source chain mapping')
  chain_map[ch.name]=candidates[0]
 seqs={};fixed={};mapping={};a_xyz=[];b_xyz=[];changed=[]
 for ch in st[0]:
  seq='';fr=[];maps=[]
  for i,r in enumerate(ch,1):
   pos=r.label_seq;source_chain=chain_map[ch.name];original=src[(source_chain,pos)]
   aa=gemmi.find_tabulated_residue(r.name).one_letter_code
   seq+=aa
   redesign=pos in designed.get(source_chain,set())
   maps.append({'index':i,'source_label_position':pos,'redesign':redesign})
   if not redesign:
    fr.append(i)
    if r.name!=original.name:raise ValueError(f'Fixed sequence changed {target} {ch.name}:{pos}')
    a_xyz.append(list(original['CA'][0].pos));b_xyz.append(list(r['CA'][0].pos))
   elif r.name!=original.name:changed.append(f'{ch.name}:{pos}')
   r.seqid=gemmi.SeqId(i,' ')
  seqs[ch.name]=seq;fixed[ch.name]=fr;mapping[ch.name]=maps
 a=np.array(a_xyz);b=np.array(b_xyz);aa=a-a.mean(0);bb=b-b.mean(0);u,_,vt=np.linalg.svd(bb.T@aa);rot=u@np.diag([1,1,np.linalg.det(u@vt)])@vt
 rms=float(np.sqrt(np.mean(np.sum((bb@rot-aa)**2,axis=1))))
 out=ROOT/'mpnn-witness-v3'/target;out.mkdir(parents=True,exist_ok=False)
 pdb=out/'complex.pdb';pdb_text=st.make_pdb_string()
 if not pdb_text or '\x00' in pdb_text:raise ValueError('Invalid PDB serialization')
 temp=out/'complex.pdb.writing'
 with temp.open('x') as f:
  f.write(pdb_text);f.flush();__import__('os').fsync(f.fileno())
 if temp.read_text()!=pdb_text:raise ValueError('PDB write/read mismatch')
 temp.rename(pdb)
 if pdb.read_text()!=pdb_text:raise ValueError('PDB final readback mismatch')
 (out/'fixed.json').write_text(json.dumps({'complex':fixed}))
 result={'target':target,'scientific':False,'input_cif':str(inp),'input_sha256':hashlib.sha256(inp.read_bytes()).hexdigest(),'pdb_path':str(pdb),'sequences':seqs,'mapping':mapping,'designed_chains':sorted(k for k,v in chain_map.items() if v in designed),'roles':{k:roles[v] for k,v in chain_map.items() if v in roles},'source_chain_map':chain_map,'fixed_ca_rmsd_after_alignment':rms,'fixed_sequence_preserved':True,'changed_cdr_positions':changed,'status':'mpnn_input_ready'}
 (out/'input.json').write_text(json.dumps(result,indent=2));reports.append({k:result[k] for k in ['target','fixed_ca_rmsd_after_alignment','fixed_sequence_preserved','status']})
print(json.dumps(reports),flush=True)
