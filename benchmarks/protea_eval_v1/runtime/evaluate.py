"""Score canonical trusted receipts; this module does not establish their provenance."""
import argparse
import json
import math
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def score(task, result):
    for key in ('task_id', 'protocol_sha256', 'initial_sha256'):
        require(result[key] == task[key], 'identity mismatch: ' + key)
    require(result['status'] in ('completed', 'failed', 'censored', 'not_evaluable'), 'invalid status')
    budget = task['candidate_budget']
    require(type(budget) is int and budget > 0, 'invalid budget')
    require(type(task['minimize']) is bool, 'invalid objective direction')
    initial, scale, goal = (task[k] for k in ('initial_objective', 'calibration_iqr', 'goal'))
    require(all(number(x) for x in (initial, scale, goal)) and scale >= 0, 'invalid calibration')
    checks = task['required_checks']
    require(bool(checks) and len(set(checks)) == len(checks), 'invalid checks')
    rows = result['observations']
    used = result['candidate_slots_used']
    require(type(used) is int and 0 <= used <= budget and len(rows) == used, 'slot accounting mismatch')
    ids, sequences, checks_passed = set(), set(), 0
    best, first_pass, curve = initial, None, []
    sign = 1 if task['minimize'] else -1
    for expected, row in enumerate(rows, 1):
        require(type(row['slot']) is int and row['slot'] == expected, 'nonsequential slot')
        ident = row['request_id']
        require(isinstance(ident, str) and ident and ident not in ids, 'duplicate request receipt')
        ids.add(ident)
        require(row['status'] in ('ok', 'failed', 'unknown'), 'invalid observation status')
        if row['status'] == 'ok':
            seq = row['sequence_sha256']
            require(isinstance(seq, str) and len(seq) == 64 and all(c in '0123456789abcdef' for c in seq), 'invalid sequence hash')
            sequences.add(seq)
            value = row['objective']
            require(number(value), 'nonfinite objective')
            require(all(k in row['checks'] and type(row['checks'][k]) is bool for k in checks), 'missing or nonboolean check')
            if all(row['checks'][k] for k in checks):
                checks_passed += 1
                if sign * value < sign * best:
                    best = value
                if sign * value <= sign * goal and first_pass is None:
                    first_pass = expected
        curve.append(sign * (initial - best))
    curve.extend([sign * (initial - best)] * (budget - used))
    calls, known_cost, unknown = set(), 0.0, 0
    categories = {}
    for call in result['calls']:
        ident = call['request_id']
        require(isinstance(ident, str) and ident and ident not in calls, 'duplicate billing receipt')
        calls.add(ident)
        category = call['component']
        require(category in ('workflow', 'summary', 'case', 'skill', 'dream', 'independent_evaluation'), 'unknown cost component')
        cost = call['cost_usd']
        bucket = categories.setdefault(category, {'known_usd': 0.0, 'unknown_calls': 0})
        if cost is None:
            unknown += 1
            bucket['unknown_calls'] += 1
        else:
            require(number(cost) and cost >= 0, 'invalid cost')
            known_cost += cost
            bucket['known_usd'] += cost
    scorable = result['status'] != 'not_evaluable'
    return dict(task_id=task['task_id'], status=result['status'],
                workflow_completed=result['status'] == 'completed', scorable=scorable,
                success=int(first_pass is not None) if scorable else 0,
                first_pass_slot=first_pass if scorable else None,
                right_censored=first_pass is None or not scorable,
                slots_used=used, unique_sequences=len(sequences),
                valid_candidate_count=checks_passed,
                best_valid_objective=best if scorable else None,
                improvement=curve[-1] if scorable else None,
                normalized_auc=sum(curve) / budget / scale if scale > 0 and scorable else None,
                improvement_curve=curve if scorable else None,
                known_cost_usd=known_cost, unknown_cost_calls=unknown,
                total_cost_usd=known_cost if unknown == 0 else None,
                cost_by_component=categories)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--task', type=Path, required=True)
    parser.add_argument('--receipts', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    value = score(json.loads(args.task.read_text()), json.loads(args.receipts.read_text()))
    args.output.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
