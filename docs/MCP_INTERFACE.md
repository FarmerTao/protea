# Protea MCP: user memory and agent experience

The default interface follows the operation split of [EverOS MCP](https://github.com/EverMind-AI/EverOS-MCP), reviewed on 2026-11-09 against its `src/everos_mcp/server.py`. It is an adaptation to Protea's native storage, not an EverOS wire-compatible server. The previous interface grouped protein-specific retrieval helpers; this interface separates user context, agent experience and session lifecycle.

| Tool | Input | Behavior |
|---|---|---|
| `search_memory` | `query`, `top_k=-1`, `include_profile=false` | Searches the bound user's extracted episodes; optional synthesized profile. Does not search agent cases. |
| `add_memory` | `user_message`, `assistant_message`, `wait=false` | At least one nonblank message; native extraction of a durable exchange. |
| `get_profile` | none | Synthesized user profile, not a search. |
| `list_memories` | `memory_type="episode"`, `page=1`, `page_size=20`, `owner="user"` | Actual chronological browsing by publication generation, newest first; total count and has_more. |
| `forget_session` | none | Removes this process's written episodes/facts/foresights/reflections/cases from retrieval; retains profiles, skills and audit records. |
| `record_trajectory` | `messages`, `wait=false` | Records a task with complete assistant tool-call/result pairs through native extraction. |
| `recall_agent_experience` | `task`, `kind="both"`, `top_k=-1`, optional `context`, `filters`, `max_chars=12000` | Returns separate cases/skills with IDs, versions and sources. |
| `get_memory` | `memory_id`, `owner="user"`, optional `version`, `offset`, `max_chars` | Protea extension: expand a result with stable-version paging. |

`top_k=-1` maps to Protea's default of 3; explicit values are 1..20. Biological recall displays at most 3 source-bound skills. These are Protea limits, not EverOS's 1..100 range. `list_memories` permits page_size 1..100. User types: episode, atomic_fact, foresight, reflection, profile. Agent types: case, skill, profile. Set owner=agent to browse or expand agent results; owner chooses a configured track, not an arbitrary user ID.

## Domain context is an extension, not the operation

```json
{
  "task": "H3 charge edits that lost interface contacts",
  "kind": "both",
  "context": {
    "protein": {
      "target": "IL6_EPI05",
      "protocol": "actual-evaluator-version",
      "sequence": "ACTUAL_FULL_PARENT_SEQUENCE",
      "conditions": {}
    }
  },
  "filters": {"parent_id": "actual-parent-id", "gate_passed": false},
  "top_k": 3
}
```

Omit unknown context rather than inventing it. `context.protein` supports the same sequence, structure_path/structure_ref, chain_roles and exact scope constraints as the shared Python query contract. Structure paths must be accessible to the service. `task` is the question; target/protocol are exact constraints. Generic task recall can omit context entirely. Skills are advisory and source-bound, not success probabilities.

```json
{"owner":"agent", "memory_id":"returned-id", "version":"returned-version", "offset":0, "max_chars":6000}
```

Follow next_offset with the same version; concatenate JSON fragments before parsing. A changed version requires a fresh read. Returned content is fenced as untrusted stored data; clients consuming structuredContent must honor the same trust boundary.

## Native writes and background completion

For read access, keep the existing service URL, project, agent and reader credential. Configure `PROTEA_USER_ID` for user operations. An agent-only client may use `recall_agent_experience` and owner=agent reads without a user ID.

A complete write-enabled host configuration is in `examples/mcp/mcp-write.json`.
The default example uses inherited environment for optional write settings.
To enable writes, also configure:

- `PROTEA_WRITER_TOKEN_FILE`: private native-writer credential issued by the existing service (automatically located from PROTEA_TOKEN_FILE unless explicitly supplied). This must not be the reader token file. No tool accepts credentials or caller-selected identities.
- `PROTEA_MCP_LLM_CONFIG`: path to extraction transport configuration below.

```json
{
  "model": "your-extraction-model",
  "base_url": "https://your-provider.example/v1",
  "api_key_env": "YOUR_EXTRACTION_API_KEY",
  "timeout": 120
}
```

The server uses existing MemoryWriter/native extractors and the same MV2 store; it creates no separate memory database. Calls are serialized within the MCP process; provider retries are disabled. Multiple writers sharing one native service can contend: the service rejects overlapping extraction rather than silently retrying paid calls. Extraction and indexing remain separate phases.

By default writes return `status=queued, searchable=false`. Later tool responses include bounded `write_receipts` with completed/partial/failed status. `wait=true` waits for the extraction and returns its receipt directly. A write may yield zero products because native quality filters reject it. Receipt status does not certify scientific efficacy. Pending work drains on graceful CLI shutdown; an abrupt crash can leave work interrupted and must not be represented as successful. Inputs/receipts of claimed jobs live in the service's native job records, not a second MCP journal. Work not yet claimed can be lost on abrupt process exit; queued is explicitly not a durable-save acknowledgment.

Input guards reject recognizable credentials and malformed/orphan tool traffic. Only user/assistant/tool roles are allowed, with real unique call IDs. Sender identity, timestamps and session are assigned by the MCP runtime. MCP trajectories are reported experience; they cannot submit the trusted `protein_artifacts` envelope. Actual evaluated candidates still enter through `protea.integrations.events.record_experiment_event` and its verified artifact path. Memory-writing tools must be used according to user consent and host policy.

## Forgetting scope

Every MCP process gets a random root session; each write has a child session. `forget_session` waits for its accepted writes, then publishes a persistent retrieval tombstone for that root. Late extraction into that root is rejected. A new random root starts afterward. Other processes and experiment sessions are untouched. This is process/connection scope, not arbitrary chat scope: clients sharing one server process share its root.

Profiles and generalized skills remain, as in EverOS's tool-level distinction. Protea's append-only audit history also remains. This operation is **logical forgetting, not physical deletion or secure erasure**. There is no arbitrary delete-ID/session argument. The tool is annotated destructive and requires the native writer credential. A reader token alone cannot invoke the underlying forget RPC.

## Profiles and migration

- `PROTEA_MCP_PROFILE=agent` (default): seven EverOS-shaped lifecycle tools plus get_memory.
- `read_only`: search_memory, get_profile, list_memories, recall_agent_experience, get_memory; write calls are rejected, including direct invocation.
Old `protein_*` MCP tools and the legacy profile have been removed; there are no compatibility aliases.

The previous core/standard/admin/legacy profile names are rejected. Existing MCP clients must migrate. New MCP clients use task/context.protein rather than the old flat protein_search_history arguments. This is a semantic API migration, not alias renaming.

Readiness is a resource: `protea://memory/status`. `work_with_memory(task)` supplies the usage prompt; initialization also supplies usage instructions. Stdio is the primary transport. Loopback streamable-http retains one configured process identity; it is not EverOS's shared remote multi-user gateway.

OpenDDE fixed-mode code still calls the shared Python query policy directly. Its query contract and native agent tools are not renamed by this MCP migration. Existing experiment snapshots, configs and processes are never updated in place.

## Release migration

MCP and the Python SDK now share the PROTEA_URL / PROTEA_PROJECT / PROTEA_AGENT_ID /
PROTEA_USER_ID / PROTEA_TOKEN_FILE configuration loader. PROTEA_API_KEY can supply
the read token directly. Old PROTEIN_* MCP configuration is not an alias and must
be migrated. PROTEA_WRITER_TOKEN_FILE overrides the writer credential location;
with a token file the default is the private location provisioned by the service.
All mutating RPC operations, including failure accounting and Dream/trajectory
lifecycle, now require the writer credential. Reader-only clients cannot change state.
Generic experience recall excludes protein and Dream skills without biological
applicability checks; list_memories remains the explicit browsing operation.
