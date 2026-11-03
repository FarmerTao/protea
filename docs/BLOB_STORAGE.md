# MV2 + immutable blobs (implemented 2026-11-02)

MV2 stores cases, trajectories, skills, audit records and its built-in indexes. Protein attachments are raw files owned by the memory system. There is no separate `indexes/` or `exports/` directory.

```text
memory/
  archive/memory.mv2
  blobs/sha256/ab/<full-sha256>.cif
  views/structures.csv
```

`ProteinMemory(root_path)` still takes the **archive directory**. Use `memory/archive` for the layout above. For a flat archive directory with a name other than `archive`, `blobs/` and `views/` live inside that directory. Paths in MV2 are original-source provenance; reads use hashes relative to the blob store, not those original paths. Copying the whole memory directory preserves functionality.

## Write and read contract

`add_case` accepts `structure_path` or local `artifact_refs` locators, within the configured `artifact_roots`. Files are limited to 8 MB each; records have an independent 8 MB limit. Sources are read once with a bounded read. References are generated internally under the reserved `_artifacts` mapping:

```json
{
  "storage": "sha256-blob-v1",
  "sha256": "<64 lowercase hex characters>",
  "size": 554803,
  "media_type": "chemical/x-mmcif",
  "suffix": ".cif",
  "role": "designed_complex"
}
```

Blob identity is SHA256 over original bytes. `.mmcif` is normalized to `.cif`, `.fa` to `.fasta`. Identical bytes reuse one file, even under different source names or suffixes; the first stored suffix/media type wins. A per-store writer lock serializes publication. New files are fsynced, published without overwrite, and their directory entries fsynced before an MV2 reference may be committed. Files are read-only as an accidental-edit safeguard; every read still verifies size and SHA256. Missing files, changed bytes, invalid references and symlinks fail explicitly. Re-ingestion does not silently repair corrupt blobs.

MV2 still uses its own internal serialization/compression; removing Base64 **attachments** does not change the MV2 envelope format. Legacy embedded attachments are rejected both on write and when reopening an archive. No compatibility reader or automatic migration is provided.

A failed MV2 commit can leave an unreferenced blob. This is safe and no automatic garbage collection occurs. Do not remove blobs merely because the latest cases do not mention them: history, trajectory records and skill evidence must all be accounted for before any future GC implementation.

## Human browsing index

Call `memory.rebuild_structure_view()` in Python, or send the authenticated, owner-scoped RPC `operation="rebuild_structure_view"`. It returns the CSV path. The default agent writes `views/structures.csv`; other owners write `views/<owner_type>/<owner_id>/structures.csv`, preventing one namespace from replacing or revealing another's view.

Columns include case/candidate ID, target, cycle, loss, gate, objective/key, role, SHA256, size and the usable absolute structure path. Harness ingestion now preserves candidate ID and candidate cycle. Missing source fields stay blank; an arbitrary objective is not mislabeled as loss. Rebuild after moving the store to refresh absolute paths. The view is explicitly generated on demand; it is not automatically refreshed on every insertion. All structures are verified before atomic replacement of the previous CSV.

Open listed `.cif`/`.pdb` files directly in PyMOL or ChimeraX. Treat them as immutable; save edited designs as new files and ingest them as new artifacts.

## Backup and restore

A lone `memory.mv2` is no longer a complete backup. Quiesce all writers and close the archive, then copy `archive/` and **all of** `blobs/` together to a destination of your choice. Compute a SHA256 checksum manifest for the copied MV2 and blob files, and verify the manifest after transfer. Copying all immutable blobs is conservative and retains historical references. `views/` is optional and can be regenerated. Do not copy a live MV2 file without a supported consistent snapshot mechanism. Automated snapshot/export and migration commands are not included in this change.

Restore into a separate directory, verify the manifest, reopen the archive and rebuild structure views to check current case structures. Do not delete the source store until verification succeeds.

## Deployment boundary

This change is installed only in the development repository. The active R12 experiment uses its frozen source and existing archive; neither has been migrated or restarted. Start a fresh memory store for the new implementation, or perform an explicit separately reviewed migration before using historical embedded archives.
