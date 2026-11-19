"""Read-only joins over committed, shared chat histories of a single bound store.

Opt-in for installations where the agent may read the joint conversation archive.
Only explicit single-project conversations participate. No answer or dataset lookup.
"""

import json
import re

PROJECT = re.compile(r"\b[Pp]roject\s+([A-Z][\w-]*)")
WORD = re.compile(r"[\w-]+")
NAME = r"[A-Za-z][\w-]*"
RENAMES = [
    re.compile(r"\b(" + NAME + r")\s+is now\s+(" + NAME + r")\b"),
    re.compile(r"\b([A-Z][\w-]*)\b(?: is | gets )[^.!?\n]{0,100}(?:[.!?]\s+)?(?:Rename|Call) it (" + NAME + r")\b"),
]
ORD = dict(first=1, second=2, third=3, fourth=4, fifth=5, sixth=6, seventh=7, eighth=8, ninth=9, tenth=10)


def project(text):
    names = {s.casefold() for s in PROJECT.findall(text or "")}
    return next(iter(names)) if len(names) == 1 else None


def words(text):
    return set(WORD.findall(text.casefold()))


def corpus(store, scope):
    messages_by_session = {}
    projects_by_session = {}
    conflicts = set()
    for commit in store.commits():
        sid = commit["session_id"]
        if store._session_forgotten(sid):
            continue
        job = store._get("job", commit["id"])
        if not job or job["request"].get("action") != "ingest":
            continue
        items = messages_by_session.setdefault(sid, {})
        names = projects_by_session.setdefault(sid, set())
        for m in job["request"]["messages"]:
            try:
                b = json.loads(m["content"])
                t = b["message"]["text"]
                meta = b["session"]
                if (
                    not isinstance(meta, dict)
                    or not isinstance(t, str)
                    or not isinstance(m.get("id"), str)
                    or m["id"] != b["message"].get("dia_id")
                ):
                    continue
            except (TypeError, ValueError, KeyError):
                continue
            # Scope is a property of the complete committed session, not a batch.
            for field in (meta.get("title"), t):
                if isinstance(field, str):
                    names.update(match.casefold() for match in PROJECT.findall(field))
            ident = m["id"]
            if ident in items:
                if items[ident][0] != m:
                    conflicts.add(sid)
            else:
                items[ident] = (m, t, meta)
    return {
        sid: list(items.values())
        for sid, items in messages_by_session.items()
        if sid not in conflicts and projects_by_session[sid] == {scope}
    }


def alias_set(name, edges):
    found = {name.casefold()}
    for _ in range(len(edges) + 1):
        add = {b for a, b in edges if a in found}
        if add <= found:
            break
        found.update(add)
    return found


class Links:
    def __init__(self, sessions, cases, query):
        self.cases = {}
        self.entities = {}
        self.messages = []
        self.edges = set()
        self.query = query
        self.explicit = {}
        for items in sessions.values():
            for m, t, meta in items:
                self.messages.append((m, t))
                if len(t) > 512:
                    continue
                for pattern in RENAMES:
                    for a, b in pattern.findall(t):
                        # Both ends must look like identifiers, rather than pronouns.
                        if a == a.lower() or b == b.lower():
                            continue
                        self.edges.update([(a.lower(), b.lower()), (b.lower(), a.lower())])
        for k, row in cases.items():
            items = sessions.get(row.get("session_id"))
            if not items:
                continue
            self.cases[k] = row
            byid = {m["id"]: (i, meta) for i, (m, t, meta) in enumerate(items)}
            group = []
            for c in (row["data"].get("protein") or {}).get("candidates", []):
                src = c.get("source_message_id")
                d = c.get("recorded_dialogue", [])
                if src not in byid or not d:
                    continue
                match = re.match(r"^(" + NAME + r")\s*[,;:]\s*", d[0]["text"])
                base = match[1] if match else c["candidate_id"]
                names = alias_set(base, self.edges) | {c["candidate_id"].casefold()}
                self.entities[k, c["candidate_id"]] = names
                if names & words(query):
                    self.explicit[k, c["candidate_id"]] = "name"
                i, meta = byid[src]
                group.append((i, c["candidate_id"], meta.get("title", "")))
            for n, (_, cid, title) in enumerate(sorted(group), 1):
                tokens = words(title) - {"the", "of", "and", "for", "set", "reference", "candidates", "shortlist"}
                if tokens & words(query) and re.search(
                    r"\b(?:" + "|".join([a for a, v in ORD.items() if v == n] + [str(n) + r"(?:st|nd|rd|th)"]) + r")\b",
                    query,
                    re.I,
                ):
                    self.explicit[k, cid] = "upload_order"

    def evidence(self, k, ids):
        names = set().union(*(self.entities.get((k, i), set()) for i in ids))
        ranked = []
        for m, t in self.messages:
            w = words(t)
            if not names & w:
                continue
            relevance = len(
                (w & words(self.query))
                - {"a", "the", "is", "in", "of", "on", "to", "it", "and", "its", "that", "what", "one", "project"}
            )
            rename = any(
                re.search(r"\b" + re.escape(a) + r"\b", t, re.I) and re.search(r"\b" + re.escape(b) + r"\b", t, re.I)
                for a, b in self.edges
                if a in names and b in names
            )
            rank = relevance + 6 * rename - 10 * ("snapshot" in t[:70].lower())
            if rank > 0:
                ranked.append((rank, m))
        return [m for _, m in sorted(ranked, key=lambda p: -p[0])[:8]]
