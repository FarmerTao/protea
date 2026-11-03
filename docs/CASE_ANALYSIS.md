# Reasoned case cards — 2026-11-02

Implemented in zkln-02:/data/tyy/dev/protein_memory (development only).

The ingestion adapter now preserves candidate metadata before search-history
normalization discards it: hypothesis, strategy, explicit analysis/reasoning
summary, structure/sequence analysis, gate evidence, weighted loss components,
quality/developability reports, and original metrics. Linked-parent evidence is
preserved separately. Existing immutable observations are not rewritten.

The prompt card adds bounded, sourced explanation:
- Design intent is explicitly an agent hypothesis, not an established mechanism.
- Structure observations describe CDR interface-residue share and contacted/missed
  hotspot counts using recorded measurements.
- Interface confidence, aligned-error interface score, pose deviation and sequence
  compatibility have readable labels. Parent metric changes are shown only under
  the card's comparison contract. These are not affinity measurements.
- Simple polar-to-nonpolar sequence changes are identified directly from sequences;
  packing/contact consequences are left untested, not inferred as improved binding.
- Available weighted structural loss contributions explain score accounting,
  not causal mechanisms. Missing complete decomposition is stated explicitly.
- Explicit analysis supplied by other coding/tool agents is displayed with source
  attribution and an unverified label. Raw transcripts are not mined for reasoning.

Generic records can include `analysis: {summary, source, evidence_refs}` or
`result.analysis`; AgentCase v2 uses `result.analysis` to preserve its seven-field
schema. Sources/references remain in original evidence; their presence alone is
not an independent validation of the explanation. The card labels recorded prose
as unverified. It does not claim an automated evidence-audit stage was added.

Cards remain capped at 1800 characters, reserving up to 800 for explanation and
prioritizing complete ID/score/gate lines. Omitted context is marked explicitly.
Additional analysis remains accessible through memory_get. Generated explanation
is deterministic; no extra model calls, folding or experimental validation occurred.

Example: `example-card.txt`, derived from existing R6 fixture evidence (not R12).
It includes the historical hypothesis, 93.5% CDR share, 6 contacted/12 missed
hotspots, interface/sequence proxies and recorded score contributions. It is a
1251-character card, not a new biological result.

Metric meanings verified against local Harness agents/phases.py `_post_filter_evidence`
and metric_definitions; CDR fraction semantics against core/gate.py; loss accounting
against servers/backends/loss_objective.py and loss_confidence_scorer.py.

Limitations: archived sparse cases are not retroactively enriched; no new
structure-analysis tool or LLM biological reviewer was added. Rich prose must be
supplied by the producing agent/tool, while measured observations are rendered
automatically. Score causality, per-mutation attribution, and experimental
binding remain unproven.

Validation: memory suite 172 passed, 1 skipped, 2 deselected (44.01s).
Harness environment candidate/analysis/adapter boundary: 13 passed (0.75s).
Ruff passed for changed production files and new tests. Capacity-growth test
was excluded; the async adapter is covered by the separate Harness run.
During integration, the current development Harness runtime no longer exposed
`evaluation_protocol_id`; the adapter now uses its already-existing protocol_id
fallback when that attribute is absent, while retaining the native function when
present. Tests cover both environment paths. No running/frozen source changed.
