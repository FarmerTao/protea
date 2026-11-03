# Protea MCP

The MCP process is a **read/consult client** of the native Protea HTTP service.
It opens no local database, owns no index, and cannot write experimental evidence.

```
Harness ──HTTP──► protein_memory service ◄──HTTP/stdio── MCP process ◄── external agent
```

Both clients share the same service, storage and identity configuration.

## Run

```sh
python -m protein_memory.mcp.server                      # stdio (default)
python -m protein_memory ... mcp                          # injected-store host (CLI)
python -m protein_memory ... mcp --transport streamable-http --host 127.0.0.1 --port 18793
```

`streamable-http` exposes `POST /mcp` and `GET /health`. `stdio` remains the
default for a single local user. SSE is not used.

## Identity

Identity is bound by the process environment and is **never** a tool argument:

| Variable | Required | Meaning |
|---|---|---|
| `PROTEIN_BASE_URL` | yes | Protea service origin |
| `PROTEIN_SCOPE` (or `PROTEIN_PROJECT_ID`) | yes | project partition |
| `PROTEIN_APP_ID` | yes | application identity |
| `PROTEIN_AGENT_ID` | yes | agent identity |
| `PROTEIN_API_KEY` | no | bearer token |
| `PROTEIN_TIMEOUT` | no | seconds, default 360 |
| `PROTEIN_TARGETS` | no | comma-separated targets for resource listing |
| `PROTEA_MCP_PROFILE` | no | `core`, `standard` (default) or `admin` |

`user_id`, `agent_id`, `app_id`, `project_id`, `scope`, `tenant` and `dataset`
are rejected before schema validation, so a model cannot address another
partition.

## Tool profiles

The contract lives in `src/protein_memory/mcp/spec.py`. Both MCP hosts build
their tools from it, so the two cannot drift.

| Profile | Tools |
|---|---|
| `core` (4) | `protein_check_status`, `protein_search_history`, `protein_get_evidence`, `protein_get_recommendations` |
| `standard` (5, default) | core + `protein_export_skill` |
| `admin` (7) | standard + `protein_distillation_status`, `protein_distillation_skills` |

**Not exposed at any profile:** `remember`, `evolve`/`observe`, `manage`,
`checkpoint`, `context`, `sync`, `maintain`, `consolidate`, `delete`. Scientific
evidence is written by the trusted Harness path (`HarnessBackend.store` /
`record_cycle`) or an operator CLI, not by an external model.

Annotations: only `protein_get_recommendations` and `protein_export_skill` are
marked non-read-only. Both may consolidate lessons; consult always records a
consultation receipt. Status/search/get/distillation reads are read-only.

## Behaviour

* `protein_search_history` returns `{"results": [...]}` preserving `content`,
  IDs, provenance and governance. Text mode rejects sequence/structure inputs;
  sequence mode requires `sequence`; structure mode requires `structure_path`.
  There is no text fallback for modality queries. Sequence mode uses the service's
  MMseqs2 binary (`PROTEIN_MEMORY_MMSEQS`, default `mmseqs`); structure mode uses
  Foldseek. No match is manufactured when binaries or required artifacts are
  unavailable; clustering records the reason and retrieval returns no biological
  match, never a silent embedding fallback. Supply `sequence_role` for role-matched
  sequence search (for example `designed_binder`), or `structure_role` with explicit
  `chain_roles` (for example `{"A": "antigen", "B": "binder"}`) for interface search.
  Optional `conditions` and `protocol` supply exact applicability filters; include
  required experiment conditions when searching condition-bound cases.
* `protein_get_evidence` expands one ID; check governance state before use.
* `protein_get_recommendations` requires the exact evaluation object and a
  controlled intervention. A support threshold is not an evaluation protocol.
  Empty advice is valid and distinct from `isError=true`.
* Distillation tools require a service implementing the dual-path extension; an
  older service returns an explicit error instead of a fabricated empty result.

Resources: `protein://memory/status` and `protein://<target>/history` (targets
limited by `PROTEIN_TARGETS`). Unscoped lesson/skill resources are removed:
lessons need conditions/evaluation, skills need an exact protocol.
`design_with_lessons` returns instructions only and never triggers a consult.

## Harness side

The Harness adapter (`protein_memory.adapters.harness.HarnessBackend`) registers
**no** `memory_*` tools. It exposes the five `MemoryBackend` methods
(`start`, `stop`, `recall`, `store`, `feedback`) plus internal hooks
(`recall_scoped`, `consult`, `observe`, `record_cycle`,
`record_task_completion`, `checkpoint`, `context`, `trial_context`,
`dream_proposal`, `status`, `maintain`, `export_skill`). Identity and partition
are fixed by the constructor; `store` metadata cannot override `app_id` or
`project_id`.

The Harness must not mount this MCP server into its own tool list; otherwise the
zero-tool goal is lost. See [MEMORY_LIFECYCLE.md](../MEMORY_LIFECYCLE.md) for the lifecycle contract.
