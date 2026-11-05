# Architecture

General agent tasks and protein design tasks share one canonical AgentCase.
Protein evidence adds verified sequences, immutable structure attachments,
source candidates, evaluation scope and native interface groups.

## Module boundaries

| Module | Responsibility |
| --- | --- |
| `memory/extraction.py` | Conversation and case extraction orchestration |
| `memory/unified_cases.py` | Protein evidence binding and canonical case retrieval |
| `memory/model_io.py` | Shared model transport, budgets, receipts and response framing |
| `memory/trajectory_dream.py` | Candidate strategy generation and historical replay |
| `memory/mv2_dream.py` | Dream scheduling and publication |
| `storage/mv2.py` | Immutable records, revisions and scoped text retrieval |
| `storage/blobs.py` | Content-addressed attachments |
| `retrieval/` | MMseqs2 sequence and Foldseek interface adapters |
| `integrations/design_recording.py` | Host candidate recording workflow |
| `integrations/harness.py` | Public host backend and protocol adapter |
| `client.py`, `server.py`, `mcp/` | Python, loopback HTTP and MCP interfaces |
| `protein_memory.py` | Storage facade and public lock boundaries |

The pinned EverAlgo source fork supplies extraction operators. MV2 owns storage
and text retrieval; EverAlgo rank is not part of retrieval. All modalities resolve
to the same canonical Case. Protein skills require source-case and biological
scope matching before prompt injection. See [Unified AgentCase](UNIFIED_AGENT_CASE.md).

Dream uses development observations, recorded continuations, independent
verification and evidence review. Replay does not predict an unobserved sequence's
outcome or demonstrate biological benefit.

## Evidence storage and removed paths

`ProteinMemory` owns immutable raw observations, blobs and their write locks.
`retrieval/candidates.py` projects the biological products of canonical Cases into
sequence/interface candidates. These projections have no persistence API.

Version 0.5 removes old Case schemas, family summaries, catalog visibility,
legacy prompt cards, and the standalone case-consolidation worker. There are no
compatibility readers or fallback routes. Historical frozen experiment archives
remain separate and are not migrated. Use a fresh bank for current experiments.
