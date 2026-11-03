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

## Cluster

Stop the worker, then use its existing state directory:

```sh
python -m protein_memory.memory.cluster_worker --state /path/to/state --abandon-batch batch-ID --reason 'Diagnosis and reason for abandoning this batch'
```

This obtains worker.lock nonblocking, rejects active workers and completed batches, and writes a separate ack-batch-ID.json tied to the original receipt digest. The batch receipt is not deleted or rewritten. Its case IDs remain consumed; restarting the worker processes subsequent cases only. A changed receipt invalidates the acknowledgement.

## Locking and timeout

Native clustering, family construction, catalog refresh and structure-view rebuilding run outside LocalService.lock. Interface operations serialize per owner; view rebuilding has a separate lock. Short case/catalog publication uses the shared write lock. Concurrent refresh calls check the current catalog after taking the interface lock, avoiding duplicate refreshes for an unchanged source digest.

Harness gives these long operations at least 600 seconds (interface_timeout may increase it). Normal RPCs retain the configured/default 180 seconds. Handler.timeout=30 is the socket I/O timeout, not a 30-second computation deadline. No automatic clustering retry was added. A generic client can still impose its own shorter deadline; an unknown result is not proof that the server stopped.
