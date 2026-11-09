"""Independent check of a Dream report before its Skills are published.

Re-derives every replay step from the stored tree instead of trusting the worker's
report: legal actions, the view the decision agent saw, revealed nodes, arithmetic,
terminal status and the selection. It deliberately does not call ``replay()``; it only
shares the record format (hash, view shape, normalization). It checks evidence and
arithmetic, not whether a Skill is good, and cannot prove recorded utilities are true.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import re
from pathlib import Path

from protea.storage.serialization import HASH_SCHEME

from .trajectory_dream import (
    REPLAY_LIMITATION,
    encoded,
    normalize_for_replay,
    replay_view,
    sha256,
    validate_skills,
    validate_tree,
)

MIN_LEAK_SEQUENCE = 8  # shorter validation sequences are too generic to flag as leaked
MAX_VIOLATIONS = 50


def close(a, b):
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def verify_replay(tree, report, skills, budget):
    """Violations for one replay report against the stored (un-normalized) tree."""
    bad = []

    def check(step, name, expected, actual, equal=None):
        if not (equal(expected, actual) if equal else expected == actual):
            bad.append(dict(trajectory_id=tree["id"], step=step, check=name, expected=expected, actual=actual))

    tree = normalize_for_replay(tree)
    try:
        validate_tree(tree, tree["scope"], tree["protocol"])
    except (ValueError, KeyError, TypeError) as exc:
        return [dict(trajectory_id=tree.get("id"), step=None, check="tree_valid", expected=True, actual=str(exc))]
    if report.get("hash_scheme") != HASH_SCHEME:
        return [
            dict(
                trajectory_id=tree["id"],
                step=None,
                check="hash_scheme",
                expected=HASH_SCHEME,
                actual=report.get("hash_scheme"),
            )
        ]
    check(None, "tree_sha256", sha256(tree), report.get("tree_sha256"))
    check(None, "trajectory_id", tree["id"], report.get("trajectory_id"))
    check(None, "direction", tree["direction"], report.get("direction"))
    check(None, "budget", budget, report.get("budget"))
    trace = report.get("trace")
    if not isinstance(trace, list) or len(trace) > budget:
        check(None, "trace_length", f"list of <= {budget}", None if not isinstance(trace, list) else len(trace))
        return bad

    pick = max if tree["direction"] == "higher" else min
    visible = [dict(id="root", observation=copy.deepcopy(tree["initial_observation"]), utility=tree["initial_utility"])]
    seen, best, cost = {"root"}, tree["initial_utility"], 0.0
    choice_points = failures = 0
    curve = []

    def legal():
        # Independent re-derivation: first unseen recorded child of each revealed parent.
        options = {}
        for node in tree["nodes"]:
            if node["id"] not in seen and node["parent_id"] in seen:
                options.setdefault(node["parent_id"], node)
        return options

    def view_hash(options, steps_taken):
        view = dict(
            observed=copy.deepcopy(visible),
            available_parents=list(options),
            remaining_budget=budget - steps_taken,
            direction=tree["direction"],
            limitation=REPLAY_LIMITATION,
        )
        return sha256(replay_view(skills, view))

    for i, step in enumerate(trace):
        options = legal()
        check(i, "legal_actions", list(options), step.get("available_parents"))
        # Proves the decision was made on the revealed prefix only (no future outcomes).
        check(i, "view_sha256", view_hash(options, i), step.get("view_sha256"))
        decision = step.get("decision")
        if (
            not isinstance(decision, dict)
            or decision.get("action") != "continue"
            or decision.get("parent_id") not in options
        ):
            check(i, "legal_decision", f"continue with one of {list(options)}", decision)
            return bad
        node = options[decision["parent_id"]]
        check(i, "revealed", node, step.get("revealed"))
        choice_points += len(options) > 1
        failures += node["status"] == "failed"
        cost += node["cost"]
        seen.add(node["id"])
        visible.append(copy.deepcopy(node))
        if node["utility"] is not None:
            best = pick(best, node["utility"])
        check(i, "best_so_far", best, step.get("best_so_far"), close)
        curve.append(best)

    status, options, terminal = report.get("status"), legal(), report.get("terminal")
    if status == "budget_exhausted":
        check(None, "budget_exhausted", budget, len(trace))
        check(None, "terminal", None, terminal)
    elif status == "history_exhausted":
        # replay() checks history before budget only while budget remains.
        check(None, "history_exhausted", [], list(options))
        check(None, "stopped_before_budget", True, len(trace) < budget)
        check(None, "terminal", None, terminal)
    elif status in ("stopped", "unsupported"):
        if not isinstance(terminal, dict):
            check(None, "terminal", "final decision record", terminal)
        else:
            check(None, "terminal_legal_actions", list(options), terminal.get("available_parents"))
            check(None, "terminal_view_sha256", view_hash(options, len(trace)), terminal.get("view_sha256"))
            decision = terminal.get("decision")
            is_stop = (
                isinstance(decision, dict)
                and set(decision) == {"action", "parent_id", "reason"}
                and decision["action"] == "stop"
                and decision["parent_id"] is None
            )
            is_legal = (
                isinstance(decision, dict)
                and set(decision) == {"action", "parent_id", "reason"}
                and isinstance(decision["reason"], str)
                and decision["action"] == "continue"
                and decision["parent_id"] in options
            )
            if status == "stopped":
                check(None, "stop_decision", True, is_stop)
            else:
                # 'unsupported' is only honest if the final decision really had no recorded support.
                check(None, "unsupported_decision_illegal", True, not is_stop and not is_legal)
                check(
                    None, "unsupported_error", True, isinstance(report.get("error"), str) and bool(report.get("error"))
                )
        check(None, "stopped_before_budget", True, len(trace) < budget)
    else:
        check(None, "status", "budget_exhausted|history_exhausted|stopped|unsupported", status)

    check(None, "calls", len(trace), report.get("calls"))
    check(None, "choice_points", choice_points, report.get("choice_points"))
    check(None, "failures", failures, report.get("failures"))
    check(None, "recorded_cost", cost, report.get("recorded_cost"), close)
    check(None, "final_best", best, report.get("final_best"), close)
    curve += [best] * (budget - len(curve))
    mean = None if status == "unsupported" else sum(curve) / budget
    check(None, "mean_best_so_far", mean, report.get("mean_best_so_far"), close)
    check(None, "new_fold_calls", 0, report.get("new_fold_calls"))
    check(None, "new_mpnn_calls", 0, report.get("new_mpnn_calls"))
    check(None, "online_benefit_established", False, report.get("online_benefit_established"))
    return bad


def _sequences(tree):
    out = {tree["initial_observation"].get("sequence")}
    out.update(n["observation"].get("sequence") for n in tree["nodes"])
    return {s for s in out if isinstance(s, str) and len(s) >= MIN_LEAK_SEQUENCE}


def verify_report(report, *, development, validation, incumbent, budget, replay_required=True, published_skills=None):
    """Check an improve() report against stored trees. Returns {'ok', 'violations', ...}.

    ``published_skills`` is what is about to be written; it must equal the selected set.
    """
    bad = []

    def fail(check, expected, actual, **where):
        bad.append(dict(where, check=check, expected=expected, actual=actual))

    dev_ids = [t["id"] for t in development]
    val_ids = [t["id"] for t in validation]
    trees = {t["id"]: t for t in development + validation}

    # Split hygiene: the propose step must have seen development only.
    if set(dev_ids) & set(val_ids):
        fail("split_disjoint", [], sorted(set(dev_ids) & set(val_ids)))
    dev_runs = {t.get("run_id") or t["id"].split("@")[0] for t in development}
    val_runs = {t.get("run_id") or t["id"].split("@")[0] for t in validation}
    if dev_runs & val_runs:
        fail("run_split_disjoint", [], sorted(dev_runs & val_runs))
    # The propose step must prove it saw development only; omission is not a pass.
    if not isinstance(report.get("proposal_tree_ids"), list) or sorted(report["proposal_tree_ids"]) != sorted(dev_ids):
        fail("proposal_saw_development_only", sorted(dev_ids), report.get("proposal_tree_ids"))

    candidates = report.get("candidates")
    if (
        not isinstance(candidates, list)
        or not candidates
        or not isinstance(candidates[0], dict)
        or candidates[0].get("id") != "incumbent"
        or candidates[0].get("skills") != incumbent
    ):
        fail(
            "incumbent_first",
            "incumbent with current skills",
            None if not isinstance(candidates, list) else candidates[:1],
        )
        return dict(ok=False, violations=bad[:MAX_VIOLATIONS], violation_count=len(bad))
    ids = [c.get("id") for c in candidates]
    if len(set(ids)) != len(ids):
        fail("candidate_ids_unique", "unique", ids)

    # Evidence may cite development nodes or carried-over incumbent evidence, never validation.
    refs = {t["id"] + ":" + n["id"] for t in development for n in t["nodes"]}
    refs.update(t["id"] + ":root" for t in development)
    refs.update(r for s in incumbent for r in s["evidence_ids"])
    for c in candidates[1:]:
        try:
            validate_skills(c.get("skills"), refs)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            fail("candidate_skills_valid", True, str(exc), candidate_id=c.get("id"))

    # Leakage: validation identities or sequences appearing in proposed Skill text.
    val_markers = set()
    for t in validation:
        val_markers.add(t["id"] + ":root")
        val_markers.update(t["id"] + ":" + n["id"] for n in t["nodes"])
    val_seqs = set().union(*[_sequences(t) for t in validation]) if validation else set()
    val_seqs -= set().union(*[_sequences(t) for t in development]) if development else set()
    inherited = encoded(incumbent)  # text carried over from the published set is not a new leak
    for c in candidates[1:]:
        text = encoded(c.get("skills"))
        hits = sorted(
            m
            for m in val_markers
            if re.search(re.escape(m) + r"(?![\w-])", text) and not re.search(re.escape(m) + r"(?![\w-])", inherited)
        )
        hits += sorted(s for s in val_seqs if s in text and s not in inherited)
        if hits:
            fail("validation_leak", [], hits, candidate_id=c.get("id"))

    selection = report.get("selection") or {}
    selected = report.get("selected") or {}
    chosen = selection.get("candidate_id")
    match = [c for c in candidates if c.get("id") == chosen]
    if len(match) != 1 or selected != match[0]:
        fail("selected_matches_candidate", chosen, selected.get("id"))
    if published_skills is not None and published_skills != selected.get("skills"):
        fail("published_equals_selected", selected.get("skills"), published_skills)
    for name in ("new_fold_calls", "new_mpnn_calls"):
        if report.get(name) != 0:
            fail(name, 0, report.get(name))
    if report.get("online_benefit_established") is not False:
        fail("online_benefit_established", False, report.get("online_benefit_established"))

    replays = report.get("replays")
    checked = 0
    if len(candidates) == 1:
        if report.get("validation") != "no_change" or replays != [] or chosen != "incumbent":
            fail(
                "no_change_consistent",
                "no_change/incumbent/no replays",
                [report.get("validation"), chosen, None if replays is None else len(replays)],
            )
    elif replay_required:
        label = "selection_validation" if validation else "retrospective_only"
        if report.get("validation") != label:
            fail("validation_label", label, report.get("validation"))
        expected = {(c["id"], "development", t) for c in candidates for t in dev_ids}
        expected |= {(c["id"], "validation", t) for c in candidates for t in val_ids}
        seen, eligible = set(), {c["id"] for c in candidates}
        skills_of = {c["id"]: c["skills"] for c in candidates}
        for r in replays if isinstance(replays, list) else []:
            key = (r.get("candidate_id"), r.get("split"), r.get("trajectory_id"))
            if key not in expected or key in seen:
                fail("replay_expected_once", "one report per candidate x tree", list(key))
                continue
            seen.add(key)
            want_split = "development" if key[2] in dev_ids else "validation"
            if key[1] != want_split:
                fail("replay_split", want_split, key[1], trajectory_id=key[2])
            bad.extend(dict(v, candidate_id=key[0]) for v in verify_replay(trees[key[2]], r, skills_of[key[0]], budget))
            checked += 1
            if r.get("status") == "unsupported":
                eligible.discard(key[0])
        if seen != expected:
            fail("replay_coverage", len(expected), len(seen), missing=sorted(map(list, expected - seen))[:10])
        eligible.add("incumbent")  # retaining existing text never depends on a replay win
        from .replay_evaluation import BASELINES, assess, baseline_replay

        baselines = report.get("baselines", [])
        expected_baselines = {
            (name, split, t)
            for name in (*BASELINES, "no_skill")
            for split, ids_ in [("development", dev_ids), ("validation", val_ids)]
            for t in ids_
        }
        baseline_seen = set()
        for r in baselines:
            key = (r.get("baseline"), r.get("split"), r.get("trajectory_id"))
            if key not in expected_baselines or key in baseline_seen:
                fail("baseline_coverage", "unique expected baseline", key)
                continue
            baseline_seen.add(key)
            bad.extend(verify_replay(trees[key[2]], r, [], budget))
            if key[0] != "no_skill":
                expected_baseline = baseline_replay(normalize_for_replay(trees[key[2]]), key[0], budget)
                if r.get("trace") != expected_baseline["trace"]:
                    fail("baseline_policy", key[0], "different recorded decisions")
        if baseline_seen != expected_baselines:
            fail("baseline_coverage", len(expected_baselines), len(baseline_seen))
        evaluation = assess(replays, baselines, validation, [c["id"] for c in candidates[1:]])
        if report.get("evaluation") != evaluation:
            fail("promotion_evaluation", evaluation, report.get("evaluation"))
        eligible &= {"incumbent"} | {k for k, v in evaluation.items() if v["status"] == "supported"}
        if chosen not in eligible:
            fail("selected_eligible", sorted(eligible), chosen)
    else:
        if report.get("validation") != "cross_trajectory_support" or replays != []:
            fail(
                "cluster_lane_consistent",
                "cross_trajectory_support, no replays",
                [report.get("validation"), None if replays is None else len(replays)],
            )

    return dict(
        ok=not bad,
        violations=bad[:MAX_VIOLATIONS],
        violation_count=len(bad),
        replays_checked=checked,
        verifier="replay-verifier-v1",
    )


def main():
    """Re-check a DreamQueue job folder (input.json, incumbent.json, replay.json)."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("job_dir", type=Path)
    parser.add_argument("--cluster", action="store_true", help="cluster lane: no per-tree replay")
    args = parser.parse_args()
    payload = json.loads((args.job_dir / "input.json").read_text())
    incumbent = json.loads((args.job_dir / "incumbent.json").read_text())
    report = json.loads((args.job_dir / "replay.json").read_text())
    result = verify_report(
        report,
        development=payload["development"],
        validation=payload["validation"],
        incumbent=incumbent,
        budget=payload["budget"],
        replay_required=not args.cluster,
    )
    print(encoded(result))
    raise SystemExit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
