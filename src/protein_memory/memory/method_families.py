"""Find live method families; Laya chooses their semantic relationship elsewhere."""

import json


def eligible_methods(engine, root_name, snap, version=None):
    from protein_memory.memory.procedure_skills import DISPLAY_FIELDS, SEMANTIC_VERSION

    with engine.evidence._db() as db:
        rows = db.execute("SELECT name,payload FROM pm_procedure_families WHERE scope=?", (engine.scope,)).fetchall()
    methods = []
    for name, raw in rows:
        state = json.loads(raw)
        if state.get("root_name") != root_name or state.get("archived"):
            continue
        ident = state.get("record_id")
        record = snap[0].get(ident)
        if not record or snap[3].get(ident) not in {"candidate", "active"}:
            continue
        spec = record["metadata"]["memory_design"]
        dream = spec["procedural_dream"]
        if dream["version"] != (version or SEMANTIC_VERSION) or any(snap[3].get(i) != "active" for i in spec["source_ids"]):
            continue
        methods.append(dict(id=name, state=state, spec=spec, method={k: dream["procedure"][k] for k in DISPLAY_FIELDS + (("operation_ids",) if "operation_ids" in dream["procedure"] else ())}))
    return sorted(methods, key=lambda m: m["id"])
