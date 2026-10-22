"""Trusted H34 panel ingestion, exact L2 retention and once-only L1 derivations."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.protein"


import copy
import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
import uuid

from .infrastructure import native
from protein_memory.storage.cards import EvidenceCardStore, quantize_plddt, dequantize_plddt, interface_pae
from protein_memory.storage.compression import ChainwiseFoldcomp, FoldcompCodec

PRODUCER = 'h34-native-extraction-v1'
PACK_SCHEMA = 'h34-native-confidence-pack-v1'


def digest(value): return hashlib.sha256(native.canonical(value).encode()).hexdigest()


def write_once(path, value):
    path = Path(path)
    if not path.exists():
        temporary=path.with_name('.'+path.name+'.publish-'+uuid.uuid4().hex)
        native.exclusive(temporary,value)
        try:
            try: os.link(temporary,path)
            except FileExistsError: pass
        finally: temporary.unlink()
        with native._directory_fd(path.parent) as fd: os.fsync(fd)
    if native.canonical(native.read(path)) != native.canonical(value):
        raise ValueError('Immutable storage receipt differs: '+str(path))
    return native.ref(path)


def media(path):
    suffix=Path(path).suffix.lower()
    return {'.json':'application/json','.cif':'chemical/x-mmcif','.mmcif':'chemical/x-mmcif',
            '.pdb':'chemical/x-pdb','.npz':'application/x-numpy-npz','.fa':'text/x-fasta',
            '.fasta':'text/x-fasta','.log':'text/plain'}.get(suffix,'application/octet-stream')


def unique_assets(values):
    return list({(v['sha256'],v['level'],v['role']):v for v in values}.values())


def exact_interface(path, binders, chains):
    """Use exact structure CA geometry for the explicitly supplied chain roles."""
    import gemmi
    structure=gemmi.read_structure(str(path))
    if len(structure)!=1: raise ValueError('One model required for interface cropping')
    model=structure[0]; available={c.name for c in model}
    if not set(chains)<=available or not binders or not set(binders)<set(chains):
        raise ValueError('Exact interface chain roles incomplete')
    by_chain={}
    for name in sorted(chains):
        rows=[]; index=0
        for residue in model[name]:
            if not gemmi.find_tabulated_residue(residue.name).is_amino_acid(): continue
            index+=1
            atoms=[a for a in residue if a.name=='CA']
            if len(atoms)!=1 or atoms[0].altloc.strip(' \x00'):
                raise ValueError('Missing or ambiguous exact interface CA')
            atom=atoms[0]
            rows.append(dict(chain=name,position=index,auth_asym_id=name,auth_seq_id=residue.seqid.num,
                             insertion_code=residue.seqid.icode.strip(),xyz=[atom.pos.x,atom.pos.y,atom.pos.z]))
        by_chain[name]=rows
    left=[r for c in sorted(binders) for r in by_chain[c]]
    right=[r for c in sorted(set(chains)-set(binders)) for r in by_chain[c]]
    hit=set()
    for a in left:
        for b in right:
            if sum((x-y)**2 for x,y in zip(a['xyz'],b['xyz']))<=64:
                hit.add((a['chain'],a['position'])); hit.add((b['chain'],b['position']))
    selected=[r for r in [*left,*right] if (r['chain'],r['position']) in hit]
    return dict(status='available',criterion='exact polymer CA distance <=8 angstrom across binder/antigen',
                residues=[{k:r[k] for k in ('auth_asym_id','auth_seq_id','insertion_code')} for r in selected],
                token_positions=[{k:r[k] for k in ('chain','position')} for r in selected])


def pack_confidence(full, request, prep, interface):
    """Explicit OpenDDE full-data schema; no scale guessing or missing fill."""
    sequences={}; order=[]
    for entry in request['sequences']:
        protein=entry['proteinChain']
        for chain in protein['id']:
            if chain in sequences: raise ValueError('Duplicate chain in native confidence request')
            sequences[chain]=protein['sequence']; order.append(chain)
    if set(sequences)!=set(prep['sequences']) or any(len(sequences[c])!=len(prep['mapping'][c]) for c in sequences):
        raise ValueError('Confidence request/prepared mapping differs')
    asym=full.get('token_asym_id')
    if not isinstance(asym,list) or any(type(i) is not int or not 0<=i<len(order) for i in asym):
        raise ValueError('Invalid native token asymmetry mapping')
    counts={c:0 for c in order}; residues=[]
    for token_id,asym_id in enumerate(asym):
        chain=order[asym_id]; counts[chain]+=1; position=counts[chain]
        if position>len(prep['mapping'][chain]): raise ValueError('Too many native tokens for chain')
        row=prep['mapping'][chain][position-1]
        if row['index']!=position: raise ValueError('Noncontiguous prepared token mapping')
        residues.append(dict(token_index=token_id,current_auth_asym_id=chain,position=position,
                             source_label_asym_id=prep['source_chain_map'][chain],
                             source_label_seq_id=row['source_label_position']))
    if any(counts[c]!=len(sequences[c]) for c in sequences): raise ValueError('Native token count differs from request sequence')
    values=full.get('atom_plddt'); atom_to_token=full.get('atom_to_token_idx')
    plddt=None; plddt_status='missing'
    if values is not None:
        if (not isinstance(values,list) or not isinstance(atom_to_token,list) or len(values)!=len(atom_to_token)
                or any(type(i) is not int or not 0<=i<len(asym) for i in atom_to_token)):
            raise ValueError('Invalid native atom-to-token confidence mapping')
        if any(v is not None and (type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1) for v in values):
            raise ValueError('Native atom pLDDT must use declared 0..1 producer units')
        scaled=[None if v is None else v*100 for v in values]
        packed=quantize_plddt(scaled); restored=dequantize_plddt(packed)
        errors=[abs(a-b) for a,b in zip(scaled,restored) if a is not None]
        plddt=dict(source_pointer='/atom_plddt',native_unit='0_1',stored_unit='0_100',granularity='atom',
                   encoding=packed,atom_to_token_idx=atom_to_token,max_abs_error_0_100=max(errors,default=None))
        plddt_status='packed'
    selected={(x['chain'],x['position']) for x in interface.get('token_positions',[])}
    left=[i for i,r in enumerate(residues) if r['current_auth_asym_id'] in prep['roles']
          and (r['current_auth_asym_id'],r['position']) in selected]
    right=[i for i,r in enumerate(residues) if r['current_auth_asym_id'] not in prep['roles']
           and (r['current_auth_asym_id'],r['position']) in selected]
    pae=full.get('token_pair_pae'); blocks=None
    if pae is None: pae_status='missing'
    elif interface.get('status')!='available': pae_status='interface_unavailable'
    elif not left or not right: pae_status='no_interface_contacts'
    else:
        blocks=interface_pae(pae,left,right,residue_map=residues); pae_status='cropped'
    return dict(schema=PACK_SCHEMA,producer_format='OpenDDE full_data; pinned native source',
                plddt=plddt,plddt_status=plddt_status,interface_pae=blocks,pae_status=pae_status,
                pae_source_pointer='/token_pair_pae',residue_map=residues,
                interface_definition=interface.get('criterion'),full_matrix_retained_in_L2=True)


class H34StoragePipeline:
    def __init__(self, root, *, native_registration_receipt, foldcomp=None, compressor=None,
                 interface_reader=None, three_di_extractor=None, allow_synthetic=False):
        self.root=Path(root).resolve(); self.root.mkdir(parents=True,exist_ok=True)
        self.registration_receipt=copy.deepcopy(native_registration_receipt)
        self.registration=native.read(native.verify(self.registration_receipt))
        if self.registration.get('schema')!=native.REG_SCHEMA: raise ValueError('H34 native registration required')
        self.synthetic=bool(self.registration.get('source_manifest',{}).get('synthetic'))
        if self.synthetic and not allow_synthetic: raise ValueError('Synthetic panel requires explicit test opt-in')
        self.allow_synthetic=allow_synthetic; self.foldcomp=copy.deepcopy(foldcomp)
        if compressor is not None and not allow_synthetic:
            raise ValueError('Injected compressor requires explicit test opt-in')
        if compressor is None and (not isinstance(foldcomp,dict) or set(foldcomp)!={'path','sha256','version'} or foldcomp['version']!='1.0.0'):
            raise ValueError('Hash-pinned Foldcomp 1.0.0 configuration required')
        self.compressor=compressor; self.interface_reader=interface_reader or exact_interface
        self.three_di_extractor=three_di_extractor
        self.producer_version='native-registration:'+self.registration_receipt['sha256']+':extractor:'+native.sha(__file__)
        self.store=EvidenceCardStore(self.root/'cards.sqlite',scope=native.SCOPE,
                                    trusted_producers={PRODUCER:self.producer_version})
        self.codec_identity=(copy.deepcopy(compressor.metadata) if compressor is not None else copy.deepcopy(foldcomp))
        write_once(self.root/'pipeline-registration.json',dict(schema='h34-storage-pipeline-v1',
                   native_registration=self.registration_receipt,producer=PRODUCER,producer_version=self.producer_version,
                   codec=self.codec_identity,synthetic=self.synthetic))

    def _asset(self, receipt, role, level='L2'):
        path=native.verify(receipt)
        return self.store.import_asset(path,level=level,role=role,media_type=media(path))

    def _once(self, kind, key, compute):
        folder=self.root/'derivations'/kind; folder.mkdir(parents=True,exist_ok=True)
        identity=digest(key); path=folder/(identity+'.json'); claim=folder/(identity+'.claim')
        with (folder/(identity+'.lock')).open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if path.exists(): return native.read(path),native.ref(path)
            if claim.exists():
                value=dict(status='unavailable',reason='Interrupted derivation; retry prohibited',key=key)
            else:
                native.exclusive(claim,dict(key=key,attempted_at=native.now()))
                start=time.monotonic()
                try: value=compute()
                except Exception as exc:
                    value=dict(status='unavailable',reason=type(exc).__name__+': '+str(exc),key=key)
                value['elapsed_seconds']=time.monotonic()-start
            native.exclusive(path,value)
            return value,native.ref(path)

    def _structure(self, receipt, binders, chains):
        exact=self._asset(receipt,'structure')
        key=dict(structure_sha256=receipt['sha256'],codec=self.codec_identity,
                 binders=sorted(binders),chains=sorted(chains),interface_rule='CA<=8A')
        def compute():
            try: interface=self.interface_reader(receipt['path'],set(binders),set(chains))
            except Exception as exc:
                interface=dict(status='unavailable',reason=type(exc).__name__+': '+str(exc),residues=[],token_positions=[])
            try:
                if self.compressor is None:
                    codec=FoldcompCodec(self.foldcomp['path'],expected_sha256=self.foldcomp['sha256'],license_id='MIT')
                    if not re.search(r'(?<![0-9])1\.0\.0(?![0-9])',codec.metadata['version']):
                        raise ValueError('Foldcomp reported a version other than 1.0.0')
                    self.compressor=ChainwiseFoldcomp(codec=codec)
                result=self.compressor.compress_structure(self.store,receipt['path'],expected_sha256=receipt['sha256'],
                                                           interface_residues=interface['residues'])
            except Exception as exc:
                reason=type(exc).__name__+': '+str(exc)
                return dict(status='unavailable',reason=reason,interface=interface,
                            source_sha256=receipt['sha256'],l1=[],l2=[exact],
                            required_chain_ids=sorted(chains),chain_inventory_complete=False,
                            chains=[dict(auth_asym_id=chain,status='unavailable',reason=reason,
                                         chain_observed=False,identity_origin='required_role_binding',
                                         label_asym_id=None,entity_id=None,residue_map=[])
                                    for chain in sorted(chains)])
            if result.get('codec',{}).get('synthetic') and not self.allow_synthetic:
                raise ValueError('Synthetic codec cannot enter production storage')
            result['interface']=interface
            result['status']='available' if any(c['status']=='compressed' for c in result['chains']) else 'unavailable'
            return result
        result,summary=self._once('structures',key,compute)
        l1=[self._asset(summary,'structure_compression_manifest','L1'),*result.get('l1',[])]
        for asset in result.get('l1',[]): self.store.read_asset(asset)
        three_di=None; extra=[]
        if self.three_di_extractor is not None:
            three_di=self.three_di_extractor.extract(receipt,role_manifest=None)
            if three_di.get('structure_sha256')!=receipt['sha256']: raise ValueError('3Di source binding differs')
            for artifact in three_di.get('artifacts',[]):
                extra.append(self._asset(artifact,artifact.get('role','3di_artifact'),'L1'))
        return dict(exact=exact,l1=unique_assets(l1+extra),compression=result,compression_receipt=summary,three_di=three_di)

    def _validate(self, raw, path, expected_sha, prepared):
        native.verify(self.registration_receipt)
        path=Path(path).resolve()
        native.verify(dict(path=str(path),sha256=expected_sha))
        if native.canonical(native.read(path))!=native.canonical(raw): raise ValueError('In-memory panel differs from trusted saved panel')
        if (raw.get('schema')!=native.PANEL_SCHEMA or raw.get('scope')!=native.SCOPE or raw.get('protocol')!=native.PROTOCOL
                or raw.get('source_manifest')!=self.registration['source_manifest'] or raw.get('input') not in self.registration['inputs']):
            raise ValueError('Native panel differs from registered producer/input')
        expected_path=Path(self.registration['root']).resolve()/'sealed-native'/raw['input']['id']/'panel.json'
        if path!=expected_path: raise ValueError('Panel path is outside its registered sealed input')
        if set(raw['actions'])!={'reference',*native.ACTIONS}: raise ValueError('Native panel must record original and all nine slots')
        if raw.get('backbone'):
            b=raw['backbone']; native.verify(dict(path=b['structure_path'],sha256=b['structure_sha256']))
            if b['structure_sha256']!=raw['group_id']: raise ValueError('Native group differs from exact generated backbone')
        for action,row in raw['actions'].items():
            if row.get('action_id')!=action: raise ValueError('Native action identity differs')
            for receipt in row.get('receipts',[]): native.verify(receipt)
            if row['status']=='completed':
                f=row['refold']; native.verify(dict(path=f['metrics_path'],sha256=f['metrics_sha256']))
                native.verify(dict(path=f['structure_path'],sha256=f['structure_sha256']))
                closure={str(Path(r['path']).resolve()):r['sha256'] for r in row.get('receipts',[])}
                required=[f['structure_path'],f['metrics_path'],f['evaluation_request'],
                          str(Path(row['design']['mpnn_input_path'])/'input.json'),
                          *f.get('confidence_paths',[])]
                required.extend(f[k] for k in ('atom_confidence_path','native_refold_result_path') if f.get(k))
                if any(str(Path(p).resolve()) not in closure for p in required):
                    raise ValueError('Native raw structure/confidence/mapping is outside sealed receipt closure')
                metrics=native.read(f['metrics_path'])
                if metrics!=row['raw_metrics'] or metrics.get('antigen_binder_pair_iptm_mean')!=row['raw_iptm']:
                    raise ValueError('Raw iPTM differs from native metric receipt')
                admission=metrics.get('original_antigen_admission')
                if not isinstance(admission,dict) or type(admission.get('admitted')) is not bool or admission!=row['admission']:
                    raise ValueError('Admission differs from native metric receipt')
                if type(row['raw_iptm']) not in (int,float) or not math.isfinite(row['raw_iptm']) or not 0<=row['raw_iptm']<=1:
                    raise ValueError('Native raw iPTM outside declared units')
                if row['utility']!=(row['raw_iptm'] if admission['admitted'] else 0):
                    raise ValueError('Native utility differs from registered admission rule')
            elif row['status'] not in {'failed','missing'} or row.get('utility') is not None or row.get('raw_iptm') is not None:
                raise ValueError('Missing native slot was imputed')
        reference=raw['actions']['reference']
        if reference['status']=='completed' and raw['context_id']!=reference['refold']['structure_sha256']:
            raise ValueError('Pre-action context differs from exact original structure')
        if prepared is not None:
            if ((prepared.get('group'),prepared.get('context_id'))!=(raw['group_id'],raw['context_id'])
                    or prepared.get('condition',{}).get('reference_utility')!=reference['utility']):
                raise ValueError('Feature context/reference utility differs from native observation')
        return native.ref(path)

    def _card(self, *, receipt, object_id, context, group, l0, l1, l2, parents=(), measurements=None, text_fields=None):
        return self.store.ingest_receipt(receipt['path'],expected_sha256=receipt['sha256'],producer=PRODUCER,
                   object_id=object_id,context=context,group_id=group,measurement_fields=measurements or {},
                   text_fields=text_fields or {},l0=l0,l1=unique_assets(l1),l2=unique_assets(l2),parents=list(parents))

    def _source_card(self, target):
        annotation=native.read(native.verify(target['annotation']))
        if annotation['source_sha256']!=target['source']['sha256']: raise ValueError('Public source annotation hash mismatch')
        binders=set(annotation['antibody_mapping']); chains={r['auth_id'] for r in annotation['chains']}
        source=self._structure(target['source'],binders,chains)
        source_receipt=write_once(self.root/'source-receipts'/(target['source']['sha256']+'.json'),
                    dict(schema='h34-public-source-receipt-v1',target=target['target'],source=target['source'],
                         annotation=target['annotation'],source_annotation_refs=target.get('source_annotation_refs',[])))
        source_extra=[self._asset(r,'source_annotation') for r in [target['annotation'],*target.get('source_annotation_refs',[])]]
        card=self._card(receipt=source_receipt,object_id='source:'+target['source']['sha256'],
            context=dict(target=target['target'],protocol=native.PROTOCOL,kind='public_source'),group=target['source']['sha256'],
            l0=dict(target=target['target'],kind='public_source',three_di=source['three_di']),
            l1=source['l1'],l2=[source['exact'],*source_extra],text_fields={'target':'/target'})
        return card,source

    def ingest_sources(self):
        """Real CPU-only structural compression witness; zero predictive calls."""
        native.verify(self.registration_receipt)
        rows=[]
        for target in self.registration['source_manifest']['targets']:
            card,source=self._source_card(target)
            rows.append(dict(target=target['target'],card_id=card['id'],source=target['source'],
                             compression=source['compression'],three_di=source['three_di']))
        result=dict(schema='h34-source-storage-witness-v1',sources=rows,scientific_inference_calls=0,
                    synthetic=self.synthetic,producer_version=self.producer_version)
        write_once(self.root/'source-witness.json',result)
        return result

    def summary(self, result):
        """Compact fidelity/size evidence; missing chains remain in denominators."""
        compressed=[c for s in result['compression'].values() for c in s.get('chains',[]) if c['status']=='compressed']
        all_chains=[c for s in result['compression'].values() for c in s.get('chains',[])]
        unobserved=sum(c.get('chain_observed') is False for c in all_chains)
        unknown_inventory=sum(s.get('chain_inventory_complete') is False or not s.get('chains')
                              for s in result['compression'].values())
        cards=[self.store.get(i) for i in result['card_ids'].values()]
        structural={r['sha256']:r for c in cards for r in c['l2'] if r['role']=='structure'}
        l1={r['sha256']:r for c in cards for r in c['l1']}
        errors=[r['pack']['plddt']['max_abs_error_0_100'] for r in result['confidence'].values()
                if r.get('status')=='available' and r['pack'].get('plddt') and r['pack']['plddt']['max_abs_error_0_100'] is not None]
        fidelity={key:max((c['fidelity'][key] for c in compressed if c.get('fidelity',{}).get(key) is not None),default=None)
                  for key in ('backbone_rmsd','all_atom_rmsd','interface_rmsd')}
        return dict(structures=len(result['compression']),structures_with_available_L1=sum(s['status']=='available' for s in result['compression'].values()),
                    observed_chains=len(all_chains)-unobserved,unobserved_required_chains=unobserved,
                    accounted_chain_slots=len(all_chains),compressed_chains=len(compressed),
                    unavailable_chains=len(all_chains)-len(compressed),
                    structures_with_unknown_chain_inventory=unknown_inventory,
                    whole_structure_chain_count=None if unknown_inventory else len(all_chains),
                    unavailable_chains_are_lower_bound=bool(unknown_inventory),
                    raw_structure_bytes=sum(r['size'] for r in structural.values()),fcz_bytes=sum(c['bytes']['fcz'] for c in compressed),
                    all_L1_asset_bytes=sum(r['size'] for r in l1.values()),max_global_absolute_rmsd=fidelity,
                    confidence_packs=sum(v.get('status')=='available' for v in result['confidence'].values()),
                    max_plddt_roundtrip_error_0_100=max(errors,default=None),independent_measured_groups=self.store.support_count(
                        [o['evidence_id'] for o in result['observations'].values()]),synthetic=result['synthetic'])

    def ingest_panel(self, raw_native_panel, native_panel_path, feature_prepared=None, *, expected_panel_sha256):
        raw=copy.deepcopy(raw_native_panel)
        panel_receipt=self._validate(raw,native_panel_path,expected_panel_sha256,feature_prepared)
        identity=panel_receipt['sha256']; folder=self.root/'panels'/identity; folder.mkdir(parents=True,exist_ok=True)
        with (folder/'ingest.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            result_path=folder/'ingestion.json'
            if result_path.exists():
                result=native.read(result_path)
                if feature_prepared is not None and result['condition']!=feature_prepared['condition']:
                    raise ValueError('Feature condition changed after immutable panel ingestion')
                for card_id in result['card_ids'].values():
                    card=self.store.get(card_id)
                    for asset in [*card['l1'],*card['l2']]: self.store.read_asset(asset)
                return result
            panel_asset=self._asset(panel_receipt,'native_panel')
            target=next(x for x in raw['source_manifest']['targets'] if x['target']==raw['input']['target'])
            source_card,source=self._source_card(target)
            cards={'source':source_card['id']}; compression={target['source']['sha256']:source['compression']}
            backbone=None; prep=None
            if raw.get('backbone'):
                b=raw['backbone']; prep=native.read(Path(b['mpnn_input_path'])/'input.json')
                backbone=self._structure(dict(path=b['structure_path'],sha256=b['structure_sha256']),set(prep['roles']),set(prep['sequences']))
                compression[b['structure_sha256']]=backbone['compression']
                receipt=write_once(folder/'backbone-receipt.json',dict(schema='h34-native-backbone-receipt-v1',
                        source_panel=panel_receipt,source_pointer='/backbone',input=raw['input'],backbone=b))
                card=self._card(receipt=receipt,object_id='backbone:'+b['structure_sha256'],
                    context=dict(target=target['target'],protocol=native.PROTOCOL,kind='generated_backbone'),group=raw['group_id'],
                    l0=dict(kind='generated_backbone',three_di=backbone['three_di']),l1=backbone['l1'],
                    l2=[backbone['exact'],panel_asset,self._asset(native.ref(Path(b['mpnn_input_path'])/'input.json'),'prepared_mapping')],
                    parents=[source_card['id']])
                cards['backbone']=card['id']
            observations={}; confidence={}
            for action in ['reference',*native.ACTIONS]:
                row=raw['actions'][action]; structure=None; l1=[]; l2=[panel_asset]
                for r in row.get('receipts',[]):
                    # This closure excludes the model checkpoint inventory in
                    # the panel manifest; only exact per-call raw artifacts copy.
                    role='native_artifact'
                    if row.get('refold') and r['sha256']==row['refold'].get('structure_sha256'): role='structure'
                    l2.append(self._asset(r,role))
                if row['status']=='completed':
                    fold=row['refold']; current_prep=native.read(Path(row['design']['mpnn_input_path'])/'input.json')
                    structure=self._structure(dict(path=fold['structure_path'],sha256=fold['structure_sha256']),
                                              set(current_prep['roles']),set(current_prep['sequences']))
                    compression[fold['structure_sha256']]=structure['compression']; l1+=structure['l1']; l2.append(structure['exact'])
                    full_path=fold.get('atom_confidence_path')
                    if full_path:
                        full_receipt=native.ref(full_path); l2.append(self._asset(full_receipt,'full_confidence'))
                        request_receipt=native.ref(fold['evaluation_request']); l2.append(self._asset(request_receipt,'sequence_only_request'))
                        key=dict(full_data_sha256=full_receipt['sha256'],request_sha256=request_receipt['sha256'],
                                 mapping_sha256=native.sha(Path(row['design']['mpnn_input_path'])/'input.json'),
                                 structure_sha256=fold['structure_sha256'])
                        def pack():
                            interface=structure['compression'].get('interface',{})
                            return dict(status='available',source=full_receipt,
                                        pack=pack_confidence(native.read(full_path),native.read(request_receipt['path']),current_prep,interface))
                        packed,packed_receipt=self._once('confidence',key,pack)
                        confidence[action]=packed; l1.append(self._asset(packed_receipt,'confidence_pack','L1'))
                    else: confidence[action]=dict(status='unavailable',reason='Native full confidence path missing')
                receipt=write_once(folder/(action+'-receipt.json'),dict(schema='h34-native-action-extraction-v1',
                        source_panel=panel_receipt,source_pointer='/actions/'+action,source_registration=self.registration_receipt,
                        input=raw['input'],group_id=raw['group_id'],context_id=raw['context_id'],action=row))
                group=raw['group_id'] or ('unavailable-input:'+digest(raw['input']))
                card=self._card(receipt=receipt,object_id=raw['input']['id']+':'+action,
                    context=dict(context_id=raw['context_id'],target=target['target'],action_id=action,protocol=native.PROTOCOL),
                    group=group,l0=dict(status=row['status'],action_id=action,target=target['target'],
                        source_panel_sha256=identity,source_pointer='/actions/'+action,
                        three_di=structure['three_di'] if structure else None),l1=l1,l2=l2,
                    parents=[cards[k] for k in ('source','backbone') if k in cards],
                    measurements={'utility':dict(pointer='/action/utility',tier='scored',unit='1'),
                                  'raw_iptm':dict(pointer='/action/raw_iptm',tier='predicted',unit='1')},
                    text_fields={'status':'/action/status'})
                cards[action]=card['id']
                observations[action]=dict(evidence_id=card['id'],origin='evaluator',text_kind='observed',tier='scored',
                     status='measured' if row['status']=='completed' else 'missing',utility=row['utility'],
                     raw_iptm=row['raw_iptm'],raw_iptm_tier='predicted',admission=row.get('admission'),
                     receipt_sha256=receipt['sha256'],native_panel_sha256=identity,native_pointer='/actions/'+action,
                     group=raw['group_id'],context_id=raw['context_id'],action_id=action,scope=native.SCOPE,
                     protocol=native.PROTOCOL,available_at=card['available_at'],reference_utility=raw['actions']['reference']['utility'])
            result=dict(schema='h34-storage-ingestion-v1',group=raw['group_id'],context_id=raw['context_id'],
                        scope=native.SCOPE,protocol=native.PROTOCOL,source_panel=panel_receipt,
                        observations=observations,card_ids=cards,compression=compression,confidence=confidence,
                        condition=copy.deepcopy(feature_prepared['condition']) if feature_prepared else None,
                        synthetic=self.synthetic,completed_at=native.now())
            native.exclusive(result_path,result)
            return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('source-witness')
    ingest=commands.add_parser('ingest-panel')
    ingest.add_argument('--panel',type=Path,required=True)
    ingest.add_argument('--expected-sha256',required=True)
    ingest.add_argument('--features',type=Path)
    args=parser.parse_args(); config=native.read(args.config)
    three_di=None
    if config.get('foldseek'):
        from .structure_3di import ThreeDiExtractor
        three_di=ThreeDiExtractor(Path(config['root'])/'3di',foldseek=config['foldseek'])
    pipeline=H34StoragePipeline(config['root'],native_registration_receipt=config['native_registration_receipt'],
                                foldcomp=config['foldcomp'],three_di_extractor=three_di)
    if args.command=='source-witness':
        result=pipeline.ingest_sources()
        print(native.canonical(dict(source_witness=native.ref(pipeline.root/'source-witness.json'),
                sources=len(result['sources']),scientific_inference_calls=0)))
    else:
        result=pipeline.ingest_panel(native.read(args.panel),args.panel,
                  native.read(args.features) if args.features else None,expected_panel_sha256=args.expected_sha256)
        print(native.canonical(dict(ingestion=native.ref(pipeline.root/'panels'/args.expected_sha256/'ingestion.json'),
                                    summary=pipeline.summary(result))))


if __name__=='__main__': main()
