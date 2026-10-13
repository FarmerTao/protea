"""Synthetic API/lifecycle tests; no model or scientific efficacy claims."""

import copy
import json
from datetime import datetime, timezone

import pytest
from test_procedural_dream import setup as setup

from protein_memory.memory.typed_dream import (
    OPERATION,
    DiffusionAdapter,
    sha,
    validate_episode,
)


def fixture(tmp_path):
    seq = "A" * 100
    for name, content in [
        ("backbone.cif", "synthetic"),
        ("refold.cif", "synthetic refold"),
        (
            "request.json",
            json.dumps(dict(sequence=seq, template_used=False, templates=[])),
        ),
    ]:
        (tmp_path / name).write_text(content)
    native = tmp_path / "native.json"
    native.write_text(json.dumps({"sequences": [{"proteinChain": {"sequence": seq}}]}))
    options = tmp_path / "options.json"
    options.write_text(
        json.dumps(dict(use_templates=False, enable_msa_search=False, use_msa=False))
    )
    request = json.loads((tmp_path / "request.json").read_text())
    request.update(
        native_request=dict(path=str(native), sha256=sha(native.read_bytes())),
        options=dict(path=str(options), sha256=sha(options.read_bytes())),
    )
    (tmp_path / "request.json").write_text(json.dumps(request))
    protocol = dict(
        schema_version=1,
        operation=OPERATION,
        allowed_parameters={
            "design_mask": ["redesign_A_21_40"],
            "steps": [50],
            "mpnn_temperature": [0.1],
        },
        length=100,
        min_plddt_0_100=80,
        max_ca_rmsd=2,
        artifact_roots=[str(tmp_path)],
    )

    def artifact(name):
        p = tmp_path / name
        return str(p), sha(p.read_bytes())

    bp, bh = artifact("backbone.cif")
    rp, rh = artifact("refold.cif")
    qp, qh = artifact("request.json")
    episode = dict(
        attempt_id="a",
        parent_sha256="a" * 64,
        operation=OPERATION,
        parameters={
            "design_mask": "redesign_A_21_40",
            "steps": 50,
            "mpnn_temperature": 0.1,
        },
        status="completed",
        quality_pass=True,
        sequence=seq,
        sequence_sha256=sha(seq.encode()),
        backbone=dict(path=bp, sha256=bh),
        refold=dict(
            structure_path=rp,
            structure_sha256=rh,
            request_path=qp,
            request_sha256=qh,
            plddt_0_100=90,
            ca_rmsd=1,
        ),
    )
    return protocol, episode


def test_typed_quality_and_failure(tmp_path):
    p, e = fixture(tmp_path)
    assert validate_episode(e, p)["classification"] == "supported"
    failed = {
        k: e[k] for k in ("attempt_id", "parent_sha256", "operation", "parameters")
    }
    failed.update(
        status="failed",
        quality_pass=False,
        failed_stage="generation",
        error_type="ToolError",
    )
    assert validate_episode(failed, p)["classification"] == "adverse"
    failed["parameters"].pop("mpnn_temperature")
    assert validate_episode(failed, p)["classification"] == "adverse"
    failed["parameters"]["unavailable_tool"] = "x"
    with pytest.raises(ValueError):
        validate_episode(failed, p)
    for change in [
        dict(quality_pass=False),
        dict(sequence_sha256="b" * 64),
        dict(operation="shell"),
        dict(parameters={"seed": 2}),
    ]:
        with pytest.raises(ValueError):
            validate_episode({**e, **change}, p)
    r = copy.deepcopy(e)
    r["refold"]["ca_rmsd"] = float("nan")
    with pytest.raises(ValueError):
        validate_episode(r, p)


def test_template_and_artifact_rejected(tmp_path):
    p, e = fixture(tmp_path)
    q = tmp_path / "request.json"
    q.write_text(json.dumps(dict(sequence=e["sequence"], template_used=True)))
    e["refold"]["request_sha256"] = sha(q.read_bytes())
    with pytest.raises(ValueError):
        validate_episode(e, p)
    e["backbone"]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        validate_episode(e, p)


def test_official_typed_api_lifecycle(setup, tmp_path, monkeypatch):
    m, *_ = setup
    p, e = fixture(tmp_path)
    a = m.evolve(
        "observe_typed",
        task_id="typed",
        target="T",
        conditions={},
        protocol=p,
        episode=e,
    )
    bad = copy.deepcopy(e)
    bad.update(attempt_id="b", quality_pass=False)
    bad["refold"]["plddt_0_100"] = 60
    b = m.evolve(
        "observe_typed",
        task_id="typed",
        target="T",
        conditions={},
        protocol=p,
        episode=bad,
    )
    assert (
        m.evolve(
            "observe_typed",
            task_id="typed",
            target="T",
            conditions={},
            protocol=p,
            episode=e,
        )["id"]
        == a["id"]
    )

    def generator(payload):
        rows = payload["observations"]
        return dict(
            action="revise",
            title="Compare valid generation settings",
            when_to_use=["Same fixed protocol."],
            steps=["Inspect failures before another legal generation."],
            preserve=["Keep evaluation fixed."],
            stop_or_revise=["Stop if prerequisites are unknown."],
            limitations=["Prediction only; unvalidated."],
            scope="exact_parents",
            supporting_ids=[a["id"]],
            counterexample_ids=[b["id"]],
            inconclusive_ids=[],
            considered_evidence_ids=[r["evidence_id"] for r in rows],
            operation_ids=[OPERATION],
            reason="Synthetic engineering fixture.",
        ), dict(model="mock")

    m.evolution.procedure_generator = generator
    import protein_memory.memory.semantic_decisions as sd

    def audit(engine, point, state, questions):
        choices = {
            "dream_review_worthiness": "review",
            "dream_method_relation": "new_method",
            "dream_skill_publication": "publish",
            "dream_method_applicability": "applicable",
        }
        answers = {
            key: dict(
                type="choice", choice=choices.get(point, "different"), confidence=0.9
            )
            for key in questions
        }
        if point == "dream_episode_relation":
            answers = {
                key: dict(
                    type="choice", choice=next(iter(q["criteria"])), confidence=0.9
                )
                for key, q in questions.items()
            }
        return dict(provider="laya", context_complete=True, answers=answers)

    monkeypatch.setattr(sd, "_audit", audit)
    now = datetime.now(timezone.utc).isoformat()
    out = m.evolve(
        "dream",
        task_id="typed",
        child_ids=[a["id"], b["id"]],
        as_of=now,
        algorithm="procedure-v6",
    )
    assert out["status"] == "completed", out
    assert len(out["skills"]) == 1, out
    assert out["request"]["adapter_id"] == "diffusion-loop-v1"
    assert "delta" not in out["request"]["observations"][0]
    advice = m.evolve(
        "typed_procedural_advice",
        task_id="typed",
        protocol_hash=sha(
            json.dumps(
                p, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()
        ),
        parent_sha256=e["parent_sha256"],
    )
    # Use canonical hash saved in the actual governed record.
    advice = m.evolve(
        "typed_procedural_advice",
        task_id="typed",
        protocol_hash=a["metadata"]["typed_evolution"]["protocol_hash"],
        parent_sha256=e["parent_sha256"],
    )
    assert len(advice["items"]) == 1, advice
    assert not m.evolve(
        "typed_procedural_advice",
        task_id="other",
        protocol_hash=a["metadata"]["typed_evolution"]["protocol_hash"],
        parent_sha256=e["parent_sha256"],
    )["items"]
    assert (
        m.evolve(
            "dream",
            task_id="typed",
            child_ids=[a["id"], b["id"]],
            as_of=now,
            algorithm="procedure-v6",
        )["skills"]
        == []
    )
    with pytest.raises(ValueError):
        m.evolve(
            "dream",
            task_id="other",
            child_ids=[a["id"]],
            as_of=now,
            algorithm="procedure-v6",
        )


def test_typed_proposal_cannot_hide_failure_or_add_tool(tmp_path):
    p, e = fixture(tmp_path)
    row = validate_episode(e, p)
    row["evidence_id"] = "one"
    proposal = dict(
        action="hold",
        title="Wait",
        when_to_use=["Fixed protocol."],
        steps=["Inspect evidence."],
        preserve=["Keep constraints."],
        stop_or_revise=["Stop when uncertain."],
        limitations=["Not validated."],
        scope="exact_parents",
        supporting_ids=["one"],
        counterexample_ids=[],
        inconclusive_ids=[],
        considered_evidence_ids=["one"],
        operation_ids=[OPERATION],
        reason="No inference.",
    )
    assert DiffusionAdapter().validate_proposal(proposal, [row])["action"] == "hold"
    for change in [
        dict(operation_ids=["shell"]),
        dict(considered_evidence_ids=[]),
        dict(counterexample_ids=["one"]),
        dict(supporting_ids=["foreign"]),
    ]:
        with pytest.raises(ValueError):
            DiffusionAdapter().validate_proposal({**proposal, **change}, [row])
    row["classification"] = "adverse"
    with pytest.raises(ValueError):
        DiffusionAdapter().validate_proposal(proposal, [row])


def test_protocol_and_native_options_immutable(tmp_path):
    p, e = fixture(tmp_path)
    for change in [
        dict(min_plddt_0_100=70),
        dict(length=99),
        dict(allowed_parameters={"shell": ["x"]}),
    ]:
        with pytest.raises(ValueError):
            validate_episode(e, {**p, **change})
    options = tmp_path / "options.json"
    options.write_text(
        json.dumps(dict(use_templates=True, enable_msa_search=False, use_msa=False))
    )
    receipt = json.loads((tmp_path / "request.json").read_text())
    receipt["options"]["sha256"] = sha(options.read_bytes())
    (tmp_path / "request.json").write_text(json.dumps(receipt))
    e["refold"]["request_sha256"] = sha((tmp_path / "request.json").read_bytes())
    with pytest.raises(ValueError):
        validate_episode(e, p)
