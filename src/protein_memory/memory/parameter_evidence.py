"""Descriptive parameter evidence. No causal estimates or automatic advice."""

from collections import defaultdict
from .conditioning import canonical, context_id, digest, summarize_batch


def parameter_facts(rows):
    """Preserve each case and attach its cumulative comparable distribution.

    Only exact conditioning contexts and operation parameters are pooled.
    Summaries repeat for readability; member IDs explicitly prevent counting
    repeated summaries as independent evidence. Inputs must already be validated.
    """
    groups = defaultdict(list)
    seen = set()
    for i, row in enumerate(rows):
        if row["attempt_id"] in seen:
            raise ValueError("Duplicate evidence attempt")
        seen.add(row["attempt_id"])
        if context_id(row["context"]) != row["context_id"]:
            raise ValueError("Context identity differs from actual context")
        key = (row["context_id"], row["operation"], canonical(row["parameters"]))
        groups[key].append((i + 1, row))
    distributions = {}
    for key, members in groups.items():
        first = members[0][1]
        slots = [dict(slot, slot_id=f"{case}:{slot['slot_id']}")
                 for case, row in members for slot in row["slots"]]
        total = sum(row["requested_count"] for _, row in members)
        summary = summarize_batch(first["context"], first["operation"],
                                  first["parameters"], slots, total)
        distributions[key] = {
            "member_cases": [case for case, _ in members],
            **{k: summary[k] for k in (
                "requested", "completed", "failed", "not_attempted", "quality_pass",
                "quality_yield_per_requested", "score_mean_completed",
                "score_sample_variance_completed")},
            "independent_validation": False,
        }
    facts = []
    for i, row in enumerate(rows):
        params = row["parameters"]
        key = (row["context_id"], row["operation"], canonical(params))
        # Explicit comparison grouping is not lineage and excludes missing params.
        group = digest([row["context_id"], row["operation"]]) if params.get("parameters_present") is True else None
        fact = dict(case=i + 1, context_id=row["context_id"],
                    mode=row["context"]["mode"], target=row["context"]["target"],
                    operation=row["operation"], parameters=params,
                    summary={k: row["summary"][k] for k in ("requested", "completed", "failed", "not_attempted", "quality_pass", "score_mean_completed")},
                    classification=row["classification"],
                    comparison_group=group, parameter_distribution=distributions[key],
                    limitation="Observed prediction only; repeated summaries are not independent; no causal parameter effect.")
        fact.update(row.get("sequence_lineage", {}))
        if params.get("parameters_present") and "position" in params:
            fact["position"] = [params["chain"], params["position"]]
        facts.append(fact)
    return facts
