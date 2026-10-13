"""One offline Dream on already completed donor history. Never run before outbound approval."""

import datetime
import json
import time
import urllib.request
from pathlib import Path

from protein_memory.remote import RemoteMemoryStore


def main():
    b = Path.home() / ".opendde_harness"
    root = b / "protea/procedure-skills-20260930"
    source = b / "protein_design/e13746c855ca5d588b1f3c38bf654b3b"
    cap = json.load(urllib.request.urlopen("http://127.0.0.1:18796/api/v2/memory/protein/capabilities"))
    assert "procedure-v3" in json.dumps(cap)
    history = [r for r in json.loads((source / "search_history.json").read_text()) if r["cycle"] >= 0]
    assert len(history) == 20 and {r["cycle"] for r in history} == set(range(20))
    journal = {
        r["candidate_id"]: r["record_id"]
        for r in (json.loads(line) for line in (source / "protea-evolution.jsonl").read_text().splitlines())
        if r.get("record_id")
    }
    req = dict(
        task_id=source.name,
        child_ids=[journal[r["candidate_id"]] for r in history],
        as_of=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        algorithm="procedure-v3",
    )
    with (root / "generation-request.json").open("x") as f:
        json.dump(req, f, indent=2)
    s = RemoteMemoryStore(
        base_url="http://127.0.0.1:18796",
        scope="CRLF2",
        app_id="protein-design",
        agent_id="protea-dream-v2-20260929-dream",
        timeout=360,
    )
    t = time.time()
    result = s.evolve("dream", **req)
    result["wall_seconds"] = time.time() - t
    (root / "generation-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                "status": result["status"],
                "skills": len(result.get("skills", [])),
                "action": result.get("proposal", {}).get("action"),
                "error_type": result.get("error_type"),
                "generation": result.get("generation"),
                "seconds": result["wall_seconds"],
            }
        )
    )


if __name__ == "__main__":
    main()
