# Deterministic Dream admission

Dream admission is deterministic and uses recorded trajectory evidence.

The model `dream_trigger` call has been removed from `execute`. All subsequent
proposal, replay, selection, evidence audit/correction, and publication verifier
code remains unchanged. A queued Dream may still retain its incumbent or produce
no skill; admission is not a guarantee of publication.

Default evolution policy:

```json
{"enabled": true, "min_new_steps": 40, "interval_seconds": 1800,
 "checkpoint_budget": 20, "checkpoint_candidates": 2, "checkpoint_max_calls": 200}
```

A step is a recorded trajectory outcome (completed or failed), not a chat message
or arbitrary textual case. Forty is an initial configurable threshold, roughly
five full eight-candidate batches; it is not tied to cycles. The old
checkpoint_interval setting is no longer used for scheduling.

- Count: queue at least min_new_steps since the prior submitted evidence boundary.
- Time: queue remaining new evidence after interval_seconds since the previous
  submission (or session creation for the first batch).
- End: queue any remaining new evidence once the session is closed.
- No new evidence: skip, including a final checkpoint already fully processed.
- Same protocol/target scope already queued/running: defer. New evidence waits
  for the outstanding job, then is reconsidered.
- Failed/interrupted scope job: block automatic scheduling pending diagnosis;
  no retry of uncertain model calls. Existing explicit recovery/new-run policy applies.

Harness checks the policy at every cycle boundary, registers it durably through
trajectory_schedule, and closes before the final check. The Dream worker polls
trajectory_tick before claiming jobs, including idle polls every three seconds.
Therefore a timer works without another tool event. A busy Dream worker evaluates
it after its current job finishes; this is not a hard real-time scheduler.
Worker restart recovers policies from MV2; submitted job/tree history supplies
the evidence watermark, avoiding a separate fragile local counter. Policies are
immutable per session; changed thresholds require a new session.

Other coding/tool hosts use the same RPC:
1. trajectory_open, then trajectory_schedule(session_id, min_new_steps,
   interval_seconds, budget, candidates, max_calls) to opt into scheduling.
2. trajectory_record records real outcomes; the worker polls independently.
3. trajectory_close marks completion; the next tick flushes remaining evidence.
Manual trajectory_submit/dream_submit remain explicit immediate-admission APIs.

All schedule RPC operations execute under the single-writer service lock.
A trajectory_admission frame records the reason, policy, evidence count, job ID
and admission time. Polling does not rewrite the archive when nothing is due.
Invalid or unresolved lineage still prevents building a replayable tree.

Tests cover no model trigger calls, count/time/final admission, no-evidence and
in-flight deduplication, persisted policy reload, failed-job blocking, adapter
routing and the unchanged replay/publication verifier. No online benefit claimed.

The worker accepts `dream_max_tokens` in the Protea plugin configuration (default
4,000). This limits each model response, including provider reasoning where
applicable. The per-job `max_calls` budget remains separate. Truncated responses
are recorded as failures; they are not silently retried or treated as valid skills.

Proposal, replay, selection and evidence audit all use the shared extraction
transport. The provider-compatible JSON/tool choice policy is applied consistently
to every phase; replay results and final skills still undergo domain validation.

## Shared defaults and cost

Manual Dream submission, trajectory submission/scheduling and the Protea Harness
adapter share `DREAM_DEFAULT_BUDGET=20`, `DREAM_DEFAULT_CANDIDATES=2` and
`DREAM_DEFAULT_MAX_CALLS=200`. NativeAgent's default call limit is also 200.
An explicit value, including a deliberately smaller 4/1/60 budget, takes precedence.
Existing queued jobs and persisted policies keep their recorded settings; changing
these constants does not migrate them or authorize retrying failed paid calls.

These are exploration and call limits, not a cost estimate. Relative to the old
4/1/60 defaults they allow deeper exploration, more proposals and more calls.
Actual cost depends on early stopping, tokens and provider pricing: neither 5x
nor any other fixed bill multiplier is established by the parameter changes.
