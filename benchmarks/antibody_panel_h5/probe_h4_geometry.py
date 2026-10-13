"""Read-only structural proxy probe on one previously completed H4 artifact."""
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("antigen_fidelity", "/tmp/protea_h5_antigen_fidelity.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
root = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
source_root = Path("/data/tyy/protea-antibody-panel-20261003")
target = "EGFR"
mapping = json.loads((root / "mpnn-cropped-v1" / target / "input.json").read_text())
annotation = json.loads((source_root / "annotation-v3" / target / "mapping.json").read_text())
source = source_root / "sources" / annotation["pdb"] / (annotation["pdb"] + ".cif")
run = root / "science-H4-v1/runs/antibody-panel-H4-v1-EGFR-diffusion_cdr_generation-s102-full_laya_dream"
folder = next((run / "tools/tool-artifacts").glob("*/metrics.json")).parent
result = json.loads((folder / "evaluation/result.json").read_text())
value = module.from_structure_files(source, Path(result["structure_path"]), mapping, mapping["roles"])
old = json.loads((folder / "metrics.json").read_text())
print(json.dumps({"proxy": value, "old_fixed_ca_rmsd": old["fixed_ca_rmsd_by_chain"]}, sort_keys=True))
