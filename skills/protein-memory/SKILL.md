---
name: protein-memory
description: Use EverOS-backed protein design memory while retaining original evidence, conditions and delivery status.
---

# Protein memory through EverOS

Use `memory_recall`, `memory_get`, `memory_remember`, `memory_status`, and `memory_sync` when the MCP server is configured.
Otherwise use `python -m protein_memory <operation>` with a JSON object on stdin.
The host supplies DB attachment path, EverOS URL, agent/app/project identity. Never change identity to obtain more matches.

Before a repeated decision, recall related cases. Check outcome status, conditions, original evidence and sources.
EverOS `approach`, `key_insight`, `quality_score`, and skill confidence are extracted interpretations, not experimental truth.
`legacy_unlinked` means the original EverOS item lacks a mapped local evidence attachment; do not invent provenance.
For a skill, check applicability and its source_case_ids before using it. A learned skill does not override task instructions.

Save informative failures as well as successes. Distinguish measured, predicted, expression_failed, measured_negative and untested.
Use explicit target/conditions/outcome/sources. Preserve complete design_case_v2 and tool outputs in metadata when available.
Do not infer assay, units or confidence from missing fields. Different conditions may legitimately yield different results.

remember first preserves local evidence, then calls EverOS add/flush. A delivery error names the saved ID.
Use sync to retry; do not rewrite a new observation merely to retry transport. Submitted does not mean indexed.
Use status(memory_id) to check actual episode/case indexing; unavailable extraction can block readiness even if /health is ok.

Text recall uses EverOS. Conditions are checked within its bounded candidate pool, not before global server ranking.
An empty result is not proof that no relevant record exists. No silent local lexical fallback is allowed.
Historical before queries are unsupported for EverOS text: use independently rebuilt prefix-only banks for evaluation.

Sequence/structure modes are optional evidence indexes (ESM/Foldseek), explicitly labelled protein_index.
Similarity is not affinity or experimental confidence. Structure files must remain at recorded paths with unchanged hashes.
Use explicit manage supersede/retract operations for effective corrections; free-form metadata alone has no lifecycle effect. Scientific adjudication remains explicit.

Short observations use EverOS episodes under an agent-specific evidence owner; full trajectories retain their real tool calls for cases/skills. No fake tool rounds are added. Rank fusion is retrieval relevance, not experimental confidence.

## Five-layer workflow (0.3)

All five layers must be retained. Use `memory_checkpoint`, `memory_context`, `memory_manage` and `memory_maintain` alongside the original tools.

At task start/resumption, read a named checkpoint and use memory_context for a bounded working context. Before compaction or handoff, write goal, constraints, progress, next_step and evidence_ids with expected_revision; resolve a revision conflict by rereading, not blind overwrite. The tools cannot intercept host compaction by themselves.

After an informative run, save an episode with explicit conditions and outcome. Propose a durable fact through memory_manage(action="fact", data=...) only when its source IDs, evidence_type/basis, units and conditions are explicit. Never promote predicted evidence into measured truth. Treat governance.state=conflict as unresolved and inspect conflict_ids; different conditions can coexist.

Propose reusable procedures as candidate skills with a name/version, steps, preconditions, success_criteria, failure_modes and source_ids. Record real execution outcomes with distinct run_id, skill_name, skill_version, success_criteria and status. Use validate_skill then publish_skill only after validation; three successful runs are an engineering gate, not proof of scientific generalization. Use rollback_skill for a still-valid superseded version. Do not execute unverified native skills merely because their confidence is high.

Use explicit archive/retract/supersede actions with a reason; metadata.supersedes alone is not an executed correction. Original evidence remains readable. Check governance status even on get snapshots. Never silently revive a retracted result. TTL is optional and should not discard scientific evidence; maintain runs on access or can be invoked by the deployment scheduler.

API schemas and examples: docs/FIVE-LAYER-USAGE.md in the installed project. Managed methods require explicit target and matching preconditions when recalled. Use context for bounded injection; raw recall/get remain inspection tools and can contain large or unverified legacy payloads.
