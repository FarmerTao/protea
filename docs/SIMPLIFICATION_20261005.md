# 2026-10-05 default-path simplification

## Changed

- The package console default now selects `protein_memory.current`; the old CLI
  has the explicit `protein-memory-legacy` name. The old `python -m` entry is
  preserved because H5 registers its bytes.
- New Agent integration uses nine common memory/governance operations. `evolve`,
  `maintain` and `consult` are rejected at dispatch, not merely hidden in docs.
  Old template/procedure-version selection and implicit old consolidation are
  therefore absent from this default tool surface.
- Shared Agent-bias contracts moved from benchmark implementation to
  `memory/design_bias.py` without changing their bytes or numerical behavior.
  H7's main-source module re-exports it. Frozen running snapshots are untouched.
- The README now documents current entry points, evidence limits and the explicit
  separation between ordinary memory and the experimental design lifecycle.

## Deliberately retained

Native EverOS interfaces, user/project identity, condition matching, structure and
sequence retrieval, failure evidence, governance and original experiment assets.
Laya/Dream in the latest full-system experiment are retained as experimental;
this change does not claim their benefit is established.

## Deferred physical deletion

H5 is still running with main-source references. Its registered old code cannot
be deleted or rewritten without invalidating reproducibility. This is a default
entry/API simplification and one implementation extraction, not a completed
physical purge or a migration of deployed services. After terminal audit, move
obsolete implementations to an explicit compatibility distribution using import
and API regression checks. Do not hide dependency reuse behind claims of zero
legacy code: the current adapter intentionally delegates stable common operations
to the existing store and tool dispatcher.

No new Fold, model call, service restart, or trial rerun is part of this change.
