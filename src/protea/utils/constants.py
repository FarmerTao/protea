"""System-wide constants for API boundaries, storage and model budgets.

Schema definitions, validation and allocation share these constants to prevent
drift between what the API advertises and what the service enforces.

Derived limits (e.g. double top_k for bio search) live in their own modules
and reference these base values.
"""

from __future__ import annotations

# ============================================================================
# API Request Limits
# ============================================================================

# Search result count
SEARCH_TOP_K_MIN = 1
SEARCH_TOP_K_MAX = 50
SEARCH_TOP_K_DEFAULT = 8

# Record list pagination
RECORDS_LIMIT_MIN = 1
RECORDS_LIMIT_MAX = 1000
RECORDS_LIMIT_DEFAULT = 100

# ============================================================================
# Storage Size Limits
# ============================================================================

# MV2 record size (content-addressed blob)
# Set by storage format constraints
MV2_RECORD_MAX_BYTES = 16_000_000  # 16 MB

# Extraction commit payload (outputs + tail + receipts)
# Must fit in memory during atomic commit
EXTRACTION_COMMIT_MAX_BYTES = 8_000_000  # 8 MB

# Protein artifact (structure files)
# Conservative limit for file uploads
PROTEIN_ARTIFACT_MAX_BYTES = 8_000_000  # 8 MB

# Small inline payloads (params, observations)
# Keep under this to avoid hash-by-reference
TRAJECTORY_SMALL_PAYLOAD_MAX_BYTES = 8_000  # 8 KB

# ============================================================================
# LLM Request Budgets (wire bytes, not tokens)
# ============================================================================

# General extraction request
# Derived from model context (~48K tokens) - system (~8K tokens), conservative
MODEL_REQUEST_MAX_BYTES = 240_000  # ~60K tokens UTF-8

# Dream corpus admission
# Must leave room for formatting + system prompts
DREAM_CORPUS_MAX_BYTES = 180_000  # ~45K tokens UTF-8

# Skill audit single request
# Tighter budget for batched review
AUDIT_REQUEST_MAX_BYTES = 48_000  # ~12K tokens UTF-8

# Skill audit payload per batch
# Actual evidence sent in one review call
AUDIT_PAYLOAD_MAX_BYTES = 36_000  # ~9K tokens UTF-8

# ============================================================================
# LLM Token Limits
# ============================================================================

# Audit output tokens
MAX_AUDIT_OUTPUT_TOKENS = 4096

# ============================================================================
# Text Fragment Limits
# ============================================================================

# Skill statement max length (characters, not bytes)
# For audit batching
MAX_AUDIT_STATEMENT_CHARS = 1800

# Skill rendering output
# Keep skills compact for context inclusion
MAX_SKILL_RENDER_BYTES = 6000

# Limit relationships are checked by tests/test_shared_contracts.py, not at
# import time: one edited number must never break ``import``.

# ============================================================================
# Dream Exploration Parameters
# ============================================================================

# These are per-job exploration limits, not a predicted bill. Raising them can
# increase model calls and tokens; early stopping and evidence size determine actual
# cost. Explicit caller budgets override defaults; persisted jobs/policies retain
# their recorded settings. Do not infer a fixed cost multiplier from these values.
# Dream replay session depth
DREAM_DEFAULT_BUDGET = 20  # Nodes per replay session (was 4)
DREAM_MAX_BUDGET = 100  # Upper limit for budget

# Dream candidate generation
DREAM_DEFAULT_CANDIDATES = 2  # Candidates per generation (was 1)
DREAM_MAX_CANDIDATES = 4  # Upper limit for candidates

# Dream model call limits
DREAM_DEFAULT_MAX_CALLS = 200  # Total model calls per task (was 60)
DREAM_MAX_CALLS = 2000  # Upper limit for max_calls

# Skill confidence bounds
SKILL_CONFIDENCE_FLOOR = 0.3
SKILL_CONFIDENCE_CEILING = 0.95
