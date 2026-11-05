import json
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from protein_memory.memory.trajectory_dream import NativeAgent, ask_validated


@pytest.mark.parametrize("failure", [ValueError("incomplete"), TypeError("receipt"), TimeoutError("timeout")])
def test_provider_boundary_exceptions_are_not_validation_corrections(failure):
    class Agent:
        calls = 0

        def ask(self, *args):
            self.calls += 1
            raise failure

    agent = Agent()
    with pytest.raises(type(failure)):
        ask_validated(agent, "dream_trigger", {}, {}, lambda value: None)
    assert agent.calls == 1


def test_native_error_response_is_recorded_once(tmp_path):
    @dataclass(frozen=True)
    class ErrorClassification:
        category: str = "service_unavailable"
        retryable: bool = True

    class Provider:
        calls = 0

        async def chat(self, **kwargs):
            self.calls += 1
            return SimpleNamespace(
                content="503 busy",
                tool_calls=[],
                finish_reason="error",
                usage=None,
                error_classification=ErrorClassification(),
                pi_message={"errorMessage": "503 busy"},
            )

    agent = NativeAgent(tmp_path / "receipt.jsonl")
    agent.runtime_config = "fixture"
    agent.provider = Provider()
    agent.model = "fixture"
    try:
        with pytest.raises(RuntimeError, match="Incomplete"):
            ask_validated(agent, "dream_trigger", {}, {}, lambda value: None)
        assert agent.provider.calls == 1
        rows = [json.loads(x) for x in agent.receipt_path.read_text().splitlines()]
        assert [r["event"] for r in rows] == ["request", "response", "error"]
        assert rows[1]["error_classification"]["category"] == "service_unavailable"
    finally:
        agent.loop.close()
