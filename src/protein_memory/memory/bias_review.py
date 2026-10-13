"""Bounded semantic views; original evidence remains in the trajectory ledger.

Review each whole pair. Never truncate sequences to fit a classifier: it receives
sequence equality and parameter/outcome facts, while the generator gets full facts.
"""

import hashlib
import json


def packets(point, state):
    if point == "bias_episode_review":
        groups = {}
        for index, fact in enumerate(state["new_pairs"]):
            groups.setdefault(fact.get("pair_id") or f"unpaired-{index}", []).append(fact)
        result = []
        for pair, facts in groups.items():
            rows = []
            ids = {}
            for i, f in enumerate(facts):
                ident = f"e{i}"
                ids[ident] = f["evidence_id"]
                gate = f.get("original_antigen_admission") or {}
                rows.append(
                    {
                        "id": ident,
                        "label": f.get("label"),
                        "status": f["status"],
                        "failure_stage": f.get("failure_stage"),
                        "consumed": f.get("parameters_consumed"),
                        "temperature": f.get("temperature"),
                        "strength": f.get("strength"),
                        "positions": f.get("positions"),
                        "score": f.get("pair_iptm"),
                        "admitted": gate.get("admitted"),
                        "reason": gate.get("reason"),
                    }
                )
            seq = [f.get("binder_sequences") for f in facts]
            view = {
                "completed_total": state["completed"],
                "versions": state["existing_versions"],
                "outcomes": rows,
                "same_sequence": seq[0] == seq[1] if len(seq) == 2 and all(seq) else None,
                "note": "Paired proxy observations. No sequence change in one sample does not refute a probability bias.",
            }
            result.append((view, {"pair_id": pair, "evidence_ids": ids}))
        if not result:
            result = [
                ({"completed_total": state["completed"], "outcomes": [], "versions": state["existing_versions"]}, {})
            ]
    elif point in ("bias_candidate_trial", "bias_applicability"):
        base = {k: v for k, v in state.items() if k not in ("rationale", "expected_result", "contradiction")}
        chunks = []
        for name in ("rationale", "expected_result", "contradiction"):
            text = state.get(name, "")
            current = ""
            for char in text:
                if len((current + char).encode()) > 400:
                    chunks.append((name, current))
                    current = ""
                current += char
            if current:
                chunks.append((name, current))
        if len(chunks) > 16:
            raise ValueError("Candidate semantic review exceeds bounded chunk count")
        result = [
            ({**base, "claim_field": name, "claim": text, "part": i + 1, "parts": len(chunks)}, {})
            for i, (name, text) in enumerate(chunks)
        ] or [(base, {})]
    else:
        raise ValueError("Unregistered bias judgment point")
    for view, source in result:
        # A byte guard is only an early guard; server context_complete is mandatory.
        if len(json.dumps(view, ensure_ascii=False).encode()) > 2400:
            raise ValueError("Indivisible bias judgment packet exceeds budget")
        source["original_state_sha256"] = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return result


def combine(point, decisions):
    if not decisions:
        raise ValueError("Missing semantic judgments")
    if point == "bias_episode_review":
        return "review" if "review" in decisions else "hold" if all(x == "hold" for x in decisions) else "uncertain"
    return "reject" if "reject" in decisions else "allow" if all(x == "allow" for x in decisions) else "uncertain"
