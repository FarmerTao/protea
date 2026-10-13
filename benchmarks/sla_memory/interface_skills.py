"""Skills indexed by real pre-action complexes; native Foldseek interface search."""
import copy
import hashlib
import json
from pathlib import Path
from .durable import PersistenceError

FOLDSEEK='/data/tyy/dev/protein_memory/.tools/foldseek/bin/foldseek'
FOLDSEEK_SHA256='56ec365f98227b07b7de4eba97aa1ae5f3cbf70fd9819311fab98eec42ada6ae'

def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def prepare_interface(original,result,output):
    import gemmi
    output=Path(output)
    if not output.resolve().is_relative_to('/data'):raise ValueError('Interface artifacts must remain server /data')
    source=Path(result['structure_path'])
    if digest(source)!=result['structure_sha256']:raise ValueError('Observed original structure changed')
    prep=json.loads((Path(original['mpnn_input_path'])/'input.json').read_text())
    structure=gemmi.read_structure(str(source));normalized=gemmi.Structure();normalized.add_model(gemmi.Model('1'))
    roles={c:prep['roles'].get(c,'antigen') for c in original['sequences']}
    if 'antigen' not in set(roles.values()) or not set(roles.values())-{'antigen'}:raise ValueError('Both interface partners required')
    for name,sequence in original['sequences'].items():
        residues=[r for r in structure[0][name] if gemmi.find_tabulated_residue(r.name).is_amino_acid()]
        actual=''.join(gemmi.find_tabulated_residue(r.name).one_letter_code for r in residues)
        if actual!=sequence:raise ValueError('Original refold sequence/chain binding differs')
        chain=gemmi.Chain(name)
        for i,residue in enumerate(residues,1):
            r=residue.clone();r.seqid=gemmi.SeqId(i,' ');chain.add_residue(r)
        normalized[0].add_chain(chain)
    output.mkdir(parents=True,exist_ok=False)
    path=output/'interface-source.pdb';path.write_text(normalized.make_pdb_string())
    record={'path':str(path),'sha256':digest(path),'source':str(source),'source_sha256':result['structure_sha256'],
            'roles':roles,'sequences':copy.deepcopy(original['sequences']),'mapping':copy.deepcopy(prep['mapping']),
            'observation':'current original refold, measured before changed action; not changed result',
            'search_semantics':'full observed complex supplied to Foldseek easy-interfacesearch; biological role assignments checked'}
    (output/'interface.json').write_text(json.dumps(record,indent=2))
    return record

def check_record(record):
    for path,sha in [('path','sha256'),('source','source_sha256')]:
        if digest(record[path])!=record[sha]:raise ValueError('Bound interface artifact changed')
    return record

def bind_anchor(plan,records):
    by={r['pair_id']:r for r in records}
    anchor=plan['interface_evidence_id']
    if anchor not in plan['evidence_ids'] or anchor not in by:raise ValueError('Interface anchor must be cited own evidence')
    record=by[anchor].get('interface_ref')
    if not record:raise ValueError('Cited pre-action original has no valid interface structure')
    return copy.deepcopy(check_record(record))

def public_record(record):
    return {k:record[k] for k in ('sha256','source_sha256','roles','observation','search_semantics') if k in record}

def provider_memory(memory):
    result=copy.deepcopy(memory);result.pop('plan_library',None)
    result['errors']=[{'kind':e.get('kind','background'),'error':'validation_failed; full diagnostic archived'} for e in result.get('errors',[])]
    for p in result.get('plans',[]):
        record=p.pop('interface_ref',None)
        if record:p['interface']=public_record(record)
    return result

def clean_records(records):
    output=copy.deepcopy(records)
    for row in output:
        record=row.pop('interface_ref',None)
        if record:row['interface']=public_record(record)
    return output

def retrieve(memory,query,output):
    from benchmarks.multimodal_replay.retrieval import foldseek
    folder=Path(output);folder.mkdir(parents=True,exist_ok=False)
    value=copy.deepcopy(memory);library=value.pop('plan_library',[]);value['plans']=[]
    receipt={'library_revision':memory.get('revision',0),'library_ids':[p['id'] for p in library],
             'status':'not_needed_empty_library','new_model_calls':0,'new_folds':0,'foldseek_calls':0,
             'meaning':'interface similarity ranks hypotheses; does not certify action benefit'}
    try:
        if library and not query:receipt['status']='unavailable_query_interface'
        elif library:
            check_record(query)
            if digest(FOLDSEEK)!=FOLDSEEK_SHA256:raise ValueError('Registered Foldseek executable changed')
            records={'query':query};anchors={};plan_target={}
            for p in library:
                anchor=p['interface_evidence_id']
                if anchor not in anchors:
                    rid=f'anchor{len(anchors)+1:04d}';anchors[anchor]=rid;records[rid]=check_record(p['interface_ref'])
                plan_target[p['id']]=anchors[anchor]
            manifest={'records':records,'prepared':{'text_order':list(anchors.values())}}
            (folder/'manifest.json').write_text(json.dumps(manifest,indent=2))
            receipt['foldseek_calls']=1
            hits=foldseek(manifest,FOLDSEEK,folder)
            eligible=[p for p in library if hits[plan_target[p['id']]]['score'] is not None]
            eligible.sort(key=lambda p:(-hits[plan_target[p['id']]]['score'],p['id']))
            value['plans']=[{**p,'retrieved_interface':hits[plan_target[p['id']]]} for p in eligible[:3]]
            receipt.update(status='completed' if eligible else 'no_valid_interface_hit',hits=hits,
                           plan_target=plan_target,selected_ids=[p['id'] for p in value['plans']],
                           query_sha256=query['sha256'])
    except PersistenceError:raise
    except Exception as exc:receipt.update(status='failed_no_retry',error_type=type(exc).__name__,error=str(exc));value['plans']=[]
    value['interface_retrieval']={k:v for k,v in receipt.items() if k not in ('hits','plan_target','library_ids')}
    (folder/'retrieval.json').write_text(json.dumps(receipt,indent=2))
    return provider_memory(value)
