"""Adaptive offline Dream: proposal -> frozen replay -> feedback -> revision.

An actual Agent supplies responses; this controller never fabricates hypotheses.
The development set is reusable training evidence. A separate audit must happen
only after this controller reaches ready_audit and provisional rules are frozen.
"""
from __future__ import annotations

import copy
import json

from .two_path_distillation import make_requests, replay_skill, validate_skill


def start_loop(*, max_rounds=3):
    if max_rounds is not None and (type(max_rounds) is not int or max_rounds < 2):
        raise ValueError("Iterative Dream needs at least two rounds")
    return dict(schema="iterative-dream-v1", max_rounds=max_rounds, round=0,
                status="awaiting_agent", proposals=[], history=[], active_ids=[])


def resume_loop(state):
    """Resume a parked loop; the caller is responsible for admitting new evidence."""
    if state["status"] != "waiting_for_evidence":
        raise ValueError("Only a loop waiting_for_evidence may resume")
    return dict(copy.deepcopy(state), status="awaiting_agent")


def _check_split(discovery, validation, *, discovery_rounds=(1, 2, 3), validation_rounds=(4,)):
    if any(r["split"] != "training" or (discovery_rounds is not None and r["round"] not in discovery_rounds) for r in discovery):
        raise ValueError("Discovery requires training rounds 1–3 by default, or explicit allowed discovery rounds")
    if any(r["split"] != "training" or (validation_rounds is not None and r["round"] not in validation_rounds) for r in validation):
        raise ValueError("Development validation requires training round 4 by default, or explicit allowed validation rounds")
    ids = [r["id"] for r in [*discovery, *validation]]
    if len(ids) != len(set(ids)):
        raise ValueError("Discovery and validation IDs must be disjoint and unique")


def executable_key(skill):
    # Budget two is the declared primary comparison. Reversing the same pair
    # or renaming a rule is not a new primary hypothesis.
    conditions = {(c["field"], c["op"], c["value"].as_integer_ratio()) for c in skill["conditions"]}
    return json.dumps(dict(targets=sorted(skill["targets"]),
        conditions=sorted(conditions),
        actions=sorted(skill["action_order"][:2])), sort_keys=True)


def loop_request(state, discovery, validation, clustering, catalog, *, discovery_rounds=(1, 2, 3), validation_rounds=(4,)):
    _check_split(discovery, validation, discovery_rounds=discovery_rounds, validation_rounds=validation_rounds)
    if state["status"] != "awaiting_agent":
        raise ValueError("Dream loop is finished")
    base = make_requests(discovery, clustering, catalog, discovery_rounds=discovery_rounds)["dream"]
    if state["round"]:
        extra = copy.deepcopy(validation)
        for row in extra:
            for key in ("interface", "source_path", "source_receipt"):
                row.pop(key, None)
            for a in row["actions"]:
                a.pop("source_receipts", None)
        base["trajectories"].extend(extra)
    for row in base["trajectories"]:
        row.pop("source_receipt", None)
    base.update(schema="iterative-dream-request-v1", iteration=state["round"]+1,
        max_rounds=state["max_rounds"], history=copy.deepcopy(state["history"]),
        proposals=copy.deepcopy(state["proposals"]), active_ids=list(state["active_ids"]),
        response_schema=dict(skills=["new skill object using contract"], reflection="explain what feedback changed",
                             retire_ids=["earlier active IDs to abandon"], stop=False),
        task="Read all available trajectories and accumulated feedback. Propose new falsifiable hypotheses, "
             "or revise/abandon old ones with explicit reasoning. Supply at most six new skills. "
             "Retain prior active skills by not retiring them; do not resubmit them. New IDs and distinct "
             "target/conditions/top-two sets are required. No arbitrary code. Primary comparison is "
             "budget2 vs fixed a1,a9. Mechanistic claims remain tentative. Natural-language scope must "
             "exactly match executable predicates. Empty proposals are allowed on exhaustion; explicit "
             "stop is allowed after at least two rounds. You never get round5 audit outcomes.")
    base["contract"]["backtest"] = "Adaptive training round4 development validation, then frozen round5 reused-data audit"
    base["contract"]["id_guidance"] = "Use dream-prefixed unique IDs, distinct from consolidation and all prior proposals"
    base["contract"]["legal_evidence_ids"] = sorted({f'{r["id"]}:{a["action_id"]}'
                                                  for r in base["trajectories"] for a in r["actions"]})
    base["instructions"] += (" The round4 records supplied after feedback are allowed adaptive training "
                             "evidence. Never read other files or source panels. Only supplied requests "
                             "and earlier feedback belong to your discovery context. Write Chinese text.")
    if state["max_rounds"] is None:
        base["task"] = base["task"].replace(
            "stop is allowed after at least two rounds. You never get round5 audit outcomes.",
            "stop is allowed on any iteration when evidence is exhausted. There is no total round limit. "
            "Explicit stop parks this lane waiting_for_evidence until the scheduler admits new training evidence; "
            "it never triggers final audit. You never get reserved audit outcomes.")
        base["contract"]["backtest"] = "Adaptive registered training development replay only; no automatic final audit"
    if discovery_rounds is None or validation_rounds != (4,):
        base["instructions"] = base["instructions"].replace("The round4 records", "The development records")
    return base


def validate_proposal(state, response, discovery, validation, *, discovery_rounds=(1, 2, 3), validation_rounds=(4,)):
    """Validate an Agent submission using only evidence already revealed to it."""
    _check_split(discovery, validation, discovery_rounds=discovery_rounds, validation_rounds=validation_rounds)
    if state["status"] != "awaiting_agent":
        raise ValueError("Dream loop is finished")
    if set(response) != {"skills", "reflection", "retire_ids", "stop"}:
        raise ValueError("Iterative response schema differs")
    if (not isinstance(response["skills"], list) or len(response["skills"]) > 6
            or not isinstance(response["reflection"], str) or not response["reflection"].strip()
            or type(response["stop"]) is not bool):
        raise ValueError("Invalid proposals, reflection or stop flag")
    retires = response["retire_ids"]
    if (not isinstance(retires, list) or any(not isinstance(x, str) for x in retires)
            or len(retires) != len(set(retires)) or not set(retires) <= set(state["active_ids"])):
        raise ValueError("Retire IDs must refer to distinct earlier active proposals")
    iteration = state["round"] + 1
    if response["stop"] and iteration < 2 and state["max_rounds"] is not None:
        raise ValueError("Run at least two actual Agent rounds before stopping")
    evidence = discovery if state["round"] == 0 else [*discovery, *validation]
    identities = {p["skill"]["id"] for p in state["proposals"]}
    keys = {executable_key(p["skill"]) for p in state["proposals"]}
    skills = []
    for raw in response["skills"]:
        validate_skill(raw, evidence)
        if raw["id"] in identities:
            raise ValueError("Duplicate proposal ID")
        key = executable_key(raw)
        if key in keys:
            raise ValueError("Duplicate executable budget2 rule; retain prior ID instead")
        identities.add(raw["id"])
        keys.add(key)
        skills.append(dict(copy.deepcopy(raw), path="agent_trajectory_dream", iteration=iteration,
                           status="candidate_generated"))
    return skills


def advance_loop(state, response, discovery, validation, clustering, *, discovery_rounds=(1, 2, 3), validation_rounds=(4,)):
    skills = validate_proposal(state, response, discovery, validation,
                               discovery_rounds=discovery_rounds, validation_rounds=validation_rounds)
    iteration = state["round"] + 1
    retires = response["retire_ids"]
    results = [replay_skill(s, validation, discovery, clustering, replay_rounds=validation_rounds) for s in skills]
    feedback = dict(iteration=iteration, reflection=response["reflection"], results=results,
                    retired_ids=list(retires), requested_stop=response["stop"],
                    evaluation_scope="adaptive_development_round4", independent_validation=False)
    if validation_rounds != (4,):
        feedback["evaluation_scope"] = "adaptive_development_registered_training"
    value = copy.deepcopy(state)
    value["round"] = iteration
    value["history"].append(feedback)
    value["proposals"].extend(dict(skill=s, development=r, iteration=iteration) for s, r in zip(skills, results))
    value["active_ids"] = [i for i in state["active_ids"] if i not in retires] + [s["id"] for s in skills]
    if state["max_rounds"] is None:
        if response["stop"]:
            value["status"] = "waiting_for_evidence"
    elif response["stop"] or iteration >= state["max_rounds"]:
        value["status"] = "ready_audit"
    return value, feedback


def final_skills(state):
    if state["status"] != "ready_audit":
        raise ValueError("Dream loop is not finished")
    return [dict(p["skill"], status="provisional_development_supported") for p in state["proposals"]
            if p["skill"]["id"] in state["active_ids"]
            and p["development"]["status"] == "backtest_positive_descriptive"]
