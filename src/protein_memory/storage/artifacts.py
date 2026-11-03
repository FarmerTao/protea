"""Reference-only case artifacts: stable IDs, checksums and explicit selectors."""

from __future__ import annotations

import hashlib
from pathlib import Path

from protein_memory.storage.serialization import canonical, sequence_text


class ArtifactResolver:
    def __init__(self, *, roots=(), lookup=None, registry_path=None, scope="default"):
        self.roots = tuple(Path(p).expanduser().resolve() for p in roots)
        self.lookup = lookup
        if registry_path is not None:
            raise ValueError(
                "SQLite artifact registries are retired; supply an MV2 lookup"
            )
        self.scope = scope

    def lookup_ref(self, identity):
        return self.lookup(identity) if self.lookup else {}

    def path(self, ref):
        value = dict(ref)
        if (
            not value.get("locator")
            and not value.get("path")
            and value.get("artifact_id")
        ):
            value = {**self.lookup_ref(value["artifact_id"]), **value}
        locator = value.get("locator") or value.get("path")
        if not locator:
            raise FileNotFoundError("Artifact ID has no registered locator")
        path = Path(locator).expanduser().resolve(strict=True)
        if not path.is_file():
            raise ValueError("Artifact must be a file")
        if self.roots and not any(path.is_relative_to(root) for root in self.roots):
            raise ValueError("Artifact is outside allowed roots")
        expected = value.get("content_hash") or value.get("sha256")
        if expected and self.checksum(path) != expected:
            raise ValueError("Artifact content changed")
        return path

    @staticmethod
    def checksum(path):
        digest = hashlib.sha256()
        with Path(path).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    def register(self, refs):
        if not isinstance(refs, list):
            raise ValueError("artifact_refs must be a list")
        result = []
        for supplied in refs:
            ref = dict(supplied)
            if ref.get("kind") not in {"structure", "sequence"} or not ref.get("role"):
                raise ValueError("Artifact kind and biological role are required")
            if ref.get("sequence"):
                ref["sequence"] = sequence_text(ref["sequence"])
                ref["content_hash"] = hashlib.sha256(
                    ref["sequence"].encode()
                ).hexdigest()
            else:
                try:
                    path = self.path(ref)
                except FileNotFoundError:
                    if not ref.get("artifact_id") or not ref.get("content_hash"):
                        raise ValueError(
                            "Unresolved artifacts need stable ID and content hash"
                        )
                    ref["availability"] = "unresolved"
                else:
                    ref.update(
                        locator=str(path),
                        content_hash=self.checksum(path),
                        availability="available",
                    )
            ref.setdefault(
                "artifact_id",
                "artifact-" + hashlib.sha256(canonical(ref).encode()).hexdigest()[:24],
            )
            result.append(ref)
        return result

    def sequence(self, ref):
        if ref.get("artifact_id"):
            ref = {**self.lookup_ref(ref["artifact_id"]), **ref}
        if ref.get("sequence"):
            value = sequence_text(ref["sequence"])
            expected = ref.get("content_hash")
            if expected and hashlib.sha256(value.encode()).hexdigest() != expected:
                raise ValueError("Artifact content changed")
            return value
        entries, key, chunks = {}, None, []
        for line in self.path(ref).read_text().splitlines():
            if line.startswith(">"):
                if key is not None:
                    entries[key] = sequence_text("".join(chunks))
                key, chunks = line[1:].split()[0], []
                if key in entries:
                    raise ValueError("Duplicate FASTA record ID")
            elif line.strip():
                if key is None:
                    raise ValueError("FASTA header required")
                chunks.append(line.strip())
        if key is not None:
            entries[key] = sequence_text("".join(chunks))
        selected = ref.get("sequence_id")
        if selected is None and len(entries) == 1:
            return next(iter(entries.values()))
        if selected not in entries:
            raise ValueError("Explicit sequence_id required for multi-record FASTA")
        return entries[selected]


def references(record):
    """Read explicit references; never guess chain roles from filenames."""
    from protein_memory.storage.agent_case import read_case

    unified = read_case(record)
    refs = list(unified["evidence_refs"] if unified is not None else record.get("artifact_refs", []))
    # P0 FIX: Extract artifacts from conditions if refs are empty
    if not refs and unified is not None:
        conds = unified["context"].get("conditions", {})
        if "target_sequence" in conds:
            refs.append(dict(kind="sequence", role="target", sequence=conds["target_sequence"],
                             artifact_id=f"seq_{conds['target_sequence'][:8]}"))
        if "target_structure" in conds:
            refs.append(dict(kind="structure", role="target", path=conds["target_structure"],
                             artifact_id=f"pdb_{conds['target_structure'].split('/')[-1]}"))
    structure = record.get("structure")
    if structure and not any(r.get("kind") == "structure" for r in refs):
        refs.append(dict(kind="structure", role="design_structure", **structure))
    if record.get("sequence") and not any(r.get("kind") == "sequence" for r in refs):
        refs.append(
            dict(kind="sequence", role="designed_sequence", sequence=record["sequence"])
        )
    return refs


def is_design(record):
    meta = record.get("metadata", {})
    explicit = record.get("case_kind") or meta.get("case_kind")
    if explicit in {"general", "protein_design"}:
        return explicit == "protein_design"
    return bool(
        meta.get("design_case")
        or meta.get("evolution")
        or record.get("target")
        or any(
            r.get("role")
            in {
                "designed_complex",
                "designed_binder",
                "target",
                "design_structure",
                "designed_sequence",
            }
            for r in references(record)
        )
    )
