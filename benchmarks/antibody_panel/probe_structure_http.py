"""One isolated native structural-retrieval fixture; no design or scoring."""
from pathlib import Path
import datetime
import hashlib
import json
import sqlite3

from protein_memory.remote import RemoteMemoryStore

ROOT = Path.home() / ".opendde_harness/protea/antibody-panel-20261004"
HOST = ROOT / "context-memory-v7c"
OUT = HOST / "structure-preflight"
OUT.mkdir(exist_ok=False)
PATH = ROOT / "cropped-source-v3/PDL1/5JDS.cif"
IDENTITY = "context-structure-engineering-20261004"
store = RemoteMemoryStore(
    base_url="http://127.0.0.1:18826",
    scope="structure-engineering",
    app_id="protein-design-engineering",
    agent_id=IDENTITY,
    timeout=180,
)
record = store.remember(
    "Synthetic retrieval fixture: public 5JDS antigen-VHH interface.",
    target="PDL1",
    conditions={"engineering_fixture": True},
    structure_path=str(PATH),
    metadata={"scientific": False},
)
(OUT / "record.json").write_text(json.dumps(record, indent=2))
hits = store.recall(
    mode="structure",
    target="PDL1",
    structure_path=str(PATH),
    conditions={"engineering_fixture": True},
    top_k=1,
)
(OUT / "hits.json").write_text(json.dumps(hits, indent=2))
assert len(hits) == 1 and hits[0]["id"] == record["id"]
with sqlite3.connect(HOST / "memory/protein/evidence.sqlite3") as db:
    row = db.execute("SELECT scope,payload FROM memories WHERE id=?", (record["id"],)).fetchone()
assert row is not None
assert json.loads(row[1])["structure"]["sha256"] == hashlib.sha256(PATH.read_bytes()).hexdigest()
result = {
    "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "scientific": False,
    "actual_scope": row[0],
    "record_id": record["id"],
    "retrieved_id": hits[0]["id"],
    "score": hits[0]["score"],
    "metric": hits[0]["metric"],
    "chain_roles_verified": hits[0]["chain_roles_verified"],
    "structure_sha256": hashlib.sha256(PATH.read_bytes()).hexdigest(),
    "new_design_calls": 0,
}
(OUT / "summary.json").write_text(json.dumps(result, indent=2))
print(json.dumps(result), flush=True)
