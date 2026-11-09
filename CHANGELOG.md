# Changelog

## Unreleased — release hardening

- Require private writer credentials for every mutating RPC, including failure accounting.
- Enforce protein-skill applicability in MCP generic recall; keep explicit browsing separate.
- Keep read responses responsive during synchronous extraction and session forgetting.
- Cache active forgotten-session filtering and paginated listings with publication invalidation.
- Use the common model transport and PROTEA_* SDK/MCP configuration; migrate old PROTEIN_* MCP settings.
- Restore Dream audit tests with held-out discriminating fixtures; tied replay still cannot publish skills.
- Include integration resources in wheels and verify them during distribution checks.

## Unreleased

- Rename distribution, import package, CLI, plugin branding and project-owned
  environment variables to Protea. The low-level archive API is `ProteaMemory`.
  No `protein_memory` import compatibility layer is provided.
- Select records before serializing; count status/observations without copying
  large payloads, preserving active-version and retirement rules.
- Add recorded-action semantic subclusters inside verified interface families.
- Preserve search inputs, enforce exact-scope and native-only retrieval rules,
  retain different product types during rank fusion, and allow typed native-ID
  lookup through client, MCP and Harness.
- Reject semantic cluster assignments outside the candidates actually shown.
- Add README branding, contributor-facing templates and release checks.

This describes repository changes, not a published release or a benchmark claim.
