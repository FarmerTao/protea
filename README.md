# Protein Memory

Local, evidence-linked memory for agents doing protein design and other tool-based
work. General and protein tasks share one **AgentCase** and one extraction entry
point. Protein cases additionally bind real sequences, archived structures and
native interface groups to the recorded experience.

The system keeps observations, interpretations and advisory skills distinct.
Similarity and historical replay do not establish biological benefit.

## How it works

```text
Host conversation and tool results
              |
     Case extraction and evidence review
              |
     MV2 records + immutable artifact blobs
              |
   Text / sequence / interface retrieval
              |
   Applicable cases and skills in the next task
```

- **Extraction:** a pinned EverAlgo source fork, using the host's provider/model.
- **Storage and text retrieval:** the local protea-mv2 fork and a verified BGE model.
- **Protein retrieval:** MMseqs2 for sequences; Foldseek for explicit dimer interfaces;
  Biotite for structure parsing.
- **Learning:** source-bound skills and Dream's verified, budgeted historical replay.
- **Integration:** loopback HTTP, a Python client, MCP and OpenDDE Harness.

## Install from source

The supported Python version is **3.12**. Native storage is built from the bundled
Rust source; it is not interchangeable with the upstream `memvid-sdk` distribution.
Linux is the currently tested development target.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and
[Rust/rustup](https://rustup.rs/), then run from this checkout:

```bash
uv sync --locked --extra mcp
uv run python -m protein_memory --help
uv run python examples/basic_usage.py
```

The first install needs network access for dependencies and native build inputs.
The Rust toolchain is pinned in `src/native/mv2/rust-toolchain.toml`.
See [native builds](docs/NATIVE_BUILD.md) for prerequisites and offline builds.
The example uses synthetic observations and a non-semantic fixture embedder; it
needs neither a model API key nor downloaded model weights.

## Run the service

Provision a local BGE-small-en-v1.5 model directory, create a token file, and bind
the service to explicit identities:

```bash
mkdir -p .runtime
uv run python -c 'import pathlib,secrets; p=pathlib.Path(".runtime/token"); p.write_text(secrets.token_urlsafe(32)); p.chmod(0o600)'
uv run protein-memory \
  --root .runtime/memory --project demo --user-id researcher --agent-id designer \
  --model-dir /path/to/bge-small-en-v1.5 --token-file .runtime/token
```

The service listens on loopback only. Runtime model downloads are disabled. Add
`--artifact-root /path/to/structures` for explicitly permitted structure inputs.
Sequence and interface search additionally need MMseqs2 and Foldseek; configure
`PROTEIN_MEMORY_MMSEQS` and `PROTEIN_MEMORY_FOLDSEEK` when they are not on `PATH`.

```python
from protein_memory import ProteaClient

client = ProteaClient(
    "http://127.0.0.1:18805", token="read-the-local-token-file",
    project="demo", agent_id="designer", user_id="researcher",
)
cases = client.recall(query="Recorded failures and limitations", target="target-name")
```

See [Quick start](QUICKSTART.md) for environment-based clients, extraction and
multimodal queries. New automatic workflows use canonical AgentCases; the
low-level `ProteinMemory` class remains an observation/archive API.

## Repository layout

| Path | Responsibility |
| --- | --- |
| `src/protein_memory/client.py`, `server.py` | Public client and local RPC boundary |
| `src/protein_memory/memory/` | Extraction, model I/O, evidence review and learning |
| `src/protein_memory/retrieval/` | Text, sequence and interface search adapters |
| `src/protein_memory/storage/` | Canonical products, raw observations and immutable blobs |
| `src/protein_memory/integrations/` | Host adapter and design observation recording |
| `src/protein_memory/mcp/` | External tool schema and dispatch |
| `src/protein_memory/memory/{agent,user,boundary}/` | Native memory extraction and segmentation algorithms |
| `src/protein_memory/llm/`, `schemas/`, `utils/` | Model contracts, shared memory types and text utilities |
| `docs/provenance/`, `licenses/` | Original source attribution, hashes and licenses |
| `src/native/mv2/` | Native storage fork, including the HNSW patch |
| `tests/`, `examples/`, `scripts/` | Regressions, runnable usage and maintenance checks |
| `docs/` | Current guides; `archive/` for historical reports |

## Develop and verify

```bash
make check     # repository invariants, lint and formatting
make test      # offline regression suite; native storage is real
make build    # wheel and source distribution
```

The default suite uses controlled model responses; optional host/native-tool
checks are described in [Contributing](CONTRIBUTING.md). See the
[documentation index](docs/README.md), [architecture](docs/ARCHITECTURE.md) and
[unified Case contract](docs/UNIFIED_AGENT_CASE.md).

## Breaking changes and evidence limits

Version 0.5 removes legacy Case, family-summary and standalone case-consolidation
APIs. Only canonical AgentCase extraction and retrieval remain. Raw design
observations use their own evidence namespace; they are not alternative Cases.
Existing archives are not migrated or rewritten. Start a new memory bank for the
new workflow; historical evidence remains in its original frozen archive.
Structural similarity supports explicit dimer interfaces. Tests establish software
behavior, not biological benefit or real-model extraction quality.

## License

[Apache-2.0](LICENSE). Bundled code retains its own notices and licenses; see
[third-party notices](THIRD_PARTY_NOTICES.md).
