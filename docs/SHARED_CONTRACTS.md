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
| Learning status precedence | `memory.job_state` | Dream |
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
the patch from `src/native/mv2/third_party/hnsw` explicitly.
