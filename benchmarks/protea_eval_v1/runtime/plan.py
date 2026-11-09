"""Render the proposed matrix; no scheduler or paid model calls."""
import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def release_errors(campaign, targets):
    errors = []
    if campaign['status'] != 'frozen':
        errors.append('campaign is not frozen')
    for name, passed in campaign['acceptance'].items():
        if passed is not True:
            errors.append('acceptance missing: ' + name)
    for target in targets:
        if target['status'] != 'verified':
            errors.append('unbound target: ' + target['id'])
        artifacts = target.get('artifacts', [])
        if not artifacts:
            errors.append('missing artifacts: ' + target['id'])
        for artifact in artifacts:
            path = Path(artifact['path'])
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != artifact['sha256']:
                errors.append('artifact mismatch: ' + str(path))
    return errors


def matrix(campaign, targets):
    for harness, target, task, seed, arm in itertools.product(
        campaign['harnesses'], targets, campaign['tasks'], campaign['seeds'], campaign['arms']
    ):
        yield dict(run_id=f"{harness}-{target['id']}-{task}-s{seed}-{arm}",
                   harness=harness, target=target['id'], task=task, seed=seed, arm=arm,
                   candidate_budget=campaign['candidate_budget'], status='planned_not_launched')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path)
    parser.add_argument('--check-release', action='store_true')
    args = parser.parse_args()
    campaign = json.loads((ROOT / 'configs/campaign.json').read_text())
    targets = json.loads((ROOT / 'configs/targets.json').read_text())
    if args.check_release:
        errors = release_errors(campaign, targets)
        print(json.dumps({'ready': not errors, 'blockers': errors}, indent=2))
        raise SystemExit(1 if errors else 0)
    if not args.output:
        parser.error('--output or --check-release required')
    rows = list(matrix(campaign, targets))
    with args.output.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f'{len(rows)} planned runs; none launched')
