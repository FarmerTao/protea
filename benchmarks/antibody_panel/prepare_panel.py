"""CPU-only preparation of a fixed public antibody panel; never launches models."""
import argparse
import hashlib
import json
from pathlib import Path

PANEL = {
    'PDL1': ('5JDS', ['A'], {'B': 'H'}),
    'HER2': ('1N8Z', ['C'], {'B': 'H', 'A': 'L'}),
    'EGFR': ('1YY9', ['A'], {'D': 'H', 'C': 'L'}),
    'IL7RA': ('6P50', ['C'], {'H': 'H', 'L': 'L'}),
    'TNF': ('5M2I', ['A', 'B', 'C'], {'G': 'H'}),
}


def prepare(source, output):
    import gemmi
    from abnumber import Chain
    output.mkdir(parents=True, exist_ok=False)
    report = {'status': 'preparation_only', 'targets': []}
    for target, (pdb, antigens, antibodies) in PANEL.items():
        row = {'target': target, 'pdb': pdb, 'status': 'failed'}
        try:
            folder = output / target
            folder.mkdir()
            src = source / pdb / (pdb + '.cif')
            st = gemmi.read_structure(str(src))
            model = st[0]
            entity_sequences = {}
            for f in (source / pdb).glob('entity-*.json'):
                e = json.loads(f.read_text())
                for c in e['rcsb_polymer_entity_container_identifiers']['auth_asym_ids']:
                    entity_sequences[c] = e['entity_poly']['pdbx_seq_one_letter_code_can']
            mapping = {}
            for auth, role in antibodies.items():
                sequence = entity_sequences[auth]
                numbered = Chain(sequence, scheme='imgt')
                variable = numbered.seq
                offset = sequence.find(variable)
                if offset < 0:
                    raise ValueError('Variable domain does not align to entity sequence')
                if (role == 'H') != numbered.is_heavy_chain():
                    raise ValueError('Antibody chain type conflicts with source metadata')
                observed = {int(res.label_seq): res for res in model[auth]
                            if res.label_seq is not None and res.find_atom('CA', '*')}
                regions = {}
                indexed = list(numbered)
                for region, aa_map in numbered.regions.items():
                    inds = [offset + i + 1 for i, (pos, _) in enumerate(indexed)
                            if pos in aa_map]
                    if region.startswith('CDR') and any(i not in observed for i in inds):
                        raise ValueError('Missing CDR coordinates: ' + auth + ':' + region)
                    regions[region] = inds
                mapping[auth] = {'role': role, 'variable_start': offset + 1,
                                 'variable_end': offset + len(variable), 'regions': regions,
                                 'missing_variable_positions': [i for i in range(offset + 1, offset + len(variable) + 1) if i not in observed]}
            # Preserve full input: cropping and antigen assembly must be independently
            # reviewed before scientific use. Label/auth index maps are explicit.
            chains = []
            for auth in antigens + list(antibodies):
                chain = model[auth]
                ca = [res for res in chain if res.label_seq is not None and res.find_atom('CA', '*')]
                chains.append({'auth_id': auth, 'label_ids': sorted({res.subchain for res in ca}),
                               'ca_residues': len(ca), 'entity_length': len(entity_sequences[auth])})
            binder_ca = [res.find_atom('CA', '*').pos for a in antibodies for res in model[a]
                         if res.label_seq is not None and res.find_atom('CA', '*')]
            contact_count = sum(any(res.find_atom('CA', '*').pos.dist(b) <= 12 for b in binder_ca)
                                for a in antigens for res in model[a]
                                if res.label_seq is not None and res.find_atom('CA', '*'))
            if not contact_count:
                raise ValueError('Selected antigen assembly has no proximity to binder')
            row.update(status='annotated_not_scientifically_ready', chains=chains,
                       antibody_mapping=mapping, antigen_near_binder_ca_count=contact_count,
                       source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                       remaining=['assembly/crop verification', 'complex evaluator witness',
                                  'CDR-only generation and MPNN witness', 'matched LLM task witness'])
            (folder / 'mapping.json').write_text(json.dumps(row, indent=2))
        except Exception as exc:
            row['error'] = type(exc).__name__ + ': ' + str(exc)
        report['targets'].append(row)
    (output / 'preparation-report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sources', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.sources, args.output)
