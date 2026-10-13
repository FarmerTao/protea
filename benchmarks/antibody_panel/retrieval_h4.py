"""Frozen H4 case selection: same facts, different ranking signals.

This pure function never accesses a model, score oracle, or future trajectory.
The text arm uses text rank. The full arm uses unweighted reciprocal rank
fusion of text, native sequence, and native structure ranks. A modality with
no hits contributes zero. The whole case, including a failure, is selected
or omitted as one unit under the same byte and case budgets.
"""

from __future__ import annotations

import hashlib


MAX_CASES = 3
MAX_FACT_BYTES = 6000


def _rank_map(ids: list[str], allowed: set[str]) -> dict[str, int]:
    result = {}
    for item in ids:
        if item in allowed and item not in result:
            result[item] = len(result) + 1
    return result


def select_history_cases(
    case_rows: list[dict], *, text_ids: list[str], sequence_ids: list[str],
    structure_ids: list[str], arm: str,
    max_cases: int = MAX_CASES, max_fact_bytes: int = MAX_FACT_BYTES,
) -> dict:
    if arm not in {"strong_text", "full_laya_dream"}:
        raise ValueError("Unknown registered arm")
    if max_cases != MAX_CASES or max_fact_bytes != MAX_FACT_BYTES:
        raise ValueError("H4 case and fact byte budgets are frozen")
    by_id = {}
    for row in case_rows:
        key, content = row.get("record_id"), row.get("content")
        if not isinstance(key, str) or not key or not isinstance(content, str):
            raise ValueError("Every source case needs an ID and complete fact text")
        if key in by_id:
            raise ValueError("Duplicate historical case ID")
        by_id[key] = content
    if not by_id:
        raise ValueError("The matched frozen history is empty")
    allowed = set(by_id)
    text_rank = _rank_map(text_ids, allowed)
    if set(text_rank) != allowed:
        raise ValueError("Text retrieval must rank every frozen same-target case")
    seq_rank = _rank_map(sequence_ids, allowed)
    struct_rank = _rank_map(structure_ids, allowed)
    if arm == "strong_text":
        order = sorted(allowed, key=lambda key: text_rank[key])
    else:
        ranks = (text_rank, seq_rank, struct_rank)
        score = {key: sum(1 / (1 + rank[key]) for rank in ranks if key in rank)
                 for key in allowed}
        order = sorted(allowed, key=lambda key: (-score[key], text_rank[key], key))
    selected, facts, omitted = [], [], []
    used = 0
    for key in order:
        block = f"CASE_ID={key}\n{by_id[key]}"
        bytes_needed = len(block.encode("utf-8")) + (5 if facts else 0)
        if len(selected) >= max_cases:
            omitted.append({"record_id": key, "reason": "case_limit"})
        elif used + bytes_needed > max_fact_bytes:
            omitted.append({"record_id": key, "reason": "fact_byte_limit"})
        else:
            selected.append(key)
            facts.append(block)
            used += bytes_needed
    fact_text = "\n---\n".join(facts)
    if len(fact_text.encode("utf-8")) != used:
        raise AssertionError("Historical fact byte accounting mismatch")
    return {
        "record_ids": selected, "facts": fact_text, "fact_bytes": used,
        "facts_sha256": hashlib.sha256(fact_text.encode("utf-8")).hexdigest(),
        "all_case_ids": sorted(allowed), "ranked_ids": order,
        "omitted": omitted,
        "rank_evidence": {key: {"text": text_rank.get(key),
                                "sequence": seq_rank.get(key),
                                "structure": struct_rank.get(key)}
                          for key in order},
    }
