# Compact recall cards

Development change, 2026-11-02. Applies to the development Protein Memory service;
the stopped R12 frozen source and evidence are not modified.

## Data flow

Full immutable case -> unchanged retrieval/indexing -> bounded evidence card -> prompt.
`recall` and `search_multi_modal` return card text in `content`. The RPC envelope
remains JSON for transport; it no longer includes raw case JSON as the card or
in nested record/metadata fields. `memory_get(id=case_id)` (RPC `get`) returns
the original record on demand. Direct Python search retains its raw `record`
for programmatic consumers; only `content` is intended for prompt injection.

Cards are deterministic, at most 1,800 Unicode characters each (not tokens).
The existing top-k controls count; no aggregate token budget is introduced.
Search indexing, fusion ranks, source storage, and learning input are unchanged.
No LLM summarizer, extra provider call, migration or embedding rebuild is needed.

## Included facts

- Case ID, target and evaluation protocol, bounded declared context.
- Explicit action kind/tool/name/summary, or up to two steps and total step count.
- Parent-child substitutions in sequence coordinates (1-based), at most ten.
  Length-changing records report lengths; no unverified alignment is inferred.
- Score, baseline and signed delta when comparable, metric direction, gate outcome.
- AgentCase check counts grouped by evidence basis and status; goal state.
- Evidence limitations and original-record retrieval instruction.

No full sequences, raw content/transcripts, arbitrary parameter dictionaries,
fixed-residue lists, attachments or tool outputs are projected. Long declared
summaries are clipped with an ellipsis. Missing facts stay unknown. Unstructured
records without explicit summaries/actions may produce a sparse card; they are
not silently interpreted by an LLM. Conflicting/invalid AgentCase schemas still
fail validation.

Legacy `protein_design.outcome` uses `objective`, `parent_objective`,
`objective_key`, `direction`, `gate_passed` and `gate_reason`. The legacy contract
places both scores under the case protocol. An explicitly differing
`baseline_protocol` prevents a delta. Joint edits are never attributed to one
site; computational predictions are not presented as experimental binding.

General records may supply `action` (string or dict), `actions`/`steps`, and
`evaluation` (or AgentCase `result.evaluation`):

```json
{
  "action": {"kind": "llm", "name": "generate_candidates"},
  "evaluation": {
    "metric": "quality", "score": 0.8, "baseline_score": 0.6,
    "direction": "higher", "protocol": "evaluator-v1",
    "baseline_protocol": "evaluator-v1"
  }
}
```

Generic deltas require matching explicit protocol IDs or an explicit
`comparable: true`; an explicit mismatch overrides this flag. This is a
presentation contract, not a new universal action/evaluation storage schema.
It does not establish matched input conditions independently or aggregate
multi-output action statistics. Comparative grouping and task-specific
relevance explanations remain future work.

## Example and verification

The archived IL6 example compresses from 1,447 search-view JSON characters to
687 card characters (~52.5% reduction). It preserves S33A/S58A, loss
1.63882 -> 1.48114, delta -0.157686 and gate passed. This is a size example,
not evidence of improved design performance.

Tests cover score zero/NaN/infinity/boolean/missing cases, incompatible protocols,
joint edits, sequence-length changes, card limits, generic LLM/tool actions,
AgentCase checks, both RPC recall paths and original record preservation.
