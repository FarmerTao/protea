# Explicit learning-failure acknowledgement

These operations preserve failed evidence and never retry the failed paid request.
Use them only after diagnosing the failure and stopping the relevant worker. They do not repair a provider/runtime failure.

## Dream

On the local authenticated service (with PROTEA_* identity/token environment configured):

```sh
python -m protein_memory.client dream_abandon --json '{"job_id":"JOB_ID","reason":"Diagnosis and reason for abandoning this job"}'
python -m protein_memory.client trajectory_tick --json '{}'
```

Only terminal failed/interrupted results can be acknowledged. For a crashed worker, dream_recover first records interrupted only after confirming the claimed worker is gone. Original job/result frames remain immutable. Repeating the same acknowledgement is idempotent; changing its reason is rejected. Acknowledged evidence still advances the watermark, so tick requires subsequent evidence (or an unsubmitted final trajectory); it does not rerun the old job. dream_status includes the acknowledgement.

## Saved Dream outcomes (worker outbox v1)

The worker fsyncs an atomic `outcome.json` envelope before calling `dream_finish`.
It binds the job, exact claim digest and outcome digest. A durable `delivered.json`
acknowledgement records successful delivery. Startup under `worker.lock` delivers
pending verified envelopes **before** `dream_recover`; it never repeats provider
execution. Lost delivery replies use the same idempotent finish operation.
Legacy bare outcome files already committed on the service are acknowledged only
after a read-only equality check of their outcome digest; uncommitted legacy files
require explicit diagnosis.

The upgraded worker supplies its own PID and boot identity when claiming, so
recovery checks the worker rather than mistaking a live RPC service for it.

New recovery events are separate `dream_interruption` records, not fake terminal
results. A saved claim-bound outcome can still pass the normal finish validation,
including the base revision, replay verification and evidence audit. Interruption
evidence is retained. Explicitly abandoned jobs cannot be delivered. Unbound old
outcome files, corrupt envelopes, old terminal interruption results and stale
completed results require explicit diagnosis; they are not silently rewritten.
Do not change the configured archive/owner when reusing a worker state directory.

## Timeouts

Synchronous watchdogs capture stalls without replacing completed results. Async
deadlines cancel unfinished work and retain diagnostics. Neither path repeats
model execution. Extraction failures remain durable receipts and are not retried
implicitly. Diagnose ambiguous provider outcomes before starting new work.

## Interrupted extraction (paid model calls)

An extraction claims its request before any model call. If the host process dies
between `memory_begin` and `memory_fail`, the claim stays open and every later
`ingest`, `finalize_session` and `reflect` refuses to start new paid work, because
one open job means the outcome of that batch is unknown.

Inspect, then acknowledge the exact job:

```bash
python -m protein_memory.client memory_jobs --json '{}'
python -m protein_memory.client memory_fail --json \
  '{"job_id":"ingest-<32 hex>","error":{"type":"OperatorAbandon","message":"host died; batch never committed"}}'
```

Acknowledging writes an immutable failure record. The same request ID is never
issued again, so submit the messages as a new request (a new session, or corrected
content). Committed batches are unaffected: `memory_fail` returns `completed` and
refuses to turn a visible batch into a failure.
