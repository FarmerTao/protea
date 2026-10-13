"""Index five frozen, scored cases once for both matched memory arms.

The native sequence embedding and Foldseek interface are extra representations
of exactly the same records that the strong text arm can retrieve.
"""

import hashlib
import json
from pathlib import Path

from protein_memory.protein import ESMEmbedder
from protein_memory.remote import RemoteMemoryStore


ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
MANIFEST = ROOT / "history-freeze-v1/manifest.json"
EXPECTED_SHA = "b9400b24afa0fcab80bd731e31cafad98557fbeebd11dff2ab25e7f92639c507"
MODEL = Path(
    "/data/tyy/cache/models--facebook--esm2_t12_35M_UR50D/"
    "snapshots/6fbf070e65b0b7291e7bbcd451118c216cff79d8"
)
OUTPUT = ROOT / "H-index-v1"
STORE = RemoteMemoryStore(
    base_url="http://127.0.0.1:18827",
    scope="antibody-panel-H-v1",
    app_id="protein-design",
    agent_id="antibody-panel-history-import-20261004",
    timeout=240,
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if digest(MANIFEST) != EXPECTED_SHA:
        raise ValueError("History manifest changed")
    frozen = json.loads(MANIFEST.read_text())
    if len(frozen["records"]) != 5 or len({x["target"] for x in frozen["records"]}) != 5:
        raise ValueError("Expected five distinct frozen targets")
    OUTPUT.mkdir(exist_ok=False)
    embedder = ESMEmbedder(str(MODEL), model_id=MODEL.name, device="cpu")
    indexed = []
    for row in frozen["records"]:
        target = row["target"]
        for name, file_record in row["files"].items():
            path = Path(file_record["path"])
            if not path.is_file() or digest(path) != file_record["sha256"]:
                raise ValueError(f"Frozen {target} {name} changed")
        prepared = json.loads(Path(row["files"]["mpnn_input"]["path"]).read_text())
        result = json.loads(Path(row["files"]["refold_result"]["path"]).read_text())
        annotation = json.loads(Path(row["files"]["source_annotation"]["path"]).read_text())
        heavy = [chain for chain, role in prepared["roles"].items() if role == "H"]
        if len(heavy) != 1:
            raise ValueError(f"Ambiguous heavy chain {target}")
        sequence = result["sequences"][heavy[0]]
        embedding = embedder.encode(sequence)
        structure = Path(result["structure_path"])
        if digest(structure) != result["structure_sha256"]:
            raise ValueError(f"Predicted structure changed {target}")
        metrics = row["metrics"]
        conditions = {"source_pdb": annotation["pdb"], "protocol": "antibody-panel-v1"}
        content = json.dumps({
            "target": target,
            "source_pdb": annotation["pdb"],
            "operation": "constrained_CDR_generation_plus_MPNN_plus_independent_refold",
            "generator_seed": row["generator_seed"],
            "MPNN_seed": row["mpnn_seed"],
            "refold_seed": row["refold_seed"],
            "result_sequences": result["sequences"],
            "antigen_binder_pair_iptm_mean": metrics["antigen_binder_pair_iptm_mean"],
            "binder_plddt_0_100": metrics["binder_plddt_0_100"],
            "has_clash": metrics["has_clash"],
            "fixed_ca_rmsd_by_chain": metrics["fixed_ca_rmsd_by_chain"],
            "status": row["status"],
            "limitation": "One predicted engineering sample, not measured affinity or causal benefit",
        }, sort_keys=True)
        record = STORE.remember(
            content,
            target=target,
            conditions=conditions,
            sequence=sequence,
            embedding=embedding,
            embedding_model=embedder.model_id,
            structure_path=str(structure),
            metadata={"history_manifest_sha256": EXPECTED_SHA, "scientific": False},
        )
        record_id = record["id"]
        if not record_id:
            raise ValueError("History record missing ID")
        item = {"target": target, "record_id": record_id, "conditions": conditions,
                "heavy_sequence_sha256": hashlib.sha256(sequence.encode()).hexdigest(),
                "structure_sha256": digest(structure), "model_id": embedder.model_id,
                "embedding_dimensions": len(embedding), "content_sha256": hashlib.sha256(content.encode()).hexdigest()}
        indexed.append(item)
        (OUTPUT / f"{target}.json").write_text(json.dumps(item, indent=2))
        print(json.dumps({"target": target, "record_id": record_id}), flush=True)
    (OUTPUT / "index.json").write_text(json.dumps({"manifest_sha256": EXPECTED_SHA, "records": indexed}, indent=2))


if __name__ == "__main__":
    main()
