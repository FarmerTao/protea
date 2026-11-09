"""Validate trusted observations; expose quality and completion separately."""
import json
import math
import re
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def sha256(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def verify(case, data):
    for key in ('seed', 'arm', 'target'):
        require(data[key] == case[key], f'identity mismatch: {key}')
    status = data['status']
    require(status in {'completed', 'failed', 'censored'}, 'invalid status')
    require(data['parent_sha256'] == case['parent_sha256'] and sha256(data['parent_sha256']), 'parent mismatch')
    initial = data['initial_objective']
    require(finite_number(initial), 'invalid initial objective')
    n = data['completed_rounds']
    require(type(n) is int and 0 <= n <= case['max_cycles'], 'invalid completed round count')
    require(status != 'completed' or n == case['max_cycles'], 'partial run marked completed')
    rows = data['observations']
    require(isinstance(rows, list), 'observations must be a list')
    batches = {i: [] for i in range(1, n + 1)}
    ids, sequences = set(), set()
    for row in rows:
        index = row['round']
        require(type(index) is int and index in batches, 'observation outside completed rounds')
        ident = row['id']
        require(isinstance(ident, str) and bool(ident) and ident not in ids, 'invalid or duplicate observation ID')
        require(sha256(row['sequence_sha256']), 'invalid sequence hash')
        require(finite_number(row['objective']), 'nonfinite objective')
        require(type(row['gate_passed']) is bool, 'invalid gate verdict')
        ids.add(ident)
        sequences.add(row['sequence_sha256'])
        batches[index].append(row)
    best, curve = initial, []
    for index, batch in batches.items():
        require(0 < len(batch) <= case['candidates_per_cycle'], 'invalid batch size')
        for row in batch:
            if row['gate_passed']:
                best = min(best, row['objective'])
        curve.append(dict(round=index, best=best, change_from_parent=best-initial))
    return dict(status=status, completed_rounds=n, curve=curve, observations=len(ids),
                unique_sequences=len(sequences), improvement=initial-best)


def main():
    out = Path('/logs/verifier')
    out.mkdir(parents=True, exist_ok=True)
    rewards = dict(record_valid=0, completed=0, failed=0, censored=0, improvement=0)
    (out/'reward.json').write_text(json.dumps(rewards))
    try:
        case = json.loads(Path('/tests/case.json').read_text())
        parent = json.loads(Path('/trusted/parent.json').read_text())
        require(parent['seed'] == case['seed'] and parent['target'] == case['target'], 'parent identity mismatch')
        case['parent_sha256'] = parent['parent_sha256']
        data = json.loads(Path('/trusted/results.json').read_text())
        require(data['initial_objective'] == parent['objective'], 'parent score mismatch')
        metrics = verify(case, data)
        rewards.update(record_valid=1, improvement=metrics['improvement'])
        rewards[metrics['status']] = 1
        (out/'metrics.json').write_text(json.dumps(metrics, indent=2, allow_nan=False))
        (out/'reward.json').write_text(json.dumps(rewards, allow_nan=False))
    except Exception as error:
        (out/'verification_error.json').write_text(json.dumps(dict(type=type(error).__name__, error=str(error))))
        raise


if __name__ == '__main__':
    main()
