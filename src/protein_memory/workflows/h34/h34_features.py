"""Receipt-bound H34 features and cached, independent retrieval channels.

This adapter reads original conditions only. Public structures are background;
only an explicitly supplied completed native-panel receipt admits action support.
Scientific providers are injected. Importing this module never loads a model.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.h34"


import copy
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess

from protein_memory.retrieval.neighborhood import collect_channel_hits, fit_condition_scaler, retrieve_neighbors, _interface_hit
from .h34_cdr import REGIONS, SCOPE as CDR_SCOPE, ScopedESM, cluster_contexts


FEATURE_NAMES = ('contact_fraction', 'coverage', 'mean_alternative_probability',
                 'reference_utility', 'reference_nonzero', 'pre_pair_iptm',
                 'pre_binder_plddt', 'pre_epitope_recall', 'pre_target_rmsd',
                 'pre_min_ca_distance', 'pre_ca_clash')
FAMILIES = {'PDL1': 'PDL1', 'HER2': 'ERBB', 'EGFR': 'ERBB', 'IL7RA': 'IL7RA', 'TNF': 'TNF'}
DEFAULT_THRESHOLDS = dict(k=2, top_k=10, rrf_k=60, min_interface=.35, min_interface_coverage=0.,
                          max_embedding_distance=.5, explore_min_embedding_distance=.2,
                          max_condition_distance=3., min_condition_features=3)
SCOPE, PROTOCOL = 'human-antibody-panel-v1', 'H34-v1'


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value): return hashlib.sha256(encoded(value).encode()).hexdigest()


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''): h.update(block)
    return h.hexdigest()


def ref(path): return {'path':str(Path(path).resolve()), 'sha256':sha(path)}


def verify(receipt):
    if sha(receipt['path']) != receipt['sha256']:
        raise ValueError('Hash-bound feature source changed: '+receipt['path'])
    return Path(receipt['path'])


def read_ref(receipt): return json.loads(verify(receipt).read_text())


def instant(value):
    out=datetime.fromisoformat(value.replace('Z','+00:00'))
    if out.tzinfo is None or out.utcoffset() is None: raise ValueError('Timestamp needs timezone')
    return out.astimezone(timezone.utc)


def exclusive(path, value):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name('.'+path.name+'.pending-'+str(os.getpid()))
    with temporary.open('x') as stream:
        stream.write(encoded(value)+'\n'); stream.flush(); os.fsync(stream.fileno())
    try: os.link(temporary,path)
    finally: temporary.unlink()


class ReceiptCache:
    """Content-addressed computations with permanent no-retry failure receipts."""
    def __init__(self, root):
        self.root=Path(root); self.root.mkdir(parents=True,exist_ok=True)

    def call(self, kind, key, invoke):
        identity=digest(dict(kind=kind,key=key)); folder=self.root/kind
        folder.mkdir(exist_ok=True)
        path, claim=folder/(identity+'.json'), folder/(identity+'.claim')
        with (folder/(identity+'.lock')).open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if path.exists():
                saved=json.loads(path.read_text())
                if saved.get('receipt_sha256') != digest({k:v for k,v in saved.items() if k!='receipt_sha256'}):
                    raise ValueError('Cached representation receipt changed')
                if saved.get('key') != key or saved.get('kind') != kind:
                    raise ValueError('Cached representation key mismatch')
                if saved['status']!='ok': raise RuntimeError(saved['error'])
                return copy.deepcopy(saved['result'])
            if claim.exists():
                saved=dict(kind=kind,key=key,status='failed',error='Interrupted representation; retry prohibited')
            else:
                exclusive(claim,dict(kind=kind,key=key))
                try: saved=dict(kind=kind,key=key,status='ok',result=invoke())
                except Exception as exc:
                    saved=dict(kind=kind,key=key,status='failed',error=type(exc).__name__+': '+str(exc))
            saved['receipt_sha256']=digest(saved)
            exclusive(path,saved)
            if saved['status']!='ok': raise RuntimeError(saved['error'])
            return copy.deepcopy(saved['result'])


class CachedEmbedder:
    def __init__(self, provider, cache):
        self.provider,self.cache,self.model_id=provider,cache,provider.model_id

    def encode(self, sequence):
        key=dict(model_id=self.model_id,sequence_sha256=hashlib.sha256(sequence.encode()).hexdigest())
        return self.cache.call('embeddings',key,lambda:self.provider.encode(sequence))


class CachedFoldseek:
    def __init__(self, provider, cache, version):
        self.provider,self.cache,self.version=provider,cache,version

    def search_details(self, query, structures):
        for receipt in structures.values(): verify(receipt)
        query_hash=sha(query); output=[]
        # Each coordinate pair is one immutable computation. Changing a CV fold,
        # adding a record, or copying an evidence ID cannot rerun that pair.
        for identity,receipt in sorted(structures.items()):
            token=receipt['sha256']
            key=dict(version=self.version,query_sha256=query_hash,target_sha256=token)
            rows=self.cache.call('interfaces',key,lambda:self.provider.search_details(query,{token:receipt}))
            for row in rows:
                if row.get('id')!=token: raise ValueError('Unmapped cached pairwise interface target')
                output.append(dict(row,id=identity))
        return output


def structure_chains(path):
    """Modeled canonical amino-acid residues, with actual author/label namespaces."""
    import gemmi
    is_pdb=Path(path).suffix.lower()=='.pdb'
    rows=[]
    for chain in gemmi.read_structure(str(path))[0]:
        labels={}
        for residue in chain:
            info=gemmi.find_tabulated_residue(residue.name)
            if not info.is_amino_acid() or (not is_pdb and residue.label_seq is None): continue
            if info.one_letter_code not in 'ACDEFGHIKLMNPQRSTVWY':
                raise ValueError('Noncanonical modeled protein sequence requires explicit handling')
            label=chain.name if is_pdb else residue.subchain
            labels.setdefault(label,[]).append(residue)
        for label,residues in labels.items():
            entities={str(r.entity_id) for r in residues}
            if len(entities)!=1: raise ValueError('Ambiguous coordinate entity')
            rows.append(dict(auth=chain.name,label=label,entity=next(iter(entities)),
                             sequence=''.join(gemmi.find_tabulated_residue(r.name).one_letter_code for r in residues),
                             label_seq_positions=[r.label_seq for r in residues] if not is_pdb else None,
                             label_namespace_origin='pdb_author_alias' if is_pdb else 'mmcif_atom_site'))
    return rows


def _identities(rows):
    result={}
    for row in rows:
        key=(row['auth'],row['label'])
        if not all(key) or key in result: raise ValueError('Ambiguous structural chain mapping')
        result[key]=row
    return result


def _source_roles(structure, annotation_refs, target, chain_reader):
    verify(structure)
    documents=[read_ref(r) for r in annotation_refs]
    approved=[x for x in documents if 'antibody_mapping' in x and 'chains' in x]
    if len(approved)!=1: raise ValueError('One explicit source role annotation required')
    annotation=approved[0]
    if annotation.get('target')!=target or annotation.get('source_sha256')!=structure['sha256']:
        raise ValueError('Source annotation coordinate or target mismatch')
    entities={}
    for doc in documents:
        ids=doc.get('rcsb_polymer_entity_container_identifiers')
        if ids:
            entity=str(ids['entity_id'])
            if entity in entities and entities[entity]!=doc: raise ValueError('Conflicting entity annotations')
            entities[entity]=doc
    actual=_identities(chain_reader(structure['path']))
    result={}
    for row in annotation['chains']:
        for label in row['label_ids']:
            identity=(row['auth_id'],label)
            if identity not in actual: raise ValueError('Annotated chain absent from source coordinates')
            chain=actual[identity]; entity=str(chain['entity'])
            if entity not in entities: raise ValueError('Missing source polymer-entity annotation')
            doc=entities[entity]; ids=doc['rcsb_polymer_entity_container_identifiers']
            if chain['auth'] not in ids.get('auth_asym_ids',[]) or chain['label'] not in ids.get('asym_ids',[]):
                raise ValueError('Entity annotation chain membership mismatch')
            role='binder' if chain['auth'] in annotation['antibody_mapping'] else 'antigen'
            if role=='antigen' and not any(str(x.get('ncbi_taxonomy_id'))=='9606'
                                           for x in doc.get('rcsb_entity_source_organism',[])):
                raise ValueError('Registered human antigen source annotation required')
            result[identity]=dict(chain,role=role)
    if {x['role'] for x in result.values()}!={'antigen','binder'}:
        raise ValueError('Both antigen and binder source roles required')
    return result,annotation


def _primary(annotation):
    binders=annotation['antibody_mapping']
    heavy=[]
    for auth,value in binders.items():
        role=value.get('role') if isinstance(value,dict) else value
        if str(role).upper() in {'H','HEAVY','VHH'}: heavy.append(auth)
    if len(heavy)==1: return heavy[0]
    if len(binders)==1: return next(iter(binders))
    raise ValueError('Explicit unique heavy-chain sequence required')


def _cdr_regions(annotation):
    heavy=annotation['antibody_mapping'][_primary(annotation)]
    regions=heavy.get('regions') if isinstance(heavy,dict) else None
    if not regions or any(not regions.get(k) for k in REGIONS): return None
    regions={k:regions[k] for k in REGIONS}
    positions=[i for k in REGIONS for i in regions[k]]
    if (any(type(i) is not int or i<1 for i in positions) or len(set(positions))!=len(positions)
            or any(regions[k]!=sorted(regions[k]) for k in REGIONS)):
        raise ValueError('Invalid source annotation CDR label-sequence positions')
    return regions


def _cdr_mapping(annotation, sequence, source_positions, *, source_sha256, mapping_sha256=None):
    regions=_cdr_regions(annotation)
    if regions is None or source_positions is None:
        return dict(status='unavailable',reason='explicit_source_CDR_positions_or_coordinate_mapping_missing',scope=CDR_SCOPE)
    if (len(source_positions)!=len(sequence) or len(set(source_positions))!=len(source_positions)
            or any(type(i) is not int or i<1 for i in source_positions)):
        raise ValueError('Ambiguous current residue to source label-sequence mapping')
    inverse={position:i for i,position in enumerate(source_positions)}
    missing={k:[p for p in regions[k] if p not in inverse] for k in REGIONS}
    if any(missing.values()):
        return dict(status='unavailable',reason='annotated_CDR_residues_absent_from_modeled_heavy_chain',missing=missing,scope=CDR_SCOPE)
    mapped={k:[inverse[p] for p in regions[k]] for k in REGIONS}
    flat=sorted(i for values in mapped.values() for i in values)
    result=dict(status='available',scope=CDR_SCOPE,positions=flat,regions=mapped,sequence=sequence,
                region_sequences={k:''.join(sequence[i] for i in mapped[k]) for k in REGIONS},
                source_label_positions=regions,source_structure_sha256=source_sha256,
                source_annotation_sha256=digest(annotation),prepared_mapping_sha256=mapping_sha256)
    result['mapping_sha256']=digest(result)
    return result


def _parent_hierarchy(annotation, source_sha256, context):
    parent='parent:'+digest(dict(target=annotation['target'],source_structure_sha256=source_sha256,
                                 source_heavy_auth_asym_id=_primary(annotation),
                                 source_CDR_label_positions=_cdr_regions(annotation)))
    return dict(parent_id=parent,antigen_family=FAMILIES[annotation['target']],
                context_cluster_id='unassigned:'+context,support_scope='within_parent')


def source_record(target, *, available_at, chain_reader=structure_chains):
    """Read-only approved human-antigen source; never skill-action support."""
    instant(available_at)
    refs=[target['annotation'],*target.get('source_annotation_refs',[])]
    roles,annotation=_source_roles(target['source'],refs,target['target'],chain_reader)
    primary=_primary(annotation)
    chains={}
    for row in roles.values():
        if row['auth'] in chains: raise ValueError('Author chain maps to multiple polymer labels')
        chains[row['auth']]=dict(role=row['role'],entity_id=row['entity'],auth_asym_id=row['auth'],label_asym_id=row['label'])
    selected=[r for r in roles.values() if r['auth']==primary]
    if len(selected)!=1: raise ValueError('Primary source binder absent or ambiguous')
    structure=copy.deepcopy(target['source'])
    manifest=dict(namespace='auth_asym_id',structure_sha256=structure['sha256'],
                  annotation_sha256=digest(sorted(r['sha256'] for r in refs)),chains=chains,
                  sequence_chain=primary,derived_structure=False,sequence_binding_verified=True,
                  sequence_scope='modeled_residues_of_explicit_binder_chain',
                  source_annotation_hashes=sorted(r['sha256'] for r in refs))
    cdr=_cdr_mapping(annotation,selected[0]['sequence'],selected[0].get('label_seq_positions'),source_sha256=structure['sha256'])
    return dict(evidence_id='source:'+structure['sha256'],available_at=available_at,
                group_id=structure['sha256'],context_id=structure['sha256'],
                homology_group=FAMILIES[target['target']],condition=dict.fromkeys(FEATURE_NAMES),
                condition_stage='pre_action',structure=structure,role_manifest=manifest,
                sequence=selected[0]['sequence'],target=target['target'],split='background',
                cdr_mapping=cdr,hierarchy=_parent_hierarchy(annotation,structure['sha256'],structure['sha256']),
                source_receipts=copy.deepcopy(refs))


def _native_manifest(inp, target, chain_reader):
    verify(inp['structure']); mapping=read_ref(inp['prepared_chain_mapping'])
    refs=inp['source_annotation_refs']
    source,annotation=_source_roles(inp['source_structure'],refs,target,chain_reader)
    current=_identities(chain_reader(inp['structure']['path']))
    if inp.get('sequence_binding_verified') is not True: raise ValueError('Native sequence binding not verified')
    chains={}; current_seen=set()
    for supplied in inp['chains']:
        identity=(supplied['current_auth_asym_id'],supplied['current_label_asym_id'])
        source_id=(supplied['source_auth_asym_id'],supplied['source_label_asym_id'])
        if identity not in current or source_id not in source: raise ValueError('Native source/current chain identity mismatch')
        row=current[identity]; src=source[source_id]; auth=identity[0]
        if auth in chains: raise ValueError('Ambiguous native author chain')
        if (mapping['source_chain_map'].get(auth)!=src['label'] or supplied['role']!=src['role']
                or str(supplied['source_entity_id'])!=str(src['entity'])):
            raise ValueError('Native chain source annotation or preparation mapping mismatch')
        expected='binder' if auth in mapping['roles'] else 'antigen'
        if expected!=src['role']: raise ValueError('Prepared chain role mismatch')
        chains[auth]=dict(role=src['role'],entity_id=str(src['entity']),auth_asym_id=auth,label_asym_id=identity[1])
        current_seen.add(identity)
        if src['role']=='binder' and inp.get('binder_sequences',{}).get(auth)!=row['sequence']:
            raise ValueError('Modeled binder sequence differs from explicit chain sequence')
    if current_seen!=set(current) or set(chains)!=set(mapping['source_chain_map']):
        raise ValueError('Incomplete native chain binding')
    primary=inp['binder_chain_id']; sequence=inp['binder_sequence']
    matching=[r for r in inp['chains'] if r['current_auth_asym_id']==primary]
    if len(matching)!=1 or matching[0]['source_auth_asym_id']!=_primary(annotation):
        raise ValueError('Native embedding chain is not the annotated primary binder')
    if (primary not in chains or chains[primary]['role']!='binder' or
            inp['binder_sequences'].get(primary)!=sequence or
            hashlib.sha256(sequence.encode()).hexdigest()!=inp['binder_sequence_sha256']):
        raise ValueError('Native binder sequence hash or identity mismatch')
    source_positions=None
    if _cdr_regions(annotation) is not None and primary in mapping.get('mapping',{}):
        rows=mapping['mapping'][primary]
        if (mapping.get('source_sha256')!=inp['source_structure']['sha256'] or
                [r['index'] for r in rows]!=list(range(1,len(sequence)+1))):
            raise ValueError('Native CDR source hash or full-chain positional mapping mismatch')
        source_positions=[r['source_label_position'] for r in rows]
        allowed={p for values in _cdr_regions(annotation).values() for p in values}
        if any(r.get('redesign') is not (r['source_label_position'] in allowed) for r in rows):
            raise ValueError('Prepared redesign mask does not match annotated heavy CDR positions')
    cdr=_cdr_mapping(annotation,sequence,source_positions,source_sha256=inp['source_structure']['sha256'],
                     mapping_sha256=inp['prepared_chain_mapping']['sha256'])
    refs=[*refs,inp['prepared_chain_mapping'],inp['source_structure']]
    manifest=dict(namespace='auth_asym_id',structure_sha256=inp['structure']['sha256'],
                annotation_sha256=digest(sorted(r['sha256'] for r in refs)),chains=chains,
                sequence_chain=primary,derived_structure=True,sequence_binding_verified=True,
                sequence_scope='modeled_residues_of_explicit_binder_chain',
                source_annotation_hashes=sorted(r['sha256'] for r in refs))
    return manifest,cdr,_parent_hierarchy(annotation,inp['source_structure']['sha256'],inp['structure']['sha256'])


def _number(value): return type(value) in (int,float) and math.isfinite(value)


def _normalized(value, scale=1.): return min(1.,max(0.,value/scale)) if _number(value) else None


def original_conditions(condition, inp):
    """The registered H33 eleven-feature semantics, including the observed start."""
    out=dict.fromkeys(FEATURE_NAMES)
    for name in FEATURE_NAMES[:3]:
        value=condition.get(name)
        if value is not None and (not _number(value) or not 0<=value<=1):
            raise ValueError('Invalid original numeric condition: '+name)
        out[name]=value
    metrics=read_ref(inp['current_metrics_receipt'])
    proxy=metrics.get('original_antigen_proxy') or {}
    clash=proxy.get('ca_clash_against_original_antigen')
    out.update(pre_pair_iptm=_normalized(metrics.get('antigen_binder_pair_iptm_mean')),
               pre_binder_plddt=_normalized(metrics.get('binder_plddt_0_100'),100.),
               pre_epitope_recall=_normalized(proxy.get('source_epitope_contact_recall')),
               pre_target_rmsd=_normalized(proxy.get('antigen_ca_rmsd_angstrom'),10.),
               pre_min_ca_distance=_normalized(proxy.get('minimum_original_antigen_binder_ca_distance_angstrom'),20.),
               pre_ca_clash=int(clash) if type(clash) is bool else None)
    admitted=(metrics.get('original_antigen_admission') or {}).get('admitted')
    if type(admitted) is bool and out['pre_pair_iptm'] is not None:
        out['reference_utility']=out['pre_pair_iptm'] if admitted else 0.
        out['reference_nonzero']=int(out['reference_utility']>0)
    # Already-enriched callers must agree with the original evaluator receipt.
    for name in FEATURE_NAMES[3:]:
        if condition.get(name) is not None and condition[name]!=out[name]:
            raise ValueError('Conflicting original feature: '+name)
    return out


class H34FeatureIndex:
    def __init__(self, cache_root, *, foldseek=None, embedder=None, foldseek_version=None,
                 chain_namespace='auth_asym_id', background_records=(), thresholds=None,
                 chain_reader=structure_chains, scoped_embedder=None, calibration=None):
        self.cache=ReceiptCache(cache_root)
        self.foldseek=CachedFoldseek(foldseek,self.cache,foldseek_version) if foldseek else None
        self.embedder=CachedEmbedder(embedder,self.cache) if embedder else None
        self.foldseek_version,self.chain_namespace=foldseek_version,chain_namespace
        self.background=copy.deepcopy(list(background_records)); self.chain_reader=chain_reader
        self.scoped_embedder=scoped_embedder;self.calibration=copy.deepcopy(calibration)
        self.thresholds=dict(DEFAULT_THRESHOLDS if thresholds is None else thresholds)
        if set(self.thresholds)!=set(DEFAULT_THRESHOLDS): raise ValueError('Complete frozen retrieval thresholds required')
        if calibration is not None:
            if (calibration.get('schema')!='h34-source-cdr-calibration-v1' or
                    calibration.get('calibration_sha256')!=digest({k:v for k,v in calibration.items() if k!='calibration_sha256'}) or
                    scoped_embedder is None or calibration['embedding_model']!=scoped_embedder.model_id):
                raise ValueError('Frozen source CDR calibration receipt/model mismatch')
            self.thresholds['explore_min_embedding_distance']=calibration['explore_min_embedding_distance']
        self.queries={}

    def prepare_panel(self, raw_panel, *, support_receipt=None):
        original=raw_panel.get('original') or raw_panel
        inp=original['retrieval_input']; target=raw_panel.get('target') or raw_panel.get('input',{}).get('target') or inp['target']
        group=raw_panel.get('group_id') or raw_panel.get('group')
        context=raw_panel['context_id']; stamp=original.get('preaction_at',inp['preaction_at'])
        instant(stamp)
        if not group or context!=inp['structure']['sha256']: raise ValueError('Original context/structure identity mismatch')
        if raw_panel.get('scope',SCOPE)!=SCOPE or raw_panel.get('protocol',PROTOCOL)!=PROTOCOL:
            raise ValueError('Mixed native scope/protocol')
        manifest,cdr,hierarchy=_native_manifest(inp,target,self.chain_reader)
        condition=original_conditions(original['condition'],inp)
        record=dict(evidence_id=group,available_at=stamp,group_id=group,context_id=context,
                    homology_group=FAMILIES[target],condition=condition,condition_stage='pre_action',
                    hierarchy=hierarchy,cdr_mapping=cdr,
                    role_manifest=manifest,structure=copy.deepcopy(inp['structure']),sequence=inp['binder_sequence'],
                    source_receipts=copy.deepcopy([*inp['source_annotation_refs'],inp['prepared_chain_mapping'],
                                                  inp['source_structure'],inp['current_metrics_receipt']]),
                    split=raw_panel.get('input',{}).get('split','training'))
        query=dict(query_id=group,kind='complex',mode='exploit',as_of=stamp,
                   **{k:copy.deepcopy(record[k]) for k in ('group_id','context_id','homology_group','condition',
                                                          'role_manifest','structure','sequence','hierarchy','cdr_mapping')})
        if group in self.queries and self.queries[group]!=query: raise ValueError('Original query changed for existing group')
        self.queries[group]=query
        if support_receipt is not None:
            support=read_ref(support_receipt)
            if (support.get('schema')!='h34-native-panel-v1' or support.get('status')!='complete'
                    or support.get('group_id')!=group or support.get('context_id')!=context
                    or support.get('original',{}).get('retrieval_input')!=inp):
                raise ValueError('Completed native action-support receipt mismatch')
            complete=support['completed_at']
            if instant(complete)<instant(stamp): raise ValueError('Action support precedes original observation')
            observed=any(action.startswith('a') and item.get('status')=='completed'
                         for action,item in support.get('actions',{}).items())
            record['available_at']=complete
            if observed:
                record['action_support']=dict(observed=True,receipt_sha256=support_receipt['sha256'],observation_id=group)
        result=dict(raw_panel,group=group,scope=SCOPE,protocol=PROTOCOL,condition=condition,
                    homology_group=FAMILIES[target],hierarchy=copy.deepcopy(hierarchy),retrieval_record=record,retrieval_query=query)
        return result

    def prepare_query(self, raw_query):
        prepared=self.prepare_panel(raw_query)
        return dict(id=prepared['group'],**{k:copy.deepcopy(prepared[k]) for k in
                    ('group','context_id','scope','protocol','condition')})

    def retrieve(self, panels, query, *, mode='exploit', strict_family=True, excluded_groups=()):
        identity=query.get('id',query.get('query_id',query.get('group')))
        if identity not in self.queries: raise ValueError('Original query must be registered before retrieval')
        q=copy.deepcopy(self.queries[identity]); q['mode']=mode
        for key in ('condition','context_id'):
            if key in query and query[key]!=q[key]: raise ValueError('Query pre-action facts changed')
        scope='strict_family' if strict_family else 'within_parent'
        q['hierarchy']['support_scope']=scope
        if not strict_family:
            q.pop('homology_group')
            q['required_parent_id']=q['hierarchy']['parent_id']
        q['excluded_groups']=sorted(set(excluded_groups))
        records=[copy.deepcopy(p['retrieval_record']) for p in panels]+copy.deepcopy(self.background)
        for row in records: row['hierarchy']['support_scope']=scope
        clusters=None
        if not strict_family:
            # No future, CV-held-out or other-parent originals enter clustering.
            originals=[r for r in records if instant(r['available_at'])<=instant(q['as_of']) and
                       r['group_id'] not in q['excluded_groups'] and r['group_id']!=q['group_id'] and
                       r['hierarchy']['parent_id']==q['required_parent_id']]
            anchor=dict(q,evidence_id='query:'+q['query_id'])
            clusters=cluster_contexts([*originals,anchor],self._compare_original_interface)
            q['hierarchy']['context_cluster_id']=clusters['cluster_by_evidence'][anchor['evidence_id']]
            for row in records:
                if row['evidence_id'] in clusters['cluster_by_evidence']:
                    row['hierarchy']['context_cluster_id']=clusters['cluster_by_evidence'][row['evidence_id']]
        def eligible(row):
            return (instant(row['available_at'])<=instant(q['as_of']) and row['group_id'] not in q['excluded_groups']
                    and row['group_id']!=q['group_id'] and row['context_id']!=q['context_id']
                    and (row['homology_group']!=q['homology_group'] if strict_family else
                         row['hierarchy']['parent_id']==q['required_parent_id'] and
                         row['hierarchy']['context_cluster_id']!=q['hierarchy']['context_cluster_id']))
        training=[r['evidence_id'] for r in records if eligible(r) and r.get('split') in {'train','training','development'}]
        representation_status=[]
        if self.scoped_embedder:
            if mode=='explore' and self.calibration is None: raise ValueError('Exploration requires the frozen five-source CDR calibration')
            for row in [q,*[r for r in records if eligible(r)]]:
                try:
                    representation=self.scoped_embedder.encode(row['sequence'],row['cdr_mapping'])
                    row.update(embedding=representation['embedding'],embedding_model=representation['embedding_model'])
                    representation_status.append(dict(evidence_id=row.get('evidence_id',q['query_id']),status='ok',
                        cdr_mapping_sha256=row['cdr_mapping']['mapping_sha256'],
                        full_chain_embedding=representation.get('full_chain_embedding'),
                        full_chain_embedding_model=representation.get('full_chain_embedding_model')))
                except Exception as exc:
                    representation_status.append(dict(evidence_id=row.get('evidence_id',q['query_id']),status='failed',reason=type(exc).__name__+': '+str(exc)))
        config=dict(self.thresholds,support_scope=scope,
                    scaler=fit_condition_scaler(records,FEATURE_NAMES,training_ids=training,as_of=q['as_of']))
        hits=collect_channel_hits(q,records,config,foldseek=self.foldseek,embedder=None if self.scoped_embedder else self.embedder,
                                  foldseek_version=self.foldseek_version,chain_namespace=self.chain_namespace)
        receipt=retrieve_neighbors(q,records,hits,config)
        receipt.update(analysis_scope='strict_family_transfer_secondary' if strict_family else 'within_parent_primary',
                       adapter_schema='h34-feature-adapter-v1',raw_channels=hits,scaler=config['scaler'],
                       thresholds=copy.deepcopy(self.thresholds),query_hierarchy=copy.deepcopy(q['hierarchy']),
                       context_clusters=clusters,representation_status=representation_status,
                       calibration_sha256=self.calibration['calibration_sha256'] if self.calibration else None)
        self.cache.call('retrieval',dict(query_hash=receipt['query_hash'],corpus_hash=receipt['corpus_hash'],
                                        config_hash=receipt['config_hash'],raw_channels_hash=digest(hits)),lambda:receipt)
        return receipt

    def _compare_original_interface(self, first, second):
        if self.foldseek is None: return None
        # Deterministic direction; pair caching is shared with normal retrieval.
        first,second=sorted((first,second),key=lambda r:r['structure']['sha256'])
        verify(first['structure']);verify(second['structure'])
        token=second['structure']['sha256']
        try:
            rows=self.foldseek.search_details(first['structure']['path'],{token:second['structure']})
            assignments=[dict(match,chain_namespace=self.chain_namespace) for row in rows for match in row.get('matches',[])]
            hit,_=_interface_hit(first,second,assignments)
        except (RuntimeError,OSError): return None
        if hit is None: return None
        assignment=hit['assignment']
        return dict(score=hit['score'],coverage=min(assignment['query_coverage'],assignment['target_coverage']),
                    assignment=assignment,producer_version=self.foldseek_version)

    def contextualize(self, raw_panels, excluded_groups=(), *, strict_family=True):
        selected=[p for p in raw_panels if p['group'] not in set(excluded_groups)]
        def retrieve(query, mode='exploit'):
            return self.retrieve(selected,query,mode=mode,strict_family=strict_family,excluded_groups=excluded_groups)
        prepared=[]
        for panel in selected:
            core={k:copy.deepcopy(panel[k]) for k in ('group','context_id','scope','protocol','condition','observations','homology_group')}
            core['retrieval']=retrieve(dict(id=panel['group'],condition=panel['condition'],context_id=panel['context_id']))
            core['hierarchy']=copy.deepcopy(core['retrieval']['query_hierarchy'])
            prepared.append(core)
        return prepared,retrieve


def runtime_index(config, *, background_records=(), calibration_mode=False):
    """Construct pinned existing CPU providers; never download or install assets.

    Config requires cache_root, foldseek {path,sha256,version}, and esm
    {path,revision,files:[{path,sha256},...]}. The checkpoint content manifest is
    part of the embedding identity, in addition to the immutable model revision.
    """
    from protein_memory.retrieval.protein import ESMEmbedder, FoldseekSearch
    binary=config['foldseek']; executable=verify(binary)
    probe=subprocess.run([str(executable),'version'],capture_output=True,text=True,timeout=15,check=False)
    actual=(probe.stdout+probe.stderr).strip()
    if probe.returncode or actual!=binary['version']:
        raise ValueError('Pinned Foldseek version mismatch: '+actual)
    esm=config['esm']; folder=Path(esm['path']).resolve(strict=True)
    files=esm['files']
    if not files or not esm.get('revision'): raise ValueError('Pinned ESM revision and complete files required')
    paths=[p for p in folder.rglob('*') if p.is_file()]
    declared_files={str(verify(r).resolve()):r['sha256'] for r in files}
    if {str(p.resolve()) for p in paths}!=set(declared_files):
        raise ValueError('ESM checkpoint file manifest incomplete')
    checkpoint_hash=digest(sorted((str(p.relative_to(folder)),declared_files[str(p.resolve())]) for p in paths))
    model=ESMEmbedder(str(folder),model_id='facebook/esm2_t12_35M_UR50D@'+esm['revision']+':files:'+checkpoint_hash,device='cpu')
    version=binary['version']+':sha256:'+binary['sha256']
    scoped=config.get('representation_scope')=='heavy_cdr_v1'
    if scoped and not config.get('cdr_calibration') and not calibration_mode:
        raise ValueError('Main H34 runtime requires frozen source CDR calibration before native outcomes')
    if config.get('representation_scope') not in {None,'heavy_cdr_v1','full_chain_engineering_v1'}:
        raise ValueError('Unknown representation scope')
    return H34FeatureIndex(config['cache_root'],foldseek=FoldseekSearch(str(executable),
                           timeout=config.get('foldseek_timeout',120),threads=config.get('foldseek_threads',2)),
                           embedder=model,foldseek_version=version,chain_namespace=config['chain_namespace'],
                           background_records=background_records,thresholds=config.get('thresholds'),
                           scoped_embedder=ScopedESM(model,ReceiptCache(config['cache_root'])) if scoped else None,
                           calibration=read_ref(config['cdr_calibration']) if config.get('cdr_calibration') else None)
