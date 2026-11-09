import json

import pytest

from protea.memory.trajectory_dream import NativeAgent, ask_validated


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
    class Client:
        calls = 0

        async def achat(self, *args, **kwargs):
            self.calls += 1
            raise TimeoutError("unknown outcome")

    client = Client()
    agent = NativeAgent(tmp_path / "receipt.jsonl", client=client)
    try:
        with pytest.raises(TimeoutError):
            ask_validated(agent, "test", {}, {}, lambda value: None)
        assert client.calls == 1
        rows = [json.loads(x) for x in agent.receipt_path.read_text().splitlines()]
        assert [r["event"] for r in rows] == ["request", "error"]
    finally:
        agent.close()
