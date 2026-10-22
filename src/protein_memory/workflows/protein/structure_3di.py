"""Pinned CPU Foldseek 3Di extraction, with exact source/chain bindings.

This derives a structural representation, not an affinity observation. The
documented commands are createdb, lndb DB_h DB_ss_h, convert2fasta DB_ss FASTA.
An AA FASTA from the same DB independently checks chain identity and sequence.
Every structure/tool/parameter identity receives at most one extraction attempt.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.protein"


import argparse
import copy
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from .features import digest, exclusive, ref, verify


SCHEMA='h34-3di-v1'
ALPHABET=set('ACDEFGHIKLMNPQRSTVWYXacdefghiklmnpqrstvwyx')
DOCUMENTATION=(
    'https://github.com/mheinzinger/ProstT5#-how-to-derive-3di-sequences-from-structures',
    'https://github.com/steineggerlab/foldseek/blob/master/src/strucclustutils/structcreatedb.cpp',
    'https://github.com/steineggerlab/foldseek/blob/master/src/commons/LocalParameters.cpp',
)


def parse_fasta(text):
    records={}; identity=None
    for line in text.splitlines():
        line=line.strip()
        if not line: continue
        if line.startswith('>'):
            identity=line[1:].split()[0] if line[1:].strip() else ''
            if not identity or identity in records: raise ValueError('Empty or duplicate FASTA identity')
            records[identity]=''
        else:
            if identity is None or any(x.isspace() for x in line): raise ValueError('Invalid FASTA sequence line')
            records[identity]+=line
    if not records or any(not value for value in records.values()): raise ValueError('Empty FASTA sequence')
    return records


def coordinate_chains(path):
    """Canonical modeled residues with CA atoms, matching coordinate-derived 3Di."""
    import gemmi
    structure=gemmi.read_structure(str(path))
    if len(structure)!=1: raise ValueError('3Di utility requires one explicit coordinate model')
    is_pdb=Path(path).suffix.lower()=='.pdb'; rows=[]
    for chain in structure[0]:
        groups={}
        for residue in chain:
            info=gemmi.find_tabulated_residue(residue.name)
            if not info.is_amino_acid() or not any(atom.name=='CA' for atom in residue): continue
            if not is_pdb and residue.label_seq is None: continue
            letter=info.one_letter_code
            if letter not in 'ACDEFGHIKLMNPQRSTVWY':
                raise ValueError('Noncanonical coordinate residue requires an explicit sequence mapping')
            label=chain.name if is_pdb else residue.subchain
            groups.setdefault(label,[]).append((residue,letter))
        for label,residues in groups.items():
            identities=[dict(auth_seq_id=r.seqid.num,insertion_code=str(r.seqid.icode).strip(),
                             label_seq_id=r.label_seq) for r,_ in residues]
            if len({digest(x) for x in identities})!=len(identities):
                raise ValueError('Ambiguous residue identity in source chain')
            rows.append(dict(auth=chain.name,label=label,sequence=''.join(s for _,s in residues),
                             residue_ids=identities,label_namespace_origin='pdb_author_alias' if is_pdb else 'mmcif_atom_site'))
    if not rows: raise ValueError('No modeled canonical protein chains')
    return rows


def bind_sequences(aa, states, rows):
    expected={}
    for row in rows:
        if not row.get('auth') or not row.get('label'): raise ValueError('Missing coordinate chain namespace')
        identity='input_'+row['auth']
        if identity in expected: raise ValueError('Multiple polymer labels share one author chain')
        expected[identity]=row
    if set(aa)!=set(states) or set(aa)!=set(expected):
        raise ValueError('Foldseek chain identities differ from source coordinates')
    output=[]
    for identity,row in sorted(expected.items()):
        sequence=states[identity]
        if aa[identity]!=row['sequence']: raise ValueError('Foldseek amino-acid sequence differs from source chain')
        if len(sequence)!=len(aa[identity]): raise ValueError('3Di length differs from source sequence')
        if set(sequence)-ALPHABET: raise ValueError('Unexpected 3Di alphabet symbol')
        item=dict(auth_asym_id=row['auth'],label_asym_id=row['label'],sequence=sequence,length=len(sequence),
                  sequence_sha256=hashlib.sha256(sequence.encode()).hexdigest(),
                  amino_acid_sequence_sha256=hashlib.sha256(aa[identity].encode()).hexdigest(),
                  unknown_count=sequence.upper().count('X'),lowercase_count=sum(c.islower() for c in sequence),
                  label_namespace_origin=row.get('label_namespace_origin','explicit_coordinate_reader'))
        if 'residue_ids' in row: item['residue_ids']=copy.deepcopy(row['residue_ids'])
        output.append(item)
    return output


class ThreeDiExtractor:
    def __init__(self, cache_root, foldseek, *, threads=2, timeout=120,
                 chain_reader=coordinate_chains, runner=subprocess.run):
        if set(foldseek)-{'path','sha256','version'} or not foldseek.get('version'):
            raise ValueError('Exact Foldseek path, SHA256 and version pin required')
        if type(threads) is not int or threads<1 or type(timeout) is not int or timeout<1:
            raise ValueError('Positive CPU threads and timeout required')
        self.root=Path(cache_root); self.root.mkdir(parents=True,exist_ok=True)
        self.foldseek=copy.deepcopy(foldseek); self.tool_receipt=copy.deepcopy(foldseek)
        self.threads,self.timeout,self.chain_reader,self.runner=threads,timeout,chain_reader,runner
        self.parameters=dict(gpu=0,threads=threads,timeout_seconds=timeout,chain_name_mode=1,
                             model_name_mode=0,mask_bfactor_threshold=0,write_lookup=1,
                             method='coordinate_createdb_then_ss_convert2fasta',version='h34-3di-cli-v1')

    def _command(self, folder, role, argv):
        environment=dict(os.environ,CUDA_VISIBLE_DEVICES='',OMP_NUM_THREADS=str(self.threads))
        try:
            result=self.runner(argv,capture_output=True,text=True,timeout=self.timeout,check=False,env=environment)
            log=dict(argv=argv,returncode=result.returncode,stdout=result.stdout,stderr=result.stderr,gpu=0)
        except subprocess.TimeoutExpired as exc:
            log=dict(argv=argv,returncode=None,stdout=str(exc.stdout or ''),stderr=str(exc.stderr or ''),gpu=0,
                     error='TimeoutExpired',timeout_seconds=self.timeout)
            exclusive(folder/(role+'.json'),log)
            raise RuntimeError('Foldseek '+argv[1]+' exceeded registered timeout') from exc
        exclusive(folder/(role+'.json'),log)
        if result.returncode: raise RuntimeError('Foldseek '+argv[1]+' failed: '+(result.stderr or result.stdout)[-2000:])
        return result

    @staticmethod
    def _artifacts(folder):
        rows=[]
        for name,role in (('version_log.json','version_log'),('createdb_log.json','createdb_log'),
                          ('lndb_log.json','lndb_log'),('aa_fasta_log.json','aa_fasta_log'),
                          ('three_di_fasta_log.json','three_di_fasta_log'),
                          ('amino-acids.fasta','amino_acid_fasta'),('3di.fasta','three_di_fasta')):
            path=folder/name
            if path.is_file(): rows.append(dict(ref(path),role=role))
        return rows

    @staticmethod
    def _check_manifest(structure, role_manifest, rows):
        if role_manifest is None: return
        if role_manifest.get('structure_sha256')!=structure['sha256']:
            raise ValueError('3Di role manifest is bound to different coordinates')
        actual={(r['auth'],r['label']) for r in rows}
        for chain in role_manifest.get('chains',{}).values():
            if (chain.get('auth_asym_id'),chain.get('label_asym_id')) not in actual:
                raise ValueError('3Di role manifest chain namespace mismatch')

    def extract(self, structure_receipt, role_manifest=None):
        source=verify(structure_receipt); executable=verify(self.foldseek)
        suffix=source.suffix.lower()
        if suffix not in {'.pdb','.cif','.mmcif'}: raise ValueError('3Di requires a local PDB or mmCIF artifact')
        # Integrity checks are fatal; a computational/representation failure is
        # recorded as unavailable and cannot silently become measured evidence.
        rows=self.chain_reader(source)
        self._check_manifest(structure_receipt,role_manifest,rows)
        fmt=1 if suffix=='.pdb' else 2
        key=dict(structure_sha256=structure_receipt['sha256'],producer_sha256=self.foldseek['sha256'],
                 producer_version=self.foldseek['version'],parameters=self.parameters,input_format=fmt)
        folder=self.root/digest(key); folder.mkdir(exist_ok=True)
        result_path=folder/'receipt.json'
        with (folder/'lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if result_path.exists():
                saved=json.loads(result_path.read_text())
                if saved.get('receipt_sha256')!=digest({k:v for k,v in saved.items() if k!='receipt_sha256'}):
                    raise ValueError('3Di receipt changed after publication')
                for artifact in saved['artifacts']: verify(artifact)
                return dict(saved,receipt_file=ref(result_path))
            result=dict(schema=SCHEMA,status='unavailable',structure_sha256=structure_receipt['sha256'],
                        producer=copy.deepcopy(self.foldseek),parameters=copy.deepcopy(self.parameters),
                        chains=[],artifacts=[],evidence_tier='scored',
                        interpretation='coordinate-derived structural representation; not an affinity observation',
                        documentation=list(DOCUMENTATION))
            if (folder/'claim.json').exists():
                result['reason']='Interrupted 3Di extraction; retry prohibited'
            else:
                exclusive(folder/'claim.json',key)
                try:
                    staged=folder/('input.pdb' if fmt==1 else 'input.cif')
                    with source.open('rb') as original,staged.open('xb') as target: shutil.copyfileobj(original,target)
                    verify(dict(path=str(staged),sha256=structure_receipt['sha256']))
                    version=self._command(folder,'version_log',[str(executable),'version'])
                    if (version.stdout+version.stderr).strip()!=self.foldseek['version']:
                        raise ValueError('Foldseek reported version differs from pin')
                    db=folder/'db'
                    self._command(folder,'createdb_log',[str(executable),'createdb',str(staged),str(db),
                        '--gpu','0','--threads',str(self.threads),'--chain-name-mode','1','--model-name-mode','0',
                        '--mask-bfactor-threshold','0','--write-lookup','1','--input-format',str(fmt)])
                    if not Path(str(db)+'_ss').is_file(): raise ValueError('Foldseek createdb did not emit a 3Di database')
                    self._command(folder,'lndb_log',[str(executable),'lndb',str(db)+'_h',str(db)+'_ss_h'])
                    aa_path,ss_path=folder/'amino-acids.fasta',folder/'3di.fasta'
                    self._command(folder,'aa_fasta_log',[str(executable),'convert2fasta',str(db),str(aa_path)])
                    self._command(folder,'three_di_fasta_log',[str(executable),'convert2fasta',str(db)+'_ss',str(ss_path)])
                    result['chains']=bind_sequences(parse_fasta(aa_path.read_text()),parse_fasta(ss_path.read_text()),rows)
                    result['status']='available'
                except Exception as exc:
                    result['status']='unavailable'; result['chains']=[]
                    result['reason']=type(exc).__name__+': '+str(exc)
            result['artifacts']=self._artifacts(folder)
            result['computed_at']=datetime.now(timezone.utc).isoformat()
            result['receipt_sha256']=digest(result)
            exclusive(result_path,result)
            return dict(result,receipt_file=ref(result_path))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True); parser.add_argument('--output',required=True)
    args=parser.parse_args(); config=json.loads(Path(args.config).read_text())
    extractor=ThreeDiExtractor(config['cache_root'],config['foldseek'],threads=config.get('threads',2),
                               timeout=config.get('timeout',120))
    rows=[extractor.extract(receipt) for receipt in config['structures']]
    exclusive(args.output,dict(schema='h34-3di-extraction-batch-v1',config_sha256=digest(config),results=rows))
    print(json.dumps({'available':sum(x['status']=='available' for x in rows),'unavailable':sum(x['status']=='unavailable' for x in rows)}))


if __name__=='__main__': main()
