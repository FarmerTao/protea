"""One extractor, verified protein products, multimodal recall and bounded skill scope."""

import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from tests.test_native_memory_flow import STAMP, Provider, rpc, writer
from tests.test_native_memory_flow import service as service
from tests.test_structure_io import write_cif


class ProteinProvider(Provider):
    def __init__(self, overrides=None):
        def summary(kw):
            evidence = json.loads(kw["messages"][1]["content"])["protein_evidence"]
            ids = [c["candidate_id"] for c in evidence["candidates"]]
            return {
                key: dict(text=text, evidence_ids=ids)
                for key, text in dict(
                    problem="Explore the supplied protein candidates.",
                    actions="Generate and evaluate the recorded variants.",
                    outcomes="The available observations do not establish biological benefit.",
                    structural_insight="Structural mechanism is unknown from these observations.",
                    design_advice="Try a matched single-edit control before attributing benefit.",
                    applicability="Use the recorded target and evaluation conditions.",
                    limitations="Similarity alone does not establish transfer.",
                ).items()
            }

        def audit(kw):
            payload = json.loads(kw["messages"][1]["content"])
            return dict(
                reviews=[
                    dict(
                        statement_id=r["id"],
                        verdict="hypothesis",
                        reason="Bounded statement",
                        evidence_ids=r["evidence_ids"],
                    )
                    for r in payload["statements"]
                ]
            )

        super().__init__({"CaseSummary": summary, "ProteinEvidenceReview": audit, **(overrides or {})})


def messages(candidates, *, target="T", protocol="p", stamp=STAMP, conditions=None):
    manifest = dict(
        schema="protein-artifacts-v1",
        target=target,
        protocol=protocol,
        conditions=conditions or {},
        candidates=candidates,
    )
    return [
        dict(role="user", content="Design a protein and examine the result.", timestamp=stamp),
        dict(
            role="assistant",
            content="Run the recorded design operation.",
            timestamp=stamp + 1,
            tool_calls=[dict(id="design", type="function", function=dict(name="protein_design", arguments="{}"))],
        ),
        dict(
            role="tool",
            tool_call_id="design",
            content=json.dumps(dict(protein_artifacts=manifest)),
            timestamp=stamp + 2,
        ),
        dict(role="assistant", content="Keep the evaluation limitations.", timestamp=stamp + 3),
    ]


def ingest(service, candidates, *, session="s", provider=None, **kw):
    p = provider or ProteinProvider()
    result = asyncio.run(
        writer(service, p).ingest(
            session, messages(candidates, **kw), metadata=dict(is_final=True, memory_type="design_case")
        )
    )
    return result, p


def sequence_candidate(ident="c", sequence="ACDEFGHIK"):
    return dict(
        candidate_id=ident,
        role="evaluated",
        sequences={"D": sequence},
        evaluation=dict(objective=None, gate_passed=False),
    )


def test_one_tool_round_protein_case_is_canonical_and_idempotent(service):
    first, p = ingest(service, [sequence_candidate()])
    cases = rpc(service, "memory_records", dict(memory_type="agent_case"))
    assert len(cases) == 1
    case = cases[0]["data"]
    assert case["case_kind"] == "protein_design"
    assert case["protein"]["candidates"][0]["sequences"] == {"D": "ACDEFGHIK"}
    assert case["protein"]["candidates"][0]["evaluation"]["gate_passed"] is False
    assert case["evidence_review"]["passed"]
    assert service.memories["agent"].observations() == []
    assert "_CaseFilterReply" not in {name for name, _ in p.calls}
    assert [name for name, _ in p.calls].count("CaseSummary") == 1
    count = len(p.calls)
    second, _ = ingest(service, [sequence_candidate()], provider=p)
    assert first == second and len(p.calls) == count
    skill = rpc(service, "memory_records", dict(memory_type="agent_skill"))[0]["data"]
    assert skill["applicability"]["source_case_ids"] == [case["id"]]
    assert skill["applicability"]["transfer_status"] == "hypothesis_requires_query_match"
    assert not skill.get("evidence_review")


def test_multicandidate_sequence_recall_binds_case_and_restricts_skills(service, monkeypatch):
    ingest(service, [sequence_candidate("first", "AAAA"), sequence_candidate("second", "CCCC")])

    def search(self, query, sequences):
        return [dict(id=i, bits=100, fident=1.0) for i, seq in sequences.items() if seq == query]

    monkeypatch.setattr("protea.retrieval.mmseqs.MMseqsSearch.search_details", search)
    hits = rpc(
        service,
        "memory_search",
        dict(memory_type="agent_case", sequence="CCCC", target="T", protocol="p", conditions={}, include_skills=True),
    )
    assert len(hits) == 2
    assert hits[0]["memory_type"] == "agent_case" and hits[0]["matched_candidate_id"] == "second"
    assert hits[1]["memory_type"] == "agent_skill"
    assert "Similarity" in hits[1]["content"]
    assert not rpc(service, "memory_search", dict(memory_type="agent_case", sequence="CCCC", target="OTHER"))
    assert not rpc(
        service,
        "memory_search",
        dict(memory_type="agent_case", sequence="CCCC", target="T", protocol="p", conditions={"different": True}),
    )
    text_only = rpc(
        service,
        "memory_search",
        dict(query="protein variants", memory_type="agent_case", target="T", protocol="p", include_skills=True),
    )
    assert all(h["memory_type"] == "agent_case" for h in text_only)


def test_structure_is_archived_analyzed_clustered_and_searchable_after_source_changes(service, tmp_path, monkeypatch):
    path = tmp_path / "complex.cif"
    write_cif(
        path,
        [
            dict(auth_asym_id="A", label_asym_id="A", auth_seq_id="1"),
            dict(auth_asym_id="D", label_asym_id="D", auth_seq_id="1", Cartn_x="3"),
        ],
    )
    calls = []

    def cluster(view, ids, **kw):
        calls.append(ids)
        return dict(
            method="foldseek-easy-interfacecluster-v1",
            groups=[dict(case_ids=ids, representative_interface_id=ids[0] + "_A_D")],
            status="completed",
        )

    monkeypatch.setattr("protea.retrieval.interface_clustering.cluster_records", cluster)
    cand = sequence_candidate(sequence="A")
    cand.update(structure_path=str(path), chain_roles={"A": "target", "D": "binder"})
    original_messages = messages

    def semantic_messages(*args, **kwargs):
        values = original_messages(*args, **kwargs)
        for item in values:
            if item["role"] == "tool":
                payload = json.loads(item["content"])
                payload["action"] = {"design_scope": ["Improve binding affinity using CDR mutations"]}
                item["content"] = json.dumps(payload)
        return values

    monkeypatch.setattr(__import__(__name__, fromlist=["messages"]), "messages", semantic_messages)
    ingest(service, [cand])
    data = rpc(service, "memory_records", dict(memory_type="agent_case"))[0]["data"]
    assert calls and data["protein"]["clusters"][0]["candidate_ids"] == ["c"]
    semantic = data["protein"]["clusters"][0]["semantic_subclusters"]
    assert semantic["status"] == "completed"
    assert semantic["method"] == "everalgo-cluster-by-geometry"
    assert len(semantic["groups"]) == 1
    from protea.memory.protein_case import compact

    assert compact(data["protein"])["clusters"][0]["semantic_subclusters"] == semantic
    c = data["protein"]["candidates"][0]
    assert c["analysis"]["chain_lengths"] == {"A": 1, "D": 1}
    assert c["analysis"]["sequence_structure_match"] == {"D": True}
    archived = service.memories["agent"].blobs.resolve(c["_artifacts"][str(path)])
    original = archived.read_bytes()
    query = tmp_path / "query.cif"
    query.write_bytes(original)
    path.write_text("original file overwritten")

    def search(self, query_path, targets, **kw):
        assert all(__import__("pathlib").Path(t["path"]).read_bytes() == original for t in targets.values())
        return [dict(id=i, score=0.9) for i in targets]

    monkeypatch.setattr("protea.retrieval.foldseek.FoldseekSearch.search_details", search)
    hits = rpc(
        service,
        "memory_search",
        dict(
            memory_type="agent_case",
            structure_path=str(query),
            chain_roles={"A": "target", "D": "binder"},
            target="T",
            protocol="p",
        ),
    )
    assert len(hits) == 1 and hits[0]["case_id"] == data["id"]
    assert hits[0]["matches"][0]["lane"] == "structure"


def test_foreign_manifest_scope_and_invalid_structure_publish_nothing(service, tmp_path):
    p = ProteinProvider()
    with pytest.raises(ValueError, match="scope mismatch"):
        asyncio.run(
            writer(service, p).ingest(
                "foreign", messages([sequence_candidate()]), metadata=dict(target="OTHER", is_final=True)
            )
        )
    assert not p.calls
    path = tmp_path / "bad.pdb"
    path.write_text("not a protein structure")
    candidate = dict(sequence_candidate(), structure_path=str(path))
    with pytest.raises(ValueError):
        ingest(service, [candidate], provider=p)
    assert not rpc(service, "memory_records", dict(memory_type="agent_case"))
    assert "CaseSummary" not in {n for n, _ in p.calls}


def test_failed_protein_review_is_not_published(service):
    def reject(kw):
        payload = json.loads(kw["messages"][1]["content"])
        return dict(
            reviews=[
                dict(statement_id=r["id"], verdict="reject", reason="unsupported", evidence_ids=r["evidence_ids"])
                for r in payload["statements"]
            ]
        )

    provider = ProteinProvider({"ProteinEvidenceReview": reject})
    first, _ = ingest(service, [sequence_candidate()], provider=provider)
    assert first["status"] == "completed"
    assert first["diagnostics"]["case_decisions"][-1]["reason"] == "case_quarantined"
    assert not rpc(service, "memory_records", dict(memory_type="agent_case"))
    assert not rpc(service, "memory_records", dict(memory_type="agent_skill"))
    count = len(provider.calls)
    replay, _ = ingest(service, [sequence_candidate()], provider=provider)
    assert replay == first and len(provider.calls) == count
    next_cycle, _ = ingest(service, [sequence_candidate("next")], stamp=STAMP + 100)
    assert next_cycle["status"] == "completed"
    assert len(rpc(service, "memory_records", dict(memory_type="agent_case"))) == 1
    assert len(rpc(service, "memory_records", dict(memory_type="agent_skill"))) == 1


def test_same_target_unrelated_sequences_do_not_update_one_skill(service):
    ingest(service, [sequence_candidate(sequence="AAAA")])
    ingest(service, [sequence_candidate(sequence="CCCC")], session="other", stamp=STAMP + 100)
    skills = rpc(service, "memory_records", dict(memory_type="agent_skill"))
    assert len(skills) == 2
    assert all(len(s["data"]["source_case_ids"]) == 1 for s in skills)


def test_recorded_event_without_fabricated_user_turn_uses_same_extractor(service):
    event = messages([sequence_candidate()])[1:3]
    result = asyncio.run(
        writer(service, ProteinProvider()).ingest(
            "recorded-event", event, metadata=dict(is_final=True, memory_type="design_case")
        )
    )
    assert result["status"] == "completed"
    assert len(rpc(service, "memory_records", dict(memory_type="agent_case"))) == 1
    assert not rpc(service, "memory_records", owner="user")


def test_dream_only_binds_development_products_and_keeps_conditions(service):
    from protea.memory.protein_case import protein_scope
    from tests.test_mv2_dream import tree

    ingest(service, [sequence_candidate(sequence="AAAA")], session="dev", conditions={"fixed": [1]})
    ingest(service, [sequence_candidate(sequence="CCCC")], session="validation", stamp=STAMP + 100)
    rows = rpc(service, "memory_records", dict(memory_type="agent_case"))
    dev_case = next(r for r in rows if r["session_id"] == "dev")
    validation_case = next(r for r in rows if r["session_id"] == "validation")
    dev, val = tree("dev@c4", "dev"), tree("validation@c4", "validation")
    for t in (dev, val):
        t.update(scope="p", target="T")
    val["initial_observation"]["sequence"] = "CCCC"
    rpc(service, "dream_submit", dict(development=[dev], validation=[val], budget=2))
    claim = rpc(service, "dream_claim")
    bindings = claim["protein_bindings"]
    assert all(key.startswith("dev@c4:") for key in bindings)
    assert bindings["dev@c4:root"]["source_case_ids"] == [dev_case["logical_id"]]
    assert validation_case["logical_id"] not in json.dumps(bindings)
    bound = protein_scope([bindings["dev@c4:root"]])
    assert bound["conditions"] == [{"fixed": [1]}]
    assert bound["source_case_versions"] == {dev_case["logical_id"]: dev_case["id"]}
    assert bound["transfer_status"] == "hypothesis_requires_query_match"


def test_commit_rejects_forged_protein_binding(service):
    w = writer(service, ProteinProvider())
    original = w.rpc

    async def forged(op, args=None, **kw):
        if op == "memory_commit":
            args = copy.deepcopy(args)
            case = next(o for o in args["outputs"] if o["memory_type"] == "agent_case")
            case["data"]["protein"]["candidates"][0]["sequences"]["D"] = "YYYY"
        return await original(op, args, **kw)

    w.rpc = forged
    with pytest.raises(ValueError, match="binding differs"):
        asyncio.run(
            w.ingest(
                "forged", messages([sequence_candidate()]), metadata=dict(is_final=True, memory_type="design_case")
            )
        )
    assert not rpc(service, "memory_records", dict(memory_type="agent_case"))


def backend_for(service, tmp_path):
    from protea.integrations.harness import HarnessBackend

    token = tmp_path / "backend-token"
    token.write_text("x" * 48)
    backend = HarnessBackend(
        SimpleNamespace(
            config=dict(project_id="p", app_id="protea", base_url="http://localhost:18815", token_file=str(token)),
            services=SimpleNamespace(user_id="u", agent_id="a", provider=ProteinProvider(), model="fixture"),
        )
    )
    backend._rpc = lambda op, args=None, owner="agent": rpc(service, op, args, owner)
    return backend


def test_record_cycle_publishes_one_canonical_case_and_keeps_raw_evidence(service, tmp_path, monkeypatch):
    backend = backend_for(service, tmp_path)
    monkeypatch.setattr("protea.integrations.harness.protocol_id", lambda config: "p")
    config = SimpleNamespace(
        target="T", minimize=True, objective_key="loss", design_type="minibinder", hotspots=[], fixed_residues={}
    )
    parent = dict(candidate_id="parent", sequence="AAAA", objective=2.0)
    child = dict(candidate_id="child", parent_id="parent", sequence="AAAC", objective=3.0, gate_passed=False)
    arguments = dict(task_id="recorded-run", cycle=1, config=config, parent=parent, candidates=[child], skill_id="s")
    receipts = asyncio.run(backend.record_cycle(**arguments))
    assert len(receipts) == 2
    cases = rpc(service, "memory_records", dict(memory_type="agent_case"))
    assert len(cases) == 1
    candidates = cases[0]["data"]["protein"]["candidates"]
    assert [c["candidate_id"] for c in candidates] == ["parent", "child"]
    assert candidates[1]["evaluation"]["gate_passed"] is False
    assert candidates[1]["parent_id"] == "parent"
    calls = len(backend._memory_provider.calls)
    repeated = asyncio.run(backend.record_cycle(**arguments))
    assert [r["id"] for r in repeated] == [r["id"] for r in receipts]
    assert len(backend._memory_provider.calls) == calls
    assert len(service.memories["agent"].observations()) == 2
    assert len(rpc(service, "memory_records", dict(memory_type="agent_case"))) == 1


def test_real_host_recall_places_canonical_case_and_skill_into_design_prompt(service, tmp_path, monkeypatch):
    pytest.importorskip("opendde_harness.plugin.protein_design.agents.phases")
    from opendde_harness.plugin.protein_design.agents.phases import ProteinDesignPhases
    from opendde_harness.plugin.protein_design.core.contracts import (
        AnalyzeAgentOutput,
        Candidate,
        WorkflowConfig,
    )
    from opendde_harness.plugin.protein_design.core.design_cases import (
        _binder_type,
        build_design_case_v2,
    )
    from opendde_harness.plugin.protein_design.core.memory import DesignMemory
    from opendde_harness.plugin.protein_design.core.runtime import (
        evaluation_protocol_id,
    )

    config = WorkflowConfig(target="T", binder_chains={"D": "ACDE"}, target_chain_ids=["A"])
    conditions = dict(
        design_type=_binder_type(config),
        hotspots=config.hotspots,
        fixed_residues=config.fixed_residues,
        cdr_regions=config.cdr_regions,
    )
    monkeypatch.setattr(
        "protea.retrieval.mmseqs.MMseqsSearch.search_details",
        lambda self, query, seqs: [dict(id=i, bits=100, fident=1.0) for i, seq in seqs.items() if seq == query],
    )
    backend = backend_for(service, tmp_path)
    memory = DesignMemory(backend, agent_id="a", app_id="protea", project_id="p")
    candidate = Candidate(
        candidate_id="evaluated", sequence="ACDE", objective=1.0, metadata=dict(chains={"D": "ACDE"}, gate_passed=False)
    )
    outcome = build_design_case_v2(
        task_id="host-run",
        config=config,
        cycle=1,
        triggers=["mixed_gate_outcome"],
        candidates=[candidate],
        population=[candidate],
        population_size_before=1,
        population_actions={},
        admitted_ids=set(),
        selected_parent=None,
        previous_global_best=None,
        best=candidate,
        working_parent=candidate,
        selected_skill_id="test",
        no_improvement_streak_before=0,
        no_improvement_streak=1,
    )
    assert asyncio.run(memory.record("host-run", 1, "T", outcome, []))
    calls = len(backend._memory_provider.calls)
    assert asyncio.run(memory.record("host-run", 1, "T", outcome, []))
    assert len(backend._memory_provider.calls) == calls
    cases = rpc(service, "memory_records", dict(memory_type="agent_case"))
    assert len(cases) == 1 and cases[0]["data"]["protein"]["conditions"] == conditions
    assert not rpc(service, "memory_records", owner="user")

    class Captured(Exception):
        pass

    class Session:
        async def run(self, profile, prompt, **kwargs):
            self.prompt, self.skills = prompt, kwargs["skills"]
            raise Captured

    session = Session()
    phases = ProteinDesignPhases(session, SimpleNamespace(), memory=memory)
    with pytest.raises(Captured):
        asyncio.run(
            phases.design_cycle(
                config,
                1,
                AnalyzeAgentOutput(downstream_header="context"),
                [dict(candidate_id="parent", sequence="ACDE", chains={"D": "ACDE"})],
                None,
            )
        )
    assert "Explore the supplied protein candidates" in session.prompt
    assert "Similarity alone does not establish transfer" in session.prompt
    assert "verify-a-correction" in session.prompt.lower()
    assert session.skills
    assert ([], []) == asyncio.run(
        memory.retrieve_context(
            "T", "variants", sequence="ACDE", protocol=evaluation_protocol_id(config), conditions={"different": True}
        )
    )


def test_explicit_sequence_structure_disagreement_is_rejected(service, tmp_path):
    path = tmp_path / "monomer.cif"
    write_cif(path, [dict(auth_asym_id="D", label_asym_id="D", auth_seq_id="1")])
    with pytest.raises(ValueError, match="does not match"):
        ingest(service, [dict(sequence_candidate(sequence="C"), structure_path=str(path))])
    assert not rpc(service, "memory_records", dict(memory_type="agent_case"))


def test_conditions_are_filtered_before_text_top_k(service, monkeypatch):
    ingest(service, [sequence_candidate()], conditions={"fixed": [1]})
    seen = []
    original = service.extracted.search

    def search(owner, **kwargs):
        seen.append(kwargs)
        return original(owner, **kwargs)

    monkeypatch.setattr(service.extracted, "search", search)
    hits = rpc(
        service, "memory_search", dict(query="variants", memory_type="agent_case", top_k=1, conditions={"fixed": [1]})
    )
    assert len(hits) == 1
    assert seen[0]["conditions"] == {"fixed": [1]}


def test_dream_published_skill_requires_source_binding_and_query_conditions(service, monkeypatch, request):
    from protea.memory.mv2_dream import execute
    from tests.test_replay_discrimination import BranchAgent as Agent
    from tests.test_replay_discrimination import informative_tree

    ingest(service, [sequence_candidate(sequence="AAAC")], session="dev", conditions={"fixed": [1]})
    dev = informative_tree("dev")
    dev["nodes"][0]["observation"] = {"sequence": "AAAC"}
    dev.update(scope="p", target="T")
    queued = rpc(
        service,
        "dream_submit",
        dict(
            development=[dev],
            validation=[dict(informative_tree(f"held{i}"), scope="p", target="T") for i in range(5)],
            budget=7,
        ),
    )
    claim = rpc(service, "dream_claim")

    class BoundAgent(Agent):
        def ask(self, phase, payload, contract):
            result = super().ask(phase, payload, contract)
            if phase == "propose":
                result["candidates"][0]["skills"][0]["evidence_ids"] = ["dev@final:a"]
            return result

    rpc(service, "dream_finish", dict(job_id=queued["job_id"], outcome=execute(claim, BoundAgent())))
    monkeypatch.setattr(
        "protea.retrieval.mmseqs.MMseqsSearch.search_details",
        lambda self, query, seqs: [dict(id=i, bits=100, fident=1.0) for i, seq in seqs.items() if seq == query],
    )
    args = dict(
        memory_type="agent_case",
        sequence="AAAC",
        target="T",
        protocol="p",
        conditions={"fixed": [1]},
        include_skills=True,
    )
    hits = rpc(service, "memory_search", args)
    from threading import Thread

    from protea.client import ProteaClient
    from protea.server import http_server

    token = "test-token" * 4
    server = http_server(service, token, 0)
    thread = Thread(target=server.serve_forever)
    thread.start()

    def close_server():
        server.shutdown()
        thread.join()
        server.server_close()

    request.addfinalizer(close_server)
    client = ProteaClient(f"http://127.0.0.1:{server.server_port}", token, "p", "a")
    dream = next(h for h in hits if h["match_type"] == "dream_source_case_binding")
    rows = client.call("memory_records", memory_type="agent_skill", protocol="p", limit=50)
    assert len(rows) == 2
    assert {r["logical_id"] for r in rows} == {h["case_id"] for h in hits if h["memory_type"] == "agent_skill"}
    assert client.get(dream["case_id"])["source"] == "dream"
    assert client.export_skill(dream["case_id"])["markdown"] == client.get(dream["case_id"])["data"]["content"]
    assert client.status()["total_skills"] == 2
    assert client.search_memory(owner="agent", query="protein", memory_type="agent_skill", top_k=10)
    assert client.call("memory_records", memory_type="agent_skill", protocol="another") == []
    assert not rpc(service, "memory_search", dict(args, conditions={"fixed": [2]}))


def test_public_client_consult_and_export_use_canonical_records(service, tmp_path, monkeypatch):
    from protea.client import ProteaClient

    ingest(service, [sequence_candidate()], conditions={})
    monkeypatch.setattr(
        "protea.retrieval.mmseqs.MMseqsSearch.search_details",
        lambda self, query, seqs: [dict(id=i, bits=100, fident=1.0) for i, seq in seqs.items() if seq == query],
    )
    client = ProteaClient("http://localhost:18815", "unused", "p", "a")
    client.call = lambda op, **args: rpc(service, op, args)
    client.memory_call = lambda op, owner="agent", **args: rpc(service, op, args, owner)
    args = dict(target="T", conditions={}, evaluation={"provenance": "p"}, intervention="other")
    assert client.consult(**args)["items"] == []
    advice = client.consult(**args, sequence="ACDEFGHIK")
    assert advice["evidence_status"] == "advisory"
    assert len(advice["items"]) == 1
    skill = client.export_skill(advice["items"][0]["case_id"])
    assert skill["applicability"]["conditions"] == [{}]
    assert "## Steps" in skill["markdown"]
    assert client.export_skill("missing") is None
    case = rpc(service, "memory_records", dict(memory_type="agent_case"))[0]
    with pytest.raises(ValueError, match="AgentSkill"):
        client.export_skill(case["logical_id"])
    assert not client.recall(
        query="variants", mode="multi_modal", sequence="ACDEFGHIK", target="T", protocol="p", conditions={"other": True}
    )


@pytest.mark.parametrize(
    "operation",
    [
        "remember",
        "get",
        "cases",
        "case_catalog",
        "recall",
        "search_multi_modal",
        "cluster",
        "create_design_family",
        "refresh_interface_cases",
        "cluster_design_cases",
        "prepare_interface_summaries",
        "case_summary_job",
        "publish_interface_summaries",
        "claim_job",
        "publish_advisory",
    ],
)
def test_legacy_case_routes_are_removed(service, operation):
    with pytest.raises(ValueError, match="Unsupported operation"):
        service.call(
            dict(
                project=service.project,
                owner_type="agent",
                owner_id=service.identities["agent"],
                operation=operation,
                arguments={},
            )
        )


def test_oversize_skill_card_keeps_advice_and_full_record_reference():
    from protea.memory.unified_cases import skill_card

    data = dict(
        name="Gate first",
        description="Inspect the gate before selecting.",
        content="完整的建议。" * 3200,
        applicability={"cluster_refs": ["x" * 10000]},
    )
    card = skill_card(dict(logical_id="skill-c", data=data))
    assert len(card.encode()) <= 6000
    assert data["description"] in card and "memory_get(skill-c)" in card
    assert len(data["content"].encode()) > 6000


def test_skill_request_budget_skips_skill_but_commits_case(service, monkeypatch):
    from protea.memory.model_io import FlowLLM

    original = FlowLLM.achat

    async def bounded(self, messages, *, response_format, **kwargs):
        if response_format.__name__ == "_SkillExtractReply":
            kwargs["request_byte_limit"] = 1
        return await original(self, messages, response_format=response_format, **kwargs)

    monkeypatch.setattr(FlowLLM, "achat", bounded)
    result, _ = ingest(service, [sequence_candidate()])
    assert result["diagnostics"]["budget_pending"][0]["stage"] == "skill"
    assert len(rpc(service, "memory_records", {"memory_type": "agent_case"})) == 1
    assert not rpc(service, "memory_records", {"memory_type": "agent_skill"})


@pytest.mark.parametrize(
    "schema, stage", [("CaseSummary", "case"), ("ProteinEvidenceReview", "case_audit"), ("_SkillExtractReply", "skill")]
)
def test_budget_isolation_and_durable_attention(service, monkeypatch, schema, stage):
    from protea.memory.model_io import FlowLLM

    original = FlowLLM.achat

    async def bounded(self, messages, *, response_format, **kwargs):
        if response_format.__name__ == schema:
            kwargs["request_byte_limit"] = 1
        return await original(self, messages, response_format=response_format, **kwargs)

    monkeypatch.setattr(FlowLLM, "achat", bounded)
    result, provider = ingest(service, [sequence_candidate()])
    assert result["status"] == "completed"
    pending = result["diagnostics"]["budget_pending"]
    assert len(pending) == 1 and pending[0]["stage"] == stage
    assert pending[0]["status"] == "needs_input_reduction"
    assert pending[0]["actual_bytes"] > pending[0]["limit_bytes"]
    assert not pending[0]["automatic_retry"]
    assert schema not in [name for name, _ in provider.calls]
    assert len(rpc(service, "memory_records", {"memory_type": "agent_case"})) == (1 if stage == "skill" else 0)
    assert not rpc(service, "memory_records", {"memory_type": "agent_skill"})
    status = rpc(service, "status", {})["native_memory"]
    assert status["budget_pending_count"] == 1
    assert status["jobs"][0]["needs_attention"]
    calls = len(provider.calls)
    repeated, _ = ingest(service, [sequence_candidate()], provider=provider)
    assert repeated == result and len(provider.calls) == calls
    # A subsequent independent write is not blocked by this local budget failure.
    monkeypatch.setattr(FlowLLM, "achat", original)
    success, _ = ingest(service, [sequence_candidate("next")], session="next")
    assert success["status"] == "completed"
    assert rpc(service, "memory_records", {"memory_type": "agent_skill"})


def test_prompt_compaction_preserves_outcomes_and_does_not_mutate_evidence():
    from protea.memory.protein_case import compact

    protein = dict(
        version="test",
        candidates=[
            dict(
                candidate_id="c",
                parent_id="parent",
                source_tool_call_id="call",
                occurrences=[{"source_tool_call_id": "call"}],
                evaluation=dict(objective=0.4, direction="minimize", gate_passed=False, contacts=list(range(10000))),
                analysis=dict(residue_details="x" * 10000),
                sequences={"D": "ACDE"},
            )
        ],
    )
    original = copy.deepcopy(protein)
    projected = compact(protein)
    candidate = projected["candidates"][0]
    assert candidate["evaluation"]["objective"] == 0.4
    assert candidate["evaluation"]["gate_passed"] is False
    assert candidate["evaluation"]["contacts"]["omitted"] is True
    assert candidate["evaluation"]["contacts"]["item_count"] == 10000
    assert candidate["occurrences"] == protein["candidates"][0]["occurrences"]
    assert len(json.dumps(projected)) < 2000
    assert protein == original
