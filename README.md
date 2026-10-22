# Protea / Protein Memory

Current development source for evidence-backed protein memory and the H34/H34b workflow.

## Layout

```text
src/protein_memory/
  storage/          evidence, cards, compression and EverOS
  retrieval/        sequence/structure indexes and neighborhood retrieval
  memory/           skill contracts, consolidation and iterative Dream
  workflows/        discovery, distillation and protein workflows
    discovery/      campaign, experiment, scheduler and learning
    distillation/   continuous and iterative distillation
    protein/        CDR, features, storage and infrastructure
  adapters/         agent and design integrations
  judging/          typed judgment and serving
  diagnostics/      telemetry and replay diagnostics
tests/              package and current workflow regression tests
docs/               source provenance, migration and operations
```

Historical experiment launchers, benchmark copies and outputs live outside this development checkout at `/data/tyy/protea/legacy-code/pre-cleanup-20261013`. Historical experiment directories are under `/data/tyy/protea/experiments`. The old `/data/tyy/protea-*` paths are compatibility symlinks for frozen receipts and runtimes.

## Use

```sh
python -m pip install -e .
protea-continuous status --service /data/tyy/protea/experiments/protea-h34b-skill-distillation-20261013/continuous-v1
```

For the pre-existing server environment, use `scripts/continuous.sh status`. This uses this checkout's `src` without any experiment-specific Python overlay. Agent request/response generation remains orchestrated by the chat heartbeat. No model computation happens on import.

Current workflow commands:
- `python -m protein_memory.workflows.discovery.campaign` - run discovery campaigns
- `python -m protein_memory.workflows.discovery.experiment` - execute experiments
- `python -m protein_memory.workflows.distillation.iterative` - iterative distillation
- `python -m protein_memory.workflows.distillation.distill` - one-shot distillation

Configured native computation requires the previously registered model/tool runtimes; source cleanup does not rerun scientific experiments.

## Memory lifecycle

The agent-facing observe → consolidate → consult → feedback loop is tool-native and
fully documented in [MEMORY_LIFECYCLE.md](MEMORY_LIFECYCLE.md). Lesson/skill derivation
requires the local Laya judgment service: `status()["learning_degraded"]` is `true` when
Laya is not configured, meaning observations are recorded but no lessons are derived.

## Validation

```sh
PYTHONPATH=src python -m pytest -q
```

Development tests need pytest, FastAPI/HTTPX, NumPy, SciPy and Gemmi. Optional live EverOS, ESM and MCP checks require their own dependencies or explicit configuration. See `docs/REORGANIZATION.md` for historical verification results and recovery instructions.

Latest local run (2026-10-18): `610 passed, 6 skipped, 15 subtests passed`. The 6 failures are confined to `test_comparative_dream.py` / `test_contrastive_dream.py` and are caused by the optional `scipy` package being absent from this checkout's environment (no pip/network available), not by any source change.

## Evidence status

Continuous Dream has no total round cap; two independent lanes resume on new authorized training evidence. Reused development feedback is adaptive evidence, not an independent test. Existing audits and heldout records are excluded from continuous adaptation. This cleanup changes source organization and import paths, not result contents, model settings or scientific conclusions.
