"""One offline local-Laya revision proposal, isolated from active design workers.

This selects keep/revise/withdraw among authored operations. It never publishes
memory, predicts unseen protein losses, or evaluates a protein.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path

from protein_memory.judgment import LayaJudgment


class RecordedLaya(LayaJudgment):
    def _request(self, payload):
        raw = super()._request(payload)
        self.raw_response = raw
        if raw.get("context_complete") is not True:
            raise ValueError("Incomplete local judgment context")
        return raw


def prepare(card, audit):
    content = card["content"]
    if hashlib.sha256(content.encode()).hexdigest() != card.get("content_sha256"):
        raise ValueError("Current card hash mismatch")
    if audit.get("card_sha256") != card["content_sha256"] or audit.get("card_manifest_hash_matches") is not True:
        raise ValueError("Loss evidence belongs to a different or unverified card")
    if len(content.split()) > 80:
        raise ValueError("Expected the pre-registered short card")
    if audit.get("status") != "completed" or not audit.get("identity_scope_verified"):
        raise ValueError("Wait for a completed, scope-verified diagnostic")
    if (
        not audit.get("all_jobs_real")
        or not audit.get("budget_ok")
        or audit.get("B_records_in_baseline_history")
        or audit.get("B_records_in_production_memory") != 0
    ):
        raise ValueError("Unverified folds or branch leakage")
    if not audit.get("structures") or not all(row.get("ledger_hash_matches") for row in audit["structures"]):
        raise ValueError("Unverified structure evidence")
    pairs = audit.get("pairs", [])
    if sorted(row.get("prefix") for row in pairs) != [3, 6]:
        raise ValueError("Both pre-registered diagnostic prefixes are required")
    measured = []
    for pair in pairs:
        required = (
            "A1_A2_inputs_identical",
            "card_present_B",
            "card_absent_A1_A2",
            "card_hash_matches",
            "provider_models_match",
        )
        if not all(pair.get(key) for key in required):
            raise ValueError("Treatment/control input evidence incomplete")
        if not all(
            pair.get("provider_inputs", {}).get(arm, {}).get("status") == "matched" for arm in ("A1", "A2", "B")
        ):
            raise ValueError("Actual provider delivery not verified")
        arms = pair["arms"]
        if not arms.get("A2", {}).get("A2_has_no_fold"):
            raise ValueError("A2 must remain an unevaluated sampling control")
        if any(
            arms.get(arm, {}).get("failed") or not arms.get(arm, {}).get("single_substitution")
            for arm in ("A1", "A2", "B")
        ):
            raise ValueError("Invalid paired actions remain failures, not revision evidence")
        a, b = arms["A1"].get("loss"), arms["B"].get("loss")
        if not all(type(value) in (int, float) and math.isfinite(value) for value in (a, b)):
            raise ValueError("Only measured finite pair losses are accepted")
        measured.append(
            {
                "prefix": pair["prefix"],
                "loss_A1": a,
                "loss_B": b,
                "B_minus_A1": b - a,
                "AA_action_disagreement": pair.get("A1_A2_disagreement"),
                "AB_action_disagreement": pair.get("A1_B_disagreement"),
            }
        )
    values = ", ".join(f"{row['B_minus_A1']:+.5f}" for row in measured)
    revision = (
        content
        + f" Paired tests of this note versus baseline gave loss differences {values} (negative favors the note). These two tests do not establish benefit on another parent or faster ten-step convergence."
    )
    state = {
        "objective": "lower measured fold loss",
        "current_card": content,
        "paired_tests": measured,
        "candidate_revision": revision,
        "limits": "Two sampled pairs; A/A differences reflect sampling. No unseen scores or causal proof. Choose a reversible offline candidate only.",
    }
    questions = {
        "operation": {
            "type": "choice",
            "instructions": "Choose from measured losses only; preserve negative results. No minimum success count or confidence threshold. This is a candidate for a new independent experiment, not publication.",
            "criteria": {
                "keep": "Keep current note; available loss evidence does not justify changing it.",
                "revise": "Append the measured outcomes and uncertainty using the exact supplied revision.",
                "withdraw": "Propose withholding this note; its measured loss outcomes do not support reuse.",
            },
        }
    }
    return state, questions, revision


def propose(card, audit, judge):
    state, questions, revision = prepare(card, audit)
    result = judge.judge("offline_card_revision_v1", state, questions)
    operation = (
        result.get("answers", {}).get("operation", {}).get("choice") if result.get("provider") == "laya" else None
    )
    if operation not in {"keep", "revise", "withdraw"}:
        operation = "hold"
    proposed = None
    if operation in {"keep", "revise"}:
        content = card["content"] if operation == "keep" else revision
        proposed = {
            "id": card["id"] + "-offline-" + operation,
            "content": content,
            "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
            "previous_card_sha256": card["content_sha256"],
            "status": "candidate_not_published",
            "selection_method": "local Laya choice among authored operations, not free-text generation",
            "no_effectiveness_claim": True,
        }
    return {
        "operation": operation,
        "judgment": result,
        "proposed_card": proposed,
        "source_task": audit.get("task_id"),
        "current_card_sha256": card["content_sha256"],
        "new_fold_calls": 0,
        "publication": False,
        "meaning": "hold leaves current policy unchanged; withdraw proposes no-card treatment only in a later independent experiment",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--card", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    card, audit = json.loads(args.card.read_text()), json.loads(args.audit.read_text())
    state, questions, _ = prepare(card, audit)
    # Reserve before calling: a repeated invocation cannot silently draw again.
    args.out.mkdir(parents=True, exist_ok=False)
    judge = RecordedLaya()
    request = {"model": judge.model, "state": state, "questions": questions}
    (args.out / "request.json").write_text(json.dumps(request, indent=2) + "\n")
    result = propose(card, audit, judge)
    result["source_files_sha256"] = {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (args.card, args.audit)
    }
    (args.out / "decision.json").write_text(json.dumps(result, indent=2) + "\n")
    (args.out / "raw_response.json").write_text(json.dumps(getattr(judge, "raw_response", None), indent=2) + "\n")
    if result["proposed_card"] is not None:
        (args.out / "proposed_card.json").write_text(json.dumps(result["proposed_card"], indent=2) + "\n")
    print(json.dumps({"operation": result["operation"], "publication": False, "new_folds": 0}))


if __name__ == "__main__":
    main()
