"""Evidence utility functions extracted from removed Dream system.

These functions support skill verification and evidence formatting,
independent of the Dream replay system that was removed.
"""

from __future__ import annotations

import hashlib
import json


def sha256(value):
    """SHA256 digest of canonical JSON."""
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def encoded(value):
    """Canonical JSON encoding."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def evidence_facts(trees):
    """Extract evidence facts from trajectory trees (stub after Dream removal)."""
    # This is a stub implementation that returns empty facts
    # The original implementation processed Dream replay trees
    return {}


def validate_skills(skills, evidence_refs):
    """Validate that skill evidence references exist (stub after Dream removal)."""
    # This is a stub implementation
    # The original implementation validated evidence IDs against recorded facts
    pass


def normalize_for_replay(tree):
    """Normalize tree for replay (stub after Dream removal)."""
    # This is a stub that returns the tree unchanged
    # The original implementation prepared trees for Dream replay
    return tree


def ask_validated(llm, prompt, *, schema, max_tokens):
    """Ask LLM with validation (stub after Dream removal)."""
    # This is a stub that raises NotImplementedError
    # The original implementation validated LLM responses against schema
    raise NotImplementedError("ask_validated removed with Dream system")
