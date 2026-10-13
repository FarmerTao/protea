"""Instrument the actual existing MPNN sampler without changing its algorithm."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys

UTILS = Path('/data/public_repo/AureZoo/vendor/bindinggym_infer/baselines/protein_mpnn')
CLI = Path('/data/public_repo/AureZoo/vendor/proteinmpnn/protein_mpnn_run.py')
sys.path.insert(0, str(UTILS))
import protein_mpnn_utils as utils
if Path(utils.__file__).resolve() != UTILS / 'protein_mpnn_utils.py':
    raise RuntimeError('Wrong utility implementation')
original = utils.ProteinMPNN.sample

def recorded(self, *args, **kwargs):
    bias = kwargs['bias_by_res']
    mask = kwargs['chain_M_pos']
    if bias is None or not bias.isfinite().all():
        raise ValueError('Missing or invalid consumed bias')
    if (bias.abs().sum(-1) * (1-mask)).sum().item() != 0:
        raise ValueError('Actual sampler bias touches fixed positions')
    receipt = Path(os.environ['PROTEA_BIAS_SAMPLER_RECEIPT'])
    if receipt.exists():
        raise RuntimeError('Duplicate sampler invocation')
    result = original(self, *args, **kwargs)
    data = {'actual_bias': bias.detach().cpu().tolist(),
            'temperature': kwargs['temperature'],
            'nonzero': int((bias != 0).sum().item()),
            'probs_shape': list(result['probs'].shape),
            'probs_finite': bool(result['probs'].isfinite().all()),
            'probs_sha256': hashlib.sha256(result['probs'].detach().cpu().numpy().tobytes()).hexdigest(),
            'utility_sha256': hashlib.sha256((UTILS/'protein_mpnn_utils.py').read_bytes()).hexdigest(),
            'cli_sha256': hashlib.sha256(CLI.read_bytes()).hexdigest()}
    receipt.write_text(json.dumps(data))
    return result

utils.ProteinMPNN.sample = recorded
sys.argv[0] = str(CLI)
runpy.run_path(str(CLI), run_name='__main__')
