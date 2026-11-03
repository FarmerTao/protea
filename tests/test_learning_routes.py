import asyncio
from types import SimpleNamespace

import pytest

from protein_memory.integrations.harness import HarnessBackend
from tests.test_mv2_dream import rpc, service  # noqa: F401


def test_cluster_filters_exact_cohort_and_reads_back_skill(service, tmp_path, monkeypatch):  # noqa: F811
    for ident in ["a", "b", "excluded"]:
        rpc(
            service,
            "remember",
            {"case": dict(id=ident, case_kind="general", target="IL6", protocol="p", content="observed")},
        )
    selected = []

    def cluster(cases=None, **kw):
        selected.extend(r["id"] for r in cases)
        return {"groups": [{"case_ids": [r["id"] for r in cases]}], "biological_comparisons": []}

    monkeypatch.setattr(service.memories["agent"], "cluster_cases", cluster)
    token = tmp_path / "token"
    token.write_text("x" * 48)
    b = HarnessBackend(
        SimpleNamespace(
            config=dict(project_id="project", base_url="http://127.0.0.1:18815", token_file=str(token)),
            services=SimpleNamespace(user_id="u", agent_id="a"),
        )
    )
    b._rpc = lambda op, args=None, **kw: rpc(service, op, args)

    class Provider:
        async def chat(self, **kw):
            return SimpleNamespace(
                tool_calls=[
                    SimpleNamespace(
                        name="emit_skill",
                        arguments=dict(
                            title="Check recorded scores",
                            steps=["Compare recorded outcomes"],
                            when_to_use="Same evaluator",
                            counterexamples=["No validated benefit"],
                            limitations="Observations only",
                        ),
                    )
                ]
            )

    result = asyncio.run(
        b.consolidate(target="IL6", protocol="p", case_ids=["a", "b"], provider=Provider(), model="fixture")
    )
    assert selected == ["a", "b"]
    skill = rpc(service, "skills", {"protocol": "p", "target": "IL6"})[0]
    assert skill["id"] == result["published"][0]["id"]
    assert skill["source_case_ids"] == ["a", "b"]
    assert rpc(service, "skills", {"protocol": "p", "target": "OTHER"}) == []
    assert rpc(service, "status")["cluster_jobs"][0]["status"] == "completed"
    with pytest.raises(ValueError, match="Unknown cluster case"):
        rpc(service, "cluster", {"case_ids": ["missing"]})


def test_both_lanes_visible_with_small_prompt_budget(service, monkeypatch):  # noqa: F811
    for i in range(2):
        rpc(service, "remember", {"case": dict(id=f"c{i}", case_kind="general", target="IL6", protocol="p")})
    rpc(
        service,
        "publish_advisory",
        {
            "skill": dict(
                title="Cluster",
                steps=["Compare"],
                target="IL6",
                protocol="p",
                source_case_ids=["c0", "c1"],
                lane="embedding-cluster",
            )
        },
    )
    monkeypatch.setattr(
        service.dream, "skills", lambda *args: [dict(id=f"d{i}", source="dream", lane="dream") for i in range(4)]
    )
    result = rpc(service, "skills", {"protocol": "p", "target": "IL6", "limit": 2})
    assert [r["lane"] for r in result] == ["dream", "embedding-cluster"]
