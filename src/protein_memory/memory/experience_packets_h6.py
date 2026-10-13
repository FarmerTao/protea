"""Small experience views, not semantic labels or prescriptions for the Agent."""


def claim_view(context):
    # Raw claims remain in evidence. The judge sees an explicitly marked excerpt.
    return {
        key: {"text": value[:180], "excerpt": len(value) > 180}
        for key, value in context.items()
        if isinstance(value, str) and value
    }


def review_packets(rows, episodes=()):
    """Keep connected contrasts together. All cases are covered; overlap is not replication."""
    rows = list(rows)
    by_case = {r["case"]: r for r in rows}
    if len(by_case) != len(rows):
        raise ValueError("Duplicate case identifiers")
    links = set()
    for index, row in enumerate(rows):
        prior = rows[:index]
        for candidates in (
            [r for r in prior if r.get("child") and r["child"] == row.get("parent")],
            [r for r in prior if row.get("parent") not in (None, "") and r.get("parent") == row.get("parent")],
            [r for r in prior if r.get("position") is not None and r.get("position") == row.get("position")
             and r.get("context_id") == row.get("context_id")],
            [r for r in prior if row.get("comparison_group") not in (None, "")
             and r.get("comparison_group") == row.get("comparison_group")
             and r.get("context_id") == row.get("context_id")],
        ):
            if candidates:
                links.add(tuple(sorted((candidates[-1]["case"], row["case"]))))
    for episode in episodes:
        ids = [c for c in episode.get("cases", []) if c in by_case]
        for case in ids[1:]:
            links.add(tuple(sorted((ids[0], case))))
    covered = {c for pair in links for c in pair}
    links.update((r["case"],) for r in rows if r["case"] not in covered)
    return [[by_case[c] for c in ids] for ids in sorted(links)] or [[]]
