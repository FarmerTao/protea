# scripts/

Operational helpers for Protein Memory.

`continuous.sh` was removed during the Protea consolidation. Day-to-day entry
points are:

- `protein-memory` / `python -m protein_memory.server` — local RPC service
- `.venv/bin/pytest` — regression tests

Add new maintainer scripts here only when they are referenced from the project
README and kept in sync with the current package layout.
