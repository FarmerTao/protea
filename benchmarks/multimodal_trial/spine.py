"""CPU-only cohort shape witness; never a scientific outcome."""
import argparse
import json
from pathlib import Path

SEEDS = (126, 127, 128)
ARMS = ('local_review', 'native_review', 'native_dream')

def shape():
    return {'shared_prefixes': 3, 'scientific_arms': 9, 'logical_slots': 360,
            'physical_pairs': 156, 'max_backbones': 60, 'max_physical_refolds': 216,
            'max_native_calls': 183, 'max_design_calls': 156,
            'max_reflection_calls': 27, 'max_dream_calls': 9, 'max_review_calls': 18}

if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('--output', required=True); a = p.parse_args()
    path = Path(a.output)
    if not str(path.resolve()).startswith('/data/') or 'CPU_SMOKE' not in path.name:
        raise ValueError('CPU witness must have an explicit server-only smoke path')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x') as f:
        json.dump({'status': 'passed', 'synthetic': True, 'science_started': False,
                   'groups': [[f'h17-s{s}-common-prefix', *[f'h17-s{s}-{arm}'
                       for arm in ARMS[i:]+ARMS[:i]]] for i, s in enumerate(SEEDS)],
                   **shape()}, f, indent=2)
    print('F0 cohort spine passed; no model or fold calls')
