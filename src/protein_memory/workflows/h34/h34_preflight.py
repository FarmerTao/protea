"""Read-only H34 environment and source checks. Never acquire or infer."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.h34"


import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys

from . import h34_native as native


def preflight(root, runtime):
    root, runtime = Path(root).resolve(), Path(runtime).resolve()
    if not str(root).startswith('/data/') or not runtime.is_relative_to(root):
        raise ValueError('Expected a registered server runtime under H34 /data')
    environment = {**os.environ, 'CUDA_VISIBLE_DEVICES': '', 'HF_HUB_OFFLINE': '1',
                   'TRANSFORMERS_OFFLINE': '1', 'WANDB_MODE': 'disabled',
                   'PYTHONDONTWRITEBYTECODE': '1'}
    manifest = native.read(root / 'source-manifest.json')
    native.validate_manifest(manifest)
    code_manifest = native.read(runtime / 'CODE_MANIFEST.json')
    for receipt in code_manifest['files']:
        native.verify(receipt)
    # Native legacy sources and the new memory package intentionally live in
    # different worker processes. Test both import resolutions separately.
    native_probe = '''import runpy,types,json
n=types.SimpleNamespace(**runpy.run_path(%r))
m=n.read(%r)
n.import_runtime(m['runtime_paths'])
expected={r['path']:r['sha256'] for r in m['source_files']}
assert all(expected.get(r['path'])==r['sha256'] for r in n.imported_receipts())
print('NATIVE_IMPORT_SOURCE_MATCH')
''' % (str(Path(__file__).with_name('h34_native.py')), str(root / 'source-manifest.json'))
    modern_probe = '''from protein_memory.workflows.h34 import h34_features,h34_learning,h34_experiment,h34_storage_pipeline
from protein_memory.memory import falsifiable
from protein_memory.retrieval import neighborhood
from protein_memory.storage import cards,compression
print('H34_IMPORT_OK')
'''
    checks = []
    for code, expected in ((native_probe, 'NATIVE_IMPORT_SOURCE_MATCH'), (modern_probe, 'H34_IMPORT_OK')):
        result = subprocess.run([sys.executable, '-c', code], env=environment, text=True,
                                capture_output=True, timeout=120, check=True)
        if expected not in result.stdout.splitlines():
            raise ValueError('Environment import sentinel missing')
        checks.append(expected)
    tool_config = native.read(root / 'STORAGE_WITNESS_CONFIG_v3.json')
    for key in ('foldcomp', 'foldseek'):
        native.verify(tool_config[key])
    calibration = root / 'engineering/cdr-calibration-v3/cdr-calibration.json'
    if native.sha(calibration) != 'fe5b2b352d8b4662a7dec061b2d17396e9f26852b10f1b5996b9479c2beb0761':
        raise ValueError('Source-only CDR calibration changed')
    image = native.read(native.verify(manifest['backend_config']))['opendde_refold']['image']
    found = subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', image],
                           capture_output=True, text=True, check=True, timeout=30)
    if found.stdout.strip() != image:
        raise ValueError('Registered Fold runtime image unavailable')
    return dict(schema='h34-read-only-preflight-v1', source_manifest=native.ref(root/'source-manifest.json'),
                code_manifest=native.ref(runtime/'CODE_MANIFEST.json'), checks=checks,
                executable=sys.executable, prefix=sys.prefix,
                packages={n: importlib.metadata.version(n) for n in
                          ('pytest', 'torch', 'transformers', 'gemmi', 'numpy', 'fastapi')},
                cuda_visible_devices=environment['CUDA_VISIBLE_DEVICES'],
                scientific_calls=0, new_gpu_kernel_witness=False,
                native_inference_readiness_established=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--runtime', required=True)
    args = parser.parse_args()
    print(json.dumps(preflight(args.root, args.runtime), sort_keys=True))
