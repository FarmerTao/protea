# Local MV2 runtime

The default library implementation now uses `memvid-sdk==2.0.160` and CPU `fastembed==0.9.1`. No hosted Memvid API, API key, SQLite, LanceDB, EverOS backend, or Laya process is required by this runtime. Legacy modules remain in the checkout but are not part of the new runtime.

## Storage and ownership

One project uses one `memory.mv2`, with explicit `user` and `agent` namespaces. The loopback service is its sole writer. A file lock rejects another writer. Each complete immutable record is compressed, checksummed and stored in frame metadata; the adapter verifies read-after-commit. This avoids assuming SDK searchable text is an exact raw payload. A commit error blocks further writes until reopen/reconciliation.

Cases, declared evidence, original protein/numeric attachments and complete skill objects survive close/reopen. A changed payload under an existing ID is rejected. Skills reference archived case IDs; retired skills, incompatible targets/protocols and mismatched evidence are rejected. Autonomous generated skills remain advisory, never independently validated. Stronger evidence-level publication requires a separate independent validation workflow and is currently rejected.

`users/<id>/.cases/`, `agents/<id>/.cases/` and agent `skills/<id>/SKILL.md` remain physical Markdown projections. Exact supplied Markdown is also archived. Existing draft edits are preserved instead of overwritten. Only registered `structure_path` / `artifact_refs` files under allowed roots and supported protein/numeric formats are read automatically; arbitrary configuration files are not ingested. Materialized biological-tool files are disposable caches, verified against archived hashes.

User conversation memory now stores user messages as original records and retrieves them locally; agent/tool messages use the agent namespace. Synthetic design prompts are agent records. This is not a claim that EverOS profile extraction has been reproduced.

## Offline embeddings

Provision `PROTEIN_MEMORY_EMBEDDING_DIR` or `--model-dir` with a verified manifest and the five BGE model/tokenizer files. Runtime loading is offline-only, CPU-only and checks all SHA256 values. Model identity includes weights/tokenizer-manifest fingerprint and pooling version. Different spaces cannot silently share an archive. Memvid telemetry is disabled by this adapter.

The packaged SDK lacks native FastEmbed support. This adapter generates local vectors and explicitly passes them through `put_many(embeddings=..., embedding_identity=...)`. It does not use the failing short-document `put_many(embedder=...)` route. Full text is embedded in bounded UTF-8 chunks; a bounded search preview is distinct from the complete archived content.

Direct local Python use:

```python
from protein_memory import ProteinMemory
with ProteinMemory('/path/to/new-project', owner_type='agent', owner_id='default') as memory:
    memory.add_case({'id': 'example', 'case_kind': 'general', 'content': 'Observed evidence'})
    hits = memory.search_by_text('evidence')
```

## Biological search and learning

Set `PROTEIN_MEMORY_FOLDSEEK` and `PROTEIN_MEMORY_MMSEQS` to official binaries. Tools are called on demand; text-only use does not need them. Structure search requires explicit chain roles and uses interface lDDT, not an incorrectly named TM-score. MMseqs2 identity remains on its returned 0–1 scale. RRF starts rank numbering separately for each modality.

Clustering uses biological/scope gates plus complete-link text similarity, with no Laya fallback. Text threshold 0.8 is an uncalibrated engineering default. Embeddings group related observations; they do not establish scientific validity.

The Harness adapter synthesizes advisory skills with the currently configured Harness provider. Structured tool replies and valid JSON are accepted; empty/invalid replies fail. Inputs and successful skills retain source IDs. A persistent MV2 job claim prevents concurrent/repeated work on the same source set/model/algorithm; an interrupted or failed job is not silently rerun. Explicit recovery is needed for those jobs. Changed source groups create new jobs. Automatic consolidation is controlled by `evolution.enabled`, at every fifth completed cycle; `memory_maintain` can request it explicitly. This replaces the legacy Laya-driven scheduler/Dream route; it does not reproduce the retired trajectory-replay algorithm.

## Harness deployment

Set Protea plugin configuration `storage_engine="mv2"`, `base_url` to the loopback service, `token_file` to its local 0600 credential and a matching `project_id`. Memory ownership comes from Harness `memory.userId` / `memory.agentId`. A local authentication token separates same-machine clients; it is not a cloud/API subscription key.

The existing global Harness configuration is preserved. The verified deployment profile is documented in the delivery report. Use a fresh project root; existing legacy roots are never silently migrated or cleared.

## Limits

- SDK free-tier capacity reported in testing is 50 MiB. It is not unlimited; size the archive before a long experiment. Capacity errors are explicit and do not trigger data deletion.
- This adapter bounds an attachment to 8 MB and a complete record to 16 MB; oversized inputs require explicit splitting.
- BGE-small-en-v1.5 is an English model. Chinese/multilingual retrieval quality and clustering thresholds need a representative benchmark before quality claims.
- The new schema is not an automatic migration tool for old SQLite/EverOS data.
- Model files, code, Markdown drafts and reproducible tool caches are external to `.mv2`; original registered experiment attachments are inside it.
