"""Transport and input-integrity checks; no model quality claims."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from protein_memory.judgment import JevJudgment, LayaJudgment
from protein_memory.laya_server import CompleteContextRouter, check_context

QUESTIONS = {"operation": {"type": "choice", "instructions": "Pick", "criteria": {"other": "Other"}}}
REPLY = {"model": "laya-rl-agent", "routing": {"model": "multilingual"}, "answers": {
    "operation": {"type": "choice", "choice": "other", "confidence": 0.9}
}}


@pytest.fixture
def local_laya():
    calls = []
    state = {"reply": REPLY, "status": 200, "redirect": None}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            calls.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            self.send_response(state['status'])
            if state['redirect']:
                self.send_header('Location', state['redirect'])
            self.end_headers()
            self.wfile.write(json.dumps(state['reply']).encode())

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}', state, calls
    server.shutdown()
    server.server_close()
    thread.join()


def test_local_http_and_no_cloud_credentials(local_laya, monkeypatch):
    url, _, calls = local_laya
    monkeypatch.setenv('TYPESAFE_API_KEY', 'must-not-be-sent')
    monkeypatch.setenv('PROTEIN_MEMORY_JEV_MODEL', 'jev-old')
    monkeypatch.delenv('LAYA_API_KEY', raising=False)
    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:1')
    judge = LayaJudgment(base_url=url)
    result = judge.judge('normalize', {'description': 'shorten tail'}, QUESTIONS)
    assert result['provider'] == 'laya'
    assert result['routing']['model'] == 'multilingual'
    assert calls[0][0] == '/v1/systemone'
    assert 'Authorization' not in calls[0][1]
    assert calls[0][2]['model'] == 'multilingual'
    assert JevJudgment is LayaJudgment


def test_optional_local_auth_and_disabled(local_laya):
    url, _, calls = local_laya
    assert LayaJudgment(base_url=url, api_key='local-only').judge('x', {}, QUESTIONS)['provider'] == 'laya'
    assert calls[0][1]['Authorization'] == 'Bearer local-only'
    assert LayaJudgment(base_url='').judge('x', {}, QUESTIONS)['fallback'] == 'not_configured'


@pytest.mark.parametrize('url', ['https://api.typesafe.ai', 'http://example.com',
    'http://127.0.0.1/v1', 'http://user:secret@localhost', 'http://localhost?x=1'])
def test_no_remote_endpoint(url):
    with pytest.raises(ValueError):
        LayaJudgment(base_url=url)


def test_http_failure_and_redirect_are_not_followed(local_laya):
    url, state, calls = local_laya
    state.update(status=302, redirect=url + '/redirected')
    result = LayaJudgment(base_url=url).judge('x', {}, QUESTIONS)
    assert result['provider'] == 'rules'
    assert result['answers'] == {}
    assert len(calls) == 1
    state.update(status=422, redirect=None)
    assert LayaJudgment(base_url=url).judge('x', {}, QUESTIONS)['http_status'] == 422


@pytest.mark.parametrize('reply', [[], None, {'answers': []}, {'answers': {'operation': None}},
    {'answers': {'operation': {'type': 'choice', 'choice': 'other', 'confidence': float('nan')}}}])
def test_invalid_response_fails_closed(reply):
    result = LayaJudgment(transport=lambda _: reply).judge('x', {}, QUESTIONS)
    assert result['provider'] == 'rules'
    assert result['answers'] == {}


def test_score_and_noul_contract():
    questions = {'a': {'type': 'score', 'criteria': ['no', 'maybe', 'yes']}, 'b': {'type': 'noul'}}
    raw = {'answers': {'a': {'type': 'score', 'score': 1.7, 'confidence': .9},
                       'b': {'type': 'noul', 'noul': .2}}}
    assert LayaJudgment(transport=lambda _: raw).judge('x', {}, questions)['provider'] == 'laya'
    raw['answers']['a']['score'] = 2.1
    assert LayaJudgment(transport=lambda _: raw).judge('x', {}, questions)['answers'] == {}


def test_identity_changes_when_backend_changes():
    assert LayaJudgment(base_url='').identity != LayaJudgment(base_url='http://127.0.0.1:8092').identity
    assert LayaJudgment(model='english').identity != LayaJudgment(model='multilingual').identity


class EncodingAgent:
    def _check_question(self, key, spec):
        pass

    def _to_internal(self, spec):
        return spec

    def _encode_state(self, state, ids, internal, **limits):
        return [{'ids': state if limits else state[:3]}]


def test_truncated_context_is_rejected_before_inference():
    check_context(EncodingAgent(), [1, 2], QUESTIONS)
    with pytest.raises(ValueError, match='truncated'):
        check_context(EncodingAgent(), [1, 2, 3, 4], QUESTIONS)
    router = SimpleNamespace(loaded=['multilingual'], route=lambda *a, **k: SimpleNamespace(model='multilingual'),
                             load=lambda _: EncodingAgent(), predict=lambda *a, **k: pytest.fail('must not infer'))
    with pytest.raises(ValueError):
        CompleteContextRouter(router).predict([1, 2, 3, 4], QUESTIONS)


def test_context_override_bounds_and_metadata():
    from types import SimpleNamespace
    from unittest.mock import patch

    agent = SimpleNamespace(cfg={"max_len": 1024, "head_max_len": 256},
                            model=SimpleNamespace(encoder=SimpleNamespace(config=SimpleNamespace(max_position_embeddings=8192))))
    router = SimpleNamespace(route=lambda *a, **k: SimpleNamespace(model="multilingual"),
                             load=lambda *a: agent, predict=lambda *a, **k: {})
    with patch("protein_memory.laya_server.check_context") as guard:
        result = CompleteContextRouter(router, max_len=2048).predict({}, QUESTIONS)
        guard.assert_called_once_with(agent, {}, QUESTIONS)
    assert agent.cfg["max_len"] == 2048
    assert result["context_max_len"] == 2048
    for size in (8193, 256):
        with pytest.raises(ValueError):
            CompleteContextRouter(router, max_len=size).predict({}, QUESTIONS)
    for size in (0, -1, True, "2048"):
        with pytest.raises(ValueError):
            CompleteContextRouter(router, max_len=size)
