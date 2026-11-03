"""Local MV2 memory with separate user/agent namespaces and biological tools."""

from __future__ import annotations

import csv
import json
import os
import tempfile
import threading
from functools import wraps
from pathlib import Path

from .memory.text_embeddings import TextEmbeddings
from .storage.blobs import BlobStore, fsync_directory
from .storage.mv2 import MV2Archive, digest, safe_id
from .storage.serialization import canonical
from .storage.skill_with_evidence import SkillWithEvidence
from .validation.applicability_validator import ApplicabilityValidator

# Module-level constant
PROTEIN_ARTIFACT_SIZE_LIMIT = 8_000_000


def _serialized(lock_name):
    def decorate(method):
        @wraps(method)
        def wrapped(self, *args, **kwargs):
            with getattr(self, lock_name):
                return method(self, *args, **kwargs)
        return wrapped
    return decorate


class ProteinMemory:
    def __init__(
        self,
        root_path,
        *,
        owner_type="agent",
        owner_id="default",
        embedder=None,
        archive=None,
        artifact_roots=None,
    ):
        self.write_lock = threading.RLock()
        self.interface_lock = threading.RLock()
        self.view_lock = threading.RLock()
        self.root = Path(root_path).expanduser().resolve()
        self.owner_type, self.owner_id = MV2Archive.scope(owner_type, owner_id)
        self._owns_archive = archive is None
        self.embedder = embedder or (archive.embedder if archive else TextEmbeddings())
        self.archive = archive or MV2Archive(self.root, embedder=self.embedder)
        self.artifact_roots = tuple(Path(p).expanduser().resolve() for p in (artifact_roots or [self.root]))
        # root_path remains the archive directory. The service uses memory/archive;
        # direct callers with a flat archive keep blobs and views beneath that root.
        self.storage_root = self.root.parent if self.root.name == "archive" else self.root
        self.blobs = BlobStore(self.storage_root / "blobs")
        self.validator = ApplicabilityValidator()
        self.foldseek_bin = os.environ.get("PROTEIN_MEMORY_FOLDSEEK", "foldseek")
        self.mmseqs_bin = os.environ.get("PROTEIN_MEMORY_MMSEQS", "mmseqs")

    @property
    def namespace(self):
        return dict(owner_type=self.owner_type, owner_id=self.owner_id)

    def _path(self, path):
        path = Path(path).expanduser().resolve(strict=True)
        if not any(path.is_relative_to(p) for p in self.artifact_roots):
            raise ValueError("Artifact is outside the configured read roots")
        if not path.is_file():
            raise ValueError("Artifact must be a file")
        if path.suffix.lower() not in {".cif", ".mmcif", ".pdb", ".fa", ".fasta", ".a3m", ".npy", ".npz"}:
            raise ValueError("Only explicit protein/numeric artifact formats may be read from disk")
        if path.stat().st_size > PROTEIN_ARTIFACT_SIZE_LIMIT:
            raise ValueError(f"Artifact exceeds {PROTEIN_ARTIFACT_SIZE_LIMIT} limit")
        return path

    def _pack(self, case):
        record = json.loads(canonical(case))
        if "namespace" in record and record["namespace"] != self.namespace:
            raise ValueError("Cannot write into another owner namespace")
        record["namespace"] = self.namespace
        if "_artifacts" in record:
            raise ValueError("_artifacts is reserved for verified blob references")
        artifacts = {}
        paths = {}
        if record.get("structure_path"):
            paths[record["structure_path"]] = "designed_complex"
        for ref in record.get("artifact_refs", []):
            source = ref.get("locator") or ref.get("path")
            if source:
                paths.setdefault(source, ref.get("role") or "artifact")
        for source, role in paths.items():
            path = self._path(source)
            with path.open("rb") as stream:
                raw = stream.read(PROTEIN_ARTIFACT_SIZE_LIMIT + 1)
            if len(raw) > PROTEIN_ARTIFACT_SIZE_LIMIT:
                raise ValueError("Artifact exceeds size limit")
            artifacts[source] = self.blobs.put(raw, suffix=path.suffix, role=role)
        if artifacts:
            record["_artifacts"] = artifacts
        return record

    @_serialized("write_lock")
    def _put(self, kind, record):
        ident = safe_id(record["id"])
        self.archive.put(
            self.owner_type,
            self.owner_id,
            kind,
            ident,
            record,
            text=self._case_to_text(record),
        )
        markdown = (
            record.get("markdown")
            or record.get("content")
            or (
                "```json\n"
                + json.dumps({k: v for k, v in record.items() if k != "_artifacts"}, ensure_ascii=False, indent=2)
                + "\n```\n"
            )
        )
        if not isinstance(markdown, str):
            markdown = canonical(markdown)
        self.archive.project_markdown(self.owner_type, self.owner_id, kind, ident, markdown)
        return ident

    def add_case(self, case):
        if case.get("case_kind") == "protein_design_family":
            raise ValueError("Interface cases must be created by native cluster_design_cases, not supplied membership")
        record = self._pack(case)
        record["id"] = case.get("id") or "case-" + digest(record)[:24]

        # Enforce size limit on total record (not just artifacts)
        record_size = len(canonical(record).encode("utf-8"))
        if record_size > PROTEIN_ARTIFACT_SIZE_LIMIT:
            raise ValueError(f"Case record size {record_size} exceeds limit {PROTEIN_ARTIFACT_SIZE_LIMIT}")

        return self._put("case", record)

    def create_design_family(self, member_ids, *, title, definition, residue_mapping_confirmed=False, interface_min=0.5):
        """Build an immutable multi-design case from this namespace's archived evidence."""
        from .storage.design_family import build_family

        record = build_family(self, member_ids, title=title, definition=definition,
                              residue_mapping_confirmed=residue_mapping_confirmed, interface_min=interface_min)
        if len(canonical(record).encode("utf-8")) > PROTEIN_ARTIFACT_SIZE_LIMIT:
            raise ValueError("Family exceeds case record size limit; choose a bounded explicit cohort")
        self._put("case", record)
        return record

    @_serialized("interface_lock")
    def cluster_design_cases(self, member_ids, *, title, definition, residue_mapping_confirmed=False, interface_min=0.5):
        """Create one case for each native Foldseek interface cluster, never a manual cohort."""
        from .storage.design_family import build_cluster_cases

        result = build_cluster_cases(self, member_ids, title=title, definition=definition,
                                    residue_mapping_confirmed=residue_mapping_confirmed,
                                    interface_min=interface_min)
        if any(len(canonical(c).encode("utf-8")) > PROTEIN_ARTIFACT_SIZE_LIMIT for c in result["cases"]):
            raise ValueError("Interface case exceeds record size limit")
        for record in result["cases"]:
            self._put("case", record)
        return result

    @_serialized("interface_lock")
    def refresh_interface_cases(self, *, task_id, target, protocol, interface_min=0.5):
        """Publish a complete new retrieval catalog only after all native cases persist."""
        rows = [c for c in self.cases() if c.get("case_kind") == "protein_design"
                and c.get("task_id") == task_id and c.get("target") == target and c.get("protocol") == protocol]
        if not rows:
            return dict(status="waiting_for_observations", case_ids=[])
        ids = sorted(c["id"] for c in rows)
        source_digest = digest(dict(records=sorted((c["id"], digest(c)) for c in rows), interface_min=interface_min))
        catalogs = [c for c in self.archive.records(self.owner_type, self.owner_id, "interface_catalog")
                    if c["target"] == target and c["protocol"] == protocol]
        if catalogs:
            current = max(catalogs, key=lambda c: c["generation"])
            if current["source_digest"] == source_digest:
                return current
        result = self.cluster_design_cases(ids, title=f"{target} interface class",
            definition="Native Foldseek interface cluster of all recorded observations in this task and evaluation protocol",
            interface_min=interface_min)
        catalog = dict(status="ready", target=target, protocol=protocol, task_id=task_id,
                       generation=max((c["generation"] for c in catalogs), default=0)+1,
                       source_digest=source_digest, observation_count=len(ids),
                       included_member_count=result["included_member_count"],
                       excluded_member_count=result["excluded_member_count"],
                       coverage_status=result["coverage_status"],
                       case_ids=[c["id"] for c in result["cases"]], excluded=result["clustering"]["excluded"],
                       native_output_sha256=result["clustering"]["cluster_tsv_sha256"])
        with self.write_lock:
            self.archive.put(self.owner_type, self.owner_id, "interface_catalog", "catalog-"+digest(catalog)[:24], catalog, text="")
        return catalog

    @staticmethod
    def _case_to_text(record):
        # Full evidence remains in the archive. Embed the bounded family explanation,
        # not thousands of repeated atom-contact fields.
        if record.get("case_kind") == "protein_design_family":
            from .storage.design_family import family_card
            return family_card(record)
        # Full structured payload remains in the archive; this is explicitly a search view.
        value = {k: v for k, v in record.items() if k not in {"_artifacts", "structure_path", "artifact_refs"}}
        return canonical(value)

    @staticmethod
    def _case_to_prompt(record):
        from .storage.evidence_cards import render_case_card

        return render_case_card(record)

    def get_case(self, ident):
        return self.archive.get(self.owner_type, self.owner_id, "case", ident)

    def get_skill(self, ident):
        return self.archive.get(self.owner_type, self.owner_id, "skill", ident)

    def cases(self):
        return self.archive.records(self.owner_type, self.owner_id, "case")

    def _materialize(self, record, source):
        asset = record.get("_artifacts", {}).get(source)
        if not asset:
            raise ValueError("No archived bytes for artifact")
        return self.blobs.resolve(asset)

    @_serialized("view_lock")
    def rebuild_structure_view(self):
        """Rebuild this owner's browsing CSV; all referenced structures must verify."""
        folder = self.storage_root / "views"
        if (self.owner_type, self.owner_id) != ("agent", "default"):
            folder = folder / self.owner_type / self.owner_id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "structures.csv"
        fields = [
            "case_id",
            "candidate_id",
            "target",
            "cycle",
            "loss",
            "gate_passed",
            "objective",
            "objective_key",
            "role",
            "sha256",
            "size",
            "structure_path",
        ]
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".structures-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                for record in self.cases():
                    for source, ref in record.get("_artifacts", {}).items():
                        if ref.get("suffix") not in {".cif", ".pdb"}:
                            continue
                        blob = self._materialize(record, source)
                        outcome = record.get("outcome") or {}
                        writer.writerow(
                            dict(
                                case_id=record["id"],
                                candidate_id=record.get("candidate_id"),
                                target=record.get("target"),
                                cycle=record.get("cycle"),
                                loss=record.get(
                                    "loss", outcome.get("objective") if outcome.get("objective_key") == "loss" else None
                                ),
                                gate_passed=record.get("gate_passed", outcome.get("gate_passed")),
                                objective=outcome.get("objective"),
                                objective_key=outcome.get("objective_key"),
                                role=ref["role"],
                                sha256=ref["sha256"],
                                size=ref["size"],
                                structure_path=str(blob),
                            )
                        )
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
            fsync_directory(folder)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return path

    def _biological_view(self, record):
        view = {k: v for k, v in record.items() if k != "_artifacts"}
        refs = []
        for ref in record.get("artifact_refs", []):
            ref = dict(ref)
            source = ref.get("locator") or ref.get("path")
            if source:
                ref.update(
                    locator=str(self._materialize(record, source)),
                    content_hash=record["_artifacts"][source]["sha256"],
                )
            refs.append(ref)
        if record.get("structure_path") and record.get("chain_roles"):
            refs.append(
                dict(
                    kind="structure",
                    role="designed_complex",
                    locator=str(self._materialize(record, record["structure_path"])),
                    chain_roles=record["chain_roles"],
                    sha256=record["_artifacts"][record["structure_path"]]["sha256"],
                )
            )
        view["artifact_refs"] = refs
        return view

    def _qualified_case(self, record):
        catalogs = [c for c in self.archive.records(self.owner_type, self.owner_id, "interface_catalog")
                    if c["target"] == record.get("target") and c["protocol"] == record.get("protocol")]
        if catalogs:
            current = max(catalogs, key=lambda c: c["generation"])
            return record["id"] in current["case_ids"]
        return (record.get("case_kind") != "protein_design_family" or
                record.get("membership", {}).get("cluster_proof", {}).get("method") == "foldseek-easy-interfacecluster-v1")

    def search_by_text(self, query, top_k=10, mode="sem", *, target=None, protocol=None, kind="case"):
        if mode not in {"sem", "auto"}:
            raise ValueError("This adapter uses explicit local semantic search")
        hits = self.archive.search(
            self.owner_type,
            self.owner_id,
            query,
            kind=kind,
            top_k=max(top_k, len(self.cases())) if kind == "case" else top_k,
            target=target,
            protocol=protocol,
        )
        return [
            dict(
                case_id=h["id"],
                score=h["score"],
                content=self._case_to_prompt(h["record"]) if kind == "case" else self._case_to_text(h["record"]),
                record=h["record"],
                metadata=h["record"].get("metadata", {}),
                match_type="text",
            )
            for h in hits
            if kind != "case" or self._qualified_case(h["record"])
        ][:top_k]

    def search_by_sequence(self, sequence, top_k=10, min_identity=0.7, sensitivity=7.5, *, target=None, protocol=None):
        from .retrieval.mmseqs import MMseqsSearch

        rows, sequences, owners = {}, {}, {}
        for row in self.cases():
            if not self._qualified_case(row):
                continue
            if (target is not None and row.get("target") != target) or (protocol is not None and row.get("protocol") != protocol):
                continue
            entries = list(row.get("sequences", []))
            if row.get("sequence"):
                entries.append(dict(sequence=row["sequence"], member_id=row["id"]))
            for entry in entries:
                seq = entry.get("sequence")
                if not seq:
                    continue
                key = digest(seq)
                sequences[key] = seq
                owners.setdefault(key, set()).add(row["id"])
                rows[row["id"]] = row
        if not sequences:
            return []
        hits = MMseqsSearch(self.mmseqs_bin, sensitivity=sensitivity,
                           index_dir=self.root / ".cache/mmseqs" / self.owner_type / self.owner_id).search_details(sequence, sequences)
        best = {}
        for h in hits:
            if h["fident"] < min_identity:
                continue
            for ident in sorted(owners[h["id"]]):
                hit = dict(case_id=ident, score=h["bits"], identity=h["fident"], record=rows[ident],
                           match_type="sequence", matched_sequence_sha256=h["id"])
                if ident not in best or hit["score"] > best[ident]["score"]:
                    best[ident] = hit
        return sorted(best.values(), key=lambda h: (-h["score"], h["case_id"]))[:top_k]

    def search_by_structure(
        self, pdb_path, top_k=10, min_interface_score=0.5, *, chain_roles=None, target=None, protocol=None
    ):
        from .retrieval.foldseek import FoldseekSearch

        if not chain_roles:
            raise ValueError("Explicit query chain_roles required for interface search")
        from .storage.design_family import structure_refs

        rows, targets, owners = {}, {}, {}
        for row in self.cases():
            if not self._qualified_case(row):
                continue
            if (target is not None and row.get("target") != target) or (protocol is not None and row.get("protocol") != protocol):
                continue
            for ref in structure_refs(row):
                source, roles = ref["locator"], ref.get("chain_roles") or row.get("chain_roles")
                if not roles:
                    continue
                sha = row["_artifacts"][source]["sha256"]
                key = digest({"sha256": sha, "chain_roles": roles})
                targets[key] = dict(path=str(self._materialize(row, source)), chain_roles=roles, sha256=sha)
                rows[row["id"]] = row
                owners.setdefault(key, set()).add(row["id"])
        if not targets:
            return []
        hits = FoldseekSearch(
            self.foldseek_bin,
            index_dir=self.root / ".cache/foldseek" / self.owner_type / self.owner_id,
        ).search_details(str(self._path(pdb_path)), targets, query_roles=chain_roles)
        best = {}
        for h in hits:
            if h["score"] < min_interface_score:
                continue
            for ident in sorted(owners[h["id"]]):
                hit = dict(case_id=ident, score=h["score"], record=rows[ident], match_type="structure", alignment=h,
                           matched_structure_sha256=targets[h["id"]]["sha256"])
                if ident not in best or hit["score"] > best[ident]["score"]:
                    best[ident] = hit
        return sorted(best.values(), key=lambda h: (-h["score"], h["case_id"]))[:top_k]

    def search_multi_modal(
        self,
        text=None,
        sequence=None,
        structure_path=None,
        top_k=10,
        *,
        chain_roles=None,
        target=None,
        protocol=None,
    ):
        rankings = []
        if text:
            rankings.append(self.search_by_text(text, top_k * 2, target=target, protocol=protocol))
        if sequence:
            rankings.append(self.search_by_sequence(sequence, top_k * 2, target=target, protocol=protocol))
        if structure_path:
            rankings.append(
                self.search_by_structure(
                    structure_path, top_k * 2, chain_roles=chain_roles, target=target, protocol=protocol
                )
            )
        # Fuse before applying the final budget, then suppress original members
        # represented by a qualified family in this result (legacy archives too).
        fused = self._reciprocal_rank_fusion(rankings, sum(len(r) for r in rankings))
        covered = {i for hit in fused if hit["record"].get("case_kind") == "protein_design_family"
                   and self._qualified_case(hit["record"])
                   for i in hit["record"].get("membership", {}).get("source_case_ids", [])}
        hits = [h for h in fused if h["case_id"] not in covered][:top_k]
        for hit in hits:
            hit["content"] = self._case_to_prompt(hit["record"])
        return hits

    @staticmethod
    def _reciprocal_rank_fusion(rankings, top_k, k=60.0):
        scores, records, matches = {}, {}, {}
        for ranking in rankings:
            seen = set()
            for rank, row in enumerate(ranking, 1):
                ident = row["case_id"]
                if ident in seen:
                    continue
                seen.add(ident)
                scores[ident] = scores.get(ident, 0) + 1 / (k + rank)
                records.setdefault(ident, row)
                matches.setdefault(ident, []).append(
                    dict(lane=row.get("match_type"), rank=rank, score=row.get("score"))
                )
        return [
            {**records[i], "score": scores[i], "match_type": "multi_modal", "matches": matches[i]}
            for i in sorted(scores, key=lambda i: (-scores[i], i))
        ][:top_k]

    def cluster_cases(self, cases=None, *, text_min=0.8, embedder=None):
        from .memory.case_clustering import CaseClusterer
        from .retrieval.foldseek import FoldseekSearch
        from .retrieval.mmseqs import MMseqsSearch
        from .storage.artifacts import ArtifactResolver

        rows = self.cases() if cases is None else cases
        return CaseClusterer(
            embedder=embedder or self.embedder,
            text_min=text_min,
            resolver=ArtifactResolver(roots=[self.root, self.blobs.root]),
            foldseek=FoldseekSearch(self.foldseek_bin),
            mmseqs=MMseqsSearch(self.mmseqs_bin),
        ).cluster([self._biological_view(r) for r in rows])

    def _check_skill_sources(self, skill):
        if skill.evidence_level.value != "single_observation":
            raise ValueError("Stronger evidence levels require an independent validation workflow")
        if skill.status not in {"advisory", "retired"}:
            raise ValueError("Autonomous publication cannot claim validated status")
        if self.owner_type != "agent":
            raise ValueError("Skills belong to agent memory")
        for ref in skill.evidence_refs:
            case = self.get_case(ref.case_id)
            if case is None:
                raise ValueError("Evidence references an unknown case")
            if (
                case.get("parent_sequence"),
                case.get("child_sequence"),
                case.get("outcome"),
            ) != (ref.parent_sequence, ref.child_sequence, ref.outcome):
                raise ValueError("Evidence does not match archived case")
            ref.reconstruct_edits()
        if set(skill.source_case_ids) != {r.case_id for r in skill.evidence_refs}:
            raise ValueError("Skill source IDs must match its evidence")

    def add_skill(self, skill):
        self._check_skill_sources(skill)
        record = skill.to_dict()
        record["namespace"] = self.namespace
        record["target"] = skill.applicability.get("conditions", skill.applicability).get("target")
        record["protocol"] = skill.applicability.get("conditions", skill.applicability).get("protocol")
        return self._put("skill", record)

    def get_validated_skills(self, context, skills=None):
        if skills is None:
            skills = [
                SkillWithEvidence.from_dict(r)
                for r in self.archive.records(self.owner_type, self.owner_id, "skill")
                if "evidence_refs" in r
            ]
        results = []
        for skill in skills:
            try:
                self._check_skill_sources(skill)
            except ValueError:
                # One stale skill must not hide every other skill from the caller.
                continue
            report = self.validator.validate_before_use(skill, context)
            if report["should_use"]:
                results.append(
                    dict(
                        skill_id=skill.id,
                        name=skill.name,
                        description=skill.description,
                        evidence_level=report["evidence_level"],
                        applicability_rate=report["applicability_rate"],
                        injection=report["injection"],
                        evidence_count=len(skill.evidence_refs),
                        applicable_evidence=report["applicable_evidence_count"],
                    )
                )
        return results

    def publish_advisory(self, skill):
        if self.owner_type != "agent":
            raise ValueError("Skills belong to agent memory")
        sources = skill.get("source_case_ids", [])
        if not sources or len(set(sources)) != len(sources):
            raise ValueError("Unique source_case_ids required")
        rows = [self.get_case(i) for i in sources]
        if any(r is None for r in rows):
            raise ValueError("Unknown source case")
        from .memory.text_embeddings import compatible_scope

        if any(not compatible_scope(rows[0], r) for r in rows[1:]):
            raise ValueError("Incompatible evidence scopes")
        if not isinstance(skill.get("steps"), list) or not all(
            isinstance(s, str) and s.strip() for s in skill["steps"]
        ):
            raise ValueError("Advisory requires textual steps")
        for field in ("target", "protocol"):
            if skill.get(field) != rows[0].get(field):
                raise ValueError("Skill scope differs from source cases")
        if any(row.get("case_kind") == "protein_design" for row in rows):
            from .memory.cluster_evidence import case_facts
            from .memory.evidence_audit import verify_audit_facts
            from .memory.structured_skills import verify_rendered_facts
            from .memory.trajectory_dream import SKILL_FIELDS, validate_skills

            facts = case_facts(rows)
            core = {k: skill[k] for k in SKILL_FIELDS}
            validate_skills([core], set(facts))
            verify_rendered_facts([core], facts)
            verify_audit_facts(skill.get("evidence_audit"), [core], "", facts)
        record = {
            **skill,
            "status": "advisory",
            "online_benefit_established": False,
            "namespace": self.namespace,
        }
        record["id"] = skill.get("id") or "skill-" + digest(record)[:24]
        record["markdown"] = (
            "# "
            + str(skill.get("title", "Advisory"))
            + "\n\nAdvisory only; independent benefit unvalidated.\n\n"
            + "\n".join("- " + s for s in skill["steps"])
            + "\n\nSources: "
            + ", ".join(sources)
            + "\n"
        )
        return self._put("skill", record)

    def get_evidence_chain(self, skill_id):
        skill = self.get_skill(skill_id)
        return list(skill.get("source_case_ids", [])) if skill else []

    def stats(self):
        return {
            **self.archive.stats(),
            "namespace": self.namespace,
            "total_cases": len(self.cases()),
            "total_skills": len(self.archive.records(self.owner_type, self.owner_id, "skill")),
        }

    def close(self):
        try:
            if self._owns_archive:
                self.archive.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
