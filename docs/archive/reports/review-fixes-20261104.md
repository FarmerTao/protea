# Operational review fixes — 2026-11-04

These changes apply to development code. Existing experiment snapshots and data
are not migrated in place.

- AgentCase readers strip only store-owned id/namespace/_artifacts keys. Other
  unexpected fields still fail validation. Reopened memories share the service lock.
- Cluster and Dream receipts are crash-durable. See LEARNING_RECOVERY.md for saved
  result delivery and explicit corrupt-receipt recovery. Unknown paid work is never
  executed again automatically.
- Pairwise biological search degrades subprocess failures to explicit unavailable
  evidence. Empty FASTA IDs and truncated PDB lines raise descriptive ValueError.
  CIF row parsing accepts embedded primes and quoted fields; unsupported multiline
  rows fail explicitly. Parsing errors never manufacture geometry evidence.
- New family records carry geometry_storage_version=2. Counts, contact residues,
  method and limitations remain inline. Full geometry JSON is a verified SHA-256
  blob referenced by structures[key].geometry_detail and the record's _artifacts.
  Use the normal artifact resolver to retrieve it. Existing inline records remain
  readable. Do not interpret absence of inline interactions as absence of contacts.
  Identical structure aliases appear once per member.
- Successful native clustering retains receipt.json, native cluster TSV, stdout
  and stderr; copied inputs, temporary databases and reconstructible output are
  removed. Failures retain their diagnostic directory. Version probing precedes
  scratch creation. No existing experiment directory is automatically cleaned.
- Persistent Foldseek indexes use immutable content signatures including the
  binary hash. Different filter sets coexist. Publication locks are released before
  search. Corrupt generations fail explicitly; quarantine them only with workers
  stopped. Old current/ indexes are ignored, not removed. Idle snapshots now have bounded retention and reader leases; see
  runtime-stability-20261104.md for rollout and quota behavior.
- Molecule payloads and the full input list each have an 8,000-byte limit before
  trajectory storage. Oversized sequences are rejected, not truncated. Cumulative
  Dream corpus admission remains bounded separately and requires explicit cohorts.
- Case-summary prompt revision 10 bounds each field to 240 characters. The rendered
  narrative card also enforces 1,800 characters, including bounded scope metadata.
  Known target names (including the hyphenated form of a target such as IL6) are
  exempted by exact token spans. Measurements and mutations remain forbidden in
  prose; correction scaffolds remain unpublishable. Old oversized stored summaries
  must be regenerated under the new revision, not sliced during recall.
- Clustering precomputes scope, references and biological applicability once per
  record per call. Pairwise similarity semantics remain unchanged; no mutable
  cross-request cache is introduced.
- Removed unused EverOS projection adapters, unused artifact scope state,
  redundant index-manifest state and unused watchdog heartbeat method. Public
  search/version wrappers and the tested geometry-difference API remain supported;
  absence of an internal caller is not grounds for breaking an external API.
- Lint errors are corrected, including explicit fixture reuse in tests. No global
  lint suppression is introduced.
