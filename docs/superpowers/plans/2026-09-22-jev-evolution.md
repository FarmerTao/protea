# Jev evidence-to-skill implementation plan

Goal: extend the existing EverOS memory with an auditable, target-local learning loop.
Architecture: preserve native LanceDB retrieval and SQLite evidence/governance; add
Jev structured judgments and a small evolution coordinator. No new storage engine.
Spec: the user's accepted design in this conversation, 2026-09-22.
Execution: implement locally in this task; sync and test on zkln-08. No production switch.

## Constraints and review focus
- Five layers, app/project/agent isolation, immutable evidence remain intact.
- Follow/override is telemetry, not support/refutation evidence.
- Compare explicit same-protocol parent/child scores only. Missing comparability is unknown.
- Independent groups and root sequence hashes prevent repeated branches multiplying votes.
- Candidate discovery evidence cannot validate its own skill. Published skills need three
  fresh independent successful runs, exact criterion/provenance, and no failures.
- Jev errors/low confidence cannot destroy evidence or bypass deterministic checks.

## Tasks
1. Add judgment.py: official TypeSafe systemone HTTP API, typed responses,
   bounded request/response sizes, timeout, safe fallback, audit metadata.
2. Add evolution.py: validated design records, lineage, evidence aggregation,
   lesson snapshots, candidate skill templates, consult receipts and feedback.
3. Extend existing governance skill validation for evolved skills, preserving old APIs.
4. Expose evolve/consult/export_skill through native server, thin client, CLI and MCP.
5. Add tests for counterexamples, duplicate evidence, leakage, failed judgment,
   withdrawal, independent skill trials and exports. Run original five-layer regression.
6. Document configuration, schemas and limitations; provide synthetic replay benchmark.

## Execution result
All six tasks implemented. Full base regression 86 passed / 5 skipped; final related
checks after the concurrency fix 28 passed; native storage/service checks 4 passed;
synthetic replay 8/8. Real Jev evaluation remains unrun because the environment has
no TYPESAFE_API_KEY. No production switch or biological improvement claimed.
