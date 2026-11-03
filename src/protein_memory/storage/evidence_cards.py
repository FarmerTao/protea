"""Bounded, deterministic prompt projections. Never used as the search index."""

import math
import re
from collections import Counter

from .agent_case import read_case

MAX_CARD_CHARS = 1800


def brief(value, limit=160):
    if not isinstance(value, (str, int, float, bool)):
        return ""
    text = " ".join(str(value).split())
    # Structured payloads and long molecular strings are not summaries.
    if text.startswith(("{", "[", "```")):
        return "[structured detail omitted]"
    text = re.sub(r"\b[ACDEFGHIKLMNPQRSTVWY]{30,}\b", "[sequence omitted]", text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def obj(value):
    return value if isinstance(value, dict) else {}


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def action_text(value):
    if isinstance(value, str):
        return brief(value, 180)
    value = obj(value)
    return "; ".join(
        f"{key}={brief(value[key], 70)}" for key in ("kind", "tool", "name", "summary") if brief(value.get(key))
    )[:220]


def render_case_card(record):
    """Extract observed facts only; unknown schemas retain an explicit omission notice."""
    if record.get("case_kind") == "protein_design_family":
        from .design_family import family_card
        return family_card(record)
    case = read_case(record)
    data = case or record
    conditions = obj(obj(data.get("context")).get("conditions"))
    scope = "; ".join(
        f"{k}={brief(record.get(k) or conditions.get(k), 100) or 'unknown'}" for k in ("target", "protocol")
    )
    lines = [f"Case {brief(record.get('id'), 200) or 'unknown'}", f"Scope: {scope}"]
    goal = obj(data.get("goal"))
    summary = goal.get("summary") or goal.get("description") or data.get("description") or data.get("title")
    if summary:
        lines.append("Context: " + brief(summary, 180))
    actions = data.get("actions") or data.get("steps") or []
    action = action_text(data.get("action"))
    if not action and isinstance(actions, list) and actions:
        names = [action_text(obj(a).get("action") or a) or "unexpanded step" for a in actions[:2]]
        action = f"{len(actions)} steps; " + " / ".join(names)
    lines.append("Action: " + (brief(action, 230) or "not explicitly recorded"))
    parent, child = record.get("parent_sequence"), record.get("child_sequence")
    joint = False
    if isinstance(parent, str) and isinstance(child, str) and parent and child:
        if len(parent) == len(child):
            changes = [f"{a}{i}{b}" for i, (a, b) in enumerate(zip(parent, child), 1) if a != b]
            joint = len(changes) > 1
            detail = ", ".join(changes[:10]) or "no sequence change"
            if len(changes) > 10:
                detail += f"; +{len(changes) - 10} omitted"
            lines.append("Observed edits (1-based sequence positions): " + detail)
        else:
            lines.append(f"Observed length: {len(parent)} -> {len(child)}; alignment not inferred")
    legacy = record.get("case_kind") == "protein_design" and isinstance(record.get("outcome"), dict)
    result = obj(data.get("result"))
    ev = obj(record.get("outcome")) if legacy else obj(data.get("evaluation") or result.get("evaluation"))
    score = ev.get("objective" if legacy else "score")
    base = ev.get("parent_objective" if legacy else "baseline_score")
    metric = brief(ev.get("objective_key" if legacy else "metric"), 50) or "unnamed score"
    direction = ev.get("direction")
    protocol = ev.get("protocol") or record.get("protocol")
    baseline_protocol = ev.get("baseline_protocol")
    mismatch = baseline_protocol is not None and protocol != baseline_protocol
    comparable = not mismatch and (
        legacy or ev.get("comparable") is True or (bool(protocol) and baseline_protocol == protocol)
    )
    if number(score):
        scoreline = f"Score: {metric}={score:.6g}; direction={brief(direction, 20) or 'unknown'}"
        if number(base) and comparable:
            delta = score - base
            scoreline = f"Score: {metric} {base:.6g} -> {score:.6g}; delta={delta:+.6g}; direction={brief(direction, 20) or 'unknown'}"
            if direction in ("lower", "higher"):
                improved = delta < 0 if direction == "lower" else delta > 0
                scoreline += "; " + ("unchanged" if delta == 0 else "improved" if improved else "worsened")
        elif number(base):
            scoreline += f"; baseline={base:.6g}; delta withheld (comparability unconfirmed/mismatched)"
        else:
            scoreline += "; baseline unavailable"
        lines.append(scoreline)
    else:
        lines.append("Score: unavailable; no improvement inferred")
    gate = ev.get("gate_passed")
    lines.append(
        "Gate: "
        + ("passed" if gate is True else "failed" if gate is False else "unknown")
        + ("; " + brief(ev.get("gate_reason"), 90) if ev.get("gate_reason") else "")
    )
    checks = data.get("checks")
    if isinstance(checks, list) and checks:
        counts = Counter((brief(obj(c).get("basis"), 24), brief(obj(c).get("status"), 24)) for c in checks)
        lines.append(
            "Checks: " + "; ".join(f"{b or 'unknown'}/{s or 'unknown'}={n}" for (b, s), n in sorted(counts.items())[:6])
        )
    if result.get("goal_state"):
        lines.append("Goal state: " + brief(result["goal_state"], 30))
    limits = "Observed case; no causal or online-benefit claim."
    if legacy:
        limits = "Computational prediction; experimental binding not established by this card. " + limits
    if joint:
        limits += " Joint edits; no single-site attribution."
    declared = brief(obj(data.get("evidence")).get("limits"), 160)
    if declared:
        limits += " " + declared
    footer = (
        "Limits: "
        + limits
        + "\nDetails omitted (sequences, parameters, logs, attachments); use get(case ID) for original evidence."
    )
    from .case_analysis import explanation_lines

    explanations = explanation_lines(record, data, comparable=comparable)
    # Reserve explanation space; preserve complete score/gate lines before optional context.
    reasoning, used = [], 0
    for line in explanations:
        if used + len(line) + 1 <= 800:
            reasoning.append(line)
            used += len(line) + 1
    if len(reasoning) < len(explanations):
        reasoning.append("Additional interpretation omitted; expand original evidence.")
    budget = MAX_CARD_CHARS - len(footer) - len("\n".join(reasoning)) - 3
    def priority(line):
        return 0 if line.startswith(("Case ", "Score:", "Gate:")) else 1
    selected, used = [], 0
    for line in sorted(lines, key=priority):
        if used + len(line) + 1 <= budget - 35:
            selected.append(line)
            used += len(line) + 1
    if len(selected) < len(lines):
        selected.append("Additional case detail omitted.")
    return "\n".join(selected + reasoning + [footer])


def prompt_hit(hit):
    """RPC boundary: no raw record/metadata side channel into the model context."""
    record = hit["record"]
    return dict(
        case_id=hit["case_id"],
        score=hit["score"],
        content=render_case_card(record),
        record={k: brief(record.get(k), 200) for k in ("id", "target", "protocol", "case_kind")},
        matches=hit.get("matches", []),
        match_type=hit["match_type"],
    )
