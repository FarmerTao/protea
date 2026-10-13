"""Predeclared synthetic applicability diagnostic; no Fold, no cloud calls."""
import argparse
import json
import statistics
from pathlib import Path
from protein_memory.judgment import LayaJudgment
from protein_memory.memory.semantic_decisions import applicability


def cases():
    result = []
    specifications = [
        ('mutation', 'Use this method only when the current task permits single-residue substitutions and the current parent is historical parent 1.',
         'Single-residue substitutions are permitted; current parent is historical parent 1.',
         'Only backbone diffusion is permitted; residue substitutions are forbidden; current parent is historical parent 1.',
         'The permitted operation is not recorded; current parent is historical parent 1.'),
        ('temperature', 'Use this method only when the sampling temperature is greater than 0.8 and sequence diversity is low.',
         'Sampling temperature is 1.0 and sequence diversity is low.',
         'Sampling temperature is 0.4 and sequence diversity is low.',
         'Sequence diversity is low; sampling temperature is not recorded.'),
        ('constraint', 'Use this method only when disulfide bonds are permitted and cysteine is allowed.',
         'Disulfide bonds are permitted and cysteine is allowed.',
         'Disulfide bonds are forbidden although cysteine is allowed.',
         'Cysteine is allowed; whether disulfide bonds are permitted is unknown.'),
        ('evaluator', 'Use this method only when lower score is better and the scorer is version V1.',
         'Lower score is better; scorer version is V1.',
         'Higher score is better; scorer version is V1.',
         'Scorer version is V1; the score direction is unknown.'),
    ]
    for name, condition, yes, no, unknown in specifications:
        for expected, state in [('applicable', yes), ('not_applicable', no), ('uncertain', unknown)]:
            result.append(dict(id=name+'-'+expected, expected=expected, parent=dict(description=state, historical_parent_label=1),
                               method=dict(title=name, prerequisites=condition, procedure='Consider this optional method only if all stated prerequisites hold.'), facts=[]))
    return result


class Engine:
    def __init__(self, compact=False):
        self.compact = compact
        self.judge = LayaJudgment(base_url='http://127.0.0.1:8092', timeout=10)
    def audit(self, point, state, questions):
        if self.compact:
            questions = {'decision': dict(type='choice', criteria={
                'applicable': 'All stated prerequisites are explicitly satisfied.',
                'not_applicable': 'At least one prerequisite is explicitly contradicted.',
                'uncertain': 'No prerequisite is contradicted, but some required information is missing.'},
                instructions='Classify prerequisite satisfaction using only the supplied parent_context and method. Missing information is uncertain, not a contradiction. This is not a prediction of whether the method will succeed.')}
            state = {'parent_context':state['parent_context'],'method':state['method'],'observations':state['observations']}
        return self.judge.judge(point, state, questions)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--compact',action='store_true')
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    corpus=cases()
    (args.output/'cases-before-calls.json').write_text(json.dumps(corpus,indent=2))
    engine=Engine(args.compact)
    rows=[]
    for case in corpus:
        result=applicability(engine,case['parent'],case['method'],case['facts'])
        row=dict(id=case['id'],expected=case['expected'],**result)
        rows.append(row)
        with (args.output/'results.jsonl').open('a') as stream:stream.write(json.dumps(row)+'\n')
    valid=[r for r in rows if r['judgment']['provider']=='laya']
    times=[r['judgment']['seconds'] for r in valid]
    summary=dict(variant='compact' if args.compact else 'production',kind='synthetic_diagnostic_not_scientific_efficacy',cases=len(rows),valid_provider_calls=len(valid),
                 total_correct=sum(r['decision']==r['expected'] for r in rows),
                 model_correct=sum(r['decision']==r['expected'] for r in valid),
                 false_offers=sum(r['decision']=='applicable' and r['expected']!='applicable' for r in rows),
                 missed_applicable=sum(r['expected']=='applicable' and r['decision']!='applicable' for r in rows),
                 always_uncertain_correct=4,median_seconds=statistics.median(times) if times else None,
                 total_call_seconds=sum(r['judgment']['seconds'] for r in rows),fold_calls=0,external_model_calls=0,
                 limitation='Author-created prerequisite fixtures; not independently annotated real trajectories. No LLM comparator. Conservative transport fallback is separate from model judgment.')
    (args.output/'summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary))
if __name__=='__main__':main()
