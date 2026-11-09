# Dream replay promotion fix

Implemented in development Protea; active Harbor frozen experiment manifest verified unchanged. No paid model calls, no experiment restart, no commits.

## Changes

- Forced replay steps (only one available parent) bypass the model. Full traces/hashes remain independently verifiable. This does not add hypothetical actions or hidden outcomes.
- Add recorded-only first, observed-utility greedy, and eight reproducibly seeded random baselines, plus actual model no-skill replay. Reuse empty incumbent replay when equivalent instead of paying again.
- Compare proposed skill against strongest baseline AND incumbent per held-out tree using mean-best-so-far, with direction normalized. Group checkpoint differences by independent run before inference.
- Require informative held-out histories from at least five independent runs. Use 2000 deterministic paired bootstrap draws over run means; the lower endpoint of the nominal95% interval must be positive. Zero-choice, ties, development-only results, insufficient independent runs, or invalid replay cannot promote.
- Incumbent is retained when no candidate qualifies; selector is not called. Candidate proposals remain in the report, not newly published as validated recommendations. Retaining an old incumbent is an operational fallback, not retroactive proof of its efficacy.
- Independent report verifier checks baseline coverage, each replay trace, deterministic baseline behavior, recomputed promotion assessment and selected eligibility before publication. Existing leakage and published-equals-selected checks remain.

## Limits

This is conservative historical-replay admission, not proof of new-action or biological benefit. Bootstrap intervals are estimates and small held-out samples limit certainty. Random-policy repetitions are baseline draws, not independent samples. Matching scope/protocol and run separation remain required; distinct run identifiers do not alone establish population diversity.

No new fold/MPNN calls or action panels were introduced. Prospective action-panel evaluation requires a separately specified scientific protocol. Current single-run campaigns may produce proposed hypotheses but cannot demonstrate five-run held-out gain; fewer newly published Dream skills is expected under this rule.

The independent trace verifier rederives legal actions and utility arithmetic; promotion arithmetic is shared between worker and verifier to keep one policy definition. Greedy/random baseline traces are also recomputed. This verifies adherence, not model truth.

## Validation

63 tests passed covering publication/reopen atomicity, provider transport, scheduler, defaults, trace tampering, linear forced-step bypass, tie rejection, checkpoint independence and positive held-out promotion. Ruff and git diff --check passed.

Three saved completed Dream reports from the current experiment were assessed offline: all development-only, thus all candidate sets are not_evaluable for promotion under the new rule. Old archives were not altered.

Files: src/protea/memory/replay_evaluation.py, trajectory_dream.py, replay_verifier.py; tests/test_replay_discrimination.py and updated publication/verifier tests.
