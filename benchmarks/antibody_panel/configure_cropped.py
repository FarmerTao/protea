"""Run the existing BoltzGen antibody configuration on the audited source crop."""
from pathlib import Path
import json

from benchmarks.antibody_panel.configure_panel import configure


ORIGINAL = Path("/data/tyy/protea-antibody-panel-20261003")
ROOT = Path.home() / ".opendde_harness/protea/antibody-panel-20261004"


def main():
    source = ROOT / "cropped-source-v3"
    links = ROOT / "cropped-source-v3-by-pdb"
    output = ROOT / "configure-cropped-v1"
    if links.exists() or output.exists():
        raise FileExistsError("Never restart an existing configured design")
    links.mkdir()
    for target in ("PDL1", "HER2", "EGFR", "IL7RA", "TNF"):
        annotation = json.loads((ORIGINAL / "annotation-v3" / target / "mapping.json").read_text())
        pdb = annotation["pdb"]
        manifest = json.loads((source / target / "manifest.json").read_text())
        dest = source / target / (pdb + ".cif")
        if manifest["output"] != str(dest):
            raise ValueError("Crop manifest path differs")
        (links / pdb).mkdir()
        (links / pdb / (pdb + ".cif")).symlink_to(dest)
    configure(links, ORIGINAL / "annotation-v3",
              Path("/data/tyy/protea-diffusion-loop-20261003/frozen-v6/backend.json"),
              output)


if __name__ == "__main__":
    main()
