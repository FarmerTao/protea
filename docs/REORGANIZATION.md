# Protea consolidation — 2026-10-13

## Locations

- Repository: `/data/tyy/dev/protein_memory`
- Working branch: `codex/consolidate-protea-src-20261013`
- Previous-code branch: `archive/pre-cleanup-20261013`
- Baseline commit: `3d94e8b23ac648bb87d58a4e7ca9b9d8e38d12e9`
- Experiments: `/data/tyy/protea/experiments/` (47 original directories)
- Historical logs: `/data/tyy/protea/logs/` (2 original files)
- Previous checkout material: `/data/tyy/protea/legacy-code/pre-cleanup-20261013/`
- Exact move map: `/data/tyy/protea/MIGRATION_20261013.json`

The initial repository had no commits. A 585-file source baseline was committed before cleanup. Previous source, tests, benchmarks, integrations, scripts, docs, experiments, output artifacts and dependency files were also moved intact into the external legacy-code archive, including files not selected for Git. Existing virtual environments and runtime installations were retained.

## Current source

The local current reusable package is the core source. The verified H34b runtime provides 23 workflow modules; the latest shared-admission amendment and three corrected distillation controllers bring the workflow package to 27 modules. Source receipts are in `SOURCE_PROVENANCE.json`. No history of failed scientific candidates was deleted from the experiment archive.

The new package uses internal package imports rather than ad-hoc experiment-directory overlays. `protea-continuous` and `scripts/continuous.sh` invoke the continuous controller under `src`. Both `python -m` and filename command entry points are checked. Direct native-worker entry points use a private sibling namespace, so they do not preload the modern `protein_memory` package before loading the registered legacy model backend. Frozen native backend assets remain explicitly registered external runtime dependencies; this is not a model-runtime migration.

The old top-level benchmarks, one-off experiments and per-experiment scripts are removed from the development branch. Tests follow current package behavior. The historical `test_procedural_dream.py` expected the obsolete `dream(task_id, child_ids, as_of)` contract, while the current `Evolution.dream` accepts `development` and `protocol`; that test is retained in the legacy archive rather than changing the current scientific API to satisfy an obsolete test. Current Dream implementations and controller contracts retain their regression tests.

## Validation

- Full package suite after package-import fixes and obsolete-contract archival: 594 passed, 7 skipped, 15 subtests passed.
- Added entry-point and native-worker-isolation tests plus affected workflow/controller regressions: 52 passed locally.
- All 49 original archive entries resolve through compatibility symlinks to the same original device/inode.
- One previously disclosed discovery training record was normalized by the new package and matched its saved record exactly.
- New and frozen old continuous entry points report the same underlying Dream round4 and both evidence-waiting lanes.
- No native model calls or new scientific experiment results were produced by cleanup.

The local restricted environment cannot bind the HTTP test-double sockets and lacks optional FastAPI dependencies. Complete regression verification therefore runs on the server. The existing server FastAPI/Starlette stack emits one deprecation warning; this does not fail tests.

See `/data/tyy/protea/reorganization-tests-*.log` and `REORGANIZATION_VERIFICATION.json` for verification receipts. Final packaging and regression results are recorded alongside this document after completion.

## Recovery and path compatibility

Compatibility symlinks retain the original absolute receipt paths and virtualenv shebang paths. Scientific JSON, hashes and manifests were not rewritten. To restore an individual experiment: stop writers, verify its source is the recorded symlink, remove that symlink and rename the recorded destination back. Restore old code from the archive branch into a separate worktree or from the external archive. Do not blindly switch branches over untracked data.

The continuous heartbeat retains its 30-minute schedule and training/audit separation; its invocation is switched to the new source launcher after verification. Reusing existing development records remains adaptive development, not independent validation.

## Final verification

- Final complete server suite: **603 passed, 7 skipped, 15 subtests passed**, 87.41 seconds. Skip reasons: optional EverOS, MCP or OpenDDE packages unavailable, or live EverOS/ESM tests not enabled.
- Built both sdist and wheel successfully under `/data/tyy/protea/packages/`.
- Installed the wheel with `--no-deps` into a separate tooling directory and ran the continuous controller from `/tmp`, without the source checkout on PYTHONPATH; it read the original service successfully.
- Heartbeat `dream-skills` remains active every 30 minutes and now invokes `/data/tyy/dev/protein_memory/scripts/continuous.sh`.
- Experiment overview: `/data/tyy/protea/EXPERIMENT_INDEX.md`.

## Lifecycle consolidation addendum (2026-10-18)

After collapsing the redundant memory-lifecycle integration (Tool-Native retained, six redundant adapters and four overlapping docs removed) and fixing the `status()` consolidation audit:

- Local full suite: **610 passed, 6 skipped, 15 subtests passed**, 85.97s. Six failures are confined to `test_comparative_dream.py` / `test_contrastive_dream.py` and stem from the optional `scipy` package being absent in this checkout's environment, not from source changes.
- `tests/test_evolution.py`: 31 passed, including new regressions for `status()["learning_degraded"]` and `status()["lifecycle_stats"]["last_consolidation"]`.
