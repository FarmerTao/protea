"""Inactive experimental binding for a frozen, target-local experience pool."""

import hashlib
import json

from memory_card_run import CardSession, save
from parent_experience_pool import SHA256, context_for_parent, digest_pool

CONTEXT_MARKER = "Exact-parent historical observations:"
MAX_CONTEXT_BYTES = 2000


def seen_from_fold_ledger(path, cycle):
    """Read this fixed-budget task's completed prefix, excluding future results."""
    if type(cycle) is not int or cycle < 0:
        raise ValueError("Expected a nonnegative design cycle")
    indexed = {}
    for row in json.loads(path.read_text()):
        index = row["index"]
        if type(index) is not int or index < 0 or index in indexed:
            raise ValueError("Fold ledger has invalid or duplicate indices")
        indexed[index] = row
    seen = set()
    for index in range(cycle + 1):
        row = indexed.get(index, {})
        value = row.get("evaluated_sequence_sha256")
        if (
            row.get("status") != "completed"
            or not isinstance(value, str)
            or not SHA256.fullmatch(value)
            or row.get("requested_sequence_sha256") != value
        ):
            raise ValueError("Prior fold evidence is incomplete or inconsistent")
        seen.add(value)
    return sorted(seen)


def render_context(context):
    if not context:
        return ""
    lines = [
        CONTEXT_MARKER,
        "Lower computed loss is better. Evaluation protocol equivalence is unverified.",
    ]
    for index, row in enumerate(context["observations"], 1):
        position, before, after = row["edit"]
        lines.append(
            f"E{index}: {before}{position}{after} "
            f"{row['parent_loss']:.9f}->{row['child_loss']:.9f} "
            f"delta={row['loss_delta']:+.9f}"
        )
    return "\n\n" + "\n".join(lines)


class ParentPoolSession:
    """Record opportunities in both arms; add observations only in exact_parent.

    ``seen_child_sha256(cycle)`` must return identities of sequences actually
    evaluated by this task before the design call. A future worker must bind this
    to its own fold ledger, not to model text or other runs' live histories.
    The caller supplies the same optional generic card for both conditions.
    """

    def __init__(self, original, *, directory, frozen_pool, mode, seen_child_sha256, card=None):
        if mode not in {"control", "exact_parent"} or not callable(seen_child_sha256):
            raise ValueError("Expected a registered condition and an evaluated-history reader")
        self.pool = json.loads(json.dumps(frozen_pool, allow_nan=False))
        if digest_pool(self.pool["pool"]) != self.pool["pool_sha256"]:
            raise ValueError("Frozen pool hash mismatch")
        self.wrapped = CardSession(original, directory=directory, card=card)
        self.mode = mode
        self.seen_child_sha256 = seen_child_sha256

    async def run(self, profile, prompt, **kwargs):
        if str(profile.role) != "design":
            return await self.wrapped.run(profile, prompt, **kwargs)
        metadata = getattr(kwargs.get("tool_context"), "metadata", {})
        parent = metadata.get("parent")
        cycle = metadata.get("cycle")
        if not isinstance(parent, dict) or type(cycle) is not int or cycle < 0:
            raise ValueError("Design context must contain the selected parent and cycle")
        if metadata.get("target") != self.pool["target"]:
            raise ValueError("Target mismatch")
        seen = sorted(set(self.seen_child_sha256(cycle)))
        context = context_for_parent(
            self.pool["pool"],
            expected_sha256=self.pool["pool_sha256"],
            target=metadata["target"],
            parent_sequence=parent.get("sequence"),
            seen_child_sha256=seen,
        )
        available_text = render_context(context)
        added_text = available_text if self.mode == "exact_parent" else ""
        if len(added_text.encode()) > MAX_CONTEXT_BYTES:
            raise ValueError("Experience context exceeds its registered byte budget")
        record = {
            "condition": self.mode,
            "cycle": cycle,
            "parent_id": parent.get("candidate_id") or parent.get("id"),
            "parent_sequence_sha256": hashlib.sha256(parent["sequence"].encode()).hexdigest(),
            "source_pool_sha256": self.pool["pool_sha256"],
            "seen_child_sha256": seen,
            "opportunity_observations": len(context["observations"]) if context else 0,
            "context": context,
            "added_to_phase_prompt": bool(added_text),
            "added_text": added_text,
            "added_words": len(added_text.split()),
            "added_bytes": len(added_text.encode()),
            "available_text_sha256": hashlib.sha256(available_text.encode()).hexdigest(),
            "action_override": False,
        }
        folder = self.wrapped.directory / "design_calls" / f"{self.wrapped.calls:03d}"
        save(folder / "parent_pool.json", record)
        return await self.wrapped.run(profile, prompt + added_text, **kwargs)
