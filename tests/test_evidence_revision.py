from protea.memory.mv2_dream import execute
from tests.test_mv2_dream import Agent, rpc, service, tree  # noqa: F401


def test_one_feedback_revision_gets_fresh_replay_and_audit(service):  # noqa: F811
    class Correct(Agent):
        audits = 0

        def ask(self, phase, payload, contract):
            if phase == "propose" and self.audits:
                assert payload["evidence_audit_feedback"]["rejected_statements"]
            result = super().ask(phase, payload, contract)
            if phase == "evidence_audit":
                self.audits += 1
                if self.audits == 1:
                    result["reviews"][0].update(verdict="reject", reason="fixture factual error")
            return result

    q = rpc(service, "dream_submit", dict(development=[tree()], budget=3))
    agent = Correct()
    outcome = execute(rpc(service, "dream_claim"), agent)
    report = outcome["report"]
    assert agent.audits == 2
    assert agent.phases.count("replay_action") == 12
    assert report["evidence_audit"]["passed"]
    assert len(report["audit_revision_history"]) == 1
    assert not report["audit_revision_history"][0]["evidence_audit"]["passed"]
    assert rpc(service, "dream_finish", dict(job_id=q["job_id"], outcome=outcome))["status"] == "completed"
    assert len(service.extracted.records("agent", memory_type="agent_skill", protocol="p")) == 1
