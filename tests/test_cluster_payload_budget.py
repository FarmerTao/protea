import asyncio
import json
from types import SimpleNamespace

import pytest
from tests.test_synthesis_budget import make_backend
from tests.test_cluster_worker import Backend
from protein_memory.memory.cluster_worker import run_once


@pytest.mark.parametrize('oversized_facts', [False, True])
def test_design_budget_checks_actual_facts_not_unused_metadata(tmp_path, oversized_facts):
    backend, records, _ = make_backend(tmp_path)
    original = backend._rpc
    rows = [dict(id=i, case_kind='protein_design', target='IL6', protocol='p',
                 unused_metadata='x' * 40000,
                 outcome=dict(direction='lower', objective=score, scoring_status='recorded',
                              gate_reason='x' * 40000 if oversized_facts else 'observed gate failure',
                              gate_passed=False)) for i, score in [('a', 2.1), ('b', 1.8)]]
    backend._rpc = lambda op, args=None, **kw: rows if op == 'cases' else original(op, args, **kw)

    class Provider:
        calls = 0
        async def chat(self, **kw):
            self.calls += 1
            payload = json.loads(kw['messages'][-1]['content'])
            assert set(payload['verified_evidence_facts']) == {'a', 'b'}
            assert payload['verified_evidence_facts']['a']['gate_passed'] is False
            assert payload['verified_evidence_facts']['b']['child_value'] == 1.8
            assert 'unused_metadata' not in kw['messages'][-1]['content']
            return SimpleNamespace(content='{"test_steps":[]}', tool_calls=[], finish_reason='stop', usage={})

    provider = Provider()
    result = asyncio.run(backend.consolidate(provider=provider, model='fixture'))
    if oversized_facts:
        assert provider.calls == 0 and not records['claims']
        assert result['published'][0]['status'] == 'deferred'
        assert result['published'][0]['prompt_bytes'] > 32000
    else:
        assert provider.calls == 1
        assert records['results'][-1]['reason'] == 'no_supported_lesson'


def test_deferred_budget_is_durable_failure_not_no_skill(tmp_path):
    backend = Backend()
    async def blocked(**kwargs):
        backend.calls.append(kwargs)
        return dict(published=[dict(status='deferred', reason='evidence_exceeds_synthesis_budget')])
    backend.consolidate = blocked
    with pytest.raises(RuntimeError, match='synthesis blocked'):
        asyncio.run(run_once(backend, tmp_path))
    row = json.loads(next(tmp_path.glob('batch-*.json')).read_text())
    assert row['status'] == 'failed'
    assert row['report']['published'][0]['reason'] == 'evidence_exceeds_synthesis_budget'
    with pytest.raises(RuntimeError, match='interrupted/failed'):
        asyncio.run(run_once(backend, tmp_path))
    assert len(backend.calls) == 1
