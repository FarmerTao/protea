"""Biological and scope gating, then complete-link text embedding grouping."""

from __future__ import annotations

import hashlib
import itertools
import math

from protein_memory.storage.agent_case import read_case, requires_biology
from protein_memory.storage.artifacts import ArtifactResolver, references
from protein_memory.storage.serialization import canonical

from .text_embeddings import TextEmbeddings, compatible_scope, cosine


def case_text(case):
    unified = read_case(case)
    if unified is not None:
        return canonical(unified)
    return canonical(
        {
            k: case[k]
            for k in (
                "content",
                "description",
                "goal",
                "steps",
                "task_intent",
                "approach",
                "key_insight",
                "target",
                "conditions",
                "outcome",
                "initial_observation",
                "nodes",
            )
            if k in case
        }
    )


class CaseClusterer:
    """No biological match is manufactured from missing artifacts or tool errors.

    Either role-matched modality can establish a candidate edge. Thresholds are
    explicit engineering defaults, not calibrated biological validity claims.
    Complete-link assignment prevents transitive weak bridges.
    """

    def __init__(
        self,
        scanner=None,
        *,
        embedder=None,
        text_min=0.8,
        resolver=None,
        foldseek=None,
        mmseqs=None,
        interface_min=0.5,
        identity_min=0.3,
        coverage_min=0.6,  # Lowered from 0.8 to enable clustering
    ):
        if scanner is not None:
            raise ValueError("Laya clustering has been removed; pass embedder= instead")
        if (
            isinstance(text_min, bool)
            or not math.isfinite(text_min)
            or not 0 <= text_min <= 1
        ):
            raise ValueError("Invalid text similarity threshold")
        self.text_min = text_min
        self.embedder = embedder or TextEmbeddings()
        self.resolver = resolver or ArtifactResolver()
        self.foldseek, self.mmseqs = foldseek, mmseqs
        self.thresholds = dict(
            interface_min=interface_min,
            identity_min=identity_min,
            coverage_min=coverage_min,
        )
        if any(
            type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1
            for v in self.thresholds.values()
        ):
            raise ValueError("Invalid biological grouping threshold")

    def biological_match(self, left, right, *, artifact_query=False):
        a, b = references(left), references(right)
        evidence, unavailable = [], []
        if not artifact_query:
            design_a, design_b = requires_biology(left), requires_biology(right)
            if design_a is None or design_b is None:
                return dict(
                    match=False,
                    status="biological_applicability_unknown",
                    evidence=[],
                    unavailable=[],
                )
            if not design_a and not design_b:
                return dict(
                    match=True, status="general_text", evidence=[], unavailable=[]
                )
            if design_a != design_b:
                return dict(
                    match=False,
                    status="different_applicability",
                    evidence=[],
                    unavailable=[],
                )
        if not a and not b:
            return dict(
                match=False,
                status="biological_reference_unavailable",
                evidence=[],
                unavailable=[],
            )
        attempted = False
        for x, y in itertools.product(a, b):
            if x.get("kind") != y.get("kind") or x.get("role") != y.get("role"):
                continue
            try:
                hits = []
                if x["kind"] == "sequence":
                    if self.mmseqs is None:
                        raise RuntimeError("MMseqs2 unavailable")
                    xs, ys = self.resolver.sequence(x), self.resolver.sequence(y)
                    attempted = True
                    hits = self.mmseqs.search_details(xs, {"candidate": ys})
                    accepted = [
                        h
                        for h in hits
                        if all(
                            math.isfinite(float(h[k]))
                            for k in ("fident", "qcov", "tcov")
                        )
                        and h["fident"] >= self.thresholds["identity_min"]
                        and min(h["qcov"], h["tcov"]) >= self.thresholds["coverage_min"]
                    ]
                    metric = "mmseqs2"
                elif x["kind"] == "structure":
                    roles_x, roles_y = x.get("chain_roles"), y.get("chain_roles")
                    if not roles_x or not roles_y:
                        raise ValueError(
                            "Interface search requires explicit chain_roles"
                        )
                    if self.foldseek is None:
                        raise RuntimeError("Foldseek-interface unavailable")
                    xp, yp = self.resolver.path(x), self.resolver.path(y)
                    target = dict(
                        path=str(yp),
                        chain_roles=roles_y,
                        sha256=self.resolver.checksum(yp),
                    )
                    attempted = True
                    hits = self.foldseek.search_details(
                        str(xp), {target["sha256"]: target}, query_roles=roles_x
                    )
                    accepted = [
                        h
                        for h in hits
                        if math.isfinite(float(h["score"]))
                        and h["score"] >= self.thresholds["interface_min"]
                    ]
                    metric = "foldseek-interface"
                else:
                    continue
                evidence.append(
                    dict(
                        metric=metric,
                        left=x.get("artifact_id"),
                        right=y.get("artifact_id"),
                        accepted=bool(accepted),
                        hits=hits,
                    )
                )
            except (FileNotFoundError, ValueError, RuntimeError, OSError) as exc:
                unavailable.append(
                    dict(
                        left=x.get("artifact_id"),
                        right=y.get("artifact_id"),
                        reason=str(exc),
                    )
                )
        match = any(e["accepted"] for e in evidence)
        return dict(
            match=match,
            status="matched"
            if match
            else "unavailable"
            if unavailable or not attempted
            else "not_matched",
            evidence=evidence,
            unavailable=unavailable,
        )

    def cluster(self, cases):
        rows = {c["id"]: c for c in cases}
        if len(rows) != len(cases):
            raise ValueError("Duplicate case identity")
        biology, semantic, groups = {}, {}, []
        identities = sorted(rows)
        vectors = (
            self.embedder.embed_documents([case_text(rows[key]) for key in identities])
            if rows
            else []
        )
        if len(vectors) != len(rows):
            raise ValueError("Embedding count does not match cases")
        vectors = dict(zip(identities, vectors))
        dimensions = {len(vector) for vector in vectors.values()}
        if len(dimensions) > 1:
            raise ValueError("Mixed embedding dimensions")
        for vector in vectors.values():
            cosine(vector, vector)  # Validate singleton vectors too.

        for ident in sorted(rows):
            for group in groups:
                eligible = True
                for peer in group:
                    key = (peer, ident)
                    if not compatible_scope(rows[peer], rows[ident]):
                        semantic[key] = dict(decision="no", reason="incompatible_scope")
                        eligible = False
                        break
                    biology[key] = self.biological_match(rows[peer], rows[ident])
                    if not biology[key]["match"]:
                        eligible = False
                        break
                if not eligible:
                    continue
                results = []
                for peer in group:
                    score = cosine(vectors[peer], vectors[ident])
                    result = dict(
                        decision="yes" if score >= self.text_min else "no",
                        score=score,
                        metric="cosine",
                        threshold=self.text_min,
                    )
                    semantic[(peer, ident)] = result
                    results.append(result)
                if all(r["decision"] == "yes" for r in results):
                    group.append(ident)
                    break
            else:
                groups.append([ident])
        return dict(
            schema="biological-embedding-v2",
            text_backend="embedding",
            embedding_model=self.embedder.model_name,
            embedding_identity=(
                self.embedder.identity
                if rows and hasattr(self.embedder, "identity")
                else {"model": self.embedder.model_name}
            ),
            text_min=self.text_min,
            thresholds=self.thresholds,
            groups=[
                dict(
                    id="cluster-"
                    + hashlib.sha256(canonical(g).encode()).hexdigest()[:16],
                    case_ids=g,
                )
                for g in groups
            ],
            biological_comparisons=[
                dict(left=a, right=b, **v) for (a, b), v in biology.items()
            ],
            semantic_comparisons=[
                dict(left=a, right=b, **v) for (a, b), v in semantic.items()
            ],
        )
