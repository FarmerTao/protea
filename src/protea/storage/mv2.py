"""Single-writer MV2 archive: immutable records, exact payloads, scoped retrieval.

This module is the Python adapter. The Rust engine and its `memvid_sdk` binding are
vendored source in the sibling `mv2/` directory; that directory is excluded from the
wheel and is never imported, so `protea.storage.mv2` always resolves here.

One committed frame contains a complete record (including its attachments).
Metadata carries a compressed canonical payload because SDK text ingestion does
not guarantee a raw blob. Markdown files are editable projections, never the WAL.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import logging
import os
import re
import threading
import zlib
from pathlib import Path

from ..utils.constants import MV2_RECORD_MAX_BYTES
from .serialization import canonical
from .serialization import digest as digest


def safe_id(value):
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:@-]{0,199}", value)
        or value in {".", ".."}
    ):
        raise ValueError("Invalid memory identifier")
    return value


class ArchiveWriteUncertain(RuntimeError):
    """Reopen the archive to determine which immutable frames survived."""


class MV2Archive:
    schema = "protea-mv2-record-v1"
    searchable_kinds = frozenset({"memory"})

    def __init__(self, root, *, embedder):
        os.environ["MEMVID_TELEMETRY"] = "0"
        from memvid_sdk import create, use

        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.embedder = embedder
        self._lock = threading.RLock()
        self._lease = (self.root / ".writer.lock").open("a")
        self._memory = None
        self._failed = False
        self._rows = {}
        self._by_scope = {}
        self._by_kind = {}
        self._by_session = {}
        try:
            fcntl.flock(self._lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            path = self.root / "memory.mv2"
            if path.is_symlink():
                raise ValueError("Archive must not be a symlink")
            self._memory = use("basic", str(path)) if path.exists() else create(str(path), enable_vec=True)
            count = self._memory.stats()["frame_count"]
            for entry in self._memory.timeline(limit=max(count, 1)):
                uri = entry.get("uri", "")
                if not uri.startswith("mv2://protea/"):
                    raise ValueError("Archive is not a Protea MV2 archive; migrate explicitly")
                envelope = self._read(uri)
                self._validate(envelope)
                key = self._key(envelope)
                if key in self._rows and self._rows[key] != envelope:
                    raise ValueError("Conflicting immutable record")
                self._index_row(key, envelope)
            if len(self._rows) != count:
                raise ValueError("Archive enumeration incomplete; refusing partial recovery")
        except BaseException:
            try:
                self.close()
            except BaseException:
                logging.getLogger(__name__).exception("Archive cleanup failed during construction")
            raise

    @staticmethod
    def scope(owner_type, owner_id):
        if owner_type not in {"user", "agent"}:
            raise ValueError("owner_type must be user or agent")
        return owner_type, safe_id(owner_id)

    @staticmethod
    def _key(row):
        return row["owner_type"], row["owner_id"], row["kind"], row["id"]

    @staticmethod
    def _uri(key):
        return "mv2://protea/" + "/".join(key)

    def _read(self, uri):
        frame = self._memory.frame(uri)
        extra = frame.get("extra_metadata", {})
        packed = json.loads(extra["protea_payload"])
        decoder = zlib.decompressobj()
        raw = decoder.decompress(base64.b64decode(packed, validate=True), MV2_RECORD_MAX_BYTES + 1)
        if len(raw) > MV2_RECORD_MAX_BYTES or not decoder.eof or decoder.unused_data:
            raise ValueError("Invalid or oversized MV2 payload")
        if hashlib.sha256(raw).hexdigest() != json.loads(extra["protea_sha256"]):
            raise ValueError("MV2 payload checksum mismatch")
        return json.loads(raw)

    def _validate(self, row):
        if row.get("schema") != self.schema:
            raise ValueError("Unsupported Protea record schema")
        from .blobs import validate_reference

        for ref in row.get("record", {}).get("_artifacts", {}).values():
            validate_reference(ref)
        self.scope(row["owner_type"], row["owner_id"])
        safe_id(row["kind"])
        safe_id(row["id"])
        if row.get("embedding_model") != self.embedder.model_name:
            raise ValueError("Embedding identity differs; explicit index rebuild required")

    def _index_row(self, key, envelope):
        self._rows[key] = envelope
        self._by_scope.setdefault(key[:2], {})[key] = envelope
        self._by_kind.setdefault(key[:3], {})[key] = envelope
        session_id = envelope["record"].get("session_id")
        if isinstance(session_id, str):
            self._by_session.setdefault((*key[:3], session_id), {})[key] = envelope

    def count(self, owner_type, owner_id, kind=None, *, where=None):
        """Count matching records without serializing them into Python objects."""
        scope = self.scope(owner_type, owner_id)
        with self._lock:
            rows = self._by_kind.get((*scope, safe_id(kind)), {}) if kind is not None else self._by_scope.get(scope, {})
            if where is None:
                return len(rows)
            return sum(1 for v in rows.values() if where(v["record"]))

    def records(
        self, owner_type, owner_id, kind=None, *, where=None, session_id=None, order_key=None, reverse=False, limit=None
    ):
        scope = self.scope(owner_type, owner_id)
        with self._lock:
            if session_id is not None:
                if kind is None:
                    raise ValueError("session_id lookup requires kind")
                rows = self._by_session.get((*scope, safe_id(kind), session_id), {})
            elif kind is not None:
                rows = self._by_kind.get((*scope, safe_id(kind)), {})
            else:
                rows = self._by_scope.get(scope, {})
            # Keep internal references under the archive lock; copy only returned records.
            selected = [(key, v["record"]) for key, v in rows.items() if where is None or where(v["record"])]
            selected = [row for _, row in sorted(selected, key=lambda item: item[0])]
            if order_key is not None:
                selected.sort(key=order_key, reverse=reverse)
            if limit is not None:
                if type(limit) is not int or limit < 0:
                    raise ValueError("limit must be a nonnegative integer")
                selected = selected[:limit]
            return [json.loads(canonical(row)) for row in selected]

    def record_ids(self, owner_type, owner_id, kind, *, where=None, order_key=None, reverse=False):
        """Build a lightweight ordered index without copying record payloads."""
        scope = self.scope(owner_type, owner_id)
        with self._lock:
            rows = self._by_kind.get((*scope, safe_id(kind)), {})
            selected = [v["record"] for _, v in sorted(rows.items()) if where is None or where(v["record"])]
            if order_key is not None:
                selected.sort(key=order_key, reverse=reverse)
            return tuple(row["id"] for row in selected)

    def _check_write(self, key, envelope):
        if self._memory is None:
            raise RuntimeError("Archive is closed")
        if self._failed:
            raise ArchiveWriteUncertain("Previous commit outcome uncertain; close/reopen before further writes")
        old = self._rows.get(key)
        if old is not None and canonical(old) != canonical(envelope):
            raise ValueError("Immutable ID reused for different content")
        return old

    def get(self, owner_type, owner_id, kind, ident):
        key = (*self.scope(owner_type, owner_id), safe_id(kind), safe_id(ident))
        with self._lock:
            row = self._rows.get(key)
            return json.loads(canonical(row["record"])) if row else None

    def put(self, owner_type, owner_id, kind, ident, record, *, text):
        key = (*self.scope(owner_type, owner_id), safe_id(kind), safe_id(ident))
        envelope = dict(
            schema=self.schema,
            owner_type=key[0],
            owner_id=key[1],
            kind=key[2],
            id=key[3],
            embedding_model=self.embedder.model_name,
            record=record,
        )
        envelope = json.loads(canonical(envelope))
        record = envelope["record"]
        self._validate(envelope)
        encoded = canonical(envelope).encode()
        if len(encoded) > MV2_RECORD_MAX_BYTES:
            raise ValueError("Record exceeds 16 MB limit; split large attachments explicitly")
        with self._lock:
            old = self._check_write(key, envelope)
            if old is not None:
                return json.loads(canonical(old["record"]))
        # Model inference and compression do not serialize unrelated archive I/O.
        vector = (
            self.embedder.embed_documents([text or canonical(record)])[0]
            if key[2] in self.searchable_kinds
            else [0.0] * self.embedder.dimension
        )
        packed = base64.b64encode(zlib.compress(encoded, 9)).decode()
        uri = self._uri(key)
        with self._lock:
            # A concurrent writer may have committed this ID during embedding.
            old = self._check_write(key, envelope)
            if old is not None:
                return json.loads(canonical(old["record"]))
            try:
                self._memory.put_many(
                    [
                        dict(
                            title=ident,
                            label=kind,
                            uri=uri,
                            text=(text or canonical(record))[:256],
                            metadata={
                                "protea_payload": packed,
                                "protea_sha256": hashlib.sha256(encoded).hexdigest(),
                            },
                        )
                    ],
                    embeddings=[vector],
                    embedding_identity={
                        "provider": "protea-local",
                        "model": self.embedder.model_name,
                        "dimension": self.embedder.dimension,
                        "normalized": True,
                    },
                )
                self._memory.commit()
                if self._read(uri) != envelope:
                    raise ValueError("Committed record failed read-after-write verification")
            except BaseException as exc:
                self._failed = True
                logging.getLogger(__name__).exception("MV2 write failed for %s/%s", kind, ident)
                if isinstance(exc, Exception):
                    raise ArchiveWriteUncertain(f"MV2 write outcome uncertain: {exc}") from exc
                raise
            self._index_row(key, json.loads(encoded))
            return json.loads(canonical(record))

    def search(
        self,
        owner_type,
        owner_id,
        query,
        *,
        kind="memory",
        top_k=10,
        target=None,
        protocol=None,
        predicate=None,
    ):
        scope = self.scope(owner_type, owner_id)
        kind = safe_id(kind)
        if not query.strip() or top_k <= 0:
            return []
        prefix = "mv2://protea/" + "/".join(scope) + "/" + kind + "/"
        with self._lock:
            if not self._by_kind.get((*scope, kind)):
                return []
        query_vector = self.embedder.embed_query(query)
        with self._lock:
            if self._memory is None:
                raise RuntimeError("Archive is closed")
            # Candidates are scoped by URI prefix, so only this kind's rows can match.
            scoped = self._by_kind.get((*scope, kind), {})
            if not scoped:
                return []
            # Ask for every row of this kind: narrowing the request would let other
            # targets consume the budget and starve an eligible record.
            hits = self._memory.find(
                query,
                mode="sem",
                query_embedding=query_vector,
                k=len(scoped),
                scope=prefix,
                adaptive=False,
            )["hits"]
            result = []
            for hit in hits:
                # O(1) per hit instead of materializing every record of this kind first.
                row = self._rows.get((*scope, kind, hit["uri"][len(prefix) :]))
                if row is None:
                    continue
                record = row["record"]
                if (target is not None and record.get("target") != target) or (
                    protocol is not None and record.get("protocol") != protocol
                ):
                    continue
                # Deserialize lazily: an eligibility rule must not force a full JSON
                # round-trip for candidates the caller would reject anyway.
                if predicate is not None and not predicate(record):
                    continue
                result.append(
                    dict(
                        id=row["id"],
                        score=hit["score"],
                        record=json.loads(canonical(record)),
                    )
                )
                if len(result) >= top_k:
                    break
            return result

    def project_markdown(self, owner_type, owner_id, kind, ident, markdown):
        scope = self.scope(owner_type, owner_id)
        folder = self.root / ("users" if scope[0] == "user" else "agents") / scope[1]
        path = folder / ("skills" if kind == "skill" else ".cases") / safe_id(ident)
        path = path / "SKILL.md" if kind == "skill" else path.with_suffix(path.suffix + ".md")
        if not path.resolve().is_relative_to(self.root):
            raise ValueError("Markdown path escapes memory root")
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf8") as stream:
                stream.write(markdown)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            if path.read_bytes() != markdown.encode():
                return dict(path=str(path), status="draft_preserved")
        return dict(path=str(path), status="synced")

    def stats(self):
        with self._lock:
            if self._memory is None:
                return dict(closed=True, schema=self.schema, records=len(self._rows), write_blocked=self._failed)
            return {
                **self._memory.stats(),
                "schema": self.schema,
                "records": len(self._rows),
                "embedding_model": self.embedder.model_name,
                "write_blocked": self._failed,
            }

    def close(self):
        with self._lock:
            if self._memory is not None:
                self._memory.close()
                self._memory = None
            # A failed native close retains the writer lease for explicit retry.
            if self._lease and not self._lease.closed:
                fcntl.flock(self._lease, fcntl.LOCK_UN)
                self._lease.close()
