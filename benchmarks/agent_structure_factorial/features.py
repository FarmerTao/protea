"""Local CA geometry, explicit missingness, no score-trained ranking."""
import json
from pathlib import Path
import numpy as np
import gemmi
from .bank import digest
def geometry(path,prep,source_labels=False):
    model=gemmi.read_structure(str(path))[0];coords={};coverage={}
    for ch,seq in prep['sequences'].items():
        if source_labels:
            keyed={(r.subchain,r.label_seq):r for c in model for r in c if r.label_seq is not None}
            source_chain=prep.get('source_chain_map',{}).get(ch,ch)
            residues=[keyed[(source_chain,r['source_label_position'])] for r in prep['mapping'][ch]]
        else:
            residues=[r for r in model[ch] if gemmi.find_tabulated_residue(r.name).is_amino_acid()]
        if len(residues)!=len(seq):raise ValueError('Geometry chain length/mapping differs: '+ch)
        actual=''.join(gemmi.find_tabulated_residue(r.name).one_letter_code for r in residues)
        if actual!=seq:raise ValueError('Geometry sequence binding differs: '+ch)
        xyz=[]
        for r in residues:
            a=r.find_atom('CA','*');xyz.append([a.pos.x,a.pos.y,a.pos.z] if a else [np.nan]*3)
        coords[ch]=np.asarray(xyz);coverage[ch]=float(np.isfinite(coords[ch]).all(axis=1).mean())
    binders=set(prep['roles']);antigens=set(coords)-binders
    if not binders or not antigens:raise ValueError('Missing antigen/binder roles')
    antigen_rows=[(ch,i+1,x) for ch in sorted(antigens) for i,x in enumerate(coords[ch]) if np.isfinite(x).all()]
    if not antigen_rows:raise ValueError('No antigen CA geometry')
    ax=np.asarray([x[2] for x in antigen_rows]);sites=[];epitope=set();bands=[]
    for ch in sorted(binders):
        editable=[r['index'] for r in prep['mapping'][ch] if r['redesign']]
        groups=[]
        for p in editable:
            if not groups or p!=groups[-1][-1]+1:groups.append([])
            groups[-1].append(p)
        for group in groups:
            gs=[]
            for p in group:
                ca=coords[ch][p-1]
                if not np.isfinite(ca).all():continue
                distances=np.linalg.norm(ax-ca,axis=1);near=np.where(distances<=8.)[0]
                epitope.update((antigen_rows[i][0],antigen_rows[i][1]) for i in near)
                site={'chain':ch,'position':p,'contact':bool(len(near)),'min_antigen_ca_distance':round(float(distances.min()),3)}
                sites.append(site);gs.append(site)
            bands.append({'chain':ch,'range':[group[0],group[-1]],'n':len(group),
                'observed':len(gs),'contact_n':sum(x['contact'] for x in gs)})
    return {'structure_sha256':digest(path),'coverage':min(coverage.values()),'cdr_bands':bands,'sites':sites,
        'epitope':sorted(epitope),'confidence':'CA coverage only; no calibrated fold confidence',
        'meaning':'CA distance<=8A contact proxy, not affinity or chemical interaction'}
def card(g):
    return {'structure_sha256':g['structure_sha256'],'coverage':g['coverage'],
        'cdr_bands':[[x['chain'],*x['range'],x['n'],x['observed'],x['contact_n']] for x in g['cdr_bands']],
        'contact_positions':[[s['chain'],s['position']] for s in g['sites'] if s['contact']],
        'epitope_positions':g['epitope']}
def similarity(query,case,qseq,cseq,prep,operation):
    positions=[(ch,r['index']-1) for ch in prep['roles'] for r in prep['mapping'][ch] if r['redesign']]
    seq=sum(qseq[c][i]==cseq[c][i] for c,i in positions)/len(positions)
    qe,ce=set(map(tuple,query['epitope'])),set(map(tuple,case['epitope']))
    overlap=len(qe&ce)/len(qe|ce) if qe|ce else 0.
    def fractions(g):return [x['contact_n']/x['n'] for x in g['cdr_bands']]
    qf,cf=fractions(query),fractions(case)
    if len(qf)!=len(cf):raise ValueError('CDR band correspondence differs')
    geom=1.-sum(abs(a-b) for a,b in zip(qf,cf))/len(qf)
    op=float(operation in ('constrained_de_novo_diffusion','diffusion_cdr_generation'))
    coverage=min(query['coverage'],case['coverage'])
    usable=coverage>=.9
    local=.35*seq+.30*overlap+.20*geom+.15*op
    return {'cdr_identity':seq,'epitope_jaccard':overlap,'contact_fraction_similarity':geom,
        'operation_match':op,'coverage':coverage,'usable':usable,'local_score':local}
def rank_cases(text_order,features):
    n=len(text_order);rows=[]
    for i,rid in enumerate(text_order):
        f=features[rid];text=(n-i)/n
        score=.35*text+.65*f['coverage']*f['local_score'] if f['usable'] else text
        rows.append({'record_id':rid,'text_rank':i+1,'score':score,**f})
    # If a modality lacks usable local geometry, fall back globally, not per hit.
    if not all(x['usable'] for x in rows):
        return list(text_order),{'status':'text_fallback_missing_coverage','rows':rows}
    rows.sort(key=lambda x:(-x['score'],x['text_rank'],x['record_id']))
    return [x['record_id'] for x in rows],{'status':'local_ranked','rows':rows}
async def prepare_history(backend,output,identity):
    from benchmarks.antibody_panel.panel_memory_h4 import PanelMemoryH4
    from benchmarks.antibody_panel_h6.panel_agent_h6 import native_query_sequence,live_context
    memory=PanelMemoryH4(identity=identity,arm='strong_text',target=backend.target,protocol={},
        output=output,source_pdb=backend.pdb,source_structure=backend.cropped_path,query_roles={},target_roles={},scope=identity)
    _,seq=native_query_sequence(backend,backend.original_sequences)
    recalled=await memory.recall(1,live_context(backend,'diffusion_cdr_generation',None),{},seq,structure_query_path=backend.cropped_path)
    prep=backend.history_prep
    query=geometry(backend.cropped_path,{**prep,'sequences':backend.original_sequences},source_labels=True)
    by_id=memory.case_by_record
    text_order=recalled['history_selection']['ranked_ids'];computed={};cards={};refs={str(backend.cropped_path):digest(backend.cropped_path)}
    for rid,c in by_id.items():
        path=c['structure']['path']
        if digest(path)!=c['structure']['sha256']:raise ValueError('Historical geometry changed')
        g=geometry(path,{**prep,'sequences':c['sequences']});computed[rid]=similarity(query,g,backend.original_sequences,c['sequences'],prep,c['operation'])
        cards[rid]=card(g);refs[path]=digest(path)
    local_order,evidence=rank_cases(text_order,computed)
    return {'text_order':text_order,'local_order':local_order,'rank_evidence':evidence,
        'cases':{rid:by_id[rid]['content'] for rid in text_order},'cards':cards,'query_card':card(query),
        'artifact_hashes':refs,'query':'fixed source; never own or other-arm best result'}
def history_for(prepared,arm):
    local=arm.startswith('local');with_cards=arm in ('text_cards','local_cards','local_cards_dream')
    order=prepared['local_order'] if local else prepared['text_order'];ids=order[:3]
    facts='\n---\n'.join('CASE_ID='+rid+'\n'+prepared['cases'][rid] for rid in ids)
    if len(facts.encode())>6000:raise ValueError('Whole historical cases exceed fact budget')
    result={'history_record_ids':ids,'history_text':facts,'query_reference':'fixed source',
        'selection_method':'local CDR/interface features' if local else 'native text order'}
    if with_cards:
        payload={'query':prepared['query_card'],'cases':{rid:prepared['cards'][rid] for rid in ids},
            'cdr_band_columns':'chain,start,end,residue_count,observed_CA,contact_count',
            'meaning':'CA<=8A contact proxy; sequence/index mapped; coverage is completeness, not calibrated confidence or affinity'}
        if len(json.dumps(payload,separators=(',',':')).encode())>2500:raise ValueError('Geometry cards exceed budget')
        result['structure_features']=payload
    return result
