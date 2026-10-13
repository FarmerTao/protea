# Protea / Protein Memory

Current development source for evidence-backed protein memory and the H34/H34b workflow.

## Layout

```text
src/protein_memory/
  storage/          evidence, cards, compression and EverOS
  retrieval/        sequence/structure indexes and neighborhood retrieval
  memory/           skill contracts, consolidation and iterative Dream
  workflows/h34/    current H34/H34b execution and continuous controller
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
python -m protein_memory.workflows.h34.h34b_continuous --help
protea-continuous status --service /data/tyy/protea/experiments/protea-h34b-skill-distillation-20261013/continuous-v1
```

For the pre-existing server environment, use `scripts/continuous.sh status`. This uses this checkout's `src` without any experiment-specific Python overlay. Agent request/response generation remains orchestrated by the chat heartbeat. No model computation happens on import.

Other current workflow commands are available as `python -m protein_memory.workflows.h34.<module> --help`, including `h34_campaign`, `h34_experiment`, `h34b_iterative`, and `h34b_distill`. Configured native computation requires the previously registered model/tool runtimes; source cleanup does not rerun scientific experiments. `h34_shared_admission` preserves the recorded H34b resource amendment and remains specific to its registered host and placement.

## Validation

```sh
PYTHONPATH=src python -m pytest -q
```

Development tests need pytest, FastAPI/HTTPX, NumPy, SciPy and Gemmi. Optional live EverOS, ESM and MCP checks require their own dependencies or explicit configuration. See `docs/REORGANIZATION.md` for actual verification results and recovery instructions.

## Evidence status

Continuous Dream has no total round cap; two independent lanes resume on new authorized training evidence. Reused development feedback is adaptive evidence, not an independent test. Existing audits and heldout records are excluded from continuous adaptation. This cleanup changes source organization and import paths, not result contents, model settings or scientific conclusions.
