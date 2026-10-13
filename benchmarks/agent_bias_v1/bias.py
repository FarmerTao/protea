"""Compatibility imports for the H7 runner; shared implementation lives in src.

Already frozen H7 snapshots retain their original file bytes.
"""
from protein_memory.memory.design_bias import (  # noqa: F401
    AA,
    DESIGN_PROMPT,
    LEARN_PROMPT,
    Ledger,
    PositionBias,
    Proposal,
    RoundResult,
    canonical,
    check_proposal,
    make_matrix,
    sha,
    validate_positions,
)
