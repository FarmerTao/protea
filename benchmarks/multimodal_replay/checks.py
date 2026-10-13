"""Meaningful CPU behavior checks plus captured real Design entry-point wiring.

All synthetic feedback/session returns below are explicitly CPU_SMOKE only.
They never enter a scientific prefix, model budget or retrieval library.
"""
import argparse
import asyncio
import copy
import json
from pathlib import Path
from benchmarks.positive_combo.core import CATALOG, REFERENCE, delta, DesignDecision
from .dream import FeedbackScreenController, exact_replay, select_policy, policy_action
from .integration import design_with_native_history, load_history, new_controller
from .retrieval import aligned_cdr, valid_interface, fused_order, server_output, write


def run(work, source):
    work = server_output(work); checks = []
    def check(ok, label):
        if not ok:
            raise AssertionError(label)
        checks.append(label)
    def recommendation(aid, pid):
        return {'action_id': aid, 'proposal_id': pid, 'created_after_round': 2,
                'action': delta(REFERENCE, CATALOG[aid]), 'expected_configuration': CATALOG[aid],
                'hypothesis': 'CPU_SMOKE', 'hypothesis_status': 'unverified', 'evidence_ids': []}
    def outcome(binding, reward, admitted=True):
        return {**binding, 'reward': reward, 'original_utility': .5, 'changed_utility': None if reward is None else .5 + reward,
                'reward_status': 'observed' if reward is not None else 'missing_service_failure',
                'original': {'status': 'completed', 'metrics': {}},
                'changed': {'status': 'completed' if reward is not None else 'failed',
                            'metrics': {'original_antigen_admission': {'admitted': admitted}}}}
    c = FeedbackScreenController(12, 'CPU_SMOKE_CONTEXT')
    c.offer({'recommendations': [recommendation('a3', 'p1'), recommendation('a9', 'p2')], 'lessons': []})
    first = c.choose(3, 'CPU_SMOKE:1'); check(first['action_id'] == 'a3', 'first proposal gets first trial')
    c.observe(outcome(first, -.2))
    second = c.choose(3, 'CPU_SMOKE:2'); check(second['action_id'] == 'a9', 'second proposal first precedes repeats')
    c.observe(outcome(second, .1))
    third = c.choose(4, 'CPU_SMOKE:3'); check(third['action_id'] == 'a3', 'one negative first trial cannot cancel replication')
    c.observe(outcome(third, -.1))
    fourth = c.choose(4, 'CPU_SMOKE:4'); check(fourth['action_id'] == 'a9', 'both original bounded replications remain scheduled')
    c.observe(outcome(fourth, .2))
    c.offer({'recommendations': [recommendation('a3', 'p3')], 'lessons': []})
    check(len(c.proposals) == 2 and c.test_counts['p1'] == 2, 'duplicate context cannot reset attempts')
    check(any(f['details']['kind'] == 'duplicate_action_context' for f in c.failures), 'duplicate rejection enters future error memory')
    check(c.validation()[0]['status'] == 'nonpositive_proxy', 'negative replications retained and classified')
    check(all(v['skill_status'] == 'unverified' for v in c.validation()), 'two trials do not certify Skill')
    state = json.loads(json.dumps(c.checkpoint())); restored = FeedbackScreenController.restore(state)
    check(restored.choose(5, 'CPU_SMOKE:5') == c.choose(5, 'CPU_SMOKE:5'), 'JSON checkpoint preserves RNG and full gate history')
    restored.history[0]['reward'] = 1
    check(c.history[0]['reward'] == -.2, 'cloned feedback is independent')
    fail = FeedbackScreenController(1, 'CPU_SMOKE_CONTEXT'); fail.offer({'recommendations': [recommendation('a3', 'f')], 'lessons': []})
    b = fail.choose(3, 'CPU_SMOKE:failure'); fail.observe(outcome(b, None))
    check(fail.single_observation_stop_candidate('f') == (False, 'service_failure_missing_reward'), 'rejected stop-candidate keeps missing service reward missing')
    check(fail.second_test_gate('f')[0] and fail.test_counts['f'] == 1, 'service failure consumes first position; bounded second test is not an original-identity retry')
    check(valid_interface('A,B', 'X,Y', {'A': 'H', 'B': 'antigen'}, {'X': 'H', 'Y': 'antigen'}), 'valid antigen-antibody roles accepted')
    check(not valid_interface('A,B', 'Y,X', {'A': 'H', 'B': 'antigen'}, {'X': 'H', 'Y': 'antigen'}), 'swapped roles rejected')
    check(not valid_interface('A,B', 'X,Y', {'A': 'H', 'B': 'L'}, {'X': 'H', 'Y': 'L'}), 'antibody-antibody interface excluded')
    q = {'editable': {'A': [2, 5]}, 'sequences': {'A': 'ACDEFG'}}
    t = {'editable': {'A': [2, 5]}, 'sequences': {'A': 'ACDEYG'}}
    e = aligned_cdr({'qstart': '1', 'tstart': '1', 'qend': '6', 'tend': '6', 'qaln': 'ACDEFG', 'taln': 'ACDEYG'}, q, t, 'A')
    check(e['identity'] == .5 and e['coverage'] == 1., 'CDR evidence comes from aligned masked residues')
    unsupported = exact_replay([{'id': 'unseen', 'outcomes': {'a9': [{'reward': 1.}]}}], 'cycle')
    check(unsupported['status'] == 'UNSUPPORTED' and unsupported['mean_reward'] is None, 'unexecuted action is never imputed from another action')
    ambiguous = exact_replay([{'id': 'replicate', 'outcomes': {'a1': [{'reward': .2}, {'reward': -.2}]}}], 'cycle')
    check(ambiguous['status'] == 'UNSUPPORTED', 'replicate outcomes cannot be cherry-picked')
    w1 = [{'id': 'c1', 'outcomes': {'a1': [{'reward': .1}]}}]
    w2 = copy.deepcopy(w1); w2[0]['outcomes']['a9'] = [{'reward': 100.}]
    check(exact_replay(w1, 'cycle')['trajectory'][0]['action_id'] == exact_replay(w2, 'cycle')['trajectory'][0]['action_id'], 'unrevealed high scores do not steer policy')
    try:
        select_policy({'same': w1}, {'same': w1})
        raise AssertionError('overlapping worlds accepted')
    except ValueError:
        checks.append('overlapping training/held-out world IDs rejected')
    check(select_policy({'train': [{'id': 'c', 'outcomes': {}}]}, {'test': w1})['selected'] == 'cycle', 'insufficient common support retains incumbent without deployment')
    check(policy_action('risk_averse', [{'action_id': 'a9', 'reward': 1.}], 1) == 'a2', 'one reward cannot masquerade as low-risk evidence')
    prefix = [{'action_id': 'a9', 'reward': .1}] * 4
    rp = exact_replay([{'id': 'private', 'outcomes': {'a5': [{'reward': .1}]}}], 'cycle', prefix)
    check(rp['covered'] == 1 and rp['trajectory'][0]['action_id'] == 'a5', 'fixed common prefix initializes state and is not reselected')
    check(select_policy({'train': w1}, {'test': [{'id': 'unknown', 'outcomes': {}}]})['status'] == 'held_out_unsupported', 'unsupported held-out worlds block candidate promotion')
    result = json.loads((work / 'native-retrieval/retrieval.json').read_text())
    manifest = json.loads((work / 'manifest.json').read_text())
    for tool in ('mmseqs', 'foldseek'):
        receipt = json.loads((work / ('native-retrieval/' + tool + '.receipt.json')).read_text())
        check(receipt['returncode'] == 0 and len(receipt['executable_sha256']) == 64, tool + ' real executable receipt complete')
    check(len(result['mmseqs']) == 5 and len(result['foldseek']) == 5, 'both tools covered the identical eligible case pool')
    h = load_history(work)
    for rid in h['history_record_ids']:
        check(manifest['prepared']['cases'][rid] in h['history_text'], 'complete historical case retained: ' + rid)
    check('native_retrieval_evidence' in h, 'native modality evidence is available to Design')
    prior = json.loads(next((Path(source) / 'science').glob('*-combo_off/arm-history.json')).read_text())['history']
    check(h['evidence_applicability'] == prior['evidence_applicability'], 'H15 source/parent distinction and applicability preserved exactly')
    # Real Design function, fake session only: capture actual serialized input.
    import benchmarks.positive_combo.run as base
    from benchmarks.agent_structure_factorial.budget import ModelBudget
    source_input = json.loads(next((Path(source) / 'prefix').glob('*/agent-inputs.jsonl')).read_text().splitlines()[0])['input']
    output = work / 'engineering-input-witness'; output.mkdir(exist_ok=False)
    controller = new_controller(3, manifest['prepared']['query_card']['structure_sha256'])
    binding = controller.choose(3, 'h16-CPU_SMOKE:r3:c1')
    class Backend:
        original_sequences = manifest['records']['query']['sequences']
    class Session:
        async def run(self, profile, prompt, output_validator=None):
            inp = json.loads(prompt); write(output / 'CPU_SMOKE_INPUT.json', inp)
            value = DesignDecision(action_id=binding['action_id'], reason='CPU_SMOKE_SESSION_STAND_IN')
            if output_validator:
                output_validator(value)
            return value
    old = base.design_context
    base.design_context = lambda _: copy.deepcopy(source_input['context'])
    budget = ModelBudget(100000, 36, 8000)
    try:
        actual = asyncio.run(design_with_native_history({'identity': 'h16-CPU_SMOKE'}, output, controller,
                              binding, Backend(), Session(), None, budget, work))
    finally:
        base.design_context = old
    captured = json.loads((output / 'CPU_SMOKE_INPUT.json').read_text())
    check(captured['history'] == h, 'native retrieval result reaches real Design input unchanged')
    check(captured['completed_current_experience'] == [], 'historical H15 outcomes are not injected as new science feedback')
    check(actual['agent_reason'] == 'CPU_SMOKE_SESSION_STAND_IN', 'real Design path completed with labeled session stand-in')
    check(budget.calls == 0, 'CPU input witness makes zero native model calls')
    report = {'status': 'PASS_CPU_AND_NATIVE_WIRING', 'checks': checks, 'count': len(checks),
              'native_tools_real': True, 'design_session': 'CPU_SMOKE_STAND_IN', 'new_model_calls': 0,
              'new_folds': 0, 'scientific_benefit_established': False}
    write(work / 'CHECKS.json', report)
    return {'status': report['status'], 'count': len(checks), 'new_model_calls': 0, 'new_folds': 0}


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('--work', required=True)
    p.add_argument('--source', default='/data/tyy/protea-positive-combo-h15-20261008'); a = p.parse_args()
    print(json.dumps(run(a.work, a.source)))
