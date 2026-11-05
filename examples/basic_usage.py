"""Minimal runnable example for Protein Memory (current API).

Uses a deterministic stub embedder so the script runs without
PROTEIN_MEMORY_EMBEDDING_DIR / a local BGE checkout. For real semantic
search, construct ProteinMemory with TextEmbeddings(model_dir=...) or set
that environment variable (see README).
"""

from __future__ import annotations

import hashlib
import math
import tempfile
from pathlib import Path

from protein_memory import ProteinMemory


class StubEmbedder:
    """Non-semantic fixture embedder (same contract as tests/test_local_mv2.py)."""

    model_name = "example-stub-not-semantic"
    dimension = 8

    def embed_documents(self, texts):
        vectors = []
        for text in texts:
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            raw = [((digest[i % len(digest)] / 255.0) * 2 - 1) for i in range(self.dimension)]
            norm = math.sqrt(sum(x * x for x in raw)) or 1.0
            vectors.append([x / norm for x in raw])
        return vectors

    def embed_query(self, text):
        return self.embed_documents([text])[0]


def main() -> None:
    # Synthetic raw observations exercise storage, not model extraction or biology.
    with tempfile.TemporaryDirectory(prefix="protein-memory-example-") as directory:
        memory = ProteinMemory(Path(directory), owner_type="agent", owner_id="example", embedder=StubEmbedder())
        try:
            observation_id = memory.record_observation(
                {
                    "description": "Synthetic storage fixture; no biological result is claimed.",
                    "target": "synthetic-target",
                    "protocol": "synthetic-protocol",
                    "sequence": "ACDEFGHIKLMNPQRSTVWY",
                    "outcome": {"success": False},
                }
            )
            print("Stored synthetic observation:", observation_id)
            print("Storage status:", memory.stats())
        finally:
            memory.close()


if __name__ == "__main__":
    main()
