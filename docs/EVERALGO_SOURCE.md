# Source-level EverAlgo integration

The EverAlgo-derived algorithms are integrated directly into the native
`protea` modules: `memory.agent`, `memory.user`, `memory.boundary`,
`retrieval.clustering`, `llm`, `schemas` and `utils`. There is no
separate vendor package or compatibility import layer. Original source paths,
commit and hashes are retained in [provenance/everalgo.json](provenance/everalgo.json);
modifications are recorded in [provenance/everalgo.md](provenance/everalgo.md).

The `retrieval/clustering` operators are copied as source only: no pipeline calls
them today. Their intended consumer is the semantic level of a two-level grouping
(structural interface family first, then topic clusters inside one family).

## Current canonical write path

General and protein task experience now uses the same AgentCaseExtractor entry
point and AgentCase type. Verified protein evidence is an optional input to that
entry point, and native interface groups attach to its candidates. See
[UNIFIED_AGENT_CASE.md](UNIFIED_AGENT_CASE.md) for preparation, publication,
multimodal recall, skill applicability, Dream bindings and migration limits.

## Prompt review

Reviewed the combined upstream-derived principles, domain system instruction,
JSON evidence payload and emitted schema, including correction payloads, failed
observations and empty skill proposals. The original case instruction said a
five-hundred-character maximum while the schema enforced 240; it now states 240.
The generic no-lesson instruction now returns the complete strict schema with an
empty steps list. Upstream requirements to reproduce numeric measurements and
promote confidence were not copied into the domain prompts. All data remains in
the user message; placeholders inside data are not rendered again.

This is a text/contract review, not a claim of improved model accuracy. Test and
live-provider results are recorded separately in the integration report.

## Native conversation flows (2026-11-04 extension)

The following extends the evidence-specific paths above. Native conversation
processing now uses BoundaryDetector, EpisodeExtractor, AtomicFactExtractor,
ForesightExtractor, ProfileExtractor, AgentProfileExtractor, AgentCaseExtractor
and AgentSkillExtractor directly. User-memory algorithms live in `protea.memory.user`. Reflection and episode summarization use EpisodeReflector and
EpisodeSummarizer through explicit host API calls.

`HarnessBackend.store` preserves complete turn slices (including real tool
calls/results); it no longer splits roles into raw user/agent cases. Native gates
control trajectory eligibility and skill add/update/retire. User products live
in the bound user partition, agent products in the bound agent partition. The
host provider/model is passed through CLI, gateway, TUI and import startup;
standalone callers must bind it explicitly. Provider retries must be zero.
Profiles are stored memory products, not writes to AGENTS.md or SOUL.md files.
Implicit agent-profile recurrence counts distinct session IDs; evidence must
quote the user. Synthetic design-case messages cannot establish user profiles.

MV2 stores immutable product revisions, extraction receipts and session tails.
A commit marker publishes a batch atomically to retrieval; incomplete batches
remain hidden. Repeated completed request IDs reuse results. Failed or
interrupted requests are surfaced rather than automatically repeating model
calls. Stop finalizes committed pending tails, including those left by restart;
a finalization failure remains visible and preserves the tail. Hosts that know
the actual session boundary may call `finalize_session` earlier.

### Host API map

| Surface | Entry points |
| --- | --- |
| Harness | `bind_provider`, `store`, `extract_conversation`, `finalize_session`, `recall`, `memory_profile`, `reflect_user_memory` |
| Python client | `extract_conversation`, `search_memory`, `get_memory`, `memory_profile`, `memory_call`, `recall`, `consult`, `get`, `export_skill`, `status`, `reopen` |
| Optional MCP read tools | `protein_search_memory`, `protein_get_memory_profile`, `protein_get_memory` |
| Authenticated orchestration RPC | `memory_begin`, `memory_commit`, `memory_fail`, `memory_jobs`, `memory_session`, `memory_sessions` |
| Authenticated read RPC | `memory_search`, `memory_records`, `memory_get`, `memory_profile` |

MCP never accepts user/agent identity overrides, and does not expose extraction
commit methods. Reflection is explicit, not automatically scheduled. Native
confidence indicates reusable agent experience, not validated biological gain.
Ordinary reads continue using MV2 without model calls. No EverAlgo rank package
is introduced. Historical raw cases are retained as evidence; they are not
silently reclassified as extracted user facts or profiles.

Deterministic integration tests use native algorithms and real MV2 persistence
with a controlled model responder. They establish wiring and lifecycle
behavior, not real-model extraction quality or retrieval improvement.

## Dream candidate extraction

Dream's `NativeAgent.ask("propose", ...)` now calls the native
`AgentSkillExtractor.aextract_evidence` with the shared `ExtractionProvider`.
The strict DreamProposal output adds candidate and stable policy identities to
the existing evidence-bearing SkillProposal shape. Runtime candidate limits and
delivery budgets still apply, followed by the existing deterministic renderer.

This reuses EverAlgo skill distillation and revision principles, paragraph
assembly and structured reply parsing. It is an evidence extension of the
source fork, not upstream's chat-success confidence/update path. Recorded trees
are never fabricated into chat messages. Proposal input contains development
evidence only; validation replay, selection and evidence audit retain their
separate contracts. No additional summarization call is introduced.

Receipts include `extraction_path=everalgo-dream-evidence-v1`, the actual combined
system prompt, input messages, output schema, raw response and usage. Transport
failures are not retried; completed proposals rejected by existing domain
validation retain the existing bounded correction flow.

## Online protein evidence boundary

The protein branch of the same AgentCaseExtractor now receives only verified
protein/event evidence. Raw trajectory text remains in the immutable job record;
removing it from the summarizer prevents autogenerated lessons and selection tags
from becoming fabricated action motives. The source fork's summary schema binds
candidate citation IDs and text limits explicitly. General conversation extraction
is unchanged. `docs/provenance/everalgo.json` preserves original hashes and updates fork hashes.
