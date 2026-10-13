"""Incremental Dream revisions; advisory candidates, never automatic publication."""

import json

from protein_memory.storage.evidence import canonical

from .procedural import collect, digest

VERSION = "procedural-dream-v2"


def synthesize(engine, *, task_id, child_ids, as_of):
    rows, first = collect(engine, task_id, child_ids, as_of)
    key = digest([VERSION, engine.scope, rows, engine.judgment.identity])
    with engine.evidence._db() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS pm_dream_updates(scope TEXT,key TEXT,result TEXT,PRIMARY KEY(scope,key))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS pm_dream_families(scope TEXT,name TEXT,payload TEXT,PRIMARY KEY(scope,name))"
        )
        old = db.execute("SELECT result FROM pm_dream_updates WHERE scope=? AND key=?", (engine.scope, key)).fetchone()
        if old:
            return (
                json.loads(old[0])
                if old[0]
                else dict(status="reserved_incomplete", skills=[], updates=[], new_fold_calls=0, validation="none")
            )
        db.execute("INSERT INTO pm_dream_updates VALUES(?,?,NULL)", (engine.scope, key))
    groups = {}
    for row in rows:
        groups.setdefault(tuple(row[k] for k in ("intervention", "source_class", "destination_class")), []).append(row)
    updates, skills = [], []
    for group, current in sorted(groups.items()):
        name = (
            "procedure-"
            + digest(
                [
                    VERSION,
                    task_id,
                    first["target"],
                    first["conditions"],
                    first["metadata"]["evolution"]["evaluation"],
                    group,
                ]
            )[:24]
        )
        with engine.evidence._db() as db:
            saved = db.execute(
                "SELECT payload FROM pm_dream_families WHERE scope=? AND name=?", (engine.scope, name)
            ).fetchone()
        state = json.loads(saved[0]) if saved else dict(rows=[], window=[], revision=0, record_id=None, archived=False)
        snap = engine.governance.snapshot()
        if state["archived"] or (state["record_id"] and snap[3].get(state["record_id"]) not in {"candidate", "active"}):
            updates.append(dict(skill_id=name, action="blocked_inactive"))
            continue
        if any(snap[3].get(r[k]) != "active" for r in state["window"] for k in ("parent_id", "evidence_id")):
            updates.append(dict(skill_id=name, action="blocked_inactive"))
            continue
        prior_ids = {r["evidence_id"] for r in state["rows"]}
        added = [r for r in current if r["evidence_id"] not in prior_ids]
        if not added:
            updates.append(dict(skill_id=name, action="retain", reason="no_new_evidence"))
            continue
        window = {r["evidence_id"]: r for r in state["window"] + rows}
        # Revalidate all cumulative sources and cutoff, including earlier windows.
        old_ids = sorted(window)
        for start in range(0, len(old_ids), 15):
            collect(engine, task_id, old_ids[start : start + 15], as_of)
        evidence = sorted(state["rows"] + added, key=lambda r: r["evidence_id"])
        old_spec = engine.evidence.get(state["record_id"])["metadata"]["memory_design"] if state["record_id"] else None
        judgment = engine.audit(
            "procedural_dream_update",
            dict(
                operator=list(group),
                previous_skill=(
                    {
                        "revision": state["revision"],
                        "steps": old_spec["steps"],
                        "restriction": old_spec["procedural_dream"].get("restriction"),
                    }
                    if old_spec
                    else None
                ),
                observations=[
                    {"delta": r["delta"], "new": r["evidence_id"] in {x["evidence_id"] for x in added}}
                    for r in evidence
                ],
                window_deltas=[r["delta"] for r in window.values()],
                limitation="One lineage is not independent evidence. Loss is the benefit criterion; no causal mechanism inferred.",
            ),
            {
                "p0": dict(
                    type="choice",
                    instructions="Update this optional skill from old steps and new observations. Failures can support a reversible avoid suggestion; never force an Agent action.",
                    criteria={
                        "offer": "Create or revise an advisory candidate including counterexamples",
                        "retain": "Keep the existing text and record new observations",
                        "narrow": "Revise to exact observed parents only",
                        "archive": "Stop offering this skill",
                        "hold": "Do not change the skill text; evidence insufficient",
                    },
                )
            },
        )
        action = (
            judgment.get("answers", {}).get("p0", {}).get("choice") if judgment.get("provider") == "laya" else "hold"
        )
        if action not in {"offer", "retain", "narrow", "archive", "hold"}:
            action = "hold"
        if action in {"offer", "narrow"}:
            revision = state["revision"] + 1
            mode = "consider" if any(r["delta"] < 0 for r in evidence) else "avoid"
            instruction = (
                f"Consider a legal {group[1]}-to-{group[2]} substitution as a hypothesis."
                if mode == "consider"
                else f"Consider avoiding already failed {group[1]}-to-{group[2]} edits on the recorded parents; transfer elsewhere is unknown."
            )
            spec = dict(
                layer="skill",
                name=name,
                version=revision,
                steps=[
                    f"Inspect legal positions for {group[0]}.",
                    instruction,
                    "Review supporting observations and counterexamples; choose your own edit or reject this suggestion.",
                ],
                preconditions=first["conditions"],
                success_criteria="Subsequent direct-parent loss decreases; independent benefit unproven.",
                failure_modes=["No loss reduction", "Constraint conflict", "Background dependence"],
                trial_only=True,
                procedural_dream=dict(
                    version=VERSION,
                    task_id=task_id,
                    as_of=as_of,
                    operator=list(group),
                    evaluation=first["metadata"]["evolution"]["evaluation"],
                    evidence=evidence,
                    window=list(window.values()),
                    judgment=judgment,
                    restriction="exact_parent" if action == "narrow" or mode == "avoid" else "hypothesis",
                    previous_record_id=state["record_id"],
                ),
            )
            ids = sorted({r[k] for r in window.values() for k in ("evidence_id", "parent_id")})
            record = engine.governance.derived(
                spec, canonical(spec), first["target"], first["conditions"], ids, "candidate"
            )
            if state["record_id"]:
                engine.governance.manage(
                    "archive", memory_id=state["record_id"], reason="Replaced by Dream candidate " + record["id"]
                )
            state.update(record_id=record["id"], revision=revision)
            skills.append(
                dict(
                    id=record["id"],
                    skill_id=name,
                    version=revision,
                    state="candidate",
                    steps=spec["steps"],
                    evidence=evidence,
                )
            )
        elif action == "archive":
            if state["record_id"]:
                engine.governance.manage("archive", memory_id=state["record_id"], reason="Dream review of new evidence")
            state["archived"] = True
        state.update(rows=evidence, window=list(window.values()))
        with engine.evidence._db() as db:
            db.execute("INSERT OR REPLACE INTO pm_dream_families VALUES(?,?,?)", (engine.scope, name, canonical(state)))
        updates.append(
            dict(
                skill_id=name,
                record_id=state["record_id"],
                version=state["revision"],
                action=action,
                new_evidence=len(added),
                total_evidence=len(evidence),
                judgment=judgment,
            )
        )
    result = dict(
        status="completed",
        skills=skills,
        updates=updates,
        new_fold_calls=0,
        validation="none",
        window_evidence_ids=[r["evidence_id"] for r in rows],
    )
    with engine.evidence._db() as db:
        db.execute(
            "UPDATE pm_dream_updates SET result=? WHERE scope=? AND key=?", (canonical(result), engine.scope, key)
        )
    return result
