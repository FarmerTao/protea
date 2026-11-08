# Changelog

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
