"""Dream's real EverAlgo HTTP boundary, without Harness or paid requests."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from protea.llm.openai_compat import LLMError
from protea.memory.trajectory_dream import NativeAgent


def configured(tmp_path, monkeypatch, handler):
    config = tmp_path / "llm.json"
    config.write_text(
        json.dumps(dict(model="fixture", base_url="https://fixture.test/v1/", api_key_env="DREAM_TEST_KEY"))
    )
    monkeypatch.setenv("DREAM_TEST_KEY", "secret-not-in-receipts")
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(**kw, transport=httpx.MockTransport(handler)))
    return NativeAgent(tmp_path / "receipts.jsonl", llm_config=config)


def test_direct_http_all_phases_usage_and_concurrent_calls(tmp_path, monkeypatch):
    requests = []

    async def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        assert request.url.path == "/v1/chat/completions"
        assert body["response_format"] == {"type": "json_object"}
        await asyncio.sleep(0.01)
        value = {"candidates": []} if "candidates" in body["messages"][0]["content"] else {}
        return httpx.Response(
            200,
            json={
                "model": "fixture",
                "usage": {"total_tokens": 12},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(value)}}],
            },
        )

    agent = configured(tmp_path, monkeypatch, handler)
    try:
        assert agent.ask("propose", {}, {"candidates": []}) == {"candidates": []}
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(
                pool.map(
                    lambda p: agent.ask(
                        p, {"eligible_ids": ["incumbent"]}, {"candidate_id": "incumbent"} if p == "select" else {}
                    ),
                    ["evidence_audit", "select", "test"],
                )
            )
        assert results == [{}, {}, {}]
        assert len(requests) == 4
        rows = [json.loads(line) for line in agent.receipt_path.read_text().splitlines()]
        assert len([r for r in rows if r["event"] == "response"]) == 4
        assert sum(r["usage"]["total_tokens"] for r in rows if r["event"] == "http_response") == 48
        assert "secret-not-in-receipts" not in agent.receipt_path.read_text()
    finally:
        agent.close()
    assert agent.client._http.is_closed and agent.loop.is_closed()
    agent.close()
    with pytest.raises(RuntimeError, match="closed"):
        agent.ask("test", {}, {})


@pytest.mark.parametrize("failure", ["timeout", "503", "length", "refusal", "invalid"])
def test_uncertain_and_invalid_calls_are_not_resent(tmp_path, monkeypatch, failure):
    calls = []

    def handler(request):
        calls.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("unknown outcome")
        if failure == "503":
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length" if failure == "length" else "stop",
                        "message": {
                            "content": "not json" if failure == "invalid" else "{}",
                            "refusal": "refused" if failure == "refusal" else None,
                        },
                    }
                ]
            },
        )

    agent = configured(tmp_path, monkeypatch, handler)
    try:
        with pytest.raises(LLMError):
            agent.ask("test", {}, {})
        assert len(calls) == 1
        rows = [json.loads(line) for line in agent.receipt_path.read_text().splitlines()]
        assert rows[-1]["event"] == "error"
    finally:
        agent.close()


def test_close_drains_background_tasks_before_closing_loop(tmp_path):
    class Client:
        cancelled = False
        closed = False

        async def background(self):
            try:
                await asyncio.sleep(3600)
            finally:
                self.cancelled = True

        async def achat(self, *args, **kwargs):
            asyncio.create_task(self.background())
            await asyncio.sleep(0)
            return "{}"

        async def aclose(self):
            self.closed = True

    client = Client()
    agent = NativeAgent(tmp_path / "receipts.jsonl", client=client)
    agent.ask("test", {}, {})
    agent.close()
    assert client.closed and client.cancelled and agent.loop.is_closed()


def test_missing_independent_config_fails_without_harness_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("PROTEA_DREAM_LLM_CONFIG", raising=False)
    agent = NativeAgent(tmp_path / "receipts.jsonl")
    try:
        with pytest.raises(ValueError, match="PROTEA_DREAM_LLM_CONFIG"):
            agent.ask("test", {}, {})
    finally:
        agent.close()
