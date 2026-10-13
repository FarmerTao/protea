import math
import numpy as np

from antigen_fidelity import anchored_interface_proxy, paired_best_curve
from condition_batch import batch_advice, gate_frozen_case
from backend_h5 import original_antigen_admission
from memory_h5 import PanelMemoryH5


def test_gate_rejects_cross_operation_and_requires_review_for_new_parent():
    case = {"target": "HER2", "conditioning_context_sha256": "fixed",
            "operation": "source_CDR_single_edit"}
    base = dict(target="HER2", context_fingerprint="fixed", paradigm="llm_cdr_edit")
    assert gate_frozen_case(case, **base, selected_input_id="source")["decision"] == "admit"
    assert gate_frozen_case(case, **base, selected_input_id="newly-evaluated")["decision"] == "review"
    assert gate_frozen_case(case, target="EGFR", context_fingerprint="fixed",
                            paradigm="llm_cdr_edit", selected_input_id="source")["decision"] == "abstain"
    assert gate_frozen_case(case, target="HER2", context_fingerprint="fixed",
                            paradigm="diffusion_cdr_generation", selected_input_id=None)["decision"] == "abstain"


def test_batch_counts_failed_in_denominator_and_does_not_copy_winner():
    rows = []
    for i in range(4):
        rows.append({"operation": "diffusion_cdr_generation",
                     "parameters": {"sampling_steps": 350, "temperature": .1},
                     "status": "completed" if i == 0 else "failed",
                     "metrics": {"antigen_binder_pair_iptm_mean": .98} if i == 0 else None,
                     "quality_pass": i == 0})
    for i in range(4):
        rows.append({"operation": "diffusion_cdr_generation",
                     "parameters": {"sampling_steps": 500, "temperature": .2},
                     "status": "completed",
                     "metrics": {"antigen_binder_pair_iptm_mean": .65},
                     "quality_pass": True})
    advice = batch_advice(rows)
    assert advice["suggestion"]["sampling_steps"] == 500
    assert advice["automatic_execution"] is False
    assert advice["summaries"][0]["quality_yield"] == .25
    assert batch_advice(rows[:1])["suggestion"] is None


def test_anchor_uses_original_antigen_not_predicted_antigen():
    antigen = np.array([[0, 0, 0], [4, 0, 0], [0, 4, 0], [0, 0, 4]], float)
    binder = np.array([[0, 0, 7], [4, 0, 7]], float)
    self_score = anchored_interface_proxy(antigen, binder, antigen, binder)
    assert self_score["antigen_ca_rmsd_angstrom"] < 1e-6
    assert self_score["source_epitope_contact_recall"] == 1
    drifted = antigen.copy()
    drifted[3] += [0, 0, 8]
    drift = anchored_interface_proxy(antigen, binder, drifted, binder)
    assert drift["antigen_ca_rmsd_angstrom"] > 1
    decoy = anchored_interface_proxy(antigen, binder, antigen, binder + [0, 0, 30])
    assert decoy["source_epitope_contact_recall"] == 0


def test_full_budget_curve_retains_failures():
    slots = [{"slot": i, "status": "failed", "metrics": None} for i in range(1, 41)]
    slots[2] = {"slot": 3, "status": "completed",
                "metrics": {"antigen_binder_pair_iptm_mean": .7}}
    value = paired_best_curve(slots, quality_gate=lambda row: row["slot"] == 3)
    assert value["qualified"] == 1
    assert math.isclose(value["A40"], .7 * 38 / 40)
    try:
        paired_best_curve(slots[:-1], quality_gate=lambda row: True)
    except ValueError:
        pass
    else:
        raise AssertionError("missing fixed slot must fail")


def test_original_antigen_gate_is_shared_and_fails_closed():
    base = {"sequence_binding_verified": True, "has_clash": False,
            "binder_plddt_0_100": 90.0, "antigen_binder_pair_iptm_mean": .8}
    accepted = {**base, "original_antigen_proxy": {
        "proxy_only": True, "ca_clash_against_original_antigen": False,
        "source_epitope_contact_recall": .9}}
    assert original_antigen_admission(accepted)[0]
    assert not original_antigen_admission(base)[0]
    accepted["original_antigen_proxy"]["source_epitope_contact_recall"] = .25
    assert not original_antigen_admission(accepted)[0]


def test_unavailable_laya_abstains_without_aborting_recall():
    class Unavailable:
        def judge(self, *args, **kwargs):
            raise TimeoutError("offline")

    memory = object.__new__(PanelMemoryH5)
    memory.laya = Unavailable()
    memory.target = "HER2"
    accepted, receipt = memory._review_uncertain(
        {"case_id": "old", "operation": "source_CDR_single_edit",
         "consumed_parent": "source", "content": "historical fact"},
        {"mode": "sequence_edit"}, "new-parent")
    assert accepted is False
    assert receipt == {"provider": None, "status": "failed", "error_type": "TimeoutError"}


if __name__ == "__main__":
    for name, value in sorted(globals().items()):
        if name.startswith("test_") and callable(value):
            value()
            print("PASS", name)
