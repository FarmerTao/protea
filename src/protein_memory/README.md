# Source layout

- `storage/`: immutable evidence, EverOS client and store compatibility.
- `memory/`: governance, evolution, Dream procedure construction and advisory retrieval.
- `retrieval/`: sequence/structure representations and indexes.
- `judging/`: typed Laya/Jev-compatible judgments and local serving.
- `adapters/`: tool schema/dispatcher, remote client, design and Harness integration.
- `diagnostics/`: telemetry, manifests and recorded-tree replay diagnostics.

`__init__.py` exposes the public API. Its `_LEGACY_MODULES` table maps old imports
(e.g. `protein_memory.evolution`) to the same canonical module object. New code
must import from the subpackages. `__main__.py` and `server.py` remain CLI/MCP
entry points; `laya_server.py` and `offline_dream.py` are thin legacy launch shims.
No database migration or import-time model initialization is introduced.
