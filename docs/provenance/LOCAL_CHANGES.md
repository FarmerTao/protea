# Reviewed local fork changes — 2026-11-09

Upstream commit and upstream hashes remain unchanged. The local fork hashes now
reflect already-integrated source modifications inspected during the release audit:

- `src/protea/memory/agent/case.py`: the verified protein-evidence extraction branch,
  compact case generation and explicit candidate-reference validation. Retains the
  generic native operator path; model narrative cannot certify artifact evidence.
- `src/protea/llm/openai_compat.py`: terminal cut-short/refusal handling and separately
  bounded transport/invalid-output retry policy. The MCP adapter now uses this same
  transport with both retry counts explicitly zero, with regression coverage.

The source inventory is regenerated after normal repository formatting. These are
local modifications, not a claim of byte identity with the pinned upstream source.
