"""One canonical AgentCase with optional protein products and multimodal projections."""

from __future__ import annotations

from ..retrieval.candidates import CandidateView
from ..storage.mv2 import digest
from ..storage.serialization import canonical
from .protein_case import manifests, snapshot


def candidate_rows(case_id, protein):
    result = []
    for c in protein["candidates"]:
        ident = "candidate-" + digest([case_id, c["candidate_id"], c.get("structure_sha256"), c["sequence_refs"]])[:32]
        base = dict(
            id=ident,
            canonical_case_id=case_id,
            candidate_id=c["candidate_id"],
            case_kind="protein_design",
            target=protein.get("target"),
            protocol=protein.get("protocol"),
            conditions=protein.get("conditions", {}),
            structure_path=c.get("structure_path"),
            chain_roles=c.get("chain_roles", {}),
            _artifacts=c["_artifacts"],
            role=c["role"],
            sequence=None,
        )
        # Each biological chain is independently searchable; no artificial concatenation.
        sequences = c["sequences"]
        for chain, seq in sequences.items():
            result.append(dict(base, id=ident + "-" + digest(chain)[:8], sequence=seq, sequence_chain=chain))
        if not sequences:
            result.append(base)
    return result


def render_case(row):
    data = row["data"]
    parts = [
        f"Case {row['logical_id']} ({data.get('case_kind', 'general')})",
        "Goal: " + data["task_intent"],
        "Approach: " + data.get("approach", ""),
        "Insight: " + data.get("key_insight", ""),
    ]
    if data.get("narrative"):
        for key in ("outcomes", "applicability", "limitations"):
            item = data["narrative"][key]
            parts.append(key + ": " + item["text"] + " [candidates: " + ", ".join(item["evidence_ids"]) + "]")
    if data.get("protein"):
        p = data["protein"]
        parts.append(
            "Protein scope: "
            + canonical(dict(target=p.get("target"), protocol=p.get("protocol"), conditions=p.get("conditions", {})))
        )
        parts.append("Candidate references: " + ", ".join(c["candidate_id"] for c in p["candidates"]))
        parts.append("Cluster references: " + ", ".join(c["id"] for c in p.get("clusters", [])))
        parts.append("Historical evidence only. Similarity does not establish transfer or biological benefit.")
    text = "\n".join(parts)
    if len(text.encode()) > 6000:
        # Never publish a clipped assertion or a clipped caveat as if complete.
        return f"Case {row['logical_id']}: narrative exceeds prompt budget; retrieve full case before applying it."
    return text


class UnifiedCases:
    def __init__(self, memory, extracted):
        self.memory, self.extracted = memory, extracted

    def records(self):
        active = self.extracted._active("agent")
        return self.extracted.archive.records(
            "agent",
            self.extracted.identities["agent"],
            "memory",
            where=lambda r: r["id"] in active and r["memory_type"] == "agent_case",
        )

    def prepare(self, *, job_id, cell_id, items):
        job = self.extracted._get("job", job_id)
        if job is None or self.extracted._get("failure", job_id) or self.extracted._get("commit", job_id):
            raise ValueError("Protein preparation requires an active extraction job")
        ident = "protein-" + digest([job_id, cell_id])[:32]
        old = self.extracted._get("protein_preparation", ident)
        if old:
            if old["input_sha256"] != digest(items):
                raise ValueError("Prepared cell input changed")
            return old["protein"]
        from .extraction import conversation_items

        state = self.extracted.state(session_id=job["request"]["session_id"])
        full = state["tail"] + [
            m.model_dump(mode="json")
            for m in conversation_items(
                job["request"]["messages"],
                session_id=job["request"]["session_id"],
                user_id=self.extracted.identities["user"],
                agent_id=self.extracted.identities["agent"],
                ingested_at_ms=job["ingested_at_ms"],
            )
        ]
        if not items or not any(full[i : i + len(items)] == items for i in range(len(full))):
            raise ValueError("Prepared protein evidence is not a contiguous part of the recorded trajectory")
        supplied = manifests(items)
        if not supplied:
            return None
        scope = job["request"]["scope"]
        protein = snapshot(self.memory, supplied, target=scope.get("target"), protocol=scope.get("protocol"))
        if protein is None:
            return None
        current = candidate_rows(cell_id, protein)
        rows = list(current)
        for row in self.records():
            previous = row["data"].get("protein")
            if previous and all(previous.get(k) == protein.get(k) for k in ("target", "protocol", "conditions")):
                rows.extend(candidate_rows(row["logical_id"], previous))
        # The existing interface adapter only admits explicitly identified dimers.
        eligible = [
            r
            for r in rows
            if r.get("structure_path")
            and len(r["chain_roles"]) == 2
            and set(r["chain_roles"].values()) in ({"binder", "target"}, {"binder", "antigen"})
        ]
        if eligible and protein.get("target") and protein.get("protocol"):
            from ..retrieval.interface_clustering import cluster_records

            try:
                receipt = cluster_records(CandidateView(self.memory, eligible), [r["id"] for r in eligible])
            except (RuntimeError, OSError, ValueError) as exc:
                protein["clustering"] = dict(status="unavailable", reason=str(exc))
            else:
                by_id = {r["id"]: r for r in eligible}
                proof = digest(receipt)
                protein["clustering"] = dict(status="completed", method=receipt["method"], receipt_sha256=proof)
                # Store the actual native receipt, not an invented similarity class.
                self.extracted._put("protein_cluster", proof, dict(id=proof, receipt=receipt))
                for group in receipt["groups"]:
                    members = group["case_ids"]
                    local = [r for r in current if r["id"] in members]
                    if not local:
                        continue
                    hashes = sorted({by_id[i]["_artifacts"][by_id[i]["structure_path"]]["sha256"] for i in members})
                    protein["clusters"].append(
                        dict(
                            id="interface-" + digest([proof, group["representative_interface_id"]])[:24],
                            method=receipt["method"],
                            receipt_sha256=proof,
                            candidate_ids=sorted({r["candidate_id"] for r in local}),
                            member_structure_sha256=hashes,
                            transfer_validated=False,
                        )
                    )
        else:
            protein["clustering"] = dict(
                status="unavailable", reason="interface_clustering_requires_explicit_dimer_roles_and_scope"
            )
        # The only MV2 write in this path: take the writer lock, not the whole service.
        with self.memory.write_lock:
            self.extracted._put(
                "protein_preparation", ident, dict(id=ident, input_sha256=digest(items), protein=protein)
            )
        return protein

    def search(
        self,
        *,
        text=None,
        sequence=None,
        structure_path=None,
        top_k=10,
        chain_roles=None,
        target=None,
        protocol=None,
        include_skills=False,
        conditions=None,
    ):
        if type(top_k) is not int or not 1 <= top_k <= 50:
            raise ValueError("top_k must be in 1..50")
        originals = {
            r["logical_id"]: r
            for r in self.records()
            if (target is None or r.get("target") == target)
            and (protocol is None or r.get("protocol") == protocol)
            and (conditions is None or (r["data"].get("protein") or {}).get("conditions") == conditions)
        }
        rows = [
            c
            for key, r in originals.items()
            if r["data"].get("protein")
            for c in candidate_rows(key, r["data"]["protein"])
        ]
        by_candidate = {r["id"]: r for r in rows}
        view = CandidateView(self.memory, rows)
        rankings = []
        if text:
            hits = self.extracted.search(
                "agent",
                query=text,
                top_k=min(50, top_k * 2),
                memory_type="agent_case",
                target=target,
                protocol=protocol,
                conditions=conditions,
            )
            rankings.append(
                [dict(h, case_id=h["record"]["logical_id"]) for h in hits if h["record"]["logical_id"] in originals]
            )
        sequence_queries = sequence if isinstance(sequence, list) else [sequence]
        if len(sequence_queries) > 16:
            raise ValueError("At most sixteen query sequences")
        for lane, query in [*(("sequence", q) for q in sequence_queries), ("structure", structure_path)]:
            if not query:
                continue
            if lane == "sequence":
                hits = view.search_by_sequence(query, top_k=max(1, top_k * 2), target=target, protocol=protocol)
            else:
                hits = view.search_by_structure(
                    query, top_k=max(1, top_k * 2), chain_roles=chain_roles, target=target, protocol=protocol
                )
            ranked, seen = [], set()
            for h in hits:
                candidate = by_candidate[h["case_id"]]
                key = candidate["canonical_case_id"]
                if key in seen:
                    continue
                seen.add(key)
                ranked.append(
                    dict(h, case_id=key, record=originals[key], matched_candidate_id=candidate["candidate_id"])
                )
            rankings.append(ranked[: top_k * 2])
        hits = CandidateView._reciprocal_rank_fusion(rankings, top_k)
        for h in hits:
            h["content"] = render_case(h["record"])
            h["memory_type"] = "agent_case"
        if include_skills:
            hits = self.with_skills(
                hits,
                originals,
                top_k=top_k,
                has_biology=bool(sequence or structure_path) and protocol is not None and conditions is not None,
            )
        for hit in hits:
            row = hit["record"]
            data = row["data"]
            hit["record"] = {k: row[k] for k in ("id", "logical_id", "memory_type", "target", "protocol") if k in row}
            hit["record"]["data"] = {k: data[k] for k in ("name", "case_kind", "applicability") if k in data}
        return hits

    def with_skills(self, hits, originals, *, top_k, has_biology):
        matched = {
            h["case_id"] for h in hits if any(m["lane"] in {"sequence", "structure"} for m in h.get("matches", []))
        }
        cases = {h["case_id"] for h in hits}
        skills = self.extracted.records("agent", memory_type="agent_skill", limit=1000)
        added = []
        for row in skills:
            skill = row["data"]
            bound = skill.get("applicability", {})
            sources = set(skill["source_case_ids"])
            if bound.get("domain") == "protein_design":
                if not has_biology or not sources & matched:
                    continue
            elif not sources & cases:
                continue
            text = "Advisory skill: " + skill["name"] + "\n" + skill["content"]
            text += "\nApplicability: " + canonical(bound) + "\nSimilarity is a retrieval cue, not validated transfer."
            if len(text.encode()) > 6000:
                continue
            added.append(
                dict(
                    case_id=row["logical_id"],
                    content=text,
                    score=0.0,
                    record=row,
                    memory_type="agent_skill",
                    match_type="source_case_binding",
                    matches=[],
                )
            )
        dream = getattr(self, "dream", None)
        if dream is not None and has_biology:
            scopes = {(originals[i].get("protocol"), originals[i].get("target")) for i in matched}
            for protocol, target in scopes:
                if not protocol:
                    continue
                for skill in dream.skills(protocol, target, limit=100):
                    bound = skill.get("applicability", {})
                    source_ids = set(bound.get("source_case_ids", []))
                    eligible = [
                        originals[i]
                        for i in matched & source_ids
                        if (originals[i]["data"].get("protein") or {}).get("conditions", {})
                        in bound.get("conditions", [])
                        and bound.get("source_case_versions", {}).get(i) == originals[i]["id"]
                    ]
                    if not eligible:
                        continue
                    from .structured_skills import render_skill

                    text = (
                        render_skill(skill)
                        + "\nApplicability: "
                        + canonical(bound)
                        + "\nConditional replay is not validated biological transfer."
                    )
                    if len(text.encode()) > 6000:
                        continue
                    ident = "dream-" + digest([protocol, target, skill["revision"], skill["id"]])[:32]
                    row = dict(
                        id=ident,
                        logical_id=ident,
                        memory_type="agent_skill",
                        target=target,
                        protocol=protocol,
                        data=dict(name=skill["title"], applicability=bound),
                    )
                    added.append(
                        dict(
                            case_id=ident,
                            content=text,
                            score=0.0,
                            record=row,
                            memory_type="agent_skill",
                            match_type="dream_source_case_binding",
                            matches=[],
                        )
                    )
        # Keep case evidence and skills in separately bounded slots; no invented shared score.
        return hits + added[:top_k]
