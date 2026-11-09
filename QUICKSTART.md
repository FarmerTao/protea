# Quick start

Install the project using the [README](README.md#install-from-source). The examples
below use the canonical AgentCase client. Start with a fresh memory bank.

## Offline observation example

```bash
uv run python examples/basic_usage.py
```

This creates and reopens a temporary MV2 archive with synthetic observations and
a fixture embedder. It demonstrates persistence and identity isolation, not
semantic or biological quality.

## Connect to a running service

Start the service as shown in the [README](README.md#run-the-service), then set:

```bash
export PROTEA_URL=http://127.0.0.1:18805
export PROTEA_TOKEN_FILE=.runtime/token
export PROTEA_PROJECT=demo
export PROTEA_AGENT_ID=designer
export PROTEA_USER_ID=researcher
uv run python examples/client_usage.py --target target-name --query 'Recorded failures'
```

`PROTEA_URL`, `PROTEA_PROJECT`, `PROTEA_AGENT_ID`, `PROTEA_USER_ID` and the token
configuration are shared by the Python SDK and MCP. Other PROTEA_* variables
configure local embedding and native-tool execution.

## Extract experiences with the host provider

The provider must implement async `chat(**request)` and return the host response
contract, including content/tool calls and a finish reason. Extraction reuses the
host model and does not load credentials or silently choose another model.

```python
from protea import ProteaClient

client = ProteaClient.from_env()
# In your async host code, using its actual recorded conversation/tool messages:
result = await client.extract_conversation(
    session_id="run-001", messages=recorded_messages,
    provider=host_provider, model=host_model,
    metadata={"is_final": True},
)
```

Protein tool outputs carry an explicit `protein_artifacts` manifest. See the
[complete contract](docs/UNIFIED_AGENT_CASE.md) before constructing one; model
prose and guessed file paths are not accepted as artifact evidence. Finalize a
session explicitly to extract its retained tail. Failed extraction jobs remain
visible and are not automatically retried.

## Retrieve canonical cases and skills

```python
hits = client.recall(
    query="Prior failures under these constraints", mode="multi_modal",
    target="target-name", protocol="host-evaluator-version",
    sequence="ACDEFGHIK", conditions={"design_type": "minibinder"},
    include_skills=True, top_k=5,
)
for hit in hits:
    print(hit["memory_type"], hit["content"])
    full_record = client.get(hit["case_id"])
```

Use the actual target, protocol, full conditions and sequence from the current
task. Protein skills require a biological source-case match and exact supplied
conditions. An empty result is valid. Structure queries also require an allowed
`structure_path` and explicit `chain_roles`.

## Harness and MCP

The plugin manifest is `opendde-harness-plugin.toml`; its backend factory remains
`protea.integrations.harness:make_backend`. The host owns evaluator
protocol identity and binds the active model to the backend.

For MCP, use `uv run python -m protea.mcp.server --help`. The default interface
provides user memory and agent experience operations, including writes and scoped
forgetting. Writes require the private writer credential and extraction model
configuration; `PROTEA_MCP_PROFILE=read_only` exposes only reads. See the
[MCP interface](docs/MCP_INTERFACE.md) for the full contract and migration.
