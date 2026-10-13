"""Validate antibody input specifications with installed BoltzGen, CPU only."""
import argparse
import json
import subprocess
from pathlib import Path


def configure(sources, annotations, backend, output):
    output.mkdir(parents=True, exist_ok=False)
    config = json.loads(backend.read_text())
    report = []
    for mapping_path in sorted(annotations.glob('*/mapping.json')):
        m = json.loads(mapping_path.read_text())
        target = m['target']
        folder = output / target
        folder.mkdir()
        source = sources / m['pdb'] / (m['pdb'] + '.cif')
        includes, designs = [], []
        structure_groups = [{"group": {"id": "all", "visibility": 1}}]
        for chain in m['chains']:
            if len(chain['label_ids']) != 1:
                raise ValueError('Ambiguous source chain label')
            label = chain['label_ids'][0]
            spec = {'id': label}
            antibody = m['antibody_mapping'].get(chain['auth_id'])
            if antibody:
                spec['res_index'] = str(antibody['variable_start']) + '..' + str(antibody['variable_end'])
                positions = sorted(i for region, indices in antibody['regions'].items()
                                   if region.startswith('CDR') for i in indices)
                designs.append({'chain': {'id': label, 'res_index': ','.join(map(str, positions))}})
                structure_groups.append({'group': {'id': label, 'visibility': 0,
                                                   'res_index': ','.join(map(str, positions))}})
            includes.append({'chain': spec})
        payload = {'entities': [{'file': {'path': str(source), 'include': includes, 'design': designs,
                                          'structure_groups': structure_groups}}]}
        request = folder / 'cdr-complex.yaml'
        request.write_text(json.dumps(payload, indent=2))
        protocol = 'antibody-anything' if len(m['antibody_mapping']) == 2 else 'nanobody-anything'
        cmd = [config['boltzgen_cli'], 'configure', str(request), '--output', str(folder / 'configured'),
               '--protocol', protocol, '--steps', 'design', '--num_designs', '1',
               '--diffusion_batch_size', '1', '--devices', '1', '--num_workers', '0',
               '--design_checkpoints', config['generator_checkpoint'],
               '--inverse_fold_checkpoint', config['inverse_checkpoint'],
               '--folding_checkpoint', config['refold_checkpoint'],
               '--affinity_checkpoint', config['affinity_checkpoint'],
               '--moldir', config['moldir'], '--cache', config['cache']]
        with (folder / 'configure.log').open('w') as log:
            try:
                p = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=120)
                result = {'target': target, 'exit_code': p.returncode, 'status': 'passed' if p.returncode == 0 else 'failed'}
            except subprocess.TimeoutExpired:
                result = {'target': target, 'status': 'timeout'}
        result.update(scientific_started=False, gpu_inference_calls=0, command=cmd)
        report.append(result)
        (output / 'configure-report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for key in ['sources', 'annotations', 'backend', 'output']:
        parser.add_argument('--' + key, type=Path, required=True)
    a = parser.parse_args()
    configure(a.sources, a.annotations, a.backend, a.output)
