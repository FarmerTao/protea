"""Shared state projection for learning receipts; storage records remain evidence.

A claim alone cannot prove the worker is alive. Abandonment acknowledges failed
or interrupted work and never implies permission to repeat a paid provider call.
"""

SUCCESS = frozenset({"completed", "skipped", "no_skill", "wait"})
FAILED = frozenset({"failed", "interrupted"})


def job_state(*, result=None, claimed=False, interrupted=False, abandoned=False):
    if result is not None and result not in SUCCESS | FAILED | {"running", "progress", "claimed"}:
        raise ValueError(f"Unknown learning result state: {result}")
    if result in SUCCESS:
        return result
    if abandoned:
        return "abandoned"
    if result in FAILED:
        return result
    if interrupted:
        return "interrupted"
    return "running_or_interrupted" if claimed else "queued"


def needs_attention(state):
    return state in FAILED or state == "running_or_interrupted"
