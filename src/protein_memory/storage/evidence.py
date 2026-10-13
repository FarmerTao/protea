"""Evidence attachments and optional protein indexes; lexical recall is a benchmark baseline only."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def timestamp(value: str | None = None) -> str:
    dt = datetime.now(timezone.utc) if value is None else datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timestamps must include a timezone")
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def sequence_text(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("sequence must be a string")
    value = "".join(value.split()).upper()
    if not value or not re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWYBXZJUO]+", value):
        raise ValueError("Expected an amino-acid sequence without FASTA header, gaps or stop symbols")
    return value


def unit_vector(values: list[float]) -> list[float]:
    if not isinstance(values, list) or not values or any(isinstance(x, bool) for x in values):
        raise ValueError("Embedding must be a nonempty list of finite numbers")
    vector = [float(x) for x in values]
    norm = math.hypot(*vector)
    if not math.isfinite(norm) or norm == 0:
        raise ValueError("Embedding must be finite and nonzero")
    return [x / norm for x in vector]


class EvidenceStore:
    """One explicit project scope. Optional embedders expose model_id and encode(sequence)."""

    def __init__(
        self, path: str | Path, *, scope: str, embedder: Any = None, foldseek: Any = None, protein_index: Any = None
    ):
        if not isinstance(scope, str) or not scope.strip():
            raise ValueError("scope must be a nonempty project name")
        self.path = Path(path).expanduser().resolve()
        self.scope = scope
        self.embedder = embedder
        self.foldseek = foldseek
        self.protein_index = protein_index
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS memories (
                id TEXT PRIMARY KEY, scope TEXT NOT NULL, available_at TEXT NOT NULL,
                payload TEXT NOT NULL, embedding_model TEXT, embedding TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS memory_scope ON memories(scope, available_at)")
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(id UNINDEXED, body)")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def remember(
        self,
        content: str,
        *,
        kind: str = "observation",
        target: str = "",
        conditions: dict | None = None,
        outcome: dict | None = None,
        sources: list[str] | None = None,
        sequence: str | None = None,
        structure_path: str | None = None,
        metadata: dict | None = None,
        embedding: list[float] | None = None,
        embedding_model: str | None = None,
    ) -> dict:
        """Append evidence. Identical records are idempotent; corrections are new records."""
        if not isinstance(content, str) or not content.strip() or len(content) > 500_000:
            raise ValueError("content must contain 1..500000 characters")
        if kind not in {"observation", "case", "lesson"}:
            raise ValueError("kind must be observation, case or lesson")
        if not isinstance(target, str):
            raise ValueError("target must be a string")
        for name, obj in (("conditions", conditions), ("outcome", outcome), ("metadata", metadata)):
            if obj is not None and not isinstance(obj, dict):
                raise ValueError(f"{name} must be a JSON object")
        if sources is not None and (not isinstance(sources, list) or any(not isinstance(s, str) for s in sources)):
            raise ValueError("sources must be a list of references")
        sequence = sequence_text(sequence) if sequence is not None else None
        structure = None
        if structure_path:
            path = Path(structure_path).expanduser().resolve(strict=True)
            if not path.is_file() or path.suffix.lower() not in {".pdb", ".cif", ".mmcif"}:
                raise ValueError("structure_path must reference an existing PDB/mmCIF file")
            structure = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        if embedding is None and embedding_model is not None:
            raise ValueError("embedding_model requires embedding")
        if embedding is not None and (not isinstance(embedding_model, str) or not embedding_model.strip()):
            raise ValueError("Precomputed embeddings require a model_id including pooling/version")
        if embedding is None and sequence and self.embedder:
            embedding = self.embedder.encode(sequence)
            embedding_model = self.embedder.model_id
        vector = unit_vector(embedding) if embedding is not None else None
        payload = dict(
            content=content,
            kind=kind,
            target=target,
            conditions=conditions or {},
            outcome=outcome or {},
            sources=sources or [],
            sequence=sequence,
            structure=structure,
            metadata=metadata or {},
        )
        encoded = canonical(payload)
        if len(encoded.encode()) > 1_000_000:
            raise ValueError("Record exceeds 1 MB; store large artifacts separately and reference them")
        record_id = hashlib.sha256(canonical([self.scope, payload]).encode()).hexdigest()
        with self._db() as db:
            inserted = db.execute(
                "INSERT OR IGNORE INTO memories VALUES(?,?,?,?,?,?)",
                (
                    record_id,
                    self.scope,
                    timestamp(),
                    encoded,
                    embedding_model if self.protein_index is None else None,
                    canonical(vector) if vector is not None and self.protein_index is None else None,
                ),
            ).rowcount
            if inserted:
                body = canonical({k: payload[k] for k in ("content", "target", "conditions", "outcome", "metadata")})
                db.execute("INSERT INTO memory_fts(id, body) VALUES(?,?)", (record_id, body))
            elif vector is not None and self.protein_index is None:
                old = db.execute("SELECT embedding_model, embedding FROM memories WHERE id=?", (record_id,)).fetchone()
                if old["embedding_model"] not in (None, embedding_model):
                    raise ValueError("Record already indexed with another embedding model; use a separate database")
                if old["embedding"] is None:
                    db.execute(
                        "UPDATE memories SET embedding_model=?, embedding=? WHERE id=?",
                        (
                            embedding_model,
                            canonical(vector),
                            record_id,
                        ),
                    )
        if self.protein_index is not None:
            self.protein_index.upsert(self.scope, record_id, vector, embedding_model)
        return self.get(record_id)

    def get(self, memory_id: str) -> dict:
        with self._db() as db:
            row = db.execute("SELECT * FROM memories WHERE id=? AND scope=?", (memory_id, self.scope)).fetchone()
        if row is None:
            raise KeyError(f"No memory in this scope: {memory_id}")
        return {"id": row["id"], "available_at": row["available_at"], **json.loads(row["payload"])}

    def recall(
        self,
        query: str = "",
        *,
        mode: str = "text",
        top_k: int = 5,
        target: str | None = None,
        conditions: dict | None = None,
        before: str | None = None,
        eligible_ids: set[str] | None = None,
        candidate_k: int = 100,
        sequence: str | None = None,
        structure_path: str | None = None,
        embedding: list[float] | None = None,
        embedding_model: str | None = None,
    ) -> list[dict]:
        """Return short hits with conditions/sources. get(id) expands complete evidence.

        Scores are retrieval metrics, never scientific confidence. Filters apply before top_k.
        """
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= 50:
            raise ValueError("top_k must be an integer in 1..50")
        if mode not in {"text", "sequence", "structure"}:
            raise ValueError("mode must be text, sequence or structure")
        if conditions is not None and not isinstance(conditions, dict):
            raise ValueError("conditions must be a JSON object")
        if isinstance(candidate_k, bool) or not isinstance(candidate_k, int) or not top_k <= candidate_k <= 10000:
            raise ValueError("candidate_k must be an integer between top_k and 10000")
        cutoff = timestamp(before) if before else timestamp()
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM memories WHERE scope=? AND available_at<=?", (self.scope, cutoff)
            ).fetchall()
            candidates = {}
            for row in rows:
                if eligible_ids is not None and row["id"] not in eligible_ids:
                    continue
                data = json.loads(row["payload"])
                if target is not None and data["target"] != target:
                    continue
                if any(
                    k not in data["conditions"] or canonical(data["conditions"][k]) != canonical(v)
                    for k, v in (conditions or {}).items()
                ):
                    continue
                candidates[row["id"]] = (row, data)
            if mode == "text":
                terms = re.findall(r"\w+", query, re.UNICODE)[:64]
                if not terms:
                    return []
                expression = " OR ".join('"' + t.replace('"', '""') + '"' for t in terms)
                ranked = [
                    (r["id"], -r["rank"])
                    for r in db.execute(
                        "SELECT id, bm25(memory_fts) AS rank FROM memory_fts WHERE memory_fts MATCH ? ORDER BY rank, id",
                        (expression,),
                    )
                    if r["id"] in candidates
                ]
                # unicode61 does not segment Chinese; exact substrings are a modest fallback.
                if not ranked:
                    ranked = [
                        (key, float(sum(t.casefold() in canonical(data).casefold() for t in terms)))
                        for key, (_, data) in candidates.items()
                    ]
                    ranked = [(key, score) for key, score in ranked if score > 0]
                    ranked.sort(key=lambda x: (-x[1], x[0]))
                metric = "lexical_relevance"
            elif mode == "sequence":
                if embedding is None:
                    if not sequence or self.embedder is None:
                        raise ValueError("Sequence search needs an ESM provider or a precomputed embedding/model_id")
                    embedding = self.embedder.encode(sequence_text(sequence))
                    embedding_model = self.embedder.model_id
                if not embedding_model:
                    raise ValueError("Query embedding requires embedding_model")
                vector = unit_vector(embedding)
                if self.protein_index is not None:
                    ranked = self.protein_index.select(self.scope, set(candidates), vector, embedding_model, top_k)
                else:
                    ranked = []
                    for key, (row, _) in candidates.items():
                        if row["embedding_model"] != embedding_model or row["embedding"] is None:
                            continue
                        other = json.loads(row["embedding"])
                        if len(other) != len(vector):
                            raise ValueError("Embedding dimension mismatch for the same model_id")
                        ranked.append((key, max(-1.0, min(1.0, sum(a * b for a, b in zip(vector, other))))))
                    ranked.sort(key=lambda x: (-x[1], x[0]))
                metric = "cosine"
            else:
                if self.foldseek is None or not structure_path:
                    raise ValueError("Structure search needs Foldseek and a query structure_path")
                structure_ids = {key for key, (_, data) in candidates.items() if data["structure"]}
                stages = None
                if self.protein_index is not None:
                    if embedding is None and sequence is not None:
                        if self.embedder is None:
                            raise ValueError("Sequence prefilter requires an ESM provider")
                        embedding = self.embedder.encode(sequence_text(sequence))
                        embedding_model = self.embedder.model_id
                    if embedding is not None and not embedding_model:
                        raise ValueError("Query embedding requires embedding_model")
                    vector = unit_vector(embedding) if embedding is not None else None
                    selected = self.protein_index.select(
                        self.scope,
                        structure_ids,
                        vector,
                        embedding_model,
                        candidate_k if vector is not None else None,
                    )
                    stages = {
                        "first": "everos_lancedb",
                        "second": "foldseek_interface",
                        "prefilter": "esm_cosine" if vector is not None else "metadata_only",
                        "eligible_structures": len(structure_ids),
                        "candidates": len(selected),
                        "candidate_k": candidate_k if vector is not None else None,
                    }
                    structure_ids = {key for key, _ in selected}
                interface_hits = self.foldseek.search_details(
                    structure_path,
                    {key: data["structure"] for key, (_, data) in candidates.items() if key in structure_ids},
                )
                interface_details = {hit["id"]: hit for hit in interface_hits}
                ranked = [(hit["id"], hit["score"]) for hit in interface_hits]
                metric = "interfacelddt"
        hits = []
        for key, score in ranked[:top_k]:
            row, data = candidates[key]
            hits.append(
                {
                    "id": key,
                    "score": score,
                    "metric": metric,
                    **(
                        {"interface": interface_details[key], "retrieval_stages": stages} if mode == "structure" else {}
                    ),
                    "available_at": row["available_at"],
                    "content": data["content"][:1200],
                    "truncated": len(data["content"]) > 1200,
                    **{k: data[k] for k in ("kind", "target", "conditions", "outcome", "sources", "structure")},
                }
            )
        return hits
