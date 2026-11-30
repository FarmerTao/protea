<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/protea-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/protea-logo.png">
    <img alt="Protea — a tea cup with protein ribbon steam" src="docs/assets/protea-logo.png" width="480">
  </picture>
</p>

<h3 align="center">Evidence-linked local memory for protein-design agents</h3>

<p align="center">
  Unifies general and protein-design agent experience into a single canonical <strong>AgentCase</strong>—binding sequences, archived structures, and dimer interfaces to local multimodal recall.
</p>

<p align="center">
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.12-1F4E29?style=flat-square" alt="Python 3.12"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-5E8342?style=flat-square" alt="License Apache-2.0"></a>
  <a href="https://github.com/FarmerTao/protea/releases"><img src="https://img.shields.io/badge/storage-protea--mv2-C97E24?style=flat-square" alt="Storage protea-mv2"></a>
  <a href="https://github.com/FarmerTao/protea/releases"><img src="https://img.shields.io/badge/wheels-linux--x86__64%20%7C%20macOS--arm64-2D3748?style=flat-square" alt="Prebuilt Wheels"></a>
  <a href="docs/MCP_INTERFACE.md"><img src="https://img.shields.io/badge/interfaces-Python%20%C2%B7%20HTTP%20%C2%B7%20MCP-1F4E29?style=flat-square" alt="Interfaces Python, HTTP, MCP"></a>
</p>

<p align="center">
  <a href="#how-it-works">How It Works</a> &nbsp;&middot;&nbsp;
  <a href="#install">Install</a> &nbsp;&middot;&nbsp;
  <a href="#quick-start">Quick Start</a> &nbsp;&middot;&nbsp;
  <a href="#interfaces--benchmarks">Interfaces</a> &nbsp;&middot;&nbsp;
  <a href="#development">Development</a> &nbsp;&middot;&nbsp;
  <a href="docs/README.md">Docs</a>
</p>

---

> [!NOTE]
> Protea keeps **observations**, **extracted interpretations (`AgentCase`)**, and **advisory skills** strictly distinct. Sequence or interface similarity and historical replay record computational experience—they do not establish experimental biological benefit.

## How It Works

General and protein-design tasks share one **AgentCase** schema and one extraction entry point. Protein cases additionally bind real sequences, immutable structure artifacts, and native dimer interface groups to each recorded experience.

```mermaid
flowchart LR
    A["Conversation & Tool Outputs"] --> B["Case Extraction & Evidence Review"]
    B --> C[("MV2 Archive + Immutable Blobs")]
    C --> D["Multimodal Recall (Text, Sequence, Interface)"]
    D --> E["Applicable Cases & Advisory Skills"]
```

| Layer | Engine | Responsibility |
| :--- | :--- | :--- |
| **Extraction** | Pinned EverAlgo source fork (host LLM) | Segments conversations and extracts evidence-reviewed `AgentCase` records |
| **Storage & Text Recall** | Local `protea-mv2` fork + verified BGE model | Single-file MV2 archive with HNSW vector search and immutable artifact blobs |
| **Protein Recall** | MMseqs2 &middot; Foldseek &middot; Biotite | Sequence search, explicit dimer interface search, and semantic subclustering within interface families via cosine clustering + BGE |
| **Skill Learning** | Source-bound skill extraction | Distills provenance-linked advisory skills (`skill_origin`) from accepted conversation extractions |
| **Interfaces** | Loopback HTTP &middot; Python SDK &middot; MCP | Local RPC server, typed `ProteaClient`, agent-controlled MCP tools, and host plugin adapters |

See [Query Modes & Integration](docs/QUERY_MODES.md) for agent-controlled MCP tools, scheduled retrieval hooks, and experiment event recording.

---

## Install

Protea targets **Python 3.12** and uses a custom native storage package (`protea-mv2`) that is not interchangeable with upstream `memvid-sdk`.

| Platform | Native Storage (`protea-mv2`) | Prerequisites |
| :--- | :--- | :--- |
| **Linux x86-64** & **Apple Silicon macOS** | Prebuilt wheel downloaded automatically from [GitHub Releases](https://github.com/FarmerTao/protea/releases) | [`uv`](https://docs.astral.sh/uv/getting-started/installation/) |
| **Other platforms / custom builds** | Compiled from `src/protea/storage/mv2` using the pinned toolchain (`rust-toolchain.toml`) | [`uv`](https://docs.astral.sh/uv/getting-started/installation/) + [`Rust / rustup`](https://rustup.rs/) |

Install from a source checkout and run the self-contained smoke example:

```bash
uv sync --locked --extra mcp
uv run python -m protea --help
uv run python examples/basic_usage.py
```

> [!TIP]
> The first install requires network access for Python dependencies and native wheel/build inputs; see [Native Builds](docs/NATIVE_BUILD.md) for prerequisites and offline builds. `examples/basic_usage.py` runs completely offline using synthetic observations and a fixture embedder—no LLM API key or model weights required.

---

## Quick Start

### 1. Start the loopback service

Provision a local `bge-small-en-v1.5` directory, generate a local bearer token (`0600`), and bind the service to explicit identities:

```bash
mkdir -p .runtime
uv run python -c 'import pathlib, secrets; p = pathlib.Path(".runtime/token"); p.write_text(secrets.token_urlsafe(32)); p.chmod(0o600)'

uv run protea \
  --root .runtime/memory \
  --project demo \
  --user-id researcher \
  --agent-id designer \
  --model-dir /path/to/bge-small-en-v1.5 \
  --token-file .runtime/token
```

The service listens on loopback only with runtime model downloads disabled:

- **Structure artifacts:** pass `--artifact-root /path/to/structures` to allowlist directories for structure ingestion.
- **Sequence & interface recall:** install MMseqs2 and Foldseek on `PATH`, or point `PROTEA_MMSEQS` and `PROTEA_FOLDSEEK` to their executables.

### 2. Recall cases from Python

```python
from protea import ProteaClient

client = ProteaClient(
    "http://127.0.0.1:18805",
    token="read-the-local-token-file",
    project="demo",
    agent_id="designer",
    user_id="researcher",
)

cases = client.recall(
    query="Recorded failures and limitations",
    target="target-name",
)
```

See [Quick Start](QUICKSTART.md) for environment-based clients, extraction workflows, and multimodal queries. New automatic workflows use canonical `AgentCase` records; the low-level `ProteaMemory` class remains available as an observation/archive API.

<details>
<summary><strong>Native skill publication &amp; writer credentials</strong></summary>

<br>

The service creates a private (`0600`) writer credential under `$XDG_STATE_HOME/protea/native-writers` (default `~/.local/state/protea/native-writers`), keyed by the resolved `--token-file` path.

- Keep this credential directory **outside all configured `--artifact-root` paths**, and expose it only to trusted extraction hosts.
- `ProteaClient.from_env()` and integrated host adapters load it automatically for `memory_begin` and `memory_commit`; custom Python hosts can pass `writer_token_file=` to `ProteaClient`.
- Read-only tool callers need only the ordinary RPC bearer token and cannot claim extraction work or publish native products. Upgrade servers and extraction hosts together.
- Newly published cluster skills carry `skill_origin` linking the accepted `AgentSkillExtractor` operation and source case to the extraction job, while protein cases retain their evidence review and older immutable skills preserve original metadata. Extraction call receipts record misplaced add-operation confidence values under `confidence_relocations` (older receipts may omit this field).

</details>

---

## Interfaces & Benchmarks

| Surface | Description | Reference |
| :--- | :--- | :--- |
| **Python SDK & HTTP RPC** | Typed `ProteaClient`, loopback bearer-authenticated service, and low-level `ProteaMemory` archive API | [Quick Start](QUICKSTART.md) |
| **MCP Server** | Agent-controlled memory tools exposed over Model Context Protocol | [MCP Interface](docs/MCP_INTERFACE.md) |
| **Host Adapters & Query Modes** | Pluggable host integrations, fixed-cycle retrieval hooks, and experiment event recording | [Query Modes](docs/QUERY_MODES.md) |
| **Harbor Benchmarks** | Evaluation configurations, adapters, and Docker recipes | [Benchmarks](benchmarks/README.md) |

---

## Development

```bash
make check    # repository invariants, lint, and formatting
make test     # offline regression suite against real native MV2 storage
make build    # wheel and source distribution
```

The default suite uses controlled model responses; optional host and native-tool checks are documented in [Contributing](CONTRIBUTING.md). For deeper design specs, see the [Documentation Index](docs/README.md), [Architecture](docs/ARCHITECTURE.md), and [Unified AgentCase Contract](docs/UNIFIED_AGENT_CASE.md).

<details>
<summary><strong>Repository layout</strong></summary>

<br>

| Path | Responsibility |
| :--- | :--- |
| `src/protea/client.py`, `server.py` | Public client and local RPC boundary |
| `src/protea/memory/` | Extraction, model I/O, evidence review, and skill learning |
| `src/protea/memory/{agent,user,boundary}/` | Native memory extraction and segmentation algorithms |
| `src/protea/retrieval/` | Text, sequence, and dimer-interface search adapters |
| `src/protea/storage/` | Canonical products, raw observations, and immutable blobs |
| `src/protea/storage/mv2/` | Native Rust/MV2 storage fork, including the HNSW patch |
| `src/protea/integrations/` | Host adapters and design observation recording |
| `src/protea/mcp/` | External MCP tool schemas and dispatch |
| `src/protea/llm/`, `schemas/`, `utils/` | Model contracts, shared memory types, and text utilities |
| `docs/provenance/`, `licenses/` | Upstream attribution, file hashes, and licenses |
| `tests/`, `examples/`, `scripts/` | Offline regressions, runnable usage, and invariant checks |
| `docs/` | Current guides (`archive/` holds historical reports) |

</details>

---

## Compatibility & Scope

> [!WARNING]
> **v0.5 breaking changes:** Legacy `Case`, family-summary, and standalone case-consolidation APIs have been removed. Only canonical `AgentCase` extraction and retrieval remain, and raw design observations live in their own evidence namespace. Existing archives are **not** migrated or rewritten—start a new memory bank for v0.5 workflows while keeping historical evidence in its original frozen archive.

Protea is research software. Predictions, interface similarity, and advisory skills are not experimentally validated biological claims; automated tests verify storage, contracts, and failure handling rather than biological benefit or real-model extraction quality.

- **Subclusters:** semantic subclusters serve as evidence annotations and do not yet select supporting cases for skill extraction; missing action semantics are marked unavailable.
- **Structural scope:** structural similarity currently targets explicit dimer interfaces.
- **External tools:** MMseqs2, Foldseek, local BGE weights, and optional external host runtimes are provisioned separately.
- **Package name:** renamed to `protea` (`from protea import ProteaClient, ProteaMemory`, `python -m protea`, and the `protea` CLI) with no legacy compatibility shim; follow the environment variables in [Quick Start](QUICKSTART.md).
- **Distribution:** installation steps target this source checkout and its GitHub Release wheels and do not imply a PyPI release.

---

## Resources & License

<p align="center">
  <a href="CONTRIBUTING.md">Contributing</a> &nbsp;&middot;&nbsp;
  <a href="SECURITY.md">Security</a> &nbsp;&middot;&nbsp;
  <a href="docs/RELEASING.md">Release Checklist</a> &nbsp;&middot;&nbsp;
  <a href="CHANGELOG.md">Changelog</a> &nbsp;&middot;&nbsp;
  <a href="THIRD_PARTY_NOTICES.md">Third-Party Notices</a> &nbsp;&middot;&nbsp;
  <a href="LICENSE">Apache-2.0 License</a>
</p>

<p align="center">
  <sub>Licensed under <a href="LICENSE">Apache-2.0</a>; bundled components retain their respective notices in <a href="THIRD_PARTY_NOTICES.md">THIRD_PARTY_NOTICES.md</a>.<br>
  The tea-and-protein logo in <code>docs/assets/</code> was generated with an AI image tool for illustration and carries no scientific meaning.</sub>
</p>
