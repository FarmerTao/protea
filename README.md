# Protea

<p align="center"><img src="docs/assets/protea-logo.png" alt="Protea — a tea cup with protein ribbon steam" width="640"></p>

**Evidence-linked memory for protein-design agents.**

Protea is local, evidence-linked memory for agents doing protein design and other tool-based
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
  Biotite for structure parsing. Within a verified interface family, recorded design
  scope and skill declarations can form semantic subclusters using the EverAlgo
  cosine clusterer and the configured BGE model.
- **Learning:** source-bound skills and Dream's verified, budgeted historical replay.
- **Integration:** loopback HTTP, a Python client, MCP and OpenDDE Harness.

See [query modes and plugin integration](docs/QUERY_MODES.md) for agent-controlled MCP tools, fixed per-cycle Harness retrieval, and experiment event recording.

## Install from source

The supported Python version is **3.12**. Native storage is built from the bundled
Rust source; it is not interchangeable with the upstream `memvid-sdk` distribution.
Linux is the currently tested development target.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and
[Rust/rustup](https://rustup.rs/), then run from this checkout:

```bash
uv sync --locked --extra mcp
uv run python -m protea --help
uv run python examples/basic_usage.py
```

The first install needs network access for dependencies and native build inputs.
The Rust toolchain is pinned in `src/protea/storage/mv2/rust-toolchain.toml`.
See [native builds](docs/NATIVE_BUILD.md) for prerequisites and offline builds.
The example uses synthetic observations and a non-semantic fixture embedder; it
needs neither a model API key nor downloaded model weights.

## Run the service

Provision a local BGE-small-en-v1.5 model directory, create a token file, and bind
the service to explicit identities:

```bash
mkdir -p .runtime
uv run python -c 'import pathlib,secrets; p=pathlib.Path(".runtime/token"); p.write_text(secrets.token_urlsafe(32)); p.chmod(0o600)'
uv run protea \
  --root .runtime/memory --project demo --user-id researcher --agent-id designer \
  --model-dir /path/to/bge-small-en-v1.5 --token-file .runtime/token
```

The service listens on loopback only. Runtime model downloads are disabled. Add
`--artifact-root /path/to/structures` for explicitly permitted structure inputs.
Sequence and interface search additionally need MMseqs2 and Foldseek; configure
`PROTEA_MMSEQS` and `PROTEA_FOLDSEEK` when they are not on `PATH`.

```python
from protea import ProteaClient

client = ProteaClient(
    "http://127.0.0.1:18805", token="read-the-local-token-file",
    project="demo", agent_id="designer", user_id="researcher",
)
cases = client.recall(query="Recorded failures and limitations", target="target-name")
```

See [Quick start](QUICKSTART.md) for environment-based clients, extraction and
multimodal queries. New automatic workflows use canonical AgentCases; the
low-level `ProteaMemory` class remains an observation/archive API.

## Repository layout

| Path | Responsibility |
| --- | --- |
| `src/protea/client.py`, `server.py` | Public client and local RPC boundary |
| `src/protea/memory/` | Extraction, model I/O, evidence review and learning |
| `src/protea/retrieval/` | Text, sequence and interface search adapters |
| `src/protea/storage/` | Canonical products, raw observations and immutable blobs |
| `src/protea/integrations/` | Host adapter and design observation recording |
| `src/protea/mcp/` | External tool schema and dispatch |
| `src/protea/memory/{agent,user,boundary}/` | Native memory extraction and segmentation algorithms |
| `src/protea/llm/`, `schemas/`, `utils/` | Model contracts, shared memory types and text utilities |
| `docs/provenance/`, `licenses/` | Original source attribution, hashes and licenses |
| `src/protea/storage/mv2/` | Native storage fork, including the HNSW patch |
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


### Native skill publication

The service creates a private (0600) credential under `$XDG_STATE_HOME/protea/native-writers`
(default `~/.local/state/protea/native-writers`), keyed by the resolved token-file path.
Keep this private directory outside all configured artifact roots.
Only trusted extraction hosts should receive this credential. Harness and `ProteaClient.from_env()`
load it for `memory_begin` and `memory_commit`. A separately configured Python host can pass
`writer_token_file=` to `ProteaClient`. Tool readers need only the ordinary RPC bearer.
Upgrade server and extraction hosts together. An ordinary bearer cannot claim extraction work or publish native products.

New cluster skills carry `skill_origin`, linking the accepted AgentSkillExtractor operation and its
source case to the extraction job. Protein cases retain their evidence review. Older immutable skills
keep the metadata originally recorded. A skill origin identifies its publication path and does not
establish experimental benefit. Extraction call receipts count misplaced add-operation confidence
values under `confidence_relocations`; historical receipts may lack this counter.

## Scope and limitations

Protea is research software. Predictions, interface similarity and advisory skills
are not experimentally validated biological claims. The test suite covers storage,
contracts and failure handling; it does not establish a memory-quality advantage.

- Semantic subclusters are evidence annotations. They do not yet select the skill
  extractor's supporting cases. Missing action semantics are marked unavailable.
- External Harness checks require a separately installed OpenDDE Harness. Native
  sequence/interface tools and model weights are provisioned separately.
- The project is renamed to `protea`: use `from protea import ProteaClient,
  ProteaMemory`, `python -m protea`, and the `protea` CLI. No old-package shim is
  supplied. Follow the environment names in [Quick start](QUICKSTART.md).
- Installation instructions refer to this source checkout; they do not imply a
  verified public package-index release.

## Project resources

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) ·
[Release checklist](docs/RELEASING.md) · [Changelog](CHANGELOG.md) ·
[Third-party notices](THIRD_PARTY_NOTICES.md)

The tea-and-protein logo was generated for Protea with an AI image tool. The source
asset is in `docs/assets/`; it is illustrative and carries no scientific meaning.

## Benchmarks

Harbor evaluation configurations, adapters and Docker recipes are in [benchmarks/](benchmarks/README.md).
