"""Protein Memory immutable evidence cards; JSON is authoritative and Markdown is a view.

Public API: ``EvidenceCardStore(path, scope=..., trusted_producers={id: version})``;
``import_asset`` copies bytes into a content-addressed store; ``ingest_receipt``
binds JSON pointers to an independently supplied receipt SHA and configured
producer. Only this trusted ingestion boundary can register observed evidence.
Callers must obtain the expected SHA and producer configuration from their
preregistered evaluator, never from model prose. Hashes attest bytes, not truth.

Card shape: {schema, scope, object_id, context, group_id, measurements, text,
l0, l1, l2, parents, supersedes, legacy_ids}. A measurement has metric, value,
unit, tier, status and source. A text item has kind, label, text and (for
observed text) source. Source = {sha256, pointer, producer, producer_version}.
Asset refs = {sha256, size, media_type, level, role, locator}; IDs exclude
locators. L1 is approximate; ``exact_structure`` always reads verified L2.

No network, scientific predictor, package installation or lossy fallback runs
in this module. SQLite index views are separate from immutable source records.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile

from .evidence import canonical, timestamp

SCHEMA = "protein-memory-evidence-card-v2"
# Backward compatibility: accept old schema when reading
LEGACY_SCHEMAS = ["h34-evidence-card-v1"]
TIERS = {"predicted": 0, "scored": 1, "assayed": 2}
FIELDS = {"schema", "scope", "object_id", "context", "group_id", "measurements", "text",
          "l0", "l1", "l2", "parents", "supersedes", "legacy_ids"}


def _string(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _digest(value):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("Expected lowercase SHA-256 hash")
    return value


def _number(value, low=None, high=None):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite number, not a boolean")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError("Number outside declared range")
    return value


def _semantic(value):
    if isinstance(value, dict):
        is_asset = set(value) == {"sha256", "size", "media_type", "level", "role", "locator"}
        return {k: _semantic(v) for k, v in value.items() if not (is_asset and k == "locator")}
    if isinstance(value, list):
        return [_semantic(v) for v in value]
    return value


def card_id(card):
    """Content identity excludes only returned ID/time and asset locator fields."""
    body = {k: v for k, v in card.items() if k not in {"id", "available_at"}}
    return hashlib.sha256(canonical(_semantic(body)).encode()).hexdigest()


def _pointer(document, pointer):
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError("source pointer must be a non-root JSON pointer")
    value = document
    try:
        for token in pointer[1:].split("/"):
            token = token.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list):
                if not token.isdigit() or (len(token) > 1 and token[0] == "0"):
                    raise ValueError("Invalid array index")
                value = value[int(token)]
            else:
                value = value[token]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("source pointer is missing") from exc
    return value


def quantize_plddt(values):
    """Map [0,100] to uint8 with explicit mask; max rounding error is 100/510."""
    if not isinstance(values, list):
        raise ValueError("pLDDT must be a list")
    out = []
    for value in values:
        out.append(0 if value is None else int(round(_number(value, 0, 100) * 255 / 100)))
    return {"encoding": "uint8-linear-v1", "scale": 100 / 255, "offset": 0,
            "values": out, "missing": [v is None for v in values]}


def dequantize_plddt(packed):
    if (not isinstance(packed, dict) or set(packed) != {"encoding", "scale", "offset", "values", "missing"}
            or packed["encoding"] != "uint8-linear-v1" or packed["scale"] != 100 / 255
            or packed["offset"] != 0 or not isinstance(packed["values"], list)
            or not isinstance(packed["missing"], list) or len(packed["values"]) != len(packed["missing"])):
        raise ValueError("Invalid pLDDT encoding")
    if any(type(v) is not int or not 0 <= v <= 255 for v in packed["values"]):
        raise ValueError("Invalid uint8 pLDDT")
    if any(type(v) is not bool for v in packed["missing"]):
        raise ValueError("Invalid pLDDT missing mask")
    return [None if missing else value * packed["scale"]
            for value, missing in zip(packed["values"], packed["missing"])]


def interface_pae(matrix, left, right, *, residue_map):
    """Preserve directional interface blocks; missing full PAE stays missing."""
    if matrix is None:
        return None
    if not isinstance(matrix, list):
        raise ValueError("PAE matrix must be a list")
    n = len(matrix)
    if (not n or any(not isinstance(row, list) or len(row) != n for row in matrix)
            or not isinstance(residue_map, list) or len(residue_map) != n):
        raise ValueError("PAE matrix and residue mapping dimensions differ")
    for row in matrix:
        for value in row:
            if value is not None:
                _number(value, 0)
    for indices in (left, right):
        if (not isinstance(indices, list) or not indices
                or any(type(i) is not int or not 0 <= i < n for i in indices)
                or len(set(indices)) != len(indices)):
            raise ValueError("Invalid interface residue indices")
    if set(left) & set(right):
        raise ValueError("Interface sides overlap")

    def block(rows, cols):
        return {"row_indices": list(rows), "column_indices": list(cols),
                "row_residues": [copy.deepcopy(residue_map[i]) for i in rows],
                "column_residues": [copy.deepcopy(residue_map[i]) for i in cols],
                "values": [[matrix[i][j] for j in cols] for i in rows]}
    return {"encoding": "directional-pae-blocks-v1", "unit": "angstrom",
            "forward": block(left, right), "reverse": block(right, left)}


class EvidenceCardStore:
    """Append-only cards, source bindings and derivations; scope never crosses reads."""

    def __init__(self, path, *, scope, assets_dir=None, trusted_producers=None):
        self.path = Path(path).expanduser().resolve()
        self.scope = _string(scope, "scope")
        self.assets_dir = Path(assets_dir or self.path.with_suffix(".assets")).expanduser().resolve()
        self.trusted_producers = dict(trusted_producers or {})
        for key, value in self.trusted_producers.items():
            _string(key, "producer"); _string(value, "producer version")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS evidence_cards (scope TEXT, id TEXT, available_at TEXT, payload TEXT, PRIMARY KEY(scope,id))")
            db.execute("CREATE TABLE IF NOT EXISTS card_assets (scope TEXT, sha256 TEXT, payload TEXT, PRIMARY KEY(scope,sha256))")
            db.execute("CREATE TABLE IF NOT EXISTS card_receipts (scope TEXT, sha256 TEXT, payload TEXT, PRIMARY KEY(scope,sha256))")
            db.execute("CREATE TABLE IF NOT EXISTS card_derivations (scope TEXT, id TEXT, parent_id TEXT, available_at TEXT, payload TEXT, PRIMARY KEY(scope,id))")
            for table in ("evidence_cards", "card_assets", "card_receipts", "card_derivations"):
                for operation in ("UPDATE", "DELETE"):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{operation.lower()}_immutable BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT, 'append-only record'); END")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def import_asset(self, path, *, level="L2", role, media_type="application/octet-stream"):
        """Copy exact bytes once. Locator paths do not participate in identity."""
        if level not in {"L0", "L1", "L2"}:
            raise ValueError("Asset level must be L0/L1/L2")
        _string(role, "asset role"); _string(media_type, "media type")
        data = Path(path).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        dest = self.assets_dir / digest[:2] / digest
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(data); handle.flush(); os.fsync(handle.fileno())
        try:
            try:
                os.link(temp, dest)
            except FileExistsError:
                if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
                    raise ValueError("Existing asset hash mismatch")
        finally:
            temp.unlink()
        stored = {"sha256": digest, "size": len(data), "locator": str(dest)}
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO card_assets VALUES(?,?,?)", (self.scope, digest, canonical(stored)))
            stored = json.loads(db.execute("SELECT payload FROM card_assets WHERE scope=? AND sha256=?", (self.scope, digest)).fetchone()[0])
        return {**stored, "level": level, "role": role, "media_type": media_type}

    def read_asset(self, ref):
        """Use the registered locator and recheck bytes; caller locator is only a hint."""
        digest = _digest(ref.get("sha256"))
        with self._db() as db:
            row = db.execute("SELECT payload FROM card_assets WHERE scope=? AND sha256=?", (self.scope, digest)).fetchone()
        if row is None:
            raise ValueError("Unregistered asset source")
        stored = json.loads(row[0])
        data = Path(stored["locator"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest or len(data) != ref.get("size"):
            raise ValueError("Asset hash or size mismatch")
        return data

    def ingest_receipt(self, path, *, expected_sha256, producer, object_id, context, group_id,
                       measurement_fields, text_fields=None, l0=None, l1=None, l2=None,
                       supersedes=None, parents=None, legacy_ids=None):
        """Trusted caller supplies a preregistered SHA, producer and field specification.

        ``measurement_fields={'utility': {'pointer':'/result','tier':'scored','unit':'1'}}``.
        One receipt has one immutable object/context/group/producer/spec binding.
        Missing pointers reject ingestion; explicit JSON null remains missing.
        """
        _digest(expected_sha256)
        if producer not in self.trusted_producers:
            raise ValueError("Unregistered trusted producer")
        raw = Path(path).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise ValueError("Receipt source hash mismatch")
        document = json.loads(raw)
        if not isinstance(context, dict) or not isinstance(measurement_fields, dict):
            raise ValueError("Receipt context and measurement fields must be objects")
        _string(object_id, "object id"); _string(group_id, "group id")
        text_fields = text_fields or {}
        if not isinstance(text_fields, dict):
            raise ValueError("Text fields must be an object")
        version = self.trusted_producers[producer]

        def source(pointer):
            return {"sha256": expected_sha256, "pointer": pointer, "producer": producer, "producer_version": version}
        measurements = []
        for metric, spec in measurement_fields.items():
            if not isinstance(spec, dict) or set(spec) != {"pointer", "tier", "unit"} or spec["tier"] not in TIERS:
                raise ValueError("Invalid measurement specification")
            _string(metric, "metric"); _string(spec["unit"], "unit")
            value = _pointer(document, spec["pointer"])
            if value is not None:
                _number(value)
            measurements.append({"metric": metric, "value": value, "tier": spec["tier"], "unit": spec["unit"],
                                 "status": "missing" if value is None else "measured", "source": source(spec["pointer"])})
        text = []
        for label, pointer in text_fields.items():
            value = _pointer(document, pointer)
            _string(label, "text label"); _string(value, "observed text")
            text.append({"kind": "observed", "label": label, "text": value, "source": source(pointer)})
        binding = {"object_id": object_id, "context": context, "group_id": group_id, "producer": producer,
                   "producer_version": version, "measurement_fields": measurement_fields, "text_fields": text_fields}
        encoded = canonical(binding)
        # Import exactly the bytes that were checked, avoiding a path race.
        with tempfile.NamedTemporaryFile(dir=self.assets_dir, delete=False) as handle:
            receipt_copy = Path(handle.name)
            handle.write(raw)
        try:
            ref = self.import_asset(receipt_copy, level="L2", role="receipt", media_type="application/json")
        finally:
            receipt_copy.unlink()
        with self._db() as db:
            row = db.execute("SELECT payload FROM card_receipts WHERE scope=? AND sha256=?", (self.scope, expected_sha256)).fetchone()
            if row is not None and row[0] != encoded:
                raise ValueError("Receipt source binding cannot change")
            db.execute("INSERT OR IGNORE INTO card_receipts VALUES(?,?,?)", (self.scope, expected_sha256, encoded))
        return self.append_card({"schema": SCHEMA, "scope": self.scope, "object_id": object_id, "context": context,
            "group_id": group_id, "measurements": measurements, "text": text, "l0": l0 or {}, "l1": l1 or [],
            "l2": [ref, *(l2 or [])], "supersedes": supersedes or [], "parents": parents or [], "legacy_ids": legacy_ids or []})

    def _verify_source(self, card, item, *, observed=False):
        source = item.get("source")
        if not isinstance(source, dict) or set(source) != {"sha256", "pointer", "producer", "producer_version"}:
            raise ValueError("Observed fact lacks a bound source")
        digest = _digest(source["sha256"])
        with self._db() as db:
            row = db.execute("SELECT payload FROM card_receipts WHERE scope=? AND sha256=?", (self.scope, digest)).fetchone()
        if row is None:
            raise ValueError("Unregistered evidence source")
        binding = json.loads(row[0])
        if any(canonical(card[k]) != canonical(binding[k]) for k in ("object_id", "context", "group_id")):
            raise ValueError("Evidence source context binding mismatch")
        if any(source[k] != binding[k] for k in ("producer", "producer_version")):
            raise ValueError("Evidence source producer mismatch")
        refs = [r for r in card["l2"] if r.get("sha256") == digest and r.get("role") == "receipt"]
        if len(refs) != 1:
            raise ValueError("Evidence source receipt must be retained in L2")
        expected = _pointer(json.loads(self.read_asset(refs[0])), source["pointer"])
        if observed:
            valid = binding["text_fields"].get(item["label"]) == source["pointer"] and expected == item["text"]
        else:
            spec = binding["measurement_fields"].get(item["metric"])
            valid = (spec == {"pointer": source["pointer"], "tier": item["tier"], "unit": item["unit"]}
                     and canonical(expected) == canonical(item["value"]))
        if not valid:
            raise ValueError("Fact differs from its registered source")

    def append_card(self, card):
        body = copy.deepcopy({k: v for k, v in card.items() if k not in {"id", "available_at"}})
        if set(body) != FIELDS or body["schema"] != SCHEMA or body["scope"] != self.scope:
            raise ValueError("Card schema or scope mismatch")
        _string(body["object_id"], "object id"); _string(body["group_id"], "group id")
        if not isinstance(body["context"], dict) or not isinstance(body["l0"], dict):
            raise ValueError("Context and L0 must be objects")
        for key in ("measurements", "text", "l1", "l2", "parents", "supersedes", "legacy_ids"):
            if not isinstance(body[key], list):
                raise ValueError(f"{key} must be a list")
        for level in ("l1", "l2"):
            for ref in body[level]:
                if (not isinstance(ref, dict) or set(ref) != {"sha256", "size", "media_type", "level", "role", "locator"}
                        or ref["level"] != level.upper()):
                    raise ValueError("Invalid tiered asset reference")
                self.read_asset(ref)
        keys = set()
        for item in body["measurements"]:
            if (not isinstance(item, dict) or set(item) != {"metric", "value", "unit", "tier", "status", "source"}
                    or item["tier"] not in TIERS or item["status"] != ("missing" if item["value"] is None else "measured")):
                raise ValueError("Invalid measurement fields, tier or missingness")
            _string(item["metric"], "metric"); _string(item["unit"], "unit")
            if item["value"] is not None:
                _number(item["value"])
            key = (item["metric"], item["unit"])
            if key in keys:
                raise ValueError("Duplicate metric in a card")
            keys.add(key)
            self._verify_source(body, item)
        for item in body["text"]:
            if not isinstance(item, dict) or item.get("kind") not in {"observed", "inferred", "claimed"}:
                raise ValueError("Invalid text kind")
            required = {"kind", "label", "text"} | ({"source"} if item["kind"] == "observed" else set())
            if set(item) != required:
                raise ValueError("Text source fields do not match its kind")
            _string(item["label"], "label"); _string(item["text"], "text")
            if item["kind"] == "observed":
                self._verify_source(body, item, observed=True)
        for key in ("parents", "supersedes", "legacy_ids"):
            if any(not isinstance(v, str) for v in body[key]) or len(set(body[key])) != len(body[key]):
                raise ValueError("Duplicate or invalid ancestry")
        for ancestor in set(body["parents"] + body["supersedes"]):
            previous = self.get(ancestor)
            if ancestor in body["supersedes"] and previous["object_id"] != body["object_id"]:
                raise ValueError("Supersession requires the same object")
        encoded = canonical(body)
        if len(encoded.encode()) > 2_000_000:
            raise ValueError("Card exceeds 2 MB; store arrays as assets")
        key = card_id(body)
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO evidence_cards VALUES(?,?,?,?)", (self.scope, key, timestamp(), encoded))
        return self.get(key)

    def get(self, identity):
        with self._db() as db:
            row = db.execute("SELECT * FROM evidence_cards WHERE scope=? AND id=?", (self.scope, identity)).fetchone()
        if row is None:
            raise KeyError(identity)
        body = json.loads(row["payload"])
        if card_id(body) != identity:
            raise ValueError("Card content hash mismatch")
        return {"id": identity, "available_at": row["available_at"], **body}

    def support_count(self, identities):
        """Count distinct acquisition/homology groups with nonmissing trusted facts."""
        groups = set()
        for identity in set(identities):
            card = self.get(identity)
            if any(item["status"] == "measured" for item in card["measurements"]):
                groups.add(card["group_id"])
        return len(groups)

    def resolve_measurements(self, identities):
        """Preferred view only; never erase a prediction or compare unlike properties."""
        grouped = {}
        for identity in sorted(set(identities)):
            card = self.get(identity)
            for measurement in card["measurements"]:
                key = canonical([card["object_id"], card["context"], measurement["metric"], measurement["unit"]])
                grouped.setdefault(key, []).append({**measurement, "card_id": identity, "available_at": card["available_at"]})
        result = []
        for key, history in sorted(grouped.items()):
            obj, context, metric, unit = json.loads(key)
            measured = [m for m in history if m["status"] == "measured"]
            preferred = max(measured, key=lambda m: (TIERS[m["tier"]], m["available_at"], m["card_id"])) if measured else None
            result.append({"object_id": obj, "context": context, "metric": metric, "unit": unit,
                           "preferred": preferred, "history": history})
        return result

    def append_derivation(self, parent_id, kind, payload):
        self.get(parent_id); _string(kind, "derivation kind")
        if not isinstance(payload, dict):
            raise ValueError("Derivation payload must be an object")
        body = {"parent_id": parent_id, "kind": kind, "payload": payload}
        encoded = canonical(body)
        identity = hashlib.sha256(canonical([self.scope, _semantic(body)]).encode()).hexdigest()
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO card_derivations VALUES(?,?,?,?,?)", (self.scope, identity, parent_id, timestamp(), encoded))
            row = db.execute("SELECT available_at,payload FROM card_derivations WHERE scope=? AND id=?", (self.scope, identity)).fetchone()
        return {"id": identity, "available_at": row[0], **json.loads(row[1])}

    def exact_structure(self, identity, *, purpose="fine_geometry"):
        _string(purpose, "read purpose")
        card = self.get(identity)
        refs = [r for r in card["l2"] if r["role"] == "structure"]
        if len(refs) != 1:
            raise ValueError("Exact geometry requires exactly one retained L2 structure")
        return self.read_asset(refs[0])

    def render_markdown(self, identity):
        card = self.get(identity)
        # JSON string escaping keeps text visibly quoted instead of executable Markdown.
        quote = lambda value: json.dumps(value, ensure_ascii=False).replace("`", "\\u0060")
        lines = [f"# Evidence card {identity}", "", f"Object: {quote(card['object_id'])}",
                 f"Independent group: {quote(card['group_id'])}", "", "Measurements:"]
        for item in card["measurements"]:
            value = "missing" if item["value"] is None else str(item["value"])
            lines.append(f"- {quote(item['metric'])}: {value} {quote(item['unit'])}; tier={item['tier']}; source={item['source']['sha256']}")
        lines.extend(["", "Text:"])
        for item in card["text"]:
            lines.append(f"- [{item['kind']}] {quote(item['label'])}: {quote(item['text'])}")
        lines.extend(["", f"L1 assets: {len(card['l1'])}; L2 assets: {len(card['l2'])}.",
                      "L1 is approximate. Fine geometry requires retained L2 bytes."])
        return "\n".join(lines) + "\n"
