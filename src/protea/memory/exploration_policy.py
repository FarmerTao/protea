"""Prefix-only exploration policies, shared by live callers and recorded replay.

Inspired by Dream-RSI's shared decision interface, independently implemented.
No generated code, model calls, hidden outcomes, or evaluator access.
"""

import math
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ExplorationPolicy:
    rule: str = "first"
    explore_every: int = 0

    def __post_init__(self):
        if self.rule not in {"first", "greedy", "deep", "shallow"}:
            raise ValueError("Unknown parent selection rule")
        if type(self.explore_every) is not int or self.explore_every < 0:
            raise ValueError("explore_every must be a nonnegative integer")

    @property
    def id(self):
        return f"{self.rule}-explore-{self.explore_every}"

    def to_dict(self):
        return asdict(self)

    def decide(self, view):
        """Live adapters supply only observed records and currently legal parents.

        Caller owns generation, budget enforcement and recording. One decision
        allocates one evaluation to one parent; it does not choose a new sequence.
        """
        options = view["available_parents"]
        observed = view["observed"]
        if view["direction"] not in {"lower", "higher"}:
            raise ValueError("Explicit score direction required")
        if type(view["remaining_budget"]) is not int or view["remaining_budget"] < 0:
            raise ValueError("remaining_budget must be a nonnegative integer")
        if not options or view["remaining_budget"] == 0:
            return dict(action="stop", parent_id=None, reason="No legal budgeted continuation")
        nodes = {n["id"]: n for n in observed}
        if len(nodes) != len(observed) or len(set(options)) != len(options) or any(p not in nodes for p in options):
            raise ValueError("Unique observed identities and revealed legal parents required")
        depths, children = {}, dict.fromkeys(nodes, 0)
        for node in observed:
            parent = node.get("parent_id")
            if parent is None:
                depths[node["id"]] = 0
            elif parent not in depths:
                raise ValueError("Observed parents must precede their children")
            else:
                depths[node["id"]] = depths[parent] + 1
                children[parent] += 1
        if any(
            n["utility"] is not None and (type(n["utility"]) not in (int, float) or not math.isfinite(n["utility"]))
            for n in observed
        ):
            raise ValueError("Observed utilities must be finite or unavailable")
        step = len(observed) - 1
        if self.explore_every and (step + 1) % self.explore_every == 0:
            parent = min(options, key=lambda p: children[p])
        elif self.rule == "greedy":
            sign = 1 if view["direction"] == "lower" else -1
            parent = min(
                options, key=lambda p: float("inf") if nodes[p]["utility"] is None else sign * nodes[p]["utility"]
            )
        elif self.rule in {"deep", "shallow"}:
            sign = -1 if self.rule == "deep" else 1
            parent = min(options, key=lambda p: sign * depths[p])
        else:
            parent = options[0]
        return dict(action="continue", parent_id=parent, reason=f"Prefix-only policy {self.id}")

    def __call__(self, skills, view):
        """Existing replay callback contract; prose skills do not alter this policy."""
        return self.decide(view)


def policy_grid():
    return [ExplorationPolicy(rule, period) for rule in ("first", "greedy", "deep", "shallow") for period in (0, 3, 5)]
