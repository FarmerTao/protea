"""Create role-specific antigen--binder structural views of frozen H only.

The views point to the same five scored cases.  They add no experimental
outcomes; their purpose is to keep Fab heavy--light matches from masking the
antigen interface in Foldseek retrieval.
"""

import copy
import hashlib
import json
from pathlib import Path

import gemmi

from protein_memory.remote import RemoteMemoryStore


ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
SOURCE = Path("/data/tyy/protea-antibody-panel-20261003")
FROZEN = ROOT / "history-freeze-v1/manifest.json"
INDEX = ROOT / "H-index-v1/index.json"
EXPECTED = "b9400b24afa0fcab80bd731e31cafad98557fbeebd11dff2ab25e7f92639c507"
OUTPUT = ROOT / "H-interface-index-v2"
STORE = RemoteMemoryStore(
    base_url="http://127.0.0.1:18827",
    scope="antibody-panel-H-interface-v2", app_id="protein-design",
    agent_id="antibody-panel-interface-import-v2-20261004", timeout=240,
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pair_view(structure_path: Path, chain_a: str, chain_b: str, destination: Path):
    structure = gemmi.read_structure(str(structure_path))
    if {chain_a, chain_b} - {chain.name for chain in structure[0]}:
        raise ValueError("Missing requested pair chain")
    pair = copy.deepcopy(structure)
    # Gemmi chain proxies are invalidated by remove_chain; snapshot names first.
    for name in [chain.name for chain in pair[0] if chain.name not in {chain_a, chain_b}]:
        pair[0].remove_chain(name)
    if {chain.name for chain in pair[0]} != {chain_a, chain_b}:
        raise ValueError("Pair extraction changed chain identity")
    destination.write_text(pair.make_mmcif_document().as_string())
    reread = gemmi.read_structure(str(destination))
    if {chain.name for chain in reread[0]} != {chain_a, chain_b}:
        raise ValueError("Pair view readback differs")
    return sha(destination)


def main():
    if sha(FROZEN) != EXPECTED:
        raise ValueError("Frozen H changed")
    frozen = json.loads(FROZEN.read_text())
    parent_index = json.loads(INDEX.read_text())
    canonical_ids = {x["target"]: x["record_id"] for x in parent_index["records"]}
    OUTPUT.mkdir(exist_ok=False)
    receipts = []
    for case in frozen["records"]:
        target = case["target"]
        annotation = json.loads(Path(case["files"]["source_annotation"]["path"]).read_text())
        prepared = json.loads(Path(case["files"]["mpnn_input"]["path"]).read_text())
        result = json.loads(Path(case["files"]["refold_result"]["path"]).read_text())
        source_path = ROOT / "cropped-source-v3" / target / (annotation["pdb"] + ".cif")
        case_path = Path(result["structure_path"])
        if sha(case_path) != result["structure_sha256"]:
            raise ValueError("Frozen predicted complex changed")
        output_by_source_label = {
            source_label: output_chain
            for output_chain, source_label in prepared.get("source_chain_map", {
                chain: chain for chain in prepared["sequences"]
            }).items()
        }
        source_antigens = [chain["auth_id"] for chain in annotation["chains"]
                           if chain["auth_id"] not in annotation["antibody_mapping"]]
        source_binders = list(annotation["antibody_mapping"])
        target_dir = OUTPUT / target
        target_dir.mkdir()
        for source_antigen in source_antigens:
            antigen_label = next(x["label_ids"][0] for x in annotation["chains"]
                                 if x["auth_id"] == source_antigen)
            target_antigen = output_by_source_label[antigen_label]
            for source_binder in source_binders:
                binder_label = next(x["label_ids"][0] for x in annotation["chains"]
                                    if x["auth_id"] == source_binder)
                target_binder = output_by_source_label[binder_label]
                if target_binder not in prepared["roles"]:
                    raise ValueError("Target binder role missing")
                pair_id = f"{source_antigen}-{source_binder}"
                query_path = target_dir / ("query-" + pair_id + ".cif")
                record_path = target_dir / ("case-" + pair_id + ".cif")
                query_sha = pair_view(source_path, source_antigen, source_binder, query_path)
                case_sha = pair_view(case_path, target_antigen, target_binder, record_path)
                record = STORE.remember(
                    "Representation-only antigen-binder interface view of frozen case "
                    + canonical_ids[target],
                    target=target,
                    conditions={"source_pdb": annotation["pdb"], "protocol": "antibody-panel-v1"},
                    structure_path=str(record_path),
                    metadata={"canonical_case_id": canonical_ids[target],
                              "history_manifest_sha256": EXPECTED,
                              "roles": {target_antigen: "antigen", target_binder: "binder"},
                              "scientific": False},
                )
                row = {"target": target, "pair": pair_id,
                       "canonical_case_id": canonical_ids[target],
                       "auxiliary_record_id": record["id"],
                       "query_structure": str(query_path), "query_sha256": query_sha,
                       "case_structure": str(record_path), "case_sha256": case_sha,
                       "query_roles": {source_antigen: "antigen", source_binder: "binder"},
                       "case_roles": {target_antigen: "antigen", target_binder: "binder"}}
                receipts.append(row)
                print(json.dumps({"target": target, "pair": pair_id,
                                  "auxiliary_record_id": record["id"]}), flush=True)
    (OUTPUT / "index.json").write_text(json.dumps({
        "history_manifest_sha256": EXPECTED, "scientific": False,
        "new_outcomes": 0, "interfaces": receipts,
    }, indent=2))


if __name__ == "__main__":
    main()
