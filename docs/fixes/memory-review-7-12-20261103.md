# Memory review: issues 7–12

Development repositories: zkln-02:/data/tyy/dev/protein_memory and /data/tyy/dev/release/OpenDDE-Harness. No old frozen source or archived records changed. No commits.

## Findings and fixes

7. Current native clustering already returned exclusions inside clustering.excluded; this was not absent, but easy for callers to overlook. Added top-level excluded, requested_member_count, included_member_count, excluded_member_count and coverage_status. Catalogs retain explicit coverage. A family's own member_count continues to count its actual members rather than excluded inputs.
8. _session/get(close) were direct dictionary lookups, not scans; steps() performed two full scans. MV2Archive now indexes owner scope, scope+kind and scope+kind+session_id. Both archive recovery and successful commits update these indexes. Trajectory reads use the session index; unrelated archive growth no longer expands those scans. Processing the selected trajectory itself still scales with its length.
9. Document and query embeddings now execute outside the archive lock. Writes recheck closed/uncertain state and immutable-ID conflicts after inference and before committing. SDK I/O remains serialized. Lazy embedder loading is protected separately. Actual BGE validation: four concurrent writes and eight concurrent searches passed, with all four records returned.
10. Latest interface catalogs already suppress original observations in production retrieval. Added legacy no-catalog protection after RRF and before top_k: a qualified family suppresses its source_case_ids, allowing unrelated results to fill the budget. No outcome-based ranking or interface-priority weight added.
11. Current Harness recurring_offender_ids already adds one to internal zero-based positions. Added explicit position_semantics to new observations, design-case output and Dream/Cluster evidence facts. Internal config positions remain zero-based; actual sequence mutation positions and rendered recurring offenders are one-based, with candidate-sequence versus chain-sequence coordinate frames explicitly named. Structure author residue IDs are not claimed to be sequence offsets.
12. New descendant observations require a resolvable parent ID and nonempty parent sequence, from the supplied matching parent or same-task/target/protocol archived evidence. A root is explicitly identified and legitimately has no parent. Entire batches validate before any new record is written. Mutation from/to residues derive from actual equal-length parent/child sequences, not agent annotations. Length-changing comparisons are marked not comparable; no null from residues fabricated. Existing immutable observations are not retroactively repaired without provenance. Dream no longer calls an unavailable sequence diff a no-edit event.

## Validation

- 58 memory regression tests passed (15.48s).
- 88 archive/trajectory/Dream/native-family/replay/blob regression tests passed (72.29s), including archive reopen and the existing capacity test.
- 17 actual Harness-boundary tests passed under Harness Python 3.12 (4 unrelated tests deselected).
- 37 compute-service tests passed; exception handling now logs original tracebacks while retaining the client error message.
- Real local BGE: 4 concurrent archive writes, 8 concurrent queries, all passed without paid model calls.
- Ruff checks passed for modified archive, embedding, trajectory, adapter and new/updated test files, plus modified Harness files.

R15 CUDA root cause is not yet established. Full runtime preflight and any subsequent new-run launch are recorded separately under r15-cuda-diagnosis-20261103 and r16-launch-20261103. Memory fixes alone do not establish CUDA recovery.
