# Small coverage smoke

Deployed on zkln-08 under `/data/tyy/protea/experiments/harbor-coverage-smoke-20261108`.
Five sequential design arms (none/summary/cases/case_skill/full), each3 rounds×2 candidates,
seed47 on IL6; no scientific efficacy claim. Pi separately runs2 CPU tool-use diagnostics.
The active30-round experiment is untouched. See local artifacts/harbor-coverage-smoke-20261108/REPORT.md.

`summary_backend.py` is a deterministic, bounded chronology baseline, not an LLM summary.
The deployed frozen source additionally skips skill extraction and retrieval in the cases arm;
full uses a one-shot real-trajectory Dream bridge (budget2/candidates1/max_calls12).
Do not reuse launch markers or credentials from this deployment for another run.
