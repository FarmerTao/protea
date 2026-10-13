"""Closed-world replay of evaluated protein search trees; no live actions/Fold.

Only a revealed parent's archived proposals may be evaluated. Policies never
receive unrevealed losses. Results are conditional on the recorded proposal tree,
not unbiased off-policy estimates of an unconstrained generative agent.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Node:
    id: str
    parent: str | None
    loss: float
    order: int


POLICIES = ("recorded_order", "best_parent", "least_tried_parent")


def validate(nodes):
    nodes = tuple(nodes)
    by = {n.id: n for n in nodes}
    if not nodes or len(by) != len(nodes):
        raise ValueError("empty or duplicate nodes")
    if any(not math.isfinite(n.loss) for n in nodes):
        raise ValueError("nonfinite loss")
    roots = [n for n in nodes if n.parent is None]
    if len(roots) != 1:
        raise ValueError("exactly one root required")
    for n in nodes:
        if n.parent is not None and (n.parent not in by or by[n.parent].order >= n.order):
            raise ValueError("missing parent or noncausal/cyclic edge")
    if len({n.order for n in nodes}) != len(nodes):
        raise ValueError("duplicate proposal order")
    return by, roots[0]


def choose(policy, offers, observed, tried):
    """Offers contain id/parent/order ONLY, observed contains revealed losses."""
    if policy == "recorded_order":
        key = lambda x: (x["order"], x["id"])
    elif policy == "best_parent":
        key = lambda x: (observed[x["parent"]], x["order"], x["id"])
    elif policy == "least_tried_parent":
        key = lambda x: (tried.get(x["parent"], 0), x["order"], x["id"])
    else:
        raise ValueError("unknown policy")
    return min(offers, key=key)["id"]


def replay(nodes, policy, budget):
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise ValueError("positive integer budget required")
    if policy not in POLICIES:
        raise ValueError("unknown policy")
    by, root = validate(nodes)
    observed = {root.id: root.loss}
    tried = {}
    curve = []
    for step in range(1, budget + 1):
        offers = [{"id": n.id, "parent": n.parent, "order": n.order}
                  for n in by.values() if n.id not in observed and n.parent in observed]
        if not offers:
            break
        selected = choose(policy, offers, dict(observed), dict(tried))
        node = by[selected]
        # Archived result is revealed and charged only after policy selection.
        observed[selected] = node.loss
        tried[node.parent] = tried.get(node.parent, 0) + 1
        curve.append({"step": step, "candidate_id": selected, "parent_id": node.parent,
                      "loss": node.loss, "best_so_far": min(observed.values()),
                      "available_parent_count": len({x["parent"] for x in offers}),
                      "available_archived_children": len(offers)})
    complete = len(curve) == budget
    return {"policy": policy, "budget": budget, "evaluations_revealed": len(curve),
            "initial_evaluations": 1, "complete_budget": complete,
            "mean_best_so_far": sum(r["best_so_far"] for r in curve) / budget if complete else None,
            "best": min(observed.values()), "curve": curve,
            "scope": "archived_proposal_tree_only", "new_fold_calls": 0}


def select_and_validate(training, held_out, budget):
    """Select on training task IDs only; report held-out without reselection.

Caller must freeze task/lineage split beforehand. Different IDs alone do not
prove independence: this function does not certify dataset provenance.
"""
    if not training or not held_out or set(training) & set(held_out):
        raise ValueError("nonempty disjoint task splits required")
    scores = {}
    for policy in POLICIES:
        runs = [replay(nodes, policy, budget) for nodes in training.values()]
        if any(not r["complete_budget"] for r in runs):
            raise ValueError("incomplete training support; do not discard or fill")
        scores[policy] = sum(r["mean_best_so_far"] for r in runs) / len(runs)
    selected = min(POLICIES, key=lambda p: (scores[p], POLICIES.index(p)))
    return {"selected_policy": selected, "training_scores": scores,
            "held_out": {task: {p: replay(nodes, p, budget)
                                for p in ("recorded_order", selected)}
                         for task, nodes in held_out.items()},
            "warning": "Same objective scale required; live benefit remains untested."}
