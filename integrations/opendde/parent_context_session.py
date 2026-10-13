"""Experimental input binding; no model judgments, fold calls, or action overrides."""

import hashlib

from compile_contrast_card import context_for_parent
from memory_card_run import CardSession, save

CONTEXT_MARKER = "Exact-parent historical evidence (evaluation protocol not verified):"


class ParentContextSession:
    """Add a parent-specific historical fact using the Harness's selected parent.

    Both conditions retain the same frozen generic card. The exact-parent arm
    adds a short fact when the selected sequence matches an observation. Its
    added text and token cost must be reported in the later experiment.
    """

    def __init__(self, original, *, directory, card, mode):
        if mode not in {"static", "exact_parent"}:
            raise ValueError("Expected static or exact_parent experimental condition")
        self.wrapped = CardSession(original, directory=directory, card=card)
        self.card = card
        self.mode = mode

    async def run(self, profile, prompt, **kwargs):
        if str(profile.role) != "design":
            return await self.wrapped.run(profile, prompt, **kwargs)
        metadata = getattr(kwargs.get("tool_context"), "metadata", {})
        parent = metadata.get("parent")
        if not isinstance(parent, dict) or not isinstance(parent.get("sequence"), str):
            raise ValueError("Design context must contain the Python-selected parent sequence")
        if metadata.get("target") != self.card.get("target"):
            raise ValueError("Target mismatch")
        context = (
            context_for_parent(self.card, target=metadata["target"], parent_sequence=parent["sequence"])
            if self.mode == "exact_parent"
            else None
        )
        added_text = f"\n\n{CONTEXT_MARKER}\n{context['content']}" if context else ""
        record = {
            "condition": self.mode,
            "cycle": metadata.get("cycle"),
            "parent_id": parent.get("candidate_id") or parent.get("id"),
            "parent_sequence_sha256": hashlib.sha256(parent["sequence"].encode()).hexdigest(),
            "source_card_sha256": self.card["content_sha256"],
            "matched": context is not None,
            "context": context,
            "context_words": len(context["content"].split()) if context else 0,
            "added_words": len(added_text.split()),
            "added_bytes": len(added_text.encode()),
            "action_override": False,
        }
        folder = self.wrapped.directory / "design_calls" / f"{self.wrapped.calls:03d}"
        save(folder / "parent_context.json", record)
        return await self.wrapped.run(profile, prompt + added_text, **kwargs)
