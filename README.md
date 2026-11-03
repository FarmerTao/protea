# Protein Memory

Local MV2 protein design memory with scoped evidence, multi-modal retrieval (fastembed + MMseqs2 + Foldseek), tool-boundary attempt lineage tracking, and verified Dream replay.

## Features

- **Single-Writer Local MV2 Archive**: Immutable records, verified external blob references, and scoped `user` / `agent` partitions (`memory.mv2`).
- **Multi-Modal Retrieval**: Semantic text search (`fastembed` + MV2), sequence search (`MMseqs2`), and interface-aware 3D structure search (`Foldseek` + `gemmi`).
- **Chain-of-Evidence Validation**: `EvidenceReference` and `ApplicabilityValidator` verify parent/child sequence edits and similarity before injecting skills.
- **Tool-Boundary Trajectory Recording (`TrajectoryStore`)**: Derives parent-child lineage directly from tool input/output sequence and structure hashes—usable by any coding or protein design agent via `ProteaClient`.
- **Verified Dream Replay (`mv2_dream` + `replay_verifier`)**: Background trajectory replay that distills advisory skills and independently verifies every replay step, view hash, and holdout split before publication.

Storage now uses **MV2 + immutable raw blobs**; legacy embedded attachments require explicit migration. See [storage layout, browsing CSV and backup rules](docs/BLOB_STORAGE.md).

## Install

Requires Python ≥ 3.10, and a Rust toolchain (`cargo`), because `protea-mv2` is
built from `vendor/protea-mv2`. From this repository:

```bash
# Create / sync the project environment (builds protea-mv2 from ./vendor via uv.lock)
uv sync

# Or editable install with pip into an existing venv:
#   python -m venv .venv && source .venv/bin/activate
#   pip install -e ".[structures,mcp]"
```

The build fetches Rust crates from crates.io on a fresh clone. For a machine
without network access, provision the crates once and switch to the vendored
source config:

```bash
cd vendor/protea-mv2 && cargo vendor cargo-vendor
cp .cargo/config.toml.offline .cargo/config.toml   # git-ignored, local only
```

Optional system binaries (only needed for sequence / structure search):

- `mmseqs` — override with `PROTEIN_MEMORY_MMSEQS`
- `foldseek` — override with `PROTEIN_MEMORY_FOLDSEEK`

OpenDDE Harness plugin entry (see `opendde-harness-plugin.toml`):

`protein_memory.integrations.harness:make_backend`

### Smoke check

```bash
protein-memory --help
python -c "from protein_memory import ProteinMemory; from protein_memory.integrations.harness import make_backend; print(ProteinMemory, make_backend)"
python examples/basic_usage.py   # uses a stub embedder; always offline-safe
```

Production / RPC semantic search needs a verified local BGE directory via
`--model-dir` / `PROTEIN_MEMORY_EMBEDDING_DIR` (automatic downloads are disabled).

Equivalent module entry points: `python -m protein_memory --help` and `python -m protein_memory.server --help`.

## Quick Start

### 1. Direct Python API (`ProteinMemory`)

```python
from pathlib import Path
from protein_memory import ProteinMemory

with ProteinMemory(Path("./my_memory"), owner_type="agent", owner_id="designer") as mem:
    case_id = mem.add_case({
        "description": "IL6 binder with D102F mutation",
        "target": "IL6",
        "protocol": "af2-v1",
        "sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTFS",
        "parent_sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTDS",
        "child_sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTFS",
        "outcome": {"loss_change": -2.3, "success": True},
    })

    # Text, sequence, structure, or RRF multi-modal search
    hits = mem.search_by_text("IL6 binder", top_k=5, target="IL6")
    seq_hits = mem.search_by_sequence("EVQLVESGGGLVQPGGSLRLSCAASGFTFS", min_identity=0.7)

    # Validate applicable skills against a new parent sequence
    skills = mem.get_validated_skills({
        "parent_sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTDS",
        "target": "IL6",
    })
```

### 2. Local RPC Service & Universal Agent Client (`server.py` / `client.py`)

Start the loopback-only single-writer service:

```bash
python -m protein_memory.server \
  --root ./my_memory \
  --project il6-campaign \
  --user-id researcher \
  --agent-id coding-agent \
  --model-dir /path/to/local/fastembed_model \
  --token-file ./token.txt \
  --port 18805
```

Record tool attempts from any agent (lineage is derived automatically from `inputs` -> `output` hashes):

```python
from protein_memory.client import ProteaClient

client = ProteaClient("http://127.0.0.1:18805", token="...", project="il6-campaign", agent_id="coding-agent")

s = client.call(
    "trajectory_open",
    target="IL6",
    objective={"metric": "ipae", "direction": "lower", "evaluator": "af2", "evaluator_version": "2.3", "cost_unit": "gpu_s"},
    root={"sequence": "EVQLVESGGGLVQPGGSLRLSCAAS"},
    root_utility=9.0,
)

client.call(
    "trajectory_record",
    session_id=s["session_id"],
    tool="proteinmpnn",
    inputs=[{"sequence": "EVQLVESGGGLVQPGGSLRLSCAAS"}],
    output={"sequence": "EVQLAESGGGLVQPGGSLRLSCAAS"},
    utility=7.5,
    cost=10.0,
)

client.call("trajectory_close", session_id=s["session_id"])
client.call("trajectory_submit", session_id=s["session_id"], budget=4)
```

## Architecture

```text
src/protein_memory/
├── protein_memory.py          # Core ProteinMemory facade (cases, skills, multi-modal search)
├── server.py                  # Loopback HTTP RPC server (LocalService)
├── client.py                  # Zero-dependency loopback RPC client (Python & CLI)
├── storage/
│   ├── mv2.py                 # Single-writer MV2Archive over protea-mv2
│   ├── evidence_reference.py  # Sequence-diff reconstruction & applicability checks
│   └── skill_with_evidence.py # Skill provenance & serialization
├── memory/
│   ├── trajectory.py          # Tool-boundary attempt recorder & hash-lineage tree builder
│   ├── mv2_dream.py           # MV2-backed Dream queue, worker, and skill publisher
│   ├── trajectory_dream.py    # Pure recorded-tree replay & skill proposal engine
│   └── replay_verifier.py     # Independent step-by-step replay & leak verifier
├── retrieval/
│   ├── mmseqs.py              # MMseqs2 sequence search & clustering
│   ├── foldseek.py            # Foldseek 3Di/TM-align interface structure search
│   └── interactions.py        # Atomic interaction contact profiling (gemmi)
├── validation/
│   └── applicability_validator.py
├── integrations/
│   └── harness.py             # OpenDDE Harness MemoryBackend & tool plugin
└── mcp/
    ├── spec.py                # Read/consult-only MCP tool contract
    └── server.py              # Stdio / Streamable-HTTP MCP server
```

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Document index: [docs/README.md](docs/README.md).

## Testing

```bash
.venv/bin/pytest
```
