# Embedding clustering (2026-10-29)

Clustering no longer calls Laya. It uses explicit biological/scope gates, text embeddings and deterministic complete-link grouping, followed by the existing generative synthesis interface. Opposite outcomes are not partition keys. Similarity is not scientific validation.

## Runtime

Use the independently verified environment at `/data/tyy/dev/protea-review-20261029/venv` for review. Dependencies: `fastembed==0.9.1`, `memvid-sdk==2.0.160`. These are not yet installed in the production Harness environment. The CPU provider is BAAI/bge-small-en-v1.5, 384 dimensions, 400-byte lossless input chunking, mean/L2 pooling. Input above 1 MB fails explicitly. Model loading failures do not fall back to Laya, random/hash vectors, or lexical search. The server could not reach Hugging Face, so real model inference and quality calibration remain unverified.

```python
from protein_memory.memory.case_clustering import CaseClusterer
report = CaseClusterer(text_min=0.8).cluster(cases)
```

For proteins configure the retained `FoldseekSearch`, `MMseqsSearch` and restricted `ArtifactResolver`; missing tools/artifacts/chain roles do not fabricate biological matches. `ProteinMemory.cluster_cases(cases, ...)` supplies these adapters. Its surrounding legacy constructor is still blocked by the incomplete MV2 migration; the standalone CaseClusterer is the independently tested entry point.

The 0.8 cosine threshold is an engineering starting point, not a calibrated reliability level. Incompatible namespaces/owners/targets/protocols/conditions are kept apart, including missing-vs-present scope fields. Explicit legacy Laya scanner arguments are rejected. Returned reports identify the text model/pooling and biological comparisons.

AgentCase schema validation and artifact path/hash checks were restored as pure Python helpers; this does not restore the retired EverOS storage backend or SQLite registry. Artifact registries must be supplied through an MV2 lookup; the old SQLite registry argument fails explicitly.

Batch admission uses case count (default 5), not Laya novelty/conflict classification. It claims no persisted cooldown. Existing durable per-revision job records are still needed; those legacy learning stores remain SQLite and are not a completed MV2 migration.

## Memvid SDK compatibility findings

In the installed Linux wheel, native `embedding_model="bge-small"` fails with MV015 because the fastembed feature is not compiled in. An external CPU provider is required.

In SDK 2.0.160, a minimal short-document `put_many(embedder=...)` reproduction produced zero vector-index bytes and MV011 on semantic lookup, even after commit/enable_vec. Explicit `put_many(..., embeddings=vectors, embedding_identity=...)` followed by commit and semantic lookup passed a real Rust/MV2 contract test. That test uses fixed fixture vectors and is **not** evidence of semantic quality. For long documents, align explicit vectors with the chosen document/chunk representation; do not silently drop text or confuse per-case pooling with per-chunk vectors.

Do not switch the live service yet. See the review report for broken backend imports, SDK API mismatch, incomplete evidence/skill persistence, applicability failures, and remaining SQLite dependencies. User/agent directories must remain separate in the new adapter; the user authorized replacing the EverOS user path, but a new working user-memory service has not been implemented by this clustering change.
