
## Compile a reviewed contrast case offline

`compile_contrast_card.py --packet REVIEWED_PACKET --expected-sha256 REVIEW_DIGEST
--source-root EVIDENCE_ROOT --target TARGET --out NEW_CARD_JSON` turns one selected
case into an unpublished parent-context card. Selection and experimental auditing
belong to the preceding workflow. This helper makes no Laya or folding call and
does not write to the memory service. The output path must be new.

It verifies the reviewed packet and source-file hashes, direct-parent links,
chronology, matching single substitutions, loss signs, and execution-proof fields.
Only canonical amino-acid changes and bounded identifiers enter the template;
free-form notes never become instructions. Sources must remain under the evidence
root. Both outcomes and uncertainty are retained. The current template supports
opposite-sign computational-loss observations on different parent backgrounds;
other evidence shapes require a separately reviewed template.

Sixteen synthetic checks cover the input contract and exact-parent matching. Compiling the real reviewed E1
packet reproduced the registered P2 B content and SHA256 exactly (52 words).
That verifies rendering/provenance compatibility; the six-run P2 efficacy
comparison remains in progress. The in-flight cards and runtime stay frozen.

The compiled card preserves both parent/child sequence identities, edit, measured losses and source record IDs. `context_for_parent(card, target=..., parent_sequence=...)` returns a compact historical observation only for an exact parent sequence. New parents and already-edited children get no match; different targets are rejected. It neither transfers an edit nor enforces an action.

Sequence equality does not verify evaluation-protocol equality; returned context keeps that uncertainty explicit and unpublished. The real E1 failure parent matched in read-only replay. Independent convergence evaluation of this component remains pending; frozen P2 and P3 cards are unaffected.

## Experimental selected-parent input connection

`ParentContextSession(session, directory=..., card=compiled_card, mode=...)` supports `static` and `exact_parent`. Both retain the same generic card. The latter reads the official `ToolContext.metadata["parent"]` and adds a matched historical fact before design, recording the parent and added text cost in `parent_context.json`. It does not select or override an action, and adds no model or fold call.

Five binding tests plus21direct regressions pass. Six no-network captures through the real Harness design phase matched the known success/failure parents; added text was49words including its heading. This is input-path compatibility, not actual provider receipt or convergence evidence. The separate P4 runner and parent/provider auditor are implemented; the frozen independent comparison remains pending. Active experiments do not use this connection.


## Experimental parent-context runner

`parent_context_run.py` reuses the fixed-ten budget. Each registration row must specify `parent_context_mode` (`static` or `exact_parent`) and `card_payload_sha256`, computed over the entire card using `json.dumps(card, sort_keys=True, separators=(",", ":"), allow_nan=False)`. Include compiler, session and fixed-ten runner source hashes. The entry point restores process-local wrappers on exit and rejects duplicate attempts without changing existing task state. Nine new checks plus26related regressions pass. It adds no model/fold call; protein efficacy is unvalidated. P2/P3 code and cards are unchanged.


## Parent-context treatment audit

`audit_parent_context_run.py --experiment EXPERIMENT_DIRECTORY` verifies the full structured card and reconstructs each historical fact from the actual evaluated candidate's parent. It checks the recorded match, loss signs, text cost, phase input and actual provider trace, including repair calls. All ten rounds must be covered. Generic evidence failures remain failures; generic_audit.json is separate and the final composed audit.json is published only after parent checks finish. Use this auditor for P4; a generic audit alone does not verify the added treatment. Do not run it on P2 directories.

The auditor computes matching opportunities for both arms separately from verified provider delivery, with call and unique-round counts so repair calls do not inflate exposure rounds. The comparator reports opportunities, delivery and added words/bytes; missing remains null. Zero-opportunity valid A10 stays in its original registered slot, without filtering or replacement.

Forty-six related tests and Ruff pass after this reporting correction. The unlaunched P4 v1 registration is preserved; prelaunch v2 records the postprocessing amendment with treatment/card/order/budget/A10 unchanged. The six-run screen waits for P2/P3 terminal audits. Engineering tests and registration are not evidence of real P4 provider delivery or convergence benefit. The campaign operator must enforce cross-plan ordering; the generic launcher checks earlier slots only within its own plan.
