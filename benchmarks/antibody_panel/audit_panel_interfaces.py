"""Check source-only antigen/binder queries against frozen interface views."""

import json
from pathlib import Path

from benchmarks.antibody_panel.interface_roles import matching_interfaces
from protein_memory.remote import RemoteMemoryStore

ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
INDEX = ROOT / "H-interface-index-v2/index.json"
OUTPUT = ROOT / "H-interface-index-v2/source-recall-audit.json"
STORE = RemoteMemoryStore(
    base_url="http://127.0.0.1:18827",
    scope="antibody-panel-H-interface-v2", app_id="protein-design",
    agent_id="antibody-panel-interface-import-v2-20261004", timeout=240,
)


def main():
    index = json.loads(INDEX.read_text())
    rows = []
    for item in index["interfaces"]:
        target = item["target"]
        pdb = {"PDL1": "5JDS", "HER2": "1N8Z", "EGFR": "1YY9",
               "IL7RA": "6P50", "TNF": "5M2I"}[target]
        hits = STORE.recall(
            mode="structure", target=target,
            conditions={"source_pdb": pdb, "protocol": "antibody-panel-v1"},
            structure_path=item["query_structure"], top_k=20,
        )
        accepted = matching_interfaces(
            hits, item["query_roles"], item["case_roles"]
        )
        rows.append({"target": target, "pair": item["pair"],
                     "expected_aux_id": item["auxiliary_record_id"],
                     "raw_ids": [h["id"] for h in hits],
                     "role_verified": accepted,
                     "expected_admitted": any(x["record_id"] == item["auxiliary_record_id"]
                                              for x in accepted)})
        print(json.dumps({k: rows[-1][k] for k in ("target", "pair", "expected_admitted")}), flush=True)
    summary = {"scientific": False, "pair_count": len(rows),
               "admitted_pairs": sum(x["expected_admitted"] for x in rows),
               "target_admitted": {target: any(x["expected_admitted"] for x in rows if x["target"] == target)
                                   for target in {x["target"] for x in rows}},
               "rows": rows}
    OUTPUT.write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: summary[k] for k in ("pair_count", "admitted_pairs", "target_admitted")}), flush=True)


if __name__ == "__main__":
    main()
