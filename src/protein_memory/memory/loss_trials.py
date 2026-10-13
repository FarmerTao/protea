"""Reversible, target-local trial skills. Strict loss decrease is the only benefit gate."""
from .evidence import canonical
from .evolution import digest

POLICY = "loss-only-trial-v1"


def consolidate(engine):
    records, snap = engine.records()
    groups = {}
    for ident, child in records.items():
        s = child["metadata"]["evolution"]
        if s["evaluation"]["settings"].get("strategy_policy") != POLICY:
            continue
        child = {**child, "id": ident, "available_at": engine.evidence.get(ident)["available_at"]}
        parent = records.get(s["parent_id"])
        if parent is not None:
            parent = {**parent, "id": s["parent_id"]}
        if parent is None or snap[3].get(ident) != "active" or snap[3].get(parent["id"]) != "active":
            continue
        p = parent["metadata"]["evolution"]
        if (s["evaluation"] != p["evaluation"] or child["conditions"] != parent["conditions"]
                or child["target"] != parent["target"] or s["evaluation"]["metric"] != "loss"
                or s["evaluation"]["direction"] != "lower"):
            continue
        a, b = parent.get("sequence"), child.get("sequence")
        if not a or not b or len(a) != len(b):
            continue  # This concrete strategy type describes substitutions only.
        edits = [(i, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]
        if not edits:
            continue
        key = "loss-trial:" + digest([child["target"], child["conditions"], s["evaluation"], a, edits])
        groups.setdefault(key, []).append((child.get("available_at", ""), s["run_id"], ident, child, parent, edits))
    updates = []
    for key, events in groups.items():
        events.sort()
        fingerprint = digest([x[2] for x in events])
        with engine.evidence._db() as db:
            old = db.execute("SELECT * FROM pm_evolution WHERE scope=? AND key=?", (engine.scope, key)).fetchone()
        if old and old["fingerprint"] == fingerprint:
            continue
        _, _, ident, child, parent, edits = events[-1]
        before, after = parent["metadata"]["evolution"]["scores"]["loss"], child["metadata"]["evolution"]["scores"]["loss"]
        improved = after < before
        successes = sum(e[3]["metadata"]["evolution"]["scores"]["loss"] < e[4]["metadata"]["evolution"]["scores"]["loss"] for e in events)
        judgment = {"method": "numeric_loss_comparison", "improved": improved,
                    "parent_loss": before, "child_loss": after}
        withdrawn_id = None
        if old and old["skill"]:
            with engine.evidence._db() as db:
                archived = db.execute("UPDATE pm_policy SET state='archived' WHERE scope=? AND id=? AND state='candidate'", (engine.scope, old["skill"]))
                if archived.rowcount:
                    withdrawn_id = old["skill"]
        skill_id = None
        if improved:
            name = "loss-trial-" + key.split(":")[1][:16]
            with engine.evidence._db() as db:
                version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM pm_skill_versions WHERE scope=? AND name=?", (engine.scope, name)).fetchone()[0]
            step = "Observed beneficial substitution(s), zero-based: " + canonical(edits) + ". Applicable only to the recorded parent sequence and evaluation protocol; do not generalize to other residues or parents."
            spec = {"layer": "skill", "name": name, "version": version, "steps": [step, "Evaluate with the same loss protocol; withdraw if loss does not decrease."],
                    "preconditions": child["conditions"], "success_criteria": "child loss < direct parent loss",
                    "failure_modes": ["loss did not decrease"], "trial_only": True,
                    "loss_trial": {"parent_digest": digest(parent["sequence"]), "edits": edits, "length": len(child["sequence"]), "evaluation": child["metadata"]["evolution"]["evaluation"],
                                   "gain": before-after, "successes": successes, "failures": len(events)-successes,
                                   "judgment": judgment}}
            skill = engine.governance.derived(spec, canonical(spec), child["target"], child["conditions"], [parent["id"], ident], "candidate")
            skill_id = skill["id"]
        with engine.evidence._db() as db:
            db.execute("INSERT OR REPLACE INTO pm_evolution VALUES(?,?,?,?,?)", (engine.scope, key, fingerprint, None, skill_id))
        updates.append({"key": key, "skill_id": skill_id, "lesson_id": None, "decision": "trial" if improved else ("withdrawn" if withdrawn_id else "no_improvement"), "withdrawn_id": withdrawn_id, "parent_loss": before, "child_loss": after, "judgment": judgment})
    return {"updates": updates}


def retrieve(engine, *, target, sequence, evaluation, conditions, limit=3):
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("limit must be 1..10")
    records, policies, links, states = engine.governance.snapshot()[:4]
    result = []
    for ident, record in records.items():
        spec = record.get("metadata", {}).get("memory_design", {})
        trial = spec.get("loss_trial")
        if (not trial or states.get(ident) != "candidate" or record["target"] != target
                or record["conditions"] != conditions or trial["evaluation"] != evaluation
                or len(sequence) != trial["length"] or any(states.get(x) != "active" for x in links.get(ident, []))):
            continue
        if trial.get("parent_digest") == digest(sequence) and all(0 <= i < len(sequence) and sequence[i] == a for i, a, b in trial["edits"]):
            result.append({"id": ident, "name": spec["name"], "steps": spec["steps"], "edits": trial["edits"], "gain": trial["gain"], "trial_only": True})
    return sorted(result, key=lambda r: (-r["gain"], r["id"]))[:limit]
