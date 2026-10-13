import io
import json
import urllib.error
from pathlib import Path

import pytest

from protein_memory.adapters.quality_evidence import QualityRemoteStore
from protein_memory.judgment import LayaJudgment
from protein_memory.memory.semantic_decisions import decide


def test_422_is_visible_and_never_a_successful_hold():
    def broken(payload):
        raise urllib.error.HTTPError(
            "http://localhost", 422, "invalid", {}, io.BytesIO(b'{"detail":"Laya context budget exceeded"}')
        )

    judgment = LayaJudgment(transport=broken)

    class E:
        audit = staticmethod(judgment.judge)

    out = decide(E(), "review", {}, {"hold": "no evidence", "review": "useful"}, "Decide.", "hold")
    assert out["status"] == "judgment_error"
    assert out["judgment"]["error_code"] == "context_budget_exceeded"
    assert out["judgment"]["provider"] != "laya"


def test_incomplete_context_cannot_count_as_success():
    def transport(p):
        return dict(context_complete=False, answers={"decision": dict(type="choice", choice="yes", confidence=1)})

    out = LayaJudgment(transport=transport).judge(
        "test", {}, {"decision": dict(type="choice", criteria={"yes": "yes"})}
    )
    assert out["status"] == "judgment_error"


def test_admission_bound_to_completed_sequence_and_loss(tmp_path, monkeypatch):
    task = tmp_path / ".opendde_harness/protein_design/task"
    task.mkdir(parents=True)
    (task / "search_history.json").write_text(
        json.dumps(
            [
                dict(
                    candidate_id="child",
                    sequence="AW",
                    objective=1.4,
                    population_action="quality_rejected",
                    metadata={"gate_passed": True},
                )
            ]
        )
    )
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))

    class Client:
        def request(self, path, body):
            return {"data": body["payload"]}

    store = QualityRemoteStore(base_url="http://127.0.0.1:1", scope="test", client=Client())
    out = store.evolve("observe", run_id="task:child", sequence="AW", scores={"loss": 1.4})
    assert out["admission"] == dict(population_action="quality_rejected", gate_passed=True)
    with pytest.raises(ValueError):
        store.evolve("observe", run_id="task:child", sequence="AA", scores={"loss": 1.4})
