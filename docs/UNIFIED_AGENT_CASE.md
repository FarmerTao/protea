# Unified AgentCase

General agent work and protein work use the same vendored `AgentCase` type and
`AgentCaseExtractor.aextract_with_reason` entry point. There is one published
case per extracted experience, not a second protein case beside the agent case.
The fork adds an optional verified `protein_evidence` argument; this extension is
not an upstream claim about protein reasoning.

## Write path

1. The host records actual tool calls/results. Protein results carry an explicit
   `protein_artifacts` manifest (`schema: protein-artifacts-v1`) containing target,
   host-owned evaluator protocol, conditions and candidate objects. Each candidate
   has an identity, role, optional parent, evaluation fields, chain-keyed sequences,
   and/or an allowed structure path and explicit chain roles. Assistant prose is
   never parsed to discover artifact paths or invent candidate evidence.
2. `memory_prepare_protein` verifies the cell belongs to the claimed raw request
   and its committed tail. It resolves paths under configured read roots, snapshots
   bytes in the blob store, parses structures with Biotite, records sequence and
   structure hashes, and rejects explicit chain-sequence disagreement. A structure
   is not required when the actual sequence is available.
3. Native Foldseek interface clustering groups compatible explicit dimers in the
   same target/protocol/conditions scope. The native receipt and its hash are kept;
   unavailable clustering is recorded as unavailable, never replaced by an invented
   singleton. Group membership is a relation on candidates, not a second Case type.
4. The same extractor emits an AgentCase. General trajectories keep the original
   exploration/quality gates. Verified protein tool events use citation-bearing
   problem/actions/outcomes/applicability/limitations sections and mandatory LLM
   evidence review. They do not fabricate user turns to meet conversation gates.
5. AgentSkillExtractor uses source cases and deterministic applicability bindings.
   A model cannot merge unrelated protein sources or broaden their target, protocol
   or conditions. Protein skill text is evidence-reviewed before publication.
6. MV2 publishes the complete batch atomically. Prepared evidence, raw observations,
   model receipts and source references remain auditable. An interrupted/failed
   extraction is not automatically issued again. Identical completed requests reuse
   their result without a second model invocation.

The host's `build_design_case_v2` emits candidate manifests. `DesignMemory.record`
sends explicit protein outcomes as tool events; `HarnessBackend.record_cycle` also
uses the same extractor, while preserving raw observation receipts for callers.
Automatic cycle recording no longer creates a separate interface-family summary.

## Read path

`memory_search` is the one retrieval entry: text uses MV2;
sequence similarity uses MMseqs2; explicit dimer interface similarity uses
Foldseek. Temporary candidate/chain projections map every match back to its
canonical Case and are never stored as additional cases. Target, protocol and
conditions are filtered before the text result limit. Existing RRF combines
rankings; no EverAlgo rank package is used. Case-only retrieval is
`memory_search` with `memory_type="agent_case"`; there is no separate case search
operation, and case products are agent-scoped.

With `include_skills=True`, matching cases and skills have separate bounded
slots. A protein skill requires a matched source case through a biological lane
and explicitly supplied protocol and conditions. Text similarity alone does not
inject a protein skill. Case cards include limitations and references; oversized
cards ask the caller to retrieve the full record rather than truncate a claim.

Harness `recall_scoped` feeds these cases and skills into the next design prompt.
The Python client's `recall`, `consult`, `get` and `export_skill` use canonical
records. `consult` returns advisory skills (or no advice), not a biological
recommendation certified by similarity. The MCP surface forwards the same paths;
external callers cannot call preparation or commit operations or choose identities.

Example of a client query (identities and credentials are configured by the host):

```python
hits = client.recall(
    query="Prior failed variants and limitations",
    mode="multi_modal", sequence="ACDEFGHIK",
    target="target-name", protocol="host-evaluator-version",
    conditions={"design_type": "minibinder", "hotspots": [],
                "fixed_residues": {}, "cdr_regions": {}},
    include_skills=True,
)
full_case = client.get(hits[0]["case_id"]) if hits else None
```

## Dream

Dream proposal bindings use development observations only. Exact sequence or
structure identities associate them with source cases from the same run; case
narratives and validation cases are not proposal input. The existing bounded
replay, held-out split rules and evidence audit remain mandatory. Published skill
applicability is derived by the server, including source case versions. Automatic
retrieval checks those versions and conditions. An unbound historical Dream skill
remains inspectable but cannot be automatically injected through this path.

## Compatibility and limits

- Historical raw observations and family summaries are retained, not silently
  migrated. Canonical search intentionally does not fall back to legacy families.
  Legacy archival/summary APIs have been removed; new runs use fresh banks.
- Protein manifests may carry sequences or parsed monomer structures. Native
  structural clustering/search currently supports explicitly assigned dimer
  interfaces; monomer fold similarity and ambiguous larger-complex interfaces
  are not implemented by this adapter. Sequence and text retrieval remain usable.
- For a sequence with no chain assignment (`unspecified`), no chain agreement is
  claimed. Use explicit chain-keyed sequences when binding sequence to coordinates.
- Native similarity is not binding affinity, causal evidence or validated skill
  transfer. Engineering tests with controlled model responses do not establish
  real-model extraction quality or improved protein design outcomes.
- This implementation still scans active scoped case projections and bounds skill
  lookup at 1,000 active products. Large-archive scaling needs separate evaluation.

## Model transport and audit budgets

The host provider/model is used for extraction. DeepSeek receives an explicit
JSON schema with JSON text output; other supported providers can use the
extraction tool. Both paths undergo the same typed parsing and evidence audits.
Audit citation schemas enumerate permitted fact IDs. Candidate occurrences retain
their source events when an evaluated candidate becomes a later input; changed
sequence, evaluation or parent identity is still rejected. Mutation facts are
computed from frozen chain sequences, not declared action positions.

The Protea plugin accepts `memory_max_tokens`, `memory_max_calls`, and
`memory_timeout`. Set `memory_format_repairs` to `1` to allow one correction of a
completed response that fails its JSON schema (default `0`). Each correction has
its own receipt and consumes the same call budget. Timeouts, errors, refusals and
truncated responses are not automatically retried. An evidence rejection remains
a rejection; a formatting correction cannot bypass it. Choose a token budget
that leaves room for the configured provider's reasoning and final JSON.

Finalize pending memory before closing the provider session. Failed finalization
must remain visible so the host does not report a successful memory flush.

A complete, linked protein tool call/result is published during the session, so
later design cycles can retrieve it. Incomplete tool calls remain buffered; ending
with an incomplete call is an explicit error. Protein summaries consume the same
verified candidate/event evidence that supports auditing. Raw trajectory prose,
autogenerated lessons and outcome-trigger tags remain archived but are not treated
as factual motives or injected as independent evidence. The summary schema exposes
permitted candidate IDs and text bounds to the provider; structural cluster IDs
cannot replace candidate citations.

A complete evidence audit may reject a proposed Skill. In that case, its proposal and audit are retained in job diagnostics, and it is neither published nor retrieved. The verified Case still commits. Transport errors, malformed audits and rejected Cases remain explicit extraction failures; no automatic paid-request replay is introduced.
