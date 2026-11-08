"""Render factual skill evidence from recorded values, never model-authored prose.

Separates code-computed evidence summaries from model-authored strategy hypotheses,
and performs deterministic 3-axis verification:
1. facts_accurate: blocks authored decimal scores and reverse-polarity improvement claims.
2. inference_not_overstated: blocks hard bans, optima, or single-site causal claims on joint edits.
3. effect_established: false unless prospective/replay evidence strictly beats incumbent.
"""

from __future__ import annotations

import re

from .trajectory_dream import encoded, evidence_facts, validate_skills

POSITIVE_POLARITY_RE = re.compile(
    r"\b(?:improv(?:ed|es|ing|ement)|outperform(?:ed|s|ing)?|better\s+loss|reduced\s+loss|lowered\s+loss|paper\s+improvement|数值改善|纸面上?改善|改善了?)\b",
    re.IGNORECASE,
)
NEGATION_RE = re.compile(r"\b(?:not|no|never|without|failed\s+to|did\s+not|未|没有|并无)\b", re.IGNORECASE)
OVERSTATEMENT_RE = re.compile(
    r"\b(?:strictly\s+forbid(?:den)?|forbid(?:den)?|hard\s+ban|banned|never\s+mutate|always\s+optimal|optimal\s+number|proven\s+rule|guarantees?|solely\s+caused\s+by|硬性禁止|绝对禁止)\b",
    re.IGNORECASE,
)


def observation(ref, facts):
    return "Recorded observation (not causal proof): " + encoded(dict(evidence_id=ref, **facts[ref]))


def evidence_byte_costs(facts):
    """JSON-encoded cost per citation, including its verbatim observation."""
    return {ref: len(encoded(observation(ref, facts)).encode()) + len(encoded(ref).encode()) + 4 for ref in facts}


def build_evidence_summary(refs, facts):
    rows = [facts[r] for r in refs]
    directions = {r["direction"] for r in rows}
    direction = next(iter(directions)) if len(directions) == 1 else "mixed"
    vs_parent = {"better": 0, "worse": 0, "equal": 0, "unavailable": 0}
    vs_root = {"better": 0, "worse": 0, "equal": 0, "unavailable": 0}
    gate_status = {"passed": 0, "not_passed": 0, "not_evaluated": 0}
    parents = set()
    counterexample_ids = []
    for ref, row in zip(refs, rows):
        vp = row.get("comparison_vs_parent", "unavailable")
        vr = row.get("comparison_vs_root", "unavailable")
        gv = row.get("gate_verdict", "not_evaluated")
        vs_parent[vp if vp in vs_parent else "unavailable"] += 1
        vs_root[vr if vr in vs_root else "unavailable"] += 1
        gate_status[gv if gv in gate_status else "not_evaluated"] += 1
        parents.add((ref.rsplit(":", 1)[0], row.get("parent_id")))
        if vp == "worse" or gv == "not_passed" or row.get("status") == "failed":
            counterexample_ids.append(ref)
    isolations = {r.get("edit_isolation") for r in rows}
    edit_isolation = (
        "isolated_single_edit"
        if isolations == {"isolated_single_edit"}
        else "no_sequence_edit"
        if isolations == {"no_sequence_edit"}
        else "joint_edits_only"
    )
    return dict(
        metric_name=f"utility_{direction}_is_better",
        cited_records=list(refs),
        vs_parent=vs_parent,
        vs_root=vs_root,
        gate_status=gate_status,
        edit_isolation=edit_isolation,
        distinct_parents=len(parents),
        counterexample_ids=counterexample_ids,
    )


def verify_skill_semantics(texts, refs, facts, *, effect_established=False):
    summary = build_evidence_summary(refs, facts)
    joined = " ; ".join(texts)

    # Check 1: facts_accurate
    # Block authored decimal scores (e.g. 1.7563 -> 2.0212) and reverse-polarity improvement claims
    has_decimal = bool(re.search(r"\b\d+\.\d+\b", joined))
    all_adverse = summary["vs_parent"]["better"] == 0 and (
        summary["vs_parent"]["worse"] > 0 or summary["gate_status"]["not_passed"] > 0
    )
    reverse_polarity = False
    if all_adverse:
        for clause in re.split(r"[.!?;。\n]+", joined):
            if POSITIVE_POLARITY_RE.search(clause) and not NEGATION_RE.search(clause):
                reverse_polarity = True
                break
    facts_accurate = not has_decimal and not reverse_polarity

    # Check 2: inference_not_overstated
    inference_not_overstated = not bool(OVERSTATEMENT_RE.search(joined))

    publication_status = (
        "rejected"
        if not (facts_accurate and inference_not_overstated)
        else "validated_skill"
        if effect_established
        else "unvalidated_hypothesis"
    )
    return dict(
        facts_accurate=facts_accurate,
        inference_not_overstated=inference_not_overstated,
        effect_established=bool(effect_established),
        publication_status=publication_status,
        evidence_summary=summary,
    )


def render(proposal, facts):
    required = {"id", "hypothesis", "applicability", "test_steps", "evidence_ids", "limitation"}
    optional = {"observation_prose", "mechanistic_hypothesis", "actionable_strategy"}
    if not isinstance(proposal, dict) or not required <= set(proposal) or not set(proposal) <= (required | optional):
        raise ValueError("Structured policy fields required; factual prose is not an observation")
    if not isinstance(proposal["id"], str) or not proposal["id"].strip():
        raise ValueError("Policy identity required")
    steps, refs = proposal["test_steps"], proposal["evidence_ids"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 3:
        raise ValueError("Supply one to three test steps")
    texts = [proposal[k] for k in ("hypothesis", "applicability", "limitation")] + steps
    for k in optional:
        if k in proposal and proposal[k] is not None:
            texts.append(proposal[k])
    if any(not isinstance(t, str) or not t.strip() or len(t) > 500 for t in texts):
        raise ValueError("Concise nonempty policy text required")
    if (
        not isinstance(refs, list)
        or not 1 <= len(refs) <= 4
        or any(not isinstance(r, str) or r not in facts for r in refs)
        or len(set(refs)) != len(refs)
    ):
        raise ValueError("Select one to four unique recorded observations")

    targets = {f.get("target") for f in facts.values() if isinstance(f.get("target"), str) and f["target"]}
    checked = list(texts)
    for target in targets:
        checked = [re.sub(r"(?<!\w)" + re.escape(target) + r"(?!\w)", "TARGET", t) for t in checked]
    # Residue identifiers are allowed only when they name a position that the cited
    # evidence actually edited (1-based, as printed). Every other number is a rewrite
    # of a measured value, and decimal scores are never allowed.
    allowed = set()
    for ref in refs:
        for edit in facts[ref].get("edits_1based") or []:
            match = re.fullmatch(r"[A-Za-z](\d+)[A-Za-z]", edit)
            if match:
                allowed.add(int(match.group(1)))

    def without_cited_residues(text):
        def keep(match):
            numbers = [int(n) for n in re.findall(r"\d+", match.group(0))]
            return "" if numbers and all(n in allowed for n in numbers) else match.group(0)

        # "positions 3 and 4", "Res 42, 58": strip the whole run only if every number is cited.
        text = re.sub(
            r"\b(?:Res|residues?|positions?|pos\.?)\s*\d+(?:\s*(?:,|and|-|/)\s*\d+)*",
            keep,
            text,
        )
        return re.sub(r"\b[A-Za-z]\d+[A-Za-z]\b", keep, text)

    if any(re.search(r"\b\d+\.\d+\b", t) for t in checked):
        raise ValueError("Select numeric/residue evidence by ID; do not rewrite numbers in policy text")
    if any(re.search(r"\d", without_cited_residues(t)) for t in checked):
        raise ValueError("Select numeric/residue evidence by ID; do not rewrite numbers in policy text")

    verdict = verify_skill_semantics(checked, refs, facts, effect_established=False)
    if not verdict["facts_accurate"]:
        raise ValueError("Polarity alignment or numeric check failed: prose contradicts worse/failed evidence")
    if not verdict["inference_not_overstated"]:
        raise ValueError("Inference overstated: avoid hard bans, optima, or single-site causal claims on joint edits")

    return dict(
        id=proposal["id"],
        title="Hypothesis: " + proposal["hypothesis"],
        when_to_use="Proposed applicability (unvalidated): " + proposal["applicability"],
        steps=["Prospective test (unvalidated): " + step for step in steps],
        evidence_ids=refs,
        counterexamples=[observation(ref, facts) for ref in refs],
        limitations="Unvalidated policy; recorded joint edits do not isolate site effects; replay does not establish online benefit. "
        + proposal["limitation"],
    )


def render_candidates(value, limit, trees):
    facts = evidence_facts(trees)
    if (
        not isinstance(value, dict)
        or set(value) != {"candidates"}
        or not isinstance(value["candidates"], list)
        or len(value["candidates"]) > limit
    ):
        raise ValueError("Invalid structured candidate sets")
    candidates, names = [], {"incumbent"}
    for candidate in value["candidates"]:
        if (
            not isinstance(candidate, dict)
            or set(candidate) != {"id", "skills"}
            or not isinstance(candidate["id"], str)
            or not candidate["id"].strip()
            or candidate["id"] in names
            or not isinstance(candidate["skills"], list)
            or not 1 <= len(candidate["skills"]) <= 2
        ):
            raise ValueError("Invalid structured candidate identity or policy count")
        names.add(candidate["id"])
        skills = [render(p, facts) for p in candidate["skills"]]
        rendered_bytes = len(encoded(skills).encode())
        if rendered_bytes > 6000:
            costs = [len(encoded(skill).encode()) for skill in skills]
            raise ValueError(
                f"Rendered Skill set uses {rendered_bytes} UTF-8 bytes; limit is 6000. "
                f"Per-policy byte costs: {costs}. Code-rendered evidence counts toward this budget. "
                "Return fewer policies, fewer evidence IDs or shorter prose, retaining relevant adverse evidence. "
                "Do not alter recorded values; empty candidates is valid when no grounded policy fits."
            )
        validate_skills(skills, set(facts))
        candidates.append(dict(id=candidate["id"], skills=skills))
    return dict(candidates=candidates)


def verify_rendered(skills, trees):
    """Rebuild every factual observation at the publication boundary."""
    verify_rendered_facts(skills, evidence_facts(trees))


def verify_rendered_facts(skills, facts):
    for skill in skills:
        refs = skill["evidence_ids"]
        if any(ref not in facts for ref in refs):
            raise ValueError("Structured observation references unavailable evidence")
        if skill["counterexamples"] != [observation(ref, facts) for ref in refs]:
            raise ValueError("Factual observations differ from deterministic evidence rendering")


def render_skill(skill):
    lines = ["# " + str(skill.get("title", "Advisory")), "Advisory; prospective benefit unvalidated."]
    if skill.get("when_to_use"):
        lines.append(skill["when_to_use"])
    lines.append("\n".join("- " + step for step in skill["steps"]))
    sources = skill.get("evidence_ids") or skill.get("source_case_ids") or []
    lines.append("Evidence: " + ", ".join(sources))
    if skill.get("limitations"):
        lines.append("Limitations: " + skill["limitations"])
    return "\n\n".join(lines) + "\n"
