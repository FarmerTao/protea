"""Live local inference smoke test. Not a protein benchmark or calibration study."""
import argparse
import json
from pathlib import Path

from protein_memory.judgment import LayaJudgment


def run():
    judge = LayaJudgment()
    requests = [
        ('normalize', {'description': 'The protein tail was shortened.'}, {
            'operation': {'type': 'choice', 'instructions': 'Which operation was performed?',
                          'criteria': {'truncate_tail': 'Shorten the tail', 'other': 'Another operation'}}}),
        ('consult', {'query': 'binding assay', 'record': 'binding assay'}, {
            'applicability': {'type': 'score', 'instructions': 'How relevant is the record to the query?',
                              'criteria': ['not relevant', 'uncertain', 'relevant']}}),
        ('boolean', {'measured': True}, {
            'measured': {'type': 'noul', 'instructions': 'Does the state say measured is true?'}}),
    ]
    decisions = [judge.judge(*request) for request in requests]
    rejected = judge.judge('oversized_context', {'notes': 'Evidence must not disappear. ' * 250}, requests[0][2])
    return {'kind': 'local_laya_inference_smoke', 'scientific_benchmark': False,
            'endpoint': judge.base_url, 'decisions': decisions,
            'overflow': rejected,
            'passed': all(d['provider'] == 'laya' for d in decisions)
                      and rejected.get('http_status') == 422}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    report = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'kind': report['kind'],
                      'providers': [d['provider'] for d in report['decisions']]}))
    raise SystemExit(0 if report['passed'] else 1)
