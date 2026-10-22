"""Equal-budget feedback policies over evaluator-private immutable action tables.

This is executable-policy evaluation, not an LLM-agent simulation. Unit-test
fixtures are synthetic and must never be written as scientific result files.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.discovery"


import copy
import itertools
import math

from .common import digest
from protein_memory.memory.falsifiable import validate_query

ARMS = ("base", "p", "d", "pd")


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def mean(values):
    return sum(values) / len(values) if values else None


def selected_summary(observations):
    known = [row["utility"] for row in observations if row["status"] == "measured"]
    complete = len(known) == len(observations)
    observed = max(known) if known else None
    return dict(best_selected_utility=observed if complete else None,
                observed_best_selected_utility=observed, selected_prefix_complete=complete,
                selected_action_count=len(observations), selected_measured_count=len(known))


def observation(value, *, action, group, context_id):
    if not isinstance(value, dict):
        raise ValueError("Evaluator observation must be an object")
    required = dict(origin="evaluator", text_kind="observed", action_id=action,
                    group=group, context_id=context_id)
    if any(value.get(key) != expected for key, expected in required.items()):
        raise ValueError("Evaluator observation identity/provenance differs")
    if value.get("tier") not in {"predicted", "scored", "assayed"}:
        raise ValueError("Evidence tier required")
    h = value.get("receipt_sha256")
    if not isinstance(h, str) or len(h) != 64 or any(c not in "0123456789abcdef" for c in h):
        raise ValueError("Trusted receipt hash required")
    if value.get("status") == "measured":
        if not finite(value.get("utility")) or not 0 <= value["utility"] <= 1:
            raise ValueError("Measured utility outside [0,1]")
    elif value.get("status") == "missing":
        if value.get("utility") is not None:
            raise ValueError("Missing utility cannot be filled")
    else:
        raise ValueError("Unknown observation status")
    return copy.deepcopy(value)


def validate_advice(value, actions):
    if not isinstance(value, dict) or value.get("decision") not in {"use", "abstain"}:
        raise ValueError("Explicit advice decision required")
    out = copy.deepcopy(value)
    predictions = out.get("predictions", {})
    if value["decision"] == "use":
        if not set(predictions) <= set(actions):
            raise ValueError("Advice contains unknown catalog actions")
        if any(not finite(p) or not -1 <= p <= 1 for p in predictions.values()):
            raise ValueError("Advice gains outside [-1,1]")
        if set(predictions) != set(actions):
            out.update(decision="abstain", predictions={}, ranked_actions=[],
                       rejected_prediction_count=len(predictions),
                       reasons=[*out.get("reasons", []), "incomplete_catalog_prediction"])
    elif predictions:
        raise ValueError("Abstained advice cannot expose predictions")
    return out


def action_distance(left, right):
    """Declared mixed action distance; only catalog descriptors are used."""
    return ((left["temperature"] - right["temperature"]) ** 2 / .2 ** 2
            + (left["strength"] - right["strength"]) ** 2
            + float(left["site_scope"] != right["site_scope"])
            + float(left["mode"] != right["mode"])) / 4


def action_order(catalog):
    first = [a for a in ("a1", "a9") if a in catalog]
    return first + sorted(set(catalog) - set(first))


def selected_advice(arm, step, advice):
    p, d = advice["p"], advice["d"]
    if arm == "base":
        return dict(decision="abstain", predictions={}, reasons=["base_no_memory"]), []
    if arm in {"p", "d"}:
        return advice[arm], [arm] if advice[arm]["decision"] == "use" else []
    preferred, fallback = (d, p) if step in {2, 6} else (p, d)
    name, other = ("d", "p") if step in {2, 6} else ("p", "d")
    if preferred["decision"] == "use":
        return preferred, [name]
    if fallback["decision"] == "use":
        return fallback, [other]
    return dict(decision="abstain", predictions={}, reasons=["both_lanes_abstained"]), []


def choose(view, catalog):
    """Common residual-kernel controller: input contains only own feedback."""
    remaining = view["remaining_actions"]
    advice = view["advice"]
    prior = advice.get("predictions", {}) if advice["decision"] == "use" else {}
    reference = view["reference_utility"]
    estimates, scores, novelty = {}, {}, {}
    for action in remaining:
        base = prior.get(action, 0.)
        residuals = []
        weights = []
        for item in view["feedback"]:
            if item["status"] != "measured":
                continue
            dist = action_distance(catalog[action], catalog[item["action_id"]])
            weight = math.exp(-2 * dist)
            # Evaluate prior at the observed action under THIS same fixed lane.
            residuals.append(weight * (item["utility"] - reference - prior.get(item["action_id"], 0.)))
            weights.append(weight)
        correction = sum(residuals) / (1 + sum(weights))
        estimate = min(1., max(0., reference + base + correction))
        distance = min((action_distance(catalog[action], catalog[x["action_id"]])
                        for x in view["feedback"]), default=0.)
        estimates[action] = estimate
        novelty[action] = .025 * distance
        scores[action] = estimate + novelty[action]
    order = {a: i for i, a in enumerate(action_order(catalog))}
    selected = min(remaining, key=lambda a: (-scores[a], order[a]))
    return dict(action_id=selected, predicted_utility=estimates[selected],
                scores=scores, predictions=estimates, novelty_bonus=novelty)


def run_episode(query, catalog, advice, arm, measure, commit, *, steps=8):
    """Only the evaluator callback may access the selected action's result.

    `commit` must durably append (or raise). A missing result consumes its slot.
    No retry, refill, future table, other-arm feedback, or memory update occurs.
    """
    if arm not in ARMS or type(steps) is not int or not 1 <= steps <= min(8, len(catalog)):
        raise ValueError("Unknown arm or invalid fixed action budget")
    query = validate_query(query)
    reference = query["condition"].get("reference_utility")
    if not finite(reference) or not 0 <= reference <= 1:
        raise ValueError("Known measured reference required")
    advice = {lane: validate_advice(advice[lane], catalog) for lane in ("p", "d")}
    feedback, decisions, curve = [], [], []
    retained, retained_action = reference, "reference"
    commit(dict(event="episode_start", arm=arm, query_sha256=digest(query),
                advice_sha256=digest(advice), budget=steps, reference_utility=reference))
    for step in range(1, steps + 1):
        active, exposed = selected_advice(arm, step, advice)
        remaining = [a for a in action_order(catalog) if a not in {r["action_id"] for r in feedback}]
        view = dict(step=step, arm=arm, query=copy.deepcopy(query),
                    reference_utility=reference, remaining_actions=remaining,
                    feedback=copy.deepcopy(feedback), advice=copy.deepcopy(active))
        choice = choose(view, catalog)
        action = choice["action_id"]
        if action not in remaining:
            raise ValueError("Policy chose a duplicate or unknown action")
        ranked = active.get("ranked_actions", [])
        expected = next((a for a in ranked if a in remaining), None)
        decision = dict(event="decision", step=step, action_id=action,
                        view_sha256=digest(view), advice_sha256=digest(active),
                        exposed_lanes=exposed, memory_exposed=bool(exposed),
                        recommended_action=expected, recommendation_followed=(action == expected) if expected else None,
                        **{k: v for k, v in choice.items() if k != "action_id"})
        decision_id = commit(decision)  # Must succeed BEFORE evaluator access.
        result = observation(measure(action, step, decision_id), action=action,
                             group=query["group"], context_id=query["context_id"])
        commit(dict(event="measurement", step=step, decision_event_id=decision_id, observation=result))
        feedback.append(result)
        decisions.append(decision)
        if result["status"] == "measured" and result["utility"] > retained:
            retained, retained_action = result["utility"], action
        curve.append(dict(step=step, retained_utility=retained, retained_action=retained_action,
                          **selected_summary(feedback),
                          action_id=action, measured_utility=result["utility"],
                          squared_prediction_error=((choice["predicted_utility"] - result["utility"]) ** 2)
                          if result["status"] == "measured" else None))
    result = dict(schema="protein-memory-policy-episode-v2", policy_kind="deterministic_feedback_kernel",
                  arm=arm, query_sha256=digest(query), group=query["group"],
                  context_id=query["context_id"], catalog_action_ids=list(catalog),
                  logical_calls=len(feedback), provider_calls=0, status="complete",
                  missing_count=sum(x["status"] == "missing" for x in feedback),
                  reference_utility=reference, retained_utility=retained,
                  **selected_summary(feedback),
                  retained_action=retained_action, curve=curve, feedback=feedback,
                  decisions=decisions, advice=advice,
                  exposure_count=sum(d["memory_exposed"] for d in decisions),
                  agreement_n=sum(d["recommendation_followed"] is not None for d in decisions),
                  agreement_count=sum(d["recommendation_followed"] is True for d in decisions))
    commit(dict(event="episode_end", result_sha256=digest(result)))
    return result


def evaluate_episode(episode, table):
    """Post-episode scorer sees the full table. It never returns data to policy."""
    if set(table) != {"reference", *episode["catalog_action_ids"]}:
        raise ValueError("Post-episode table catalog differs")
    for action, row in table.items():
        observation(row, action=action, group=episode["group"], context_id=episode["context_id"])
    for observed in episode["feedback"]:
        if observed != table[observed["action_id"]]:
            raise ValueError("Scoring table differs from first immutable disclosed feedback")
    values = {a: row["utility"] for a, row in table.items() if a != "reference"}
    original = table["reference"]["utility"]
    if original != episode["reference_utility"]:
        raise ValueError("Evaluator reference changed")
    known = [v for v in values.values() if v is not None]
    complete = len(known) == len(values)
    oracle = max(known) if complete else None
    observed_oracle = max(known) if known else None
    retained_oracle = max(original, oracle) if complete else None
    retained_observed_oracle = max([original, *known])
    curve = []
    for i, item in enumerate(episode["curve"], 1):
        selected = selected_summary(episode["feedback"][:i])
        best = selected["best_selected_utility"]
        observed_best = selected["observed_best_selected_utility"]
        curve.append(dict(item, **{k:v for k,v in selected.items() if k not in item},
                          regret=oracle - best if oracle is not None and best is not None else None,
                          retained_incumbent_regret=retained_oracle - item["retained_utility"] if retained_oracle is not None else None,
                          observed_action_set_regret=observed_oracle - observed_best if observed_oracle is not None and observed_best is not None else None,
                          retained_incumbent_observed_set_regret=retained_observed_oracle - item["retained_utility"]))
        if any(item.get(k) != v for k,v in selected.items()):
            raise ValueError("Selected-action curve differs from immutable disclosed feedback")
    prior_errors = {}
    for lane, advice in episode["advice"].items():
        predictions = advice.get("predictions", {})
        pairs = [(predictions[a], values[a] - original) for a in predictions if values[a] is not None]
        errors = [(p - y) ** 2 for p, y in pairs]
        zero_errors = [y ** 2 for _, y in pairs]
        prior_errors[lane] = dict(n=len(pairs), mse=mean(errors),
                                 zero_gain_mse=mean(zero_errors),
                                 error_advantage=mean([b - e for b, e in zip(zero_errors, errors)]))
    calls_to_threshold, retained_thresholds = {}, {}
    for target in (.2, .3, .4, .5):
        reached = next((r["step"] for r in curve if r["best_selected_utility"] is not None and r["best_selected_utility"] >= target), None)
        unknown = reached is None and any(not r["selected_prefix_complete"] for r in curve)
        calls_to_threshold[str(target)] = dict(calls=reached, reached=None if unknown else reached is not None,
            status="missing_selected_measurement" if unknown else "reached" if reached is not None else "right_censored",
            right_censored_at=None if reached is not None or unknown else len(curve))
        retained_reached = 0 if original >= target else next((r["step"] for r in curve if r["retained_utility"] >= target), None)
        retained_thresholds[str(target)] = dict(calls=retained_reached, reached=retained_reached is not None,
                                               right_censored_at=None if retained_reached is not None else len(curve))
    return dict(oracle_utility=oracle, observed_oracle_utility=observed_oracle,
                retained_incumbent_oracle_utility=retained_oracle,
                retained_incumbent_observed_oracle_utility=retained_observed_oracle,
                oracle_complete=complete, curve=curve, prior_prediction_errors=prior_errors,
                metric="nine_action_oracle_minus_best_selected_action_reference_excluded",
                primary_endpoints={str(k):{name:curve[k-1][name] for name in
                    ("step","best_selected_utility","regret","selected_prefix_complete","selected_measured_count")}
                    for k in (1,2) if k<=len(curve)},
                calls_to_threshold=calls_to_threshold,retained_incumbent_calls_to_threshold=retained_thresholds)


def baseline_curves(table, catalog, *, steps=8):
    if type(steps) is not int or not 1 <= steps <= min(8, len(catalog)):
        raise ValueError("Baseline exceeds the fixed eight-step budget")
    original = table["reference"]["utility"]
    if not finite(original):
        return dict(status="missing_reference")
    values = {a: table[a]["utility"] for a in catalog}
    order = action_order(catalog)
    fixed = []
    incumbent = original
    selected=[]
    for step, action in enumerate(order[:steps], 1):
        if values[action] is not None:
            incumbent = max(incumbent, values[action])
        selected.append(table[action])
        fixed.append(dict(step=step, retained_utility=incumbent, action_id=action,**selected_summary(selected)))
    complete = all(v is not None for v in values.values())
    random = []
    for k in range(1, steps + 1):
        subsets = list(itertools.combinations(order, k))
        expected = mean([max(values[a] for a in combo) for combo in subsets]) if complete else None
        retained_expected = mean([max([original, *(values[a] for a in combo)]) for combo in subsets]) if complete else None
        random.append(dict(step=k, subsets=len(subsets), expected_best_selected_utility=expected,
                           expected_retained_utility=retained_expected))
    oracle = max(values.values()) if complete else None
    retained_oracle = max(original,oracle) if complete else None
    for item in fixed:
        item['regret']=oracle-item['best_selected_utility'] if oracle is not None and item['best_selected_utility'] is not None else None
        item['retained_incumbent_regret']=retained_oracle-item['retained_utility'] if retained_oracle is not None else None
    for item in random:
        item['expected_regret']=oracle-item['expected_best_selected_utility'] if oracle is not None else None
        item['expected_retained_incumbent_regret']=retained_oracle-item['expected_retained_utility'] if retained_oracle is not None else None
    return dict(status="complete" if complete else "incomplete_action_table", fixed_order=order,
                fixed_curve=fixed, random_without_replacement_curve=random,
                fixed_a1_a9_utility=fixed[1]["best_selected_utility"] if steps>=2 else None,
                exact_random_pair_utility=random[1]["expected_best_selected_utility"] if steps>=2 else None,
                retained_incumbent_fixed_a1_a9_utility=fixed[1]["retained_utility"] if steps>=2 else None,
                retained_incumbent_exact_random_pair_utility=random[1]["expected_retained_utility"] if steps>=2 else None,
                oracle_utility=oracle,retained_incumbent_oracle_utility=retained_oracle)
