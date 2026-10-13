"""Admit only Foldseek interface matches with the same biological chain roles."""


def matching_interfaces(hits, query_roles, target_roles):
    """Return role-verified antigen--binder matches, preserving raw hits.

    ``query_roles`` and ``target_roles`` map actual structure chain IDs to
    ``binder`` or ``antigen``. A chain assignment is compared pairwise, never
    accepted merely because an interface score is high.
    """
    if not query_roles or not target_roles:
        raise ValueError("Explicit chain-role maps required")
    if set(query_roles.values()) != {"binder", "antigen"} or set(target_roles.values()) != {"binder", "antigen"}:
        raise ValueError("Both sides need antigen and binder chains")
    result = []
    for hit in hits:
        interface = hit.get("interface") or {}
        for match in interface.get("matches", []):
            query = match.get("query_chains", "").split(",")
            target = match.get("target_chains", "").split(",")
            if not query or len(query) != len(target) or len(query) != 2:
                continue
            if any(q not in query_roles or t not in target_roles for q, t in zip(query, target)):
                continue
            if {query_roles[q] for q in query} != {"binder", "antigen"}:
                continue
            if all(query_roles[q] == target_roles[t] for q, t in zip(query, target)):
                result.append({"record_id": hit["id"], "score": match["interfacelddt"],
                               "query_chains": query, "target_chains": target,
                               "assignment_id": match["assignment_id"],
                               "chain_roles_verified": True})
    return result
