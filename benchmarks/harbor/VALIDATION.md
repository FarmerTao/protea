# Offline validation

Before cross-harness extension: 12 task TOML files parsed with Python3.12; all verifier Python syntax compiled. Verifier accepts repeated sequences with distinct IDs and rejects wrong seed, repeated IDs, nonfinite score, and mixed incomplete rounds (5 synthetic cases). No Harbor runtime invocation, container build or paid call performed.

Cross-harness extension: 24 unique trial identities referencing12 existing task definitions; each harness has12 balanced arms/seeds. Runtime adapters and trusted evaluator mounting remain launch blockers. This is not Harbor-native runtime/schema validation.
