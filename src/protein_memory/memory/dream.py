"""Task-local dream proposals: measured history supplies edits, never imagined scores."""

import hashlib
import math


def dream_actions(history, *, mutable_positions, before_cycle, archive_size=3):
    """Return novel single-edit hypotheses using only completed preceding rows.

    Caller supplies one isolated task/evaluator. The sequence guard is an
    exploratory compatibility rule, not a claim of epistasis safety.
    """
    rows = sorted((r for r in history if r["cycle"] < before_cycle), key=lambda r: r["cycle"])
    seen, positives = {}, []
    for row in rows:
        loss = row.get("objective")
        if not isinstance(loss, (int, float)) or not math.isfinite(loss):
            continue
        parent = seen.get(row.get("parent_id"))
        if parent and len(parent["sequence"]) == len(row["sequence"]) and loss < parent["objective"]:
            changes = [(i, a, b) for i, (a, b) in enumerate(zip(parent["sequence"], row["sequence"])) if a != b]
            if len(changes) == 1:
                positives.append((parent, row, changes[0]))
        seen[row["candidate_id"]] = row
    known = {r["sequence"] for r in seen.values()}
    archive = sorted(seen.values(), key=lambda r: (r["objective"], r["candidate_id"]))[:archive_size]
    proposals = {}
    for source, child, (i, old, new) in positives:
        if i not in mutable_positions:
            continue
        for dest in archive:
            a, b = source["sequence"], dest["sequence"]
            if len(a) != len(b) or b[i] != old or sum(x != y for x, y in zip(a, b)) > 3:
                continue
            if a[max(0, i - 2) : i + 3] != b[max(0, i - 2) : i + 3]:
                continue
            sequence = b[:i] + new + b[i + 1 :]
            if sequence in known:
                continue
            action = dict(
                action_id="dream-" + hashlib.sha256(sequence.encode()).hexdigest()[:16],
                source_parent_id=source["candidate_id"],
                source_child_id=child["candidate_id"],
                parent_id=dest["candidate_id"],
                edit=[i, old, new],
                sequence=sequence,
                observed_source_delta=child["objective"] - source["objective"],
                destination_loss=dest["objective"],
                status="untested",
                policy="archive-transfer-v1",
            )
            previous = proposals.get(sequence)
            if previous is None or (action["destination_loss"], action["observed_source_delta"]) < (
                previous["destination_loss"],
                previous["observed_source_delta"],
            ):
                proposals[sequence] = action
    return sorted(proposals.values(), key=lambda a: (a["destination_loss"], a["observed_source_delta"], a["action_id"]))
