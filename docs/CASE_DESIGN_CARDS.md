# Protein case design-insight revision

Implemented in zkln-08 `/data/tyy/dev/protein_memory`, with modified source files mirrored locally under `protea/`. No Harness changes and no hot patches to the active seed48 frozen experiment; its source manifest was reverified unchanged.

## Generation and downstream use

The protein CaseSummary now explicitly requires cited `structural_insight` and `design_advice`. `key_insight` is taken from structural_insight, no longer a copy of numerical outcomes. Thus skill extraction also receives the structural interpretation as the case's main insight.

Hard per-field character limits: problem/actions/applicability150 each; outcomes/limitations250 each; structural_insight/design_advice500 each. Total narrative ceiling1950 characters, versus2500 previously. Interpretation plus advice receives1000 characters, just over half the narrative budget. These are character limits, not token limits.

Prompt asks for concise observed outcomes, at most two decisive metric values, and Keep/Try/Avoid advice with rationale and a discriminating test. Region/motif/chemistry descriptions should replace position inventories. Exact edit coordinates and their chain/one-based-vs-zero-based semantics remain mandatory when needed. Full sequences, measurements, raw structure evidence and conditions remain archived.

No invented motifs, buried/exposed assignments, contacts, salt bridges, mechanisms or experimental benefit. Chemistry alone is not a mechanism. Unchanged residues are controls, not proof of optimal anchors. Unsupported structural mechanisms must remain unknown; proposed explanations and advice are hypotheses. New fields pass through the existing citation/evidence audit.

## Prompt projection

Render each narrative field once. Replace repeated candidate IDs with local numeric citation aliases and one mapping. Remove per-case full fixed-residue/CDR arrays and cluster-ID inventories from the prompt; preserve target/protocol and point to the full case for exact scope and evidence. No destructive archive pruning.

This is the new protein-case schema, not a migration of old records. It does not rewrite old cases or the running experiment. Use fresh cases for the next experiment; old libraries are not automatically upgraded.

## Example of intended prose (illustration, not a new model-generated result)

Observation: Combined H3 Ser-to-Tyr edits improved the recorded loss versus their immediate parent and passed the gate; the single edits had mixed gate outcomes.
Structural insight: Tyr introduces aromatic character at previously polar Ser positions. Improved packing is a hypothesis, not established by this batch. Mixed single-edit outcomes prevent assigning the combined improvement to either site alone.
Design advice: Keep the fixed scaffold as the comparison control; test isolated substitutions beside the combination. Avoid broadly replacing polar H3 residues with aromatics. Confirm contact geometry before claiming better packing, and keep gate failure separate from objective improvement.
Limits: One computational batch; no affinity or causal validation.

## Validation

59 tests passed, 2 skipped across case projection, dynamic schemas, real extraction/audit/publish pipeline using deterministic provider fixtures, unified recall, online memory, and extraction runtime contracts. Ruff passed. No paid model call was made for validation, so new live-model narrative quality remains to be assessed in a fresh run.
