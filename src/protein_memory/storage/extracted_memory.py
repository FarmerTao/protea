"""MV2 persistence for native EverAlgo products, with commit-gated visibility.

Algorithms live in the source fork. This module owns identities, revisions and
publication: a partial write never exposes half an extraction to retrieval.
"""

from __future__ import annotations

import time

from protein_memory.schemas import (
    AgentCase,
    AgentProfileUpdate,
    AgentSkill,
    AtomicFact,
    Episode,
    Foresight,
    Profile,
)

from .mv2 import digest, safe_id
from .serialization import canonical

VERSION = "everalgo-native-memory-v1"
PRODUCTS = {
    "episode": ("user", Episode),
    "atomic_fact": ("user", AtomicFact),
    "foresight": ("user", Foresight),
    "user_profile": ("user", Profile),
    "reflection": ("user", Episode),
    "agent_case": ("agent", AgentCase),
    "agent_skill": ("agent", AgentSkill),
    "agent_profile": ("agent", AgentProfileUpdate),
}


PROMPT_CONTENT_LIMIT = 6000


def prompt_content(record):
    """Bounded prompt projection: a clipped record is replaced, never truncated silently.

    A cut string ends mid-sentence, so the model reads half a claim and half a
    caveat as if both were complete. Same rule as memory/unified_cases.render_case.
    """
    text = record.get("content") or ""
    if len(text.encode()) <= PROMPT_CONTENT_LIMIT:
        return text
    return (
        f"{record['memory_type']} {record['logical_id']}: stored content exceeds the prompt budget "
        f"({len(text.encode())} bytes). Fetch the full record before relying on it."
    )


def product_text(kind, data):
    """Project authored narrative, never arbitrary serialized fields, into MV2."""
    fields = {
        "episode": ("subject", "episode", "summary"),
        "reflection": ("subject", "episode", "summary"),
        "atomic_fact": ("content",),
        "foresight": ("foresight", "evidence"),
        "user_profile": ("summary",),
        "agent_case": ("task_intent", "approach", "key_insight"),
        "agent_skill": ("name", "description", "content"),
        "agent_profile": ("new_soul_md", "new_agents_md"),
    }[kind]
    text = "\n".join(data.get(k, "") for k in fields if isinstance(data.get(k), str) and data[k])
    if kind == "user_profile":
        text += "\n" + "\n".join(
            r["description"] for k in ("explicit_info", "implicit_traits") for r in data.get(k, [])
        )
    return text.strip()


class ExtractedMemoryStore:
    """Called under the service's writer lock; one active extraction per service."""

    def __init__(self, archive, identities):
        self.archive, self.identities = archive, identities
        # A commit is the only mutation of this history, and it happens under the
        # service writer lock. Caching both derived views turns every read from
        # "parse the whole history" into a cache hit.
        self._commit_cache = None
        self._active_cache = {}

    def _get(self, kind, ident):
        return self.archive.get("agent", self.identities["agent"], "memory_" + kind, ident)

    def _rows(self, kind):
        return self.archive.records("agent", self.identities["agent"], "memory_" + kind)

    def _put(self, kind, ident, record):
        self.archive.put("agent", self.identities["agent"], "memory_" + kind, ident, record, text="")

    def commits(self):
        if self._commit_cache is None:
            self._commit_cache = sorted(self._rows("commit"), key=lambda r: r["generation"])
        return self._commit_cache

    def _active(self, owner):
        cached = self._active_cache.get(owner)
        if cached is not None:
            return cached
        versions = {}
        for batch in self.commits():
            for row in batch["records"]:
                if row["owner"] == owner:
                    versions[(row["memory_type"], row["logical_id"])] = row["id"]
        active = set(versions.values())
        self._active_cache[owner] = active
        return active

    def records(self, owner, *, memory_type=None, limit=100, include_retired=False):
        if memory_type is not None and memory_type not in PRODUCTS:
            raise ValueError("Unknown memory_type")
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be in 1..1000")
        active = self._active(owner)
        rows = self.archive.records(
            owner,
            self.identities[owner],
            "memory",
            where=lambda r: r["id"] in active and (memory_type is None or r["memory_type"] == memory_type),
        )
        rows = [r for r in rows if include_retired or not r.get("retired")]
        return sorted(rows, key=lambda r: (r["generation"], r["id"]), reverse=True)[:limit]

    def get(self, owner, *, memory_id):
        active = self._active(owner)
        direct = self.archive.get(owner, self.identities[owner], "memory", memory_id)
        if direct is not None:
            return direct if direct["id"] in active else None
        matches = self.archive.records(
            owner, self.identities[owner], "memory", where=lambda r: r["id"] in active and r["logical_id"] == memory_id
        )
        if len(matches) > 1:
            raise ValueError("Ambiguous logical memory ID; use the returned record ID")
        return matches[0] if matches else None

    def search(
        self, owner, *, query, top_k=8, memory_type=None, target=None, protocol=None, exact_scope=False, conditions=None
    ):
        if not isinstance(query, str) or not query.strip() or len(query) > 16000:
            raise ValueError("Nonempty bounded query required")
        if type(top_k) is not int or not 1 <= top_k <= 50:
            raise ValueError("top_k must be in 1..50")
        if memory_type is not None and memory_type not in PRODUCTS:
            raise ValueError("Unknown memory_type")
        active = self._active(owner)

        def eligible(row):
            return (
                row["id"] in active
                and not row.get("retired")
                and (memory_type is None or row["memory_type"] == memory_type)
                and (conditions is None or (row["data"].get("protein") or {}).get("conditions") == conditions)
                and (not exact_scope or (row.get("target"), row.get("protocol")) == (target, protocol))
            )

        hits = self.archive.search(
            owner,
            self.identities[owner],
            query,
            kind="memory",
            top_k=top_k,
            target=target,
            protocol=protocol,
            predicate=eligible,
        )
        return [
            dict(
                case_id=h["id"],
                score=h["score"],
                content=prompt_content(h["record"]),
                record=h["record"],
                memory_type=h["record"]["memory_type"],
                match_type="text",
            )
            for h in hits
        ]

    def sessions(self):
        """List only the latest committed, unfinished tail for each session."""
        latest = {}
        for batch in self.commits():
            if batch.get("action") == "ingest":
                latest[batch["session_id"]] = batch
        return [dict(session_id=key, tail_items=len(row["tail"])) for key, row in latest.items() if row.get("tail")]

    def state(self, *, session_id=None):
        profile = self.records("user", memory_type="user_profile", limit=1)
        agent = self.records("agent", memory_type="agent_profile", limit=1)
        batches = self.commits()
        session = [b for b in batches if b["session_id"] == session_id and b.get("action") == "ingest"]
        return dict(
            version=VERSION,
            identities=self.identities,
            generation=batches[-1]["generation"] if batches else 0,
            user_profile=profile[0]["data"] if profile else None,
            agent_profile=agent[0]["data"] if agent else None,
            tail=session[-1]["tail"] if session else [],
            tail_scope=session[-1].get("scope") if session else None,
        )

    def begin(self, *, request):
        if not isinstance(request, dict) or request.get("version") != VERSION:
            raise ValueError("Native extraction version required")
        session_id = safe_id(request["session_id"])
        if len(canonical(request).encode()) > 240000:
            raise ValueError("Extraction input exceeds 240000 bytes; no silent truncation")
        ident = "ingest-" + digest(request)[:32]
        previous = self._get("job", ident)
        if previous:
            result = self._get("commit", ident) or self._get("failure", ident)
            return dict(
                claimed=False,
                id=ident,
                status="completed" if self._get("commit", ident) else "failed" if result else "running_or_interrupted",
                result=result,
            )
        for job in self._rows("job"):
            if not self._get("commit", job["id"]) and not self._get("failure", job["id"]):
                raise RuntimeError(
                    "An extraction is running or interrupted: "
                    + job["id"]
                    + ". Inspect with memory_jobs, then acknowledge that exact job with "
                    "memory_fail(job_id=..., error=...) before any new paid work"
                )
        state = self.state(session_id=session_id)
        job = dict(
            id=ident, request=request, base_generation=state["generation"], ingested_at_ms=int(time.time() * 1000)
        )
        self._put("job", ident, job)
        return dict(claimed=True, id=ident, state=state, ingested_at_ms=job["ingested_at_ms"])

    def commit(self, *, job_id, outputs, tail, receipts, diagnostics):
        job = self._get("job", job_id)
        if not job:
            raise ValueError("Extraction was not claimed")
        old = self._get("commit", job_id)
        if old:
            if old["result_digest"] != digest(
                dict(outputs=outputs, tail=tail, receipts=receipts, diagnostics=diagnostics)
            ):
                raise ValueError("Completed extraction cannot be replaced")
            return old
        if self._get("failure", job_id):
            raise ValueError("Failed extraction cannot publish")
        if self.state()["generation"] != job["base_generation"]:
            raise ValueError("Extraction state changed before publication")
        if len(canonical(dict(outputs=outputs, tail=tail, receipts=receipts)).encode()) > 8_000_000:
            raise ValueError("Extraction result exceeds storage budget")
        if not isinstance(outputs, list) or len(outputs) > 1000:
            raise ValueError("Invalid output batch")
        from pydantic import TypeAdapter

        from protein_memory.schemas import ConversationItem

        TypeAdapter(list[ConversationItem]).validate_python(tail)
        generation = job["base_generation"] + 1
        scope = job["request"].get("scope") or {}
        prepared, seen = [], set()
        for item in outputs:
            kind, logical = item["memory_type"], safe_id(item["logical_id"])
            owner, model = PRODUCTS[kind]
            if (kind, logical) in seen:
                raise ValueError("Duplicate output identity")
            seen.add((kind, logical))
            data = model.model_validate(item["data"]).model_dump(mode="json")
            if owner == "user" and data.get("owner_id") != self.identities["user"]:
                raise ValueError("Extracted memory owner mismatch")
            if kind in {"agent_case", "agent_skill"} and data["id"] != logical:
                raise ValueError("Native identity mismatch")
            if kind == "agent_case" and data.get("protein"):
                cells = item.get("source_cell_ids", [])
                if len(cells) != 1:
                    raise ValueError("Protein case requires one prepared source cell")
                prep = self._get("protein_preparation", "protein-" + digest([job_id, cells[0]])[:32])
                if not prep or data["protein"] != prep["protein"] or data.get("case_kind") != "protein_design":
                    raise ValueError("Protein case binding differs from verified preparation")
                if not data.get("evidence_review", {}).get("passed"):
                    raise ValueError("Protein case requires evidence review")
            if kind == "user_profile" and logical != "user-profile":
                raise ValueError("User profile has a single stable identity")
            if kind == "agent_profile" and logical != "agent-profile":
                raise ValueError("Agent profile has a single stable identity")
            ident = "memory-" + digest([job_id, kind, logical])[:32]
            row = dict(
                id=ident,
                logical_id=logical,
                memory_type=kind,
                data=data,
                job_id=job_id,
                generation=generation,
                session_id=job["request"]["session_id"],
                source_cell_ids=item.get("source_cell_ids", []),
                source_episode_ids=item.get("source_episode_ids", []),
                target=scope.get("target"),
                protocol=scope.get("protocol"),
                namespace=dict(owner_type=owner, owner_id=self.identities[owner]),
                content=product_text(kind, data),
                source=VERSION,
                retired=kind == "agent_skill" and data["confidence"] < 0.1,
                online_benefit_established=False,
            )
            prepared.append((owner, row))
        for owner, row in prepared:
            if row["memory_type"] == "agent_skill":
                refs = row["data"]["source_case_ids"]
                if not refs or len(refs) != len(set(refs)):
                    raise ValueError("Skill requires unique source cases")
                for ref in refs:
                    record = next(
                        (r for o, r in prepared if r["logical_id"] == ref and r["memory_type"] == "agent_case"), None
                    )
                    record = record or self.get("agent", memory_id=ref)
                    if (
                        not record
                        or record["memory_type"] != "agent_case"
                        or (record.get("target"), record.get("protocol"))
                        != (scope.get("target"), scope.get("protocol"))
                    ):
                        raise ValueError("Skill source case is missing or outside scope")
        from ..memory.protein_case import applicability

        for owner, row in prepared:
            if row["memory_type"] != "agent_skill":
                continue
            data = row["data"]
            sources = []
            for ref in data["source_case_ids"]:
                record = next(
                    (r for _, r in prepared if r["memory_type"] == "agent_case" and r["logical_id"] == ref), None
                )
                record = record or self.get("agent", memory_id=ref)
                sources.append(record["data"])
            expected = applicability(sources)
            if data.get("applicability") != expected:
                raise ValueError("Skill applicability must match its source cases")
            if expected["domain"] == "protein_design" and not data.get("evidence_review", {}).get("passed"):
                raise ValueError("Protein skill requires evidence review")
        result = dict(
            id=job_id,
            status="completed",
            generation=generation,
            session_id=job["request"]["session_id"],
            action=job["request"].get("action", "ingest"),
            scope=scope,
            records=[
                dict(id=r["id"], owner=o, memory_type=r["memory_type"], logical_id=r["logical_id"]) for o, r in prepared
            ],
            tail=tail,
            receipts=receipts,
            diagnostics=diagnostics,
            result_digest=digest(dict(outputs=outputs, tail=tail, receipts=receipts, diagnostics=diagnostics)),
        )
        for owner, row in prepared:
            self.archive.put(owner, self.identities[owner], "memory", row["id"], row, text=row["content"])
        self._put("commit", job_id, result)
        # Publish the new generation to the derived caches before returning.
        self._commit_cache = None
        self._active_cache.clear()
        return result

    def fail(self, *, job_id, error, receipts):
        if not self._get("job", job_id):
            raise ValueError("Extraction was not claimed")
        if self._get("commit", job_id):
            return dict(id=job_id, status="completed")
        old = self._get("failure", job_id)
        if old:
            return old
        record = dict(id=job_id, status="failed", error=error, receipts=receipts)
        self._put("failure", job_id, record)
        return record

    def jobs(self):
        return [
            dict(
                id=j["id"],
                session_id=j["request"]["session_id"],
                status="completed"
                if self._get("commit", j["id"])
                else "failed"
                if self._get("failure", j["id"])
                else "running_or_interrupted",
            )
            for j in self._rows("job")
        ]
