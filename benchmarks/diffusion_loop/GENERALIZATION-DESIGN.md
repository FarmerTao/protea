# Diffusion operation integration: required production changes

Status: design and interface prototypes, **not full PROTEA integration**. No scientific run.

## Confirmed current incompatibility

Production `memory/procedure_skills.py` SYSTEM explicitly permits only `single_substitution`, forbids prescribing diffusion tools, and its `validate_proposal` classifies support using antibody loss deltas. Diffusion generation changes a structure region, then MPNN may redesign many positions. Encoding that as one residue mutation would fabricate the evidence contract. The benchmark prototype therefore refuses `arm=full` in its factory.

## Proposed backward-compatible production contract

1. Add versioned `operation_context` with `kind` discriminator:
   - `single_substitution`: retain old exact-parent / position / original-AA / target-AA semantics unchanged.
   - `parent_conditioned_diffusion`: parent backbone SHA, residue design mask, generator and checkpoint identity, fixed steps, seed and generated backbone SHA.
   - `inverse_folding`: source backbone SHA, MPNN model, temperature, generated sequence SHA.
   - `sequence_refold`: only sequence input, independent predictor identity/config, artifact SHA, native-confidence scale, CA-RMSD and quality gates.
2. Production observation ingestion accepts an immutable composite episode containing these linked operations. Preserve failures as explicit status, not missing loss. Parent population entry is current task state, distinct from frozen cross-session H.
3. Production `collect/comparable` dispatches by operation kind/evaluation protocol. No comparison across incompatible objectives or fake single-AA deltas. Success is the prospective fixed-quality criterion; causal support requires a genuine comparable parent evaluation, otherwise classify as observed outcome without improvement claim.
4. Existing Laya episode grouping/review, existing method-family relation, existing proposal generation, revision/retain/archive, publication and applicability lifecycle receive the same normalized episode representation. Operation-specific prompt sections selected by schema; old single-substitution prompt frozen for old registrations.
5. Existing production method record gains supported operation kinds and required tool capabilities. Router/load filters actual current parent and tools. Scope, family version and evidence dependencies remain authoritative; unsupported parent transfer is an explicit hypothesis.
6. Tests must cover legacy byte/behavior compatibility, diffusion evidence provenance, negative/failure preservation, family revisions, hold vs error, publication failure, scoped recall/router/load and a real-provider lifecycle witness. A valid hold is allowed, but mock commit-to-offer wiring is not scientific evidence.

## Run prerequisites still unmet

- No production generalization committed yet; no claim of full memory readiness.
- BoltzGen parent redesign and MPNN CLI backend implemented as preparation, but unexecuted on GPU.
- No independent Boltz CLI in inspected environment. Existing BoltzGen folding config reads design artifacts, so template independence is not yet verified; do not substitute it silently.
- No stable available GPU established on allowed hosts. The last read-only inventory found occupied 1–7, active GPU6 on8 and transient allocations on9. Host10 was never accessed.
- No real three-stage smoke or frozen scientific registration.
