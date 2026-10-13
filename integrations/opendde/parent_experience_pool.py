"""Read a caller-frozen, target-local pool of audited historical observations.

This experimental helper neither reads live memory nor proposes/enforces edits.
The expected digest must come from the frozen evidence manifest. Source auditing
and any prospective experiment remain the caller's responsibility.
"""

import hashlib
import json
import math
import re

AMINO_ACIDS = re.compile(r"[ACDEFGHIKLMNPQRSTVWY]+")
SHA256 = re.compile(r"[0-9a-f]{64}")


def digest_pool(observations):
    return hashlib.sha256(
        json.dumps(observations, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def context_for_parent(observations, *, expected_sha256, target, parent_sequence, seen_child_sha256=()):
    """Return all unseen, legal observations for this exact parent and target.

    Positive and adverse measured outcomes are retained. No text embedding,
    reranking model, new loss estimate, cross-parent transfer or publication is
    performed. Equal sequences do not prove equal evaluation protocols.
    """
    if not isinstance(observations, list) or digest_pool(observations) != expected_sha256:
        raise ValueError("Pool differs from the frozen evidence manifest")
    if not isinstance(target, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", target):
        raise ValueError("Expected an explicit target identifier")
    if not isinstance(parent_sequence, str) or not AMINO_ACIDS.fullmatch(parent_sequence):
        raise ValueError("Expected an amino-acid parent sequence")
    seen = set(seen_child_sha256)
    if any(not isinstance(value, str) or not SHA256.fullmatch(value) for value in seen):
        raise ValueError("Invalid previously evaluated sequence identity")
    parent_sha = hashlib.sha256(parent_sequence.encode()).hexdigest()
    matches = []
    for row in observations:
        if row["target"] != target:
            raise ValueError("Pool crosses the explicit target boundary")
        for field in ("parent_sequence_sha256", "child_sequence_sha256", "structure_sha256"):
            if not isinstance(row[field], str) or not SHA256.fullmatch(row[field]):
                raise ValueError("Invalid evidence identity")
        losses = [row["parent_loss"], row["child_loss"], row["loss_delta"]]
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in losses):
            raise ValueError("Loss evidence must be finite numeric values")
        if not math.isclose(losses[1] - losses[0], losses[2], rel_tol=0, abs_tol=1e-12):
            raise ValueError("Loss difference disagrees with its evidence")
        position, before, after = row["edit"]
        if (
            type(position) is not int
            or position < 1
            or not isinstance(before, str)
            or not isinstance(after, str)
            or len(before) != 1
            or len(after) != 1
            or not AMINO_ACIDS.fullmatch(before + after)
            or before == after
        ):
            raise ValueError("Expected a single substitution")
        if row["parent_sequence_sha256"] != parent_sha:
            continue
        if position > len(parent_sequence) or parent_sequence[position - 1] != before:
            raise ValueError("Historical edit is inconsistent with the exact parent")
        child = parent_sequence[: position - 1] + after + parent_sequence[position:]
        if hashlib.sha256(child.encode()).hexdigest() != row["child_sequence_sha256"]:
            raise ValueError("Historical edit does not reconstruct its child")
        if row["child_sequence_sha256"] not in seen:
            matches.append(json.loads(json.dumps(row)))
    if not matches:
        return None
    return {
        "target": target,
        "parent_sequence_sha256": parent_sha,
        "pool_sha256": expected_sha256,
        "match": "exact_parent_sequence",
        "observations": matches,
        "evaluation_protocol_verified": False,
        "production_publication": False,
        "action_override": False,
    }
