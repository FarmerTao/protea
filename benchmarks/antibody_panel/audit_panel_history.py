"""Audit real text, ESM2 and Foldseek recall of the same five frozen cases."""

import json
import sqlite3
from pathlib import Path

from benchmarks.antibody_panel.interface_roles import matching_interfaces
from protein_memory.protein import ESMEmbedder
from protein_memory.remote import RemoteMemoryStore

ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
INDEX = ROOT / "H-index-v1/index.json"
OUTPUT = ROOT / "H-index-v1/recall-audit.json"
MODEL = Path(
    "/data/tyy/cache/models--facebook--esm2_t12_35M_UR50D/"
    "snapshots/6fbf070e65b0b7291e7bbcd451118c216cff79d8"
)
STORE = RemoteMemoryStore(
    base_url="http://127.0.0.1:18827", scope="antibody-panel-H-v1",
    app_id="protein-design", agent_id="antibody-panel-history-import-20261004",
    timeout=240,
)


def main():
    index = json.loads(INDEX.read_text())
    frozen = json.loads((ROOT / "history-freeze-v1/manifest.json").read_text())
    sources = {row["target"]: row for row in frozen["records"]}
    embedder = ESMEmbedder(str(MODEL), model_id=MODEL.name, device="cpu")
    rows = []
    for item in index["records"]:
        target = item["target"]
        source = sources[target]
        prepared = json.loads(Path(source["files"]["mpnn_input"]["path"]).read_text())
        result = json.loads(Path(source["files"]["refold_result"]["path"]).read_text())
        annotation = json.loads(Path(source["files"]["source_annotation"]["path"]).read_text())
        heavy = next(chain for chain, role in prepared["roles"].items() if role == "H")
        sequence = result["sequences"][heavy]
        kwargs = {"target": target, "conditions": item["conditions"], "top_k": 5}
        text = STORE.recall(
            f"{target} {annotation['pdb']} CDR constrained generation MPNN independent refold",
            mode="text", **kwargs,
        )
        seq = STORE.recall(
            mode="sequence", sequence=sequence, embedding=embedder.encode(sequence),
            embedding_model=embedder.model_id, **kwargs,
        )
        structure = STORE.recall(
            mode="structure", structure_path=result["structure_path"], **kwargs,
        )
        binder = set(prepared["roles"])
        roles = {chain: "binder" if chain in binder else "antigen"
                 for chain in result["sequences"]}
        admitted = matching_interfaces(structure, roles, roles)
        record_id = item["record_id"]
        row = {
            "target": target, "record_id": record_id,
            "text_ids": [hit["id"] for hit in text],
            "sequence_ids": [hit["id"] for hit in seq],
            "structure_ids": [hit["id"] for hit in structure],
            "role_verified_ids": [hit["record_id"] for hit in admitted],
            "sequence_self_score": next((hit["score"] for hit in seq if hit["id"] == record_id), None),
            "structure_self_score": next((hit["score"] for hit in structure if hit["id"] == record_id), None),
        }
        rows.append(row)
        print(json.dumps(row), flush=True)
    result = {"scientific": False, "index_manifest_sha256": index["manifest_sha256"], "rows": rows,
              "all_text": all(row["record_id"] in row["text_ids"] for row in rows),
              "all_sequence": all(row["record_id"] in row["sequence_ids"] for row in rows),
              "all_structure_role_verified": all(row["record_id"] in row["role_verified_ids"] for row in rows)}
    with sqlite3.connect(ROOT / "context-memory-panel-v1/memory/protein/evidence.sqlite3") as db:
        result["db_record_count"] = db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    OUTPUT.write_text(json.dumps(result, indent=2))
    print(json.dumps({k: result[k] for k in ("all_text", "all_sequence", "all_structure_role_verified", "db_record_count")}), flush=True)


if __name__ == "__main__":
    main()
