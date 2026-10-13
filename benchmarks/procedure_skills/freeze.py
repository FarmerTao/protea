"""Build all three cards from the same explicit donor evidence, with no network calls."""

import hashlib
import json
import sqlite3
from pathlib import Path

from protein_memory.memory.procedure_skills import validate_proposal


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def freeze():
    b = Path.home() / ".opendde_harness"
    root = b / "protea/procedure-skills-20260930"
    repo = Path("/data/tyy/dev/protein_memory")
    result = json.loads((root / "generation-result.json").read_text())
    assert result["status"] == "completed" and len(result["skills"]) == 1, (
        "No generated method; retain outcome, do not reroll"
    )
    rows = result["request"]["observations"]
    assert len(rows) == 20
    method = validate_proposal(result["proposal"], rows)
    assert method["action"] == "revise"
    source = b / "protein_design" / result["request"]["task_id"]
    evaluation = result["request"]["evaluation"]
    assert evaluation["settings"]["workflow_sha256"] == sha(source / "workflow.json")
    scope = json.dumps(
        ["http://everos-in-process", "protein-design", "CRLF2", "protea-dream-v2-20260929-dream"],
        sort_keys=True,
        separators=(",", ":"),
    )
    with sqlite3.connect((root / "memory/protein/evidence.sqlite3").resolve().as_uri() + "?mode=ro", uri=True) as con:
        records = {}
        for sc, payload in con.execute("SELECT scope,payload FROM memories"):
            if json.loads(sc) == json.loads(scope):
                r = json.loads(payload)
                records[r["id"]] = r
        families = []
        for sc, payload in con.execute("SELECT scope,payload FROM pm_dream_families"):
            if json.loads(sc) == json.loads(scope):
                families.append(json.loads(payload))
    parents = {}
    lines = []
    for r in rows:
        p = records[r["parent_id"]]
        child = records[r["evidence_id"]]
        assert p["sequence"] and hashlib.sha256(p["sequence"].encode()).hexdigest() == r["parent_sequence_sha256"]
        assert child["metadata"]["evolution"]["scores"]["loss"] == r["child_loss"]
        assert p["metadata"]["evolution"]["scores"]["loss"] == r["parent_loss"]
        parents.setdefault(r["parent_id"], dict(label="p" + str(len(parents) + 1), sequence=p["sequence"]))
        label = parents[r["parent_id"]]["label"]
        lines.append(
            f"{r['evidence_id']} | {label} | {r['old']}{r['position_1based']}{r['new']} | parent_loss={r['parent_loss']:.8f} child_loss={r['child_loss']:.8f} delta={r['delta']:.8f}"
        )
    common = "Same frozen donor history. These are predicted loss observations, not validated rules. Positions are 1-based.\n"
    common += "\n".join(v["label"] + " sequence=" + v["sequence"] for v in parents.values()) + "\n"
    common += "\n".join(lines)
    common += "\nAll failures are retained. Exact historical children may be replays, not new discoveries. Current task constraints and scoring remain authoritative. You decide whether to use any history."
    templates = []
    for f in families:
        if f.get("archived") or not f.get("record_id"):
            continue
        spec = records[f["record_id"]]["metadata"]["memory_design"]
        d = spec["procedural_dream"]
        assert d["version"] == "procedural-dream-v2"
        assert all(x["evidence_id"] in {r["evidence_id"] for r in rows} for x in d["evidence"])
        templates.append(
            dict(
                skill_id=f["record_id"],
                steps=spec["steps"],
                scope=d["restriction"],
                observed_parents=sorted({parents[r["parent_id"]]["label"] for r in d["evidence"]}),
            )
        )
    assert len(templates) == 9, "Donor skill set differs from audited terminal result"
    content = {
        "raw": "",
        "template": "\nHistorical candidate templates (scope limits preserved):\n" + json.dumps(templates),
        "procedure": "\nModel-written candidate method, still unvalidated:\n"
        + json.dumps({"skill_id": result["skills"][0]["id"], "procedure": method}),
    }
    folder = root / "cards"
    folder.mkdir(exist_ok=False)
    files = {
        str(root / "generation-request.json"): sha(root / "generation-request.json"),
        str(root / "generation-result.json"): sha(root / "generation-result.json"),
        str(source / "workflow.json"): sha(source / "workflow.json"),
    }
    for arm, suffix in content.items():
        text = common + suffix
        assert len(text.encode()) <= 24000, "Do not silently truncate cards"
        card = dict(
            arm=arm,
            content=text,
            content_sha256=hashlib.sha256(text.encode()).hexdigest(),
            fact_sha256=hashlib.sha256(common.encode()).hexdigest(),
            target=result["request"]["target"],
            evaluation=evaluation,
            objective="loss",
            source_task=source.name,
            skill_ids=[]
            if arm == "raw"
            else [x["skill_id"] for x in templates]
            if arm == "template"
            else [result["skills"][0]["id"]],
        )
        p = folder / (arm + ".json")
        p.write_text(json.dumps(card, indent=2))
        files[str(p)] = sha(p)
    old = json.loads((b / "protea/procedural-live-20260929/registration.json").read_text())
    paths = (
        list((repo / "src/protein_memory").rglob("*.py"))
        + list((repo / "integrations/opendde/procedural").glob("*.py"))
        + list((repo / "benchmarks/procedure_skills").glob("*.py"))
    )
    paths += [Path(p) for p in old["sources"] if p.startswith("/data/tyy/dev/release/OpenDDE-Harness/")]
    frozen = {str(p): sha(p) for p in paths if p.is_file()}
    (root / "prepared-sources.json").write_text(json.dumps(frozen, indent=2))
    manifest = dict(
        files=files,
        source_observations=20,
        source_fold_cost=42,
        maximum_new_folds=33,
        equal_facts=True,
        equal_prompt_length=False,
        new_online_dream=False,
    )
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest))


if __name__ == "__main__":
    freeze()
