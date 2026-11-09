# Deterministic exploration policy studies

Protea now separates **design knowledge** (case/skill advice) from **exploration
allocation** (which observed parent receives the next evaluation). This design is
inspired by [Dream-RSI](https://github.com/google-research/dream-rsi); the policy
implementation is independent, not copied from upstream.

`ExplorationPolicy.decide(view)` is the decision contract for a live adapter.
The same object implements the existing `replay(tree, [], policy, budget=...)`
callback. Policies see observed nodes, legal parent identities, direction and
remaining evaluation count. They cannot see future outcomes or invent replay
branches. The existing Dream first/greedy baselines use this same implementation.

The fixed grid contains 12 configurations: first, greedy, deep or shallow parent
selection, each with no periodic exploration or exploration every 3/5 evaluations.
Periodic exploration selects the legal parent with the fewest observed children;
it is an allocation heuristic, not a biological diversity metric. Stable input
order breaks ties. No policy source code is generated or executed.

## Run a study

From the development checkout, using its Python environment:

```sh
.venv/bin/python -m protea.memory.policy_study histories.json \
  --budget 20 --ledger artifacts/policy-validation-ledger \
  --output artifacts/policy-study/report.json
```

Input is a JSON object with `development` and `validation` arrays of existing
trajectory trees. Every tree requires a nonempty `run_id`, and trees must share
scope, protocol, target and utility direction. A run cannot appear in both splits.
Different checkpoints from one run are averaged rather than treated as independent
replicates. This version intentionally does not mix target transfer experiments.

1. Search the parameter grid on development data only, maximizing mean best-so-far
   at a fixed evaluation-count budget, normalized for score direction.
2. Freeze one challenger before evaluating any held-out outcome.
3. Reserve each validation run in the project-wide ledger using exclusive creation.
   Reservations survive errors. Do not delete or change ledgers to reuse validation
   data; fresh checkpoints of a consumed run are also rejected.
4. Evaluate that challenger, incumbent and the existing first/greedy/eight seeded
   random baselines. Independently verify each trace with `verify_replay`.
5. Apply the existing conservative run-paired bootstrap admission rule: at least
   five independent informative validation runs, with positive lower endpoint
   against the strongest baseline and incumbent. Otherwise retain the incumbent.

Reports include grid scores, full replay traces, recorded costs, source hashes,
selected configuration and uncertainty. The command never overwrites a report,
invokes a model/folding evaluator, publishes a Skill, or changes an online policy.

The ledger is an operational safeguard, not a security boundary: moving to a new
ledger can bypass it. The study validates supplied run identities, not their real
independence. Repeated synthetic trees do not establish protein-design efficacy.

## Online integration boundary

A future live Harness adapter can construct the same view and call:

```python
from protea.memory.exploration_policy import ExplorationPolicy

policy = ExplorationPolicy(**study_report["selected"])
decision = policy.decide(view)
# The adapter must enforce the budget, generate/evaluate a candidate from
# decision["parent_id"], then append its actual outcome to the observed prefix.
```

This change does **not** modify the OpenDDE controller or running frozen studies.
There is no automatic deployment. It does not yet implement parallel batch
scheduling, width/depth budgets, cost-capped replay or noisy repeated evaluations.
Recorded costs are reported, while selection currently optimizes evaluation
count, not GPU seconds. An online fixed-policy control with matched generation,
initialization, case injection and budgets remains necessary; reports keep
`online_benefit_established=False`.
