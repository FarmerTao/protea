"""CPU text embeddings usable both by Memvid and complete-link clustering.

No Laya requests or lexical/hash fallbacks. Model failures remain visible.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from importlib.metadata import version
from pathlib import Path

from protein_memory.storage.serialization import canonical


def cosine(left, right):
    if not left or len(left) != len(right):
        raise ValueError("Empty or incompatible embedding dimensions")
    if any(isinstance(x, bool) or not math.isfinite(x) for x in (*left, *right)):
        raise ValueError("Nonfinite embedding")
    a, b = math.sqrt(sum(x * x for x in left)), math.sqrt(sum(x * x for x in right))
    if not a or not b:
        raise ValueError("Zero embedding")
    return max(-1.0, min(1.0, sum(x * y for x, y in zip(left, right)) / (a * b)))


def compatible_scope(left, right):
    """Do not join owners, targets, protocols or explicit experimental conditions.

    Missing versus present constraints are conservatively incompatible. Outcomes
    are deliberately not a partition key: counterexamples must remain available.
    """
    from protein_memory.storage.agent_case import read_case

    def scope(record):
        unified = read_case(record)
        context = unified.get("context", {}) if unified else record.get("context", {})
        meta = record.get("metadata") or {}
        return {
            key: record.get(key, context.get(key, meta.get(key)))
            for key in (
                "namespace",
                "owner_type",
                "owner_id",
                "app_id",
                "project_id",
                "agent_id",
                "user_id",
                "target",
                "conditions",
                "evaluation",
                "protocol",
            )
        } | {
            "case_ref": {
                k: (unified or {}).get("case_ref", {}).get(k)
                for k in ("app_id", "project_id", "agent_id", "user_id")
            }
        }

    return canonical(scope(left)) == canonical(scope(right))


class TextEmbeddings:
    """Explicit local BGE provider; shares Memvid's external-embedder protocol.

    The installed Memvid wheel lacks native fastembed, so use its supported
    external-provider path. Bounded byte chunks prevent silent tail truncation.
    """

    base_model = "BAAI/bge-small-en-v1.5"
    model_name = base_model + "@utf8-400byte-mean-l2-v1"
    dimension = 384

    def __init__(self, *, cache_dir=None, model_dir=None):
        self.cache_dir = cache_dir
        self.model_dir = model_dir or os.environ.get("PROTEIN_MEMORY_EMBEDDING_DIR")
        self._model = None
        self._load_lock = threading.Lock()
        if self.model_dir:
            self.model_dir = Path(self.model_dir).expanduser().resolve()
            manifest = json.loads((self.model_dir / "manifest.json").read_text())
            if manifest.get("model") != self.base_model:
                raise ValueError("Embedding model manifest mismatch")
            for name, expected in manifest["files"].items():
                path = (self.model_dir / name).resolve()
                if (
                    not path.is_relative_to(self.model_dir)
                    or hashlib.sha256(path.read_bytes()).hexdigest() != expected
                ):
                    raise ValueError("Embedding model checksum mismatch")
            if not {"model_optimized.onnx", "tokenizer.json", "config.json"} <= set(
                manifest["files"]
            ):
                raise ValueError("Incomplete embedding model manifest")
            fingerprint = hashlib.sha256(canonical(manifest).encode()).hexdigest()
            self.model_name = self.model_name + "@" + fingerprint

    def _load(self):
        with self._load_lock:
            if self._model is None:
                if not self.model_dir:
                    raise RuntimeError(
                        "Set PROTEIN_MEMORY_EMBEDDING_DIR to a verified local model directory; automatic downloads are disabled"
                    )
                from fastembed import TextEmbedding

                self._model = TextEmbedding(
                    model_name=self.base_model,
                    cache_dir=self.cache_dir,
                    threads=2,
                    specific_model_path=str(self.model_dir),
                    local_files_only=True,
                    cuda=False,
                    providers=["CPUExecutionProvider"],
                )
            return self._model

    @property
    def identity(self):
        return dict(
            model=self.model_name,
            dimension=self.dimension,
            provider="fastembed",
            provider_version=version("fastembed"),
            pooling="utf8-400byte-chunks-mean-l2-v1",
        )

    @staticmethod
    def _chunks(text):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Cannot embed empty text")
        if len(text.encode()) > 1_000_000:
            raise ValueError(
                "Case text exceeds embedding input limit; no silent truncation"
            )
        parts, part, size = [], [], 0
        for char in text:
            n = len(char.encode())
            if size + n > 400:
                parts.append("".join(part))
                part, size = [], 0
            part.append(char)
            size += n
        if part:
            parts.append("".join(part))
        return parts

    def embed_documents(self, texts):
        vectors = []
        for text in texts:
            chunks = self._chunks(text)
            encoded = list(self._load().embed(chunks, batch_size=32))
            if len(encoded) != len(chunks):
                raise ValueError("Embedding provider dropped chunks")
            if any(len(row) != self.dimension for row in encoded):
                raise ValueError("Unexpected embedding dimension")
            value = [
                sum(float(row[i]) for row in encoded) / len(encoded)
                for i in range(self.dimension)
            ]
            cosine(value, value)
            norm = math.sqrt(sum(x * x for x in value))
            vectors.append([x / norm for x in value])
        return vectors

    def embed_query(self, text):
        return self.embed_documents([text])[0]
