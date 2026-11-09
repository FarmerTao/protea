from copy import deepcopy

from protea.memory.mv2_dream import execute
from tests.test_mv2_dream import rpc, service  # noqa: F401
from tests.test_replay_discrimination import BranchAgent as Agent
from tests.test_replay_discrimination import informative_tree


class Retain(Agent):
    def ask(self, phase, payload, contract):
        if phase == "select":
            return dict(candidate_id="incumbent", reason="Retain prior advisory; no demonstrated benefit")
        return super().ask(phase, payload, contract)


def test_retained_skill_uses_original_audit_and_fails_on_tampering(service, monkeypatch):  # noqa: F811
    ids = []
    for index, agent in enumerate((Agent(), Retain(), Retain())):
        q = rpc(
            service,
            "dream_submit",
            dict(
                development=[informative_tree(f"run{index}")],
                validation=[informative_tree(f"held{j}") for j in range(5)],
                budget=7,
            ),
        )
        ids.append(q["job_id"])
        outcome = execute(rpc(service, "dream_claim"), agent)
        assert outcome["report"]["selected"]["skills"], "Fixture must exercise a real skill revision"
        assert rpc(service, "dream_finish", dict(job_id=q["job_id"], outcome=outcome))["status"] == "completed"
        verification = rpc(service, "dream_verify", dict(job_id=q["job_id"]))
        assert verification["ok"], verification
        assert verification["violation_count"] == 0
    original_get = service.dream.get

    def tampered(kind, ident):
        result = original_get(kind, ident)
        if kind == "result" and ident == ids[0]:
            result = deepcopy(result)
            result["outcome"]["report"]["evidence_audit"]["evidence_sha256"] = "tampered"
        return result

    monkeypatch.setattr(service.dream, "get", tampered)
    verification = rpc(service, "dream_verify", dict(job_id=ids[-1]))
    assert not verification["ok"]
    assert verification["violation_count"] == len(verification["violations"]) > 0
    assert "Incumbent evidence verification failed" in str(verification["violations"])
