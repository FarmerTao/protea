# Retrieval evaluation evidence

`retrieval_golden.json` is an agent-authored synthetic regression dataset with explicit relevance labels, not human-validated protein evidence. `retrieval_baseline.json` preserves a historical external evaluator run requiring the real embedding model directory; the evaluator is not shipped here, so these artifacts alone do not reproduce or enforce its results. Keep both files even when there are no runtime imports.

Recall@k compares retrieved case IDs with each query's relevance labels. The historical baseline records 40 queries, model identity, text view and dataset SHA256; it is not a measurement of current code. Exact aggregation and digest serialization must be recovered from the external evaluator before claiming reproduction. Do not lower or delete this evidence to hide a regression.
