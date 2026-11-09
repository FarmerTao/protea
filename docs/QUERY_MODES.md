# Query modes and host integration

Protea uses one `protein-query-v1` contract for Python callers, MCP tools, and the
OpenDDE Harness adapter. Storage, case extraction, biological retrieval and skill
source bindings are shared. The caller controls when to query.

## MCP: user memory and agent experience

The MCP surface follows EverOS's user-memory/agent-experience split. Default tools:
`search_memory`, `add_memory`, `get_profile`, `list_memories`, `forget_session`,
`record_trajectory`, `recall_agent_experience`, and the Protea extension `get_memory`.
Read the complete [MCP interface and migration guide](MCP_INTERFACE.md) for signatures,
background write receipts, credentials, logical forgetting, and compatibility.

Start the existing service, then configure PROTEA_URL, PROTEA_PROJECT,
PROTEA_AGENT_ID, PROTEA_USER_ID, and PROTEA_TOKEN_FILE before running
`python -m protea.mcp.server`. User identity is needed for user-memory operations.
Writes additionally need PROTEA_WRITER_TOKEN_FILE and PROTEA_MCP_LLM_CONFIG.
Use PROTEA_MCP_PROFILE=read_only for a reader-only deployment.

Protein context is optional under `recall_agent_experience.context.protein`.
The Python query contract below remains the shared biological retrieval core;
its `query/context/budget` envelope is not the new MCP tool argument envelope.

## Shared query contract

```json
{
  "query": "Which edits on this parent lost the contact gate?",
  "context": {
    "target": "IL6_EPI05",
    "protocol": "the-host-evaluator-version",
    "sequence": "EVQL..."
  },
  "filters": {"parent_id": "parent-candidate-id", "gate_passed": false},
  "budget": {"top_k": 3, "max_chars": 12000, "max_skills": 1}
}
```

The sequence above is illustrative; supply the actual complete sequence. Target,
protocol and conditions are exact scope constraints when supplied. Conditions
currently match the full recorded object, not a partial dictionary. Omitting a
constraint broadens the search; a missing protocol is reported as unknown
comparability, never implicitly equal. `filters` are ANDed against the **same
candidate** before text/sequence/structure ranking. Supported fields:
`parent_id`, `candidate_id`, `gate_passed`, `outcome` (improved/equal/worsened/unavailable).
Outcome uses recorded objective/parent objective and optimization direction; it
does not imply gate passage, affinity, or causal efficacy. Filter on gate passage
separately when needed. Missing measurements remain unavailable. Natural-language
wording does not enforce filters or compute database aggregates.

Optional sequence input can be one sequence or up to sixteen separate chain
sequences. Structure input is either a service-visible `structure_path` under the
configured artifact roots, or `structure_ref` containing a returned `memory_id`,
`candidate_id` and `version`. The latter reuses a stored artifact without sharing
client filesystem paths. References do not upload files; a new remote structure
must first enter the service through a trusted host artifact workflow.

Legacy flat target/sequence/structure/protocol/conditions/top_k inputs remain
accepted. Conflicting flat and nested values are rejected. Explicit `mode` is
optional; biological lanes are inferred when context is present.

Search returns status, IDs, versions, bounded previews, modality matches,
protocol comparability, provenance and advisory source IDs. Cases precede skills;
skills are deduplicated and separately capped. `truncated` and `omitted_count`
make the response budget visible. Scores describe retrieval, not experiment success.

```json
{"memory_id": "returned-id", "version": "returned-version", "offset": 0, "max_chars": 6000}
```

Evidence content is a page of serialized canonical JSON, not independently
parseable JSON on each page. Concatenate pages in offset order to parse it.
Use `next_offset` and the **same version** for subsequent pages. On
`version_changed`, search/read again before combining content. Retired and missing
records have explicit statuses. RPC exceptions remain errors, not empty search.

Python clients use the identical envelope:

```python
result = client.search_history(query="failed edits", context={"target": "T", "protocol": "p"})
for hit in result["results"]:
    page = client.get_evidence(memory_id=hit["id"], version=hit["version"])
```

## OpenDDE Harness: fixed retrieval

With the Protea memory backend enabled, new design workflow configurations default
to fixed retrieval. Set the fields in the existing `design` YAML section:

```yaml
design:
  memory_query_mode: fixed       # fixed | agent | off
  memory_context_max_chars: 12000
```

- `fixed`: after deterministic parent selection, code constructs comparable-edit
  and failed-gate queries using the current parent, protocol and gate feedback.
  Source-bound skills are obtained with those cases, not through a free-standing
  request for generic advice. The policy deduplicates results and supplies at most
  three complete case summaries/comparison blocks and one source-bound skill.
  Blocks that exceed the budget are omitted with a receipt rather than silently
  truncated. Agent search tools are disabled in this mode.
- `agent`: the design model chooses its questions and reads evidence; the host
  binds parent sequence, structure and scope. Two search calls and four read calls
  per design invocation are allowed. A skill is eligible for declared application
  only after its full current-version content has been read.
- `off`: disables retrieval, not experiment recording or background extraction.
  Use the existing backend-disabled configuration for a no-memory control arm.

The query receipt records mode, questions, statuses and supplied/read IDs and
versions in workflow metadata and a `protein_design.memory_query` trace artifact. A repair attempt reuses the same evidence pack;
it does not silently issue more fixed searches. Unsupported optional memory
backends report retrieval unavailable and permit the design workflow to continue.
Existing frozen experiment source/configuration is not migrated or restarted.

## Plugins and other harnesses

`plugins/claude-code` is a local Claude Code plugin bundle containing a manifest,
MCP configuration and skill. Launch Claude Code from an environment with the four
variables above and a `python` that imports `protea.mcp.server`, then use:

```sh
claude --plugin-dir /absolute/path/to/protea/plugins/claude-code
```

For another MCP host, adapt `examples/mcp/mcp.json` to that host's configuration.
Environment interpolation is host-specific: replace references with configured
values or use inherited environment as supported. Set an absolute Python path
if the desktop host uses a different environment. Do not put token contents in
the plugin bundle. The skill can be installed using that host's skill mechanism;
MCP interoperability does not imply portable plugin manifest formats.

For code-driven hosts, use `ProteaClient.search_history/get_evidence`. Hosts can
reuse `design_evidence(RPCQueryStore(rpc), context=..., state=...)` when they want
the fixed policy. Identity belongs to connection configuration, not model tool
arguments. There is no global mutable “current parent” shared across requests.

For learning from new experiments, call
`protea.integrations.events.record_experiment_event` from the trusted evaluator
or tool-completion adapter. It accepts a stable event ID, experiment ID, timestamp
(milliseconds), tool name/inputs, target, protocol, conditions, and actual
candidate artifacts/evaluations. Supply input parents as well as child candidates
when comparing edits. Use the same event, timestamp and extraction configuration on retries; changed
content under the same event identity is rejected. The adapter
uses the existing extraction/artifact-validation path and returns its ingestion
receipt; it does not turn assistant prose into measured evidence. The caller
supplies the extraction provider/model and the configured writer-capable client.
Run/await this in a host-managed background task if it must not block design, and
persist failures rather than reporting success early. MCP record_trajectory saves reported task experience. It does not install this trusted
scientific event-recording lifecycle; evaluator artifacts still need the host adapter.
