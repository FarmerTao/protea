"""Read operations shared by both MCP transports; no new storage layer."""

from __future__ import annotations

from protea.query import encode, get_evidence, record_version, search_history


class MemoryOwnerTypeError(ValueError):
    """Public argument error containing only validated enum choices."""

    code = "MEMORY_OWNER_TYPE_MISMATCH"
    public_message = (
        "memory_type does not belong to selected owner. "
        "For owner=agent use case, skill or profile (default: case); "
        "for owner=user use episode, atomic_fact, foresight, reflection or profile (default: episode)."
    )


def top_k(args):
    value = args.get("top_k", -1)
    return 3 if value == -1 else value


def preview(hit, owner):
    row = hit.get("record") or hit
    content = row.get("content") or hit.get("content") or ""
    return dict(
        id=row.get("id"),
        version=record_version(row),
        owner=owner,
        memory_type=row.get("memory_type"),
        preview=content[:1000],
        preview_truncated=len(content) > 1000,
        provenance={k: row[k] for k in ("session_id", "source", "protocol", "target") if k in row},
        evidence_status="reported_experience" if row.get("session_id", "").startswith("mcp-") else "historical",
    )


def read_operation(name, args, store):
    if name == "search_memory":
        if not args["query"].strip():
            raise ValueError("Nonempty query required")
        hits = store.search_memory(owner="user", query=args["query"], top_k=top_k(args), memory_type="episode")
        result = dict(memories=[preview(h, "user") for h in hits])
        if args.get("include_profile"):
            result["profile"] = store.memory_profile(owner="user")
        return result
    if name == "get_profile":
        return dict(profile=store.memory_profile(owner="user"))
    if name == "list_memories":
        owner = args.get("owner", "user")
        kind = args.get("memory_type", "case" if owner == "agent" else "episode")
        kind = {
            "profile": "user_profile" if owner == "user" else "agent_profile",
            "case": "agent_case",
            "skill": "agent_skill",
        }.get(kind, kind)
        allowed = {
            "user": {"episode", "atomic_fact", "foresight", "reflection", "user_profile"},
            "agent": {"agent_case", "agent_skill", "agent_profile"},
        }
        if kind not in allowed[owner]:
            raise MemoryOwnerTypeError(MemoryOwnerTypeError.public_message)
        result = store.memory_call(
            "memory_list", owner=owner, memory_type=kind, page=args.get("page", 1), page_size=args.get("page_size", 20)
        )
        return {**result, "memories": [preview(r, owner) for r in result["memories"]]}
    if name == "get_memory":

        class BoundStore:
            def get(self, memory_id):
                return store.get_memory(owner=args.get("owner", "user"), memory_id=memory_id)

        return {
            **get_evidence(BoundStore(), **{k: v for k, v in args.items() if k != "owner"}),
            "owner": args.get("owner", "user"),
        }
    if name == "recall_agent_experience":
        if not args["task"].strip():
            raise ValueError("Nonempty task required")
        context = args.get("context", {}).get("protein", {})
        kind = args.get("kind", "both")
        count = top_k(args)
        if not context and not args.get("filters"):
            result = dict(
                status="empty",
                cases=[],
                skills=[],
                truncated=False,
                omitted_count=0,
                notice="Reported experience and advisory skills are not verified scientific outcomes.",
            )
            for product, key in [("case", "cases"), ("skill", "skills")]:
                if kind not in {product, "both"}:
                    continue
                hits = store.search_memory(
                    owner="agent",
                    query=args["task"],
                    top_k=count,
                    memory_type="agent_" + product,
                    generic_only=product == "skill",
                )
                for hit in hits:
                    row = hit.get("record") or hit
                    item = {
                        **preview(hit, "agent"),
                        "type": product,
                        "source_case_ids": row.get("data", {}).get("source_case_ids", []),
                    }
                    proposed = {**result, key: [*result[key], item]}
                    if len(encode(proposed)) > args.get("max_chars", 12000) - 128:
                        result["omitted_count"] += 1
                        result["truncated"] = True
                    else:
                        result[key].append(item)
            if result["cases"] or result["skills"]:
                result["status"] = "ok"
            return result

        # Select the requested product type before the query renderer spends its
        # display budget. Skill-only queries must not be crowded out by cases.
        class SelectedStore:
            def get(self, memory_id):
                return store.get(memory_id)

            def recall(self, **kwargs):
                hits = store.recall(**kwargs)
                return [
                    h for h in hits if kind == "both" or (h.get("memory_type") == "agent_skill") == (kind == "skill")
                ]

        result = search_history(
            SelectedStore(),
            query=args["task"],
            context=context,
            filters=args.get("filters", {}),
            budget=dict(
                top_k=count, max_chars=args.get("max_chars", 12000), max_skills=0 if kind == "case" else min(3, count)
            ),
        )
        shaped = {
            **{k: v for k, v in result.items() if k != "results"},
            "cases": [
                {
                    **r,
                    "owner": "agent",
                    "evidence_status": "reported_experience"
                    if r.get("provenance", {}).get("session_id", "").startswith("mcp-")
                    else r["evidence_status"],
                }
                for r in result["results"]
                if r["type"] == "case"
            ],
            "skills": [{**r, "owner": "agent"} for r in result["results"] if r["type"] == "skill"],
        }
        # The MCP envelope adds owner/type fields; honor the caller's budget
        # after adapting it, not only before adaptation.
        while len(encode(shaped)) > args.get("max_chars", 12000) and (shaped["skills"] or shaped["cases"]):
            (shaped["skills"] or shaped["cases"]).pop()
            shaped["omitted_count"] += 1
            shaped["truncated"] = True
        return shaped
    raise ValueError("Unknown read operation")
