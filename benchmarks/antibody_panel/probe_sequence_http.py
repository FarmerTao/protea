"""One isolated native ESM sequence retrieval fixture; no design or scoring."""
from pathlib import Path
import datetime
import hashlib
import json
import sqlite3

from protein_memory.protein import ESMEmbedder
from protein_memory.remote import RemoteMemoryStore

ROOT = Path.home() / ".opendde_harness/protea/antibody-panel-20261004"
HOST = ROOT / "context-memory-v7c"
OUT = HOST / "sequence-preflight"
OUT.mkdir(exist_ok=False)
SOURCE = Path("/data/tyy/protea-antibody-panel-20261003/mpnn-witness-v2/PDL1/input.json")
manifest = json.loads(SOURCE.read_text())
sequence = manifest["sequences"]["A"]
MODEL = Path("/data/tyy/cache/models--facebook--esm2_t12_35M_UR50D/snapshots/6fbf070e65b0b7291e7bbcd451118c216cff79d8")
embedder = ESMEmbedder(str(MODEL), model_id=MODEL.name, device="cpu")
embedding = embedder.encode(sequence)
store = RemoteMemoryStore(base_url="http://127.0.0.1:18826",
                          scope="sequence-engineering", app_id="protein-design-engineering",
                          agent_id="context-sequence-engineering-20261004", timeout=180)
record = store.remember(
    "Synthetic sequence retrieval fixture: public 5JDS VHH variable region.",
    target="PDL1", conditions={"engineering_fixture": True},
    sequence=sequence, embedding=embedding, embedding_model=embedder.model_id,
    metadata={"scientific": False},
)
(OUT / "record.json").write_text(json.dumps(record, indent=2))
hits = store.recall(mode="sequence", target="PDL1", conditions={"engineering_fixture": True},
                    sequence=sequence, embedding=embedding,
                    embedding_model=embedder.model_id, top_k=1)
(OUT / "hits.json").write_text(json.dumps(hits, indent=2))
assert len(hits) == 1 and hits[0]["id"] == record["id"]
with sqlite3.connect(HOST / "memory/protein/evidence.sqlite3") as db:
    row = db.execute("SELECT scope,payload FROM memories WHERE id=?", (record["id"],)).fetchone()
assert row and json.loads(row[1])["sequence"] == sequence
assert hits[0]["metric"] == "cosine"
summary = {
    "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "scientific": False, "actual_scope": row[0],
    "model_id": embedder.model_id, "sequence_len": len(sequence),
    "dimension": len(embedding),
    "embedding_sha256": hashlib.sha256(json.dumps(embedding).encode()).hexdigest(),
    "record_id": record["id"], "retrieved_id": hits[0]["id"],
    "score": hits[0]["score"], "new_design_calls": 0,
}
(OUT / "summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary), flush=True)
