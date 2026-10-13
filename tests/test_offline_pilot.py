"""Budget and branch-isolation checks; no model or folding calls."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

contracts = pytest.importorskip("opendde_harness.plugin.protein_design.core.contracts")
Candidate = contracts.Candidate
DesignAgentOutput = contracts.DesignAgentOutput
ToolContext = pytest.importorskip("opendde_harness.plugin.protein_design.tools.agent").ToolContext

spec = importlib.util.spec_from_file_location(
    "offline_pilot", Path(__file__).parents[1] / "integrations/opendde/offline_pilot.py"
)
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


def design_profile():
    from opendde_harness.plugin.protein_design.agents.profiles import AgentRole, profile_for

    return profile_for(AgentRole.DESIGN, "antibody")


def output(aa="C"):
    return DesignAgentOutput(
        skill_id=pilot.POINT_MUTATION_SKILL,
        candidates=[
            {"candidate_id": "candidate", "mutations": [{"chain_id": "D", "position": 1, "from_aa": "A", "to_aa": aa}]}
        ],
    )


class Session:
    _max_attempts = 3
    _model = "test-model"

    def __init__(self, failures=()):
        self.calls = []
        self.failures = failures

    def _system_message(self, profile):
        return "system"

    def _user_message(self, prompt, skills):
        return prompt

    def _definitions(self, profile, skills):
        return []

    async def run(self, profile, prompt, **kwargs):
        self.calls.append((prompt, kwargs["tool_context"].metadata.copy(), self._max_attempts))
        if len(self.calls) in self.failures:
            raise ValueError("deliberate invalid response")
        return output()


@pytest.mark.asyncio
async def test_identical_a_inputs_card_only_in_b_and_one_attempt(tmp_path):
    source = Session()
    probe = pilot.ProbeSession(source, tmp_path, {"content": "frozen card"})
    probe.current_cycle = 3
    context = ToolContext(metadata={"cycle": 3, "llm_max_tokens": 24576})
    await probe.run(design_profile(), "baseline", tool_context=context)
    assert [c[0] for c in source.calls] == [
        "baseline",
        "baseline\n\nOffline memory candidate (unvalidated advice):\nfrozen card",
        "baseline",
    ]
    assert all(c[1]["llm_max_tokens"] == 32768 and c[2] == 1 for c in source.calls)
    assert context.metadata["llm_max_tokens"] == 24576
    assert source._max_attempts == 3
    with pytest.raises(ValueError, match="repair/retry"):
        await probe.run(design_profile(), "repair", tool_context=context)
    assert len(source.calls) == 3
    assert json.loads((tmp_path / "prefix-3/A1/input.json").read_text()) == json.loads(
        (tmp_path / "prefix-3/A2/input.json").read_text()
    )


@pytest.mark.asyncio
async def test_failed_b_is_retained_without_replacement(tmp_path):
    source = Session(failures=(2,))
    probe = pilot.ProbeSession(source, tmp_path, {"content": "card"})
    probe.current_cycle = 3
    await probe.run(design_profile(), "prefix", tool_context=ToolContext())
    assert len(source.calls) == 3 and probe.outputs[3]["B"] is None
    assert json.loads((tmp_path / "prefix-3/B/proposal.json").read_text())["failed"]


@pytest.mark.asyncio
async def test_failed_a1_does_not_choose_a2(tmp_path):
    source = Session(failures=(1,))
    probe = pilot.ProbeSession(source, tmp_path, {"content": "card"})
    probe.current_cycle = 3
    with pytest.raises(ValueError, match="A1 failed"):
        await probe.run(design_profile(), "prefix", tool_context=ToolContext())
    assert len(source.calls) == 3


@pytest.mark.asyncio
async def test_physical_fold_limit_and_branch_results_do_not_enter_baseline(tmp_path, monkeypatch):
    observed = []
    physical = []

    async def fake_fold(self, task_id, config, candidates, **kwargs):
        physical.append(candidates)
        return [Candidate(candidate_id=candidates[0]["candidate_id"], sequence="CAAA", objective=1.5)]

    monkeypatch.setattr(pilot.DesignOrchestrator, "_fold_cycle", fake_fold)
    obj = object.__new__(pilot.PilotOrchestrator)
    obj.directory = tmp_path
    obj.fold_count = 0
    obj.fold_records = []
    obj._phases = SimpleNamespace(receive_baseline_fold=observed.append)
    for i in range(10):
        await obj._fold_cycle(
            "task", None, [{"candidate_id": str(i), "sequence": "CAAA"}], label="B-prefix-3" if i == 0 else "baseline"
        )
    assert len(physical) == 10 and len(observed) == 9
    with pytest.raises(ValueError, match="budget"):
        await obj._fold_cycle("task", None, [{"candidate_id": "extra", "sequence": "CAAA"}])
    assert len(physical) == 10


def test_shared_candidate_uses_one_evaluation_and_keeps_parent_and_global_deltas(tmp_path):
    phases = object.__new__(pilot.PilotPhases)
    phases.directory = tmp_path
    phases.pairs = {
        3: {
            "parent_loss": 2.5,
            "incumbent_loss": 2.0,
            "arms": {
                "A1": {"candidate": {"candidate_id": "x"}},
                "B": {"shared_evaluation_with": "A1"},
                "A2": {"candidate": {"candidate_id": "not-folded"}},
            },
        }
    }
    phases.receive_baseline_fold([Candidate(candidate_id="x", sequence="CAAA", objective=2.2)])
    pair = phases.pairs[3]
    assert pair["loss_B_minus_A1"] == 0
    assert pair["arms"]["B"]["delta_parent"] == pytest.approx(-0.3)
    assert pair["arms"]["B"]["delta_incumbent"] == pytest.approx(0.2)
    assert "evaluation" not in pair["arms"]["A2"]


def test_single_edit_coordinates_and_length_change():
    assert pilot.substitutions("AAAA", "AACA") == [[3, "A", "C"]]
    with pytest.raises(ValueError, match="length"):
        pilot.substitutions("AAAA", "AAA")


@pytest.mark.asyncio
@pytest.mark.parametrize("same_candidate", [False, True])
async def test_real_materialization_folds_b_only_and_never_a2(tmp_path, monkeypatch, same_candidate):
    from opendde_harness.plugin.protein_design.agents.proposals import ProposalContext

    class DifferentSession(Session):
        async def run(self, profile, prompt, **kwargs):
            await super().run(profile, prompt, **kwargs)
            return output("C" if same_candidate or len(self.calls) != 2 else "D")

    async def baseline(self, config, cycle, analysis, parents, best):
        await self._session.run(design_profile(), "same prefix", tool_context=ToolContext())
        self._executor.recorded = (
            SimpleNamespace(require_selected=lambda skill: skill),
            ProposalContext(
                parent_id="parent",
                parent_sequences={"D": "AAAA"},
                mutable_positions={"D": [0, 1, 2, 3]},
                parent_structure_path=None,
                candidate_count=1,
                cycle=3,
                mutation_count_bounds=(1, 1),
            ),
        )
        return SimpleNamespace(fold_candidates=[{"candidate_id": "a1", "sequence": "CAAA", "chains": {"D": "CAAA"}}])

    monkeypatch.setattr(pilot.ProteinDesignPhases, "design_cycle", baseline)
    phases = pilot.PilotPhases(
        DifferentSession(), object(), object(), directory=tmp_path, card={"content": "card", "content_sha256": "test"}
    )
    folds = []

    async def fold_branch(config, candidate, cycle):
        folds.append(candidate)
        return Candidate(candidate_id=candidate["candidate_id"], sequence=candidate["sequence"], objective=2.1)

    phases.fold_branch = fold_branch
    result = await phases.design_cycle(
        SimpleNamespace(target_chains={"A": "AAAA"}),
        3,
        None,
        [{"candidate_id": "parent", "chains": {"D": "AAAA"}, "objective": 2.5}],
        Candidate(candidate_id="best", sequence="AAAA", objective=2.0),
    )
    assert result.fold_candidates[0]["sequence"] == "CAAA"
    assert len(folds) == (0 if same_candidate else 1)
    assert all(x["metadata"]["pilot_arm"] == "B" for x in folds)
    assert "evaluation" not in phases.pairs[3]["arms"]["A2"]
    assert phases.pairs[3]["A1_B_sequence_disagreement"] is (not same_candidate)


def test_benign_annotation_is_recorded_without_altering_schema_or_action():
    raw = output().model_dump(mode="json")
    raw["applied_learned_skill_ids_note"] = "No learned IDs supplied"
    normalized = pilot.DiagnosticDesignOutput.model_validate(raw)
    assert normalized.model_dump(mode="json") == output().model_dump(mode="json")
    assert normalized._ignored_annotations == {"applied_learned_skill_ids_note": "No learned IDs supplied"}
    assert pilot.DiagnosticDesignOutput.model_json_schema() == DesignAgentOutput.model_json_schema()
    assert "applied_learned_skill_ids_note" in raw


def test_annotation_normalizer_keeps_unknown_fields_and_invalid_actions_strict():
    from pydantic import ValidationError

    raw = output().model_dump(mode="json")
    raw["unexpected_command"] = "change budget"
    with pytest.raises(ValidationError):
        pilot.DiagnosticDesignOutput.model_validate(raw)
    raw = output().model_dump(mode="json")
    raw["applied_learned_skill_ids_note"] = {"action": "hidden"}
    with pytest.raises(ValidationError):
        pilot.DiagnosticDesignOutput.model_validate(raw)
    raw = output().model_dump(mode="json")
    raw["applied_learned_skill_ids"] = "not a list"
    raw["applied_learned_skill_ids_note"] = "note"
    with pytest.raises(ValidationError):
        pilot.DiagnosticDesignOutput.model_validate(raw)
