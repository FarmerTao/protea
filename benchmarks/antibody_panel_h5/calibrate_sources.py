"""Read-only source-complex self-calibration across the registered five targets."""
import json
import sys
from pathlib import Path

sys.path.insert(0, "/tmp")
from protea_h5_antigen_fidelity import anchored_interface_proxy, original_ca_arrays

root = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
source_root = Path("/data/tyy/protea-antibody-panel-20261003")
for target in ("PDL1", "HER2", "EGFR", "IL7RA", "TNF"):
    mapping = json.loads((root / "mpnn-cropped-v1" / target / "input.json").read_text())
    annotation = json.loads((source_root / "annotation-v3" / target / "mapping.json").read_text())
    source = source_root / "sources" / annotation["pdb"] / (annotation["pdb"] + ".cif")
    try:
        antigen, binder = original_ca_arrays(source, mapping, mapping["roles"])
        positive = anchored_interface_proxy(antigen, binder, antigen, binder)
        decoys = [anchored_interface_proxy(antigen, binder, antigen,
                                          binder + [offset, 0, 0])
                  for offset in (20, 30, 40)]
        print(json.dumps({"target": target, "status": "ok", "positive": positive,
                          "translation_decoys": decoys}, sort_keys=True))
    except Exception as exc:
        print(json.dumps({"target": target, "status": "failed", "error": type(exc).__name__,
                          "detail": str(exc)[:200]}, sort_keys=True))
