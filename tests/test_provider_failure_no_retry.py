import pytest

from protea.memory.evidence_utils import ask_validated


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
