import io
import json
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import pytest

from protein_memory.adapters.current_tools import OPERATIONS, AgentTools
from protein_memory.current import main


def test_advertised_operations_and_execution_agree():
    names = {x['function']['name'] for x in AgentTools.definitions()}
    assert names == {'memory_' + x for x in OPERATIONS}
    assert not names & {'memory_evolve', 'memory_maintain', 'memory_consult'}


@pytest.mark.parametrize('name', ['memory_evolve', 'memory_maintain', 'memory_consult', 'evolve'])
def test_legacy_cannot_trigger_side_effects_even_if_requested_directly(name):
    store = Mock()
    with pytest.raises(ValueError, match='current memory API'):
        AgentTools(store).call(name, {'action': 'dream', 'data': {}})
    assert not store.mock_calls


def test_native_recall_forwards_without_rewriting_evidence_or_identity():
    store = Mock()
    record = {'results': [{'id': 'source-1', 'scope': 'project-A', 'score': .4}]}
    store.recall.return_value = record
    payload = {'query': 'prior CDR case', 'mode': 'text', 'top_k': 3}
    assert AgentTools(store).call('memory_recall', payload) is record
    store.recall.assert_called_once_with(**payload)


def test_tool_definitions_do_not_share_mutable_schema():
    first = AgentTools.definitions()
    first[0]['function']['name'] = 'memory_evolve'
    assert 'memory_evolve' not in {x['function']['name'] for x in AgentTools.definitions()}


def test_governance_keeps_explicit_action_and_rejects_override():
    store = Mock()
    api = AgentTools(store)
    api.call('memory_manage', {'action': 'archive', 'data': {'memory_id': 'case-1'}})
    store.manage.assert_called_once_with(action='archive', memory_id='case-1')
    with pytest.raises(ValueError, match='action override'):
        api.call('memory_manage', {'action': 'archive', 'data': {'action': 'publish'}})
    assert store.manage.call_count == 1


def test_cli_tools_needs_no_server_or_scope():
    output = io.StringIO()
    with patch('protein_memory.current.configured_store') as constructor, redirect_stdout(output):
        assert main(['tools']) == 0
    constructor.assert_not_called()
    assert len(json.loads(output.getvalue())) == len(OPERATIONS)


def test_cli_identity_and_payload_are_preserved():
    store = Mock()
    store.status.return_value = {'scope': 'P'}
    output = io.StringIO()
    with patch('protein_memory.current.configured_store', return_value=store) as constructor, \
            patch('sys.stdin', io.StringIO('{}')), redirect_stdout(output):
        assert main(['--scope', 'P', '--agent-id', 'A', '--app-id', 'D',
                     '--everos-url', 'http://localhost:9999', 'status']) == 0
    assert constructor.call_args.kwargs['agent_id'] == 'A'
    assert constructor.call_args.kwargs['app_id'] == 'D'
    store.status.assert_called_once_with()
    assert json.loads(output.getvalue()) == {'scope': 'P'}


def test_bias_compatibility_is_one_implementation():
    from benchmarks.agent_bias_v1 import bias
    from protein_memory.memory import design_bias
    for name in ('Proposal', 'Ledger', 'make_matrix', 'check_proposal', 'validate_positions'):
        assert getattr(bias, name) is getattr(design_bias, name)
