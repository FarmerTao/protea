# Shared contracts in 0.5

The development environment is Python 3.12 (`.python-version`, package metadata,
and Ruff target agree). Harness/worker environments also run 3.12, but keep their
own dependency sets. The lock retains the validated NumPy 2.2.6, ONNX Runtime
1.23.2 and tokenizers 0.23.3 versions. The native package is `protea-mv2==2.0.160+protea.2` with
`abi3-py312`; the Python import remains `memvid_sdk`.

## One owner per calculation

| Contract | Owner | Consumers |
|---|---|---|
| Canonical JSON and SHA256 | `storage.serialization` | MV2, replay, audit, identifiers |
| Finite measurements, sequence edits, score direction, coverage | `observations` | ingestion, summaries, cards, audit and CLI |
| Generic evaluation identity | `observations` | trajectory recorder, case validation |
| Harness evaluation protocol | host `evaluation_protocol_id` | one Harness adapter wrapper; no fallback namespace |
| Loopback payload/auth/error handling and retry classification | `client` | ProteaClient, Harness, Dream worker |
| Learning status precedence | `memory/mv2_dream.py` (`_job_state`) | Dream |
| Atomic product publication | `storage.extracted_memory` | canonical retrieval and status |
| Advisory markdown | `memory.structured_skills` | Dream and cluster publication |

Cases produced by Harness and trajectory sessions carry the same five-field
`observations` descriptor: metric, direction, evaluator, evaluator_version, cost_unit.
The case ingestion boundary rejects disagreement between that descriptor and the
outcome labels/protocol. The generic trajectory API accepts `objective` as its
input adapter and stores it as `observations`. An external Harness protocol is an
opaque host identity, not an alternative hash of the same generic objective.

## New formats only

New replay reports and audit receipts require
`hash_scheme = canonical-json-sha256-v1`. Missing or unknown schemes fail
verification. There is no old-spaced-JSON hash fallback. Stored narrative evidence
also uses compact canonical JSON. `attempt`, `attempt_session` and `attempt_close`
are not merged into trajectory reads. Unversioned worker outcome files are rejected
before any delivery RPC, rather than being upgraded opportunistically.

Historical experiments retain their frozen source and original files. Their old
receipts are not inputs to the current verifier; new learning work must generate current
receipts. No historical record is silently rewritten.

## State and recovery

A finished result wins over an old interruption record. `wait` is a terminal Dream
assessment (insufficient evidence), not a live claim. Failed/interrupted work with
an abandon acknowledgement displays `abandoned`; the original failure receipt is
retained. A claim alone is `running_or_interrupted`, because it is not proof of a
live worker. 

Receipt delivery retries do not repeat model execution. Source-bound skill
applicability and immutable product revisions remain part of canonical retrieval.

## Native search correction

The vendored HNSW patch copies only the found neighbor prefix. Core search expands
its search width to the requested count, capped by graph size, and returns an empty
result for zero requested neighbors. This fixes the panic for requests above the
old fixed width of 50 and falls back to an exact scan when approximate traversal returns too few candidates.
Cargo selects
the patch from `src/protea/storage/mv2/third_party/hnsw` explicitly.

## Resource admission and recovery (2026-11-05)

MMseqs accepts at most10,000 targets and10,000,000 aggregate sequence UTF-8 bytes including the query. Foldseek accepts at most10,000 targets,100,000,000 bytes per structure/query and1,000,000,000 aggregate prepared target bytes. Limits reject explicitly, never clip. Structure resolver materialization and native index scratch can still consume additional space; these are input limits, not disk quotas.

Dream corpus admission remains180,000 bytes. Shared extraction/Dream transport now checks the complete serialized request, including appended schema, formatting instructions, tool definitions and output settings, against240,000 UTF-8 bytes before calling the provider. This is a conservative resource guard, not an exact tokenizer-based context guarantee. Provider-specific context limits and output-token reserves still require model metadata/tokenizer integration.

An interrupted native extraction remains running_or_interrupted across service restart. An identical request cannot claim paid work again; new work stays blocked until that exact job is explicitly acknowledged as failed. A failed job cannot publish stale results. Recovery cleanup exceptions are logged separately while preserving the original failure.


## Protein extraction budget outcomes

Protein case extraction, narrative audit and skill extraction share one local
budget exception boundary. A completed commit can contain `diagnostics.budget_pending`: these
items have `status=needs_input_reduction`, a stage, source identity, actual and allowed
bytes, and `automatic_retry=false`. Completion means the batch was committed, not that
every product was generated. Unreviewed cases and incomplete skills remain unpublished.

`memory_jobs` exposes `needs_attention` and `budget_pending`; service status exposes
`native_memory.budget_pending_count`. These are unresolved historical outcomes, not an
automatic retry queue. New successful writes do not erase previous omissions. Unknown
provider outcomes are never caught as local budget exhaustion or automatically retried.

Prompt compaction is a projection only. Large detailed arrays/text carry explicit omission
markers and digests; full archived protein products remain unchanged. An omission cannot
be interpreted as absence of an interaction, a negative measurement, or proof of transfer.


## Monitoring boundary

Request bytes, limits and failure classifications are recorded by `memory/model_io.py`;
extraction budget outcomes are persisted in job diagnostics and exposed through status.
There is no separate in-memory budget monitor or trend-based request trimming.

`memory/plateau_detection.py` was removed: it had no caller and read-only plateau
state must be computed by the experiment runner itself. The service does not
change search strategies, relax gates, or schedule Dream on a plateau.
Test success is not evidence of completed long-running experiments.
