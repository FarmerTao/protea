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
    print("=" * 70)
    print("Protein Memory Example")
    print("=" * 70)

    root = Path(tempfile.mkdtemp(prefix="protein-memory-example-"))
    print(f"\n[1] Initializing Protein Memory at {root} ...")
    mem = ProteinMemory(root, owner_type="agent", owner_id="example", embedder=StubEmbedder())
    print("✓ Initialized (stub embedder; not for production recall quality)")

    print("\n[2] Adding example cases...")
    case1_id = mem.add_case(
        {
            "description": "IL6 binder with D102F mutation, improved affinity by 2.5x",
            "target": "IL6",
            "protocol": "af2-v1",
            "sequence": (
                "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPGKGLEWVSAISGSGGSTYYADSVKGR"
                "FTISRDNSKNTLYLQMNSLRAEDTAVYYCAKVSYLSTASSLDYWGQGTLVTVSS"
            ),
            "parent_sequence": (
                "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPGKGLEWVSAISGSGGSTYYADSVKGR"
                "FTISRDNSKNTLYLQMNSLRAEDTAVYYCAKVSYLSTASSLDYWGQGTLVTVSS"
            ),
            "child_sequence": (
                "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPGKGLEWVSAISGSGGSTYYADSVKGR"
                "FTISRDNSKNTLYLQMNSLRAEDTAVYYCAKVSYLSTASSLDYWGQGTLVTVSS"
            ),
            "outcome": {"affinity_improvement": 2.5, "success": True},
        }
    )
    print(f"✓ Added case 1: {case1_id}")

    case2_id = mem.add_case(
        {
            "description": "TNFa binder with CDR3 redesign, improved specificity",
            "target": "TNFa",
            "protocol": "af2-v1",
            "sequence": (
                "QVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPGKGLEWVSAISGSGGSTYYADSVKGR"
                "FTISRDNSKNTLYLQMNSLRAEDTAVYYCAKVGYLSTASSLDYWGQGTLVTVSS"
            ),
            "outcome": {"specificity_improvement": 3.2, "success": True},
        }
    )
    print(f"✓ Added case 2: {case2_id}")

    print("\n[3] Memory statistics:")
    stats = mem.stats()
    for key in ("total_cases", "total_skills", "namespace"):
        print(f"  {key}: {stats.get(key)}")

    print("\n[4] Text search: 'improve IL6 binding'")
    text_results = mem.search_by_text("improve IL6 binding", top_k=5, target="IL6")
    print(f"  Found {len(text_results)} results:")
    for i, result in enumerate(text_results, 1):
        content = (result.get("content") or "")[:100]
        print(f"  {i}. {result['case_id']}: score={result['score']:.4f}")
        print(f"     {content}...")

    print("\n[5] Sequence search (optional; needs mmseqs on PATH)")
    try:
        seq_results = mem.search_by_sequence(
            sequence=(
                "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPGKGLEWVSAISGSGGSTYYADSVKG"
            ),
            top_k=5,
            min_identity=0.5,
            target="IL6",
        )
        print(f"  Found {len(seq_results)} results:")
        for i, result in enumerate(seq_results, 1):
            print(
                f"  {i}. {result['case_id']}: identity={result.get('identity', 0):.0%} "
                f"score={result.get('score')}"
            )
    except Exception as exc:  # pragma: no cover - environment dependent
        print(f"  Skipped ({type(exc).__name__}: {exc})")

    print("\n[6] Multi-modal search (text + sequence)")
    try:
        multi_results = mem.search_multi_modal(
            text="IL6 binding",
            sequence="EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAP",
            top_k=5,
            target="IL6",
            protocol="af2-v1",
        )
        print(f"  Found {len(multi_results)} results:")
        for i, result in enumerate(multi_results, 1):
            print(f"  {i}. {result['case_id']}: combined_score={result['score']:.4f}")
    except Exception as exc:  # pragma: no cover
        print(f"  Skipped ({type(exc).__name__}: {exc})")

    print("\n[7] Chain-of-Evidence interface")
    context = {
        "parent_sequence": (
            "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPGKGLEWVSAISGSGGSTYYADSVKGR"
            "FTISRDNSKNTLYLQMNSLRAEDTAVYYCAKVSYLSTASSLDYWGQGTLVTVSS"
        ),
        "target": "IL6",
    }
    skills = mem.get_validated_skills(context)
    print(f"  Validated skills available: {len(skills)}")
    print("  (Publish advisory skills via Dream/Cluster or add_skill before expecting hits)")

    print("\n" + "=" * 70)
    print("Example completed successfully!")
    print(f"Memory directory left at: {root}")
    print("=" * 70)
    mem.close()


if __name__ == "__main__":
    main()
