"""Opt-in real local checkpoint smoke test; never download models."""

import os

import pytest

from protein_memory.evidence import EvidenceStore as MemoryStore
from protein_memory.protein import ESMEmbedder


@pytest.mark.skipif(not os.environ.get("PROTEIN_MEMORY_TEST_ESM"), reason="No local ESM test checkpoint configured")
def test_local_esm_self_retrieval(tmp_path):
    import torch

    torch.set_num_threads(2)
    embedder = ESMEmbedder(os.environ["PROTEIN_MEMORY_TEST_ESM"], model_id="local-smoke-test")
    store = MemoryStore(tmp_path / "esm.db", scope="esm-test", embedder=embedder)
    sequence = "MKTAYIAKQRQISFVKSHFSRQDILDLWIYHTQGYFP"
    record = store.remember("Synthetic test, not binding evidence", sequence=sequence)
    hit = store.recall(mode="sequence", sequence=sequence)[0]
    assert hit["id"] == record["id"]
    assert hit["metric"] == "cosine" and hit["score"] > 0.999
