"""CPU acceptance entry point. All fixtures are labelled and excluded from science."""
import argparse
import json
import os
from pathlib import Path

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--stage', choices=['F0', 'F1', 'F2', 'F3', 'F4'], required=True)
    a = p.parse_args()
    root = Path(os.environ['H20_ROOT'])
    assert str(root).startswith('/data/'), 'All artifacts must remain on server /data'
    checks = ['entrypoint_server_output']
    if a.stage != 'F0':
        from .evidence import cpu_checks
        checks += cpu_checks()
    if a.stage in ('F2', 'F3', 'F4'):
        from .plans import cpu_checks as plan_checks
        checks += plan_checks()
        from .interface_skills import provider_memory
        rejected={'errors':[{'kind':'plans','item':{'hypothesis':'PLACEHOLDER_rejected_hypothesis'},'error':'PLACEHOLDER_rejected_hypothesis'}], 'plan_library':[]}
        assert 'PLACEHOLDER_rejected_hypothesis' not in json.dumps(provider_memory(rejected))
        assert rejected['errors'][0]['item']['hypothesis']=='PLACEHOLDER_rejected_hypothesis'
        checks.append('rejected_hypothesis_archived_not_exposed_empty_library')
    if a.stage in ('F3', 'F4'):
        from .lineage import cpu_checks as lineage_checks
        checks += lineage_checks()
    if a.stage=='F4':
        from .protocol import check_matrix
        checks += check_matrix()
        from .integration_checks import checks as integration_checks
        checks += integration_checks(root/'implement-stage')
    out = root / 'implement-stage' / ('PLACEHOLDER_' + a.stage + '_smoke.json')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'fixture_only': True, 'science': False,
                               'checks': checks, 'stage': a.stage}, indent=2))
    print(json.dumps({'stage': a.stage, 'passed': len(checks), 'artifact': str(out)}))

if __name__ == '__main__':
    main()
