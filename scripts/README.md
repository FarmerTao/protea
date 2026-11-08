# Maintenance commands

- `check_repository.py`: source inventory, internal imports, documentation links,
  package versions and source provenance; `--write-manifest` refreshes the inventory.
- `check_distribution.py dist`: inspect the built wheel and source distribution
  for source fidelity, required licenses and bundled native source.
- `benchmark_interactions.py`: manual PLIP agreement/latency benchmark; needs a local
  Docker image and is never part of the automated suite.

Run the shared commands through the root Makefile; see [Contributing](../CONTRIBUTING.md).
