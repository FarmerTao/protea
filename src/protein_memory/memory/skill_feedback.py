"""Loss-only, version-bound observations. Matching edits never establish causality."""

import hashlib
import json
import math


def finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def feedback_record(record, parent=None):
    meta = record.get("metadata") or {}
    before = (parent or {}).get("objective", meta.get("parent_objective"))
    after = record.get("objective")
    if not finite(before) or not finite(after):
        return []
    actual = meta.get("actual_sequence_changes") or []
    receipts = meta.get("learned_skill_execution") or []
    matched = [r for r in receipts if r.get("status") == "mutation_match"]
    result = []
    for receipt in matched:
        version = receipt.get("skill_sha256")
        if not version:
            continue
        claimed = receipt.get("claimed_mutations") or []
        extra = [edit for edit in actual if edit not in claimed]
        row = {
            "candidate_id": record["candidate_id"],
            "parent_id": record.get("parent_id"),
            "cycle": record.get("cycle"),
            "skill_id": receipt["skill_id"],
            "skill_sha256": version,
            "step": receipt.get("step"),
            "claimed_mutations": claimed,
            "actual_mutations": actual,
            "extra_mutations": extra,
            "coapplied_skills": [r["skill_id"] for r in matched],
            "parent_loss": before,
            "candidate_loss": after,
            "loss_delta": after - before,
            "attribution": "mixed" if extra or len(matched) > 1 else "single_skill_edit_match",
            "causal_benefit_established": False,
            "parent_sequence_sha256": hashlib.sha256((parent or {}).get("sequence", "").encode()).hexdigest()
            if parent
            else meta.get("parent_sequence_sha256"),
        }
        result.append(row)
    return result


def from_history(history):
    lookup = {r["candidate_id"]: r for r in history}
    return [e for r in history for e in feedback_record(r, lookup.get(r.get("parent_id")))]


def from_trees(trees):
    unique = {}
    for tree in trees:
        run = tree["id"].split("@")[0]
        for node in tree["nodes"]:
            for raw in node["action"].get("skill_feedback", []):
                row = dict(raw, evidence_id=tree["id"] + ":" + node["id"])
                row["event_id"] = hashlib.sha256(
                    json.dumps([run, node["id"], row["skill_id"], row["skill_sha256"]]).encode()
                ).hexdigest()
                unique[row["event_id"]] = row
    return list(unique.values())


def summarize(events, parent_sequence=None, limit=24):
    parent_hash = hashlib.sha256(parent_sequence.encode()).hexdigest() if parent_sequence is not None else None
    groups = {}
    for e in events:
        key = (e["skill_id"], e["skill_sha256"])
        groups.setdefault(key, []).append(e)
    out = []
    for (skill, version), rows in sorted(groups.items()):
        positives = [r for r in rows if r["loss_delta"] < 0]
        negatives = [r for r in rows if r["loss_delta"] > 0]
        # Preserve both directions; same parent wins over recency.
        ordered = []
        for subset in (positives, negatives, [r for r in rows if r["loss_delta"] == 0]):
            ordered.extend(
                sorted(
                    subset,
                    key=lambda r: (
                        r.get("parent_sequence_sha256") == parent_hash if parent_hash else False,
                        r.get("cycle") or 0,
                    ),
                    reverse=True,
                )[:2]
            )
        out.append(
            {
                "skill_id": skill,
                "skill_sha256": version,
                "observations": len(rows),
                "lower_loss": len(positives),
                "higher_loss": len(negatives),
                "examples": [
                    dict(r, same_parent=bool(parent_hash and r.get("parent_sequence_sha256") == parent_hash))
                    for r in ordered
                ],
            }
        )
    return out[:limit]


def review_due(events, reviewed):
    fresh = [e for e in events if e["event_id"] not in set(reviewed)]
    counts = {}
    for e in fresh:
        key = (e["skill_id"], e["skill_sha256"])
        a = counts.setdefault(key, [0, 0])
        a[0] += 1
        a[1] += int(e["loss_delta"] > 0)
    return any(total >= 4 or adverse >= 2 for total, adverse in counts.values())


def design_feedback(task_dir, parent, names):
    from pathlib import Path

    p = Path(task_dir) / "search_history.json"
    if not p.exists():
        return []
    events = [r for r in from_history(json.loads(p.read_text())) if r["skill_id"] in names]
    return summarize(events, parent.get("sequence"))
