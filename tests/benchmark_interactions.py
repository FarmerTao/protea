"""Manual local PLIP agreement/latency benchmark; not an automated unit test.

uv run python tests/benchmark_interactions.py --history /path/search_history.json
Requires a pre-existing PLIP Docker image; runs offline, no project dependencies
installed. Residue-pair precision/recall mean agreement with PLIP, NOT scientific
accuracy. Conversion keeps standard protein heavy atoms and rounds to PDB 0.001A;
both tools receive that same PDB. PLIP's default protonation is left enabled.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import biotite.structure as struc
from biotite.structure.io import pdb

from protein_memory.retrieval.interactions import AA3_TO_1, extract_interface_interactions
from protein_memory.retrieval.structure_io import read_protein_structure

CATEGORIES = {
    "salt_bridge": "salt_bridges",
    "hbond": "hydrogen_bonds",
    "pi_stacking": "pi_stacks",
    "cation_pi": "pi_cation_interactions",
    "hydrophobic": "hydrophobic_interactions",
}


def write_protein_pdb(source: Path, destination: Path):
    atoms = read_protein_structure(source)
    file = pdb.PDBFile()
    file.set_structure(atoms[struc.filter_heavy(atoms)])
    file.write(destination)


def plip_pairs(path: Path, category: str) -> set[str]:
    pairs = set()
    for hit in ET.parse(path).findall(f".//interactions/{CATEGORIES[category]}/*"):

        def label(suffix):
            aa = AA3_TO_1[hit.findtext(f"restype{suffix}")]
            return f"{hit.findtext(f'reschain{suffix}')}:{aa}{hit.findtext(f'resnr{suffix}')}"

        pairs.add(f"{label('_lig')}-{label('')}")
    return pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--image", default="docker.1panel.live/pharmai/plip:latest")
    parser.add_argument("--binder", default="D")
    parser.add_argument("--target", default="A")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    history = json.loads(args.history.read_text())
    cases = [history[0], min(history[1:], key=lambda x: x["objective"]), max(history[1:], key=lambda x: x["objective"])]
    results = []
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", args.image], text=True
    ).strip()
    with tempfile.TemporaryDirectory(prefix="protein-interactions-benchmark-") as tmp:
        for i, case in enumerate(cases):
            folder = Path(tmp) / str(i)
            folder.mkdir()
            pdb = folder / "input.pdb"
            write_protein_pdb(Path(case["structure_path"]), pdb)
            timings = []
            extract_interface_interactions(pdb, binder_chains=[args.binder], target_chains=[args.target])
            for _ in range(20):
                start = time.perf_counter()
                profile = extract_interface_interactions(pdb, binder_chains=[args.binder], target_chains=[args.target])
                timings.append((time.perf_counter() - start) * 1000)
            start = time.perf_counter()
            run = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--pull",
                    "never",
                    "--network",
                    "none",
                    "--cpus",
                    "2",
                    "--memory",
                    "2g",
                    "-v",
                    f"{folder}:/out",
                    "--entrypoint",
                    "/usr/bin/python3",
                    image_id,
                    "-m",
                    "plip.plipcmd",
                    "-f",
                    "/out/input.pdb",
                    "--inter",
                    args.binder,
                    "-o",
                    "/out",
                    "-x",
                    "--maxthreads",
                    "1",
                ],
                capture_output=True,
                text=True,
                timeout=90,
                check=True,
            )
            wall_ms = (time.perf_counter() - start) * 1000
            xml = folder / "input_report.xml"
            version = ET.parse(xml).getroot().findtext("plipversion")
            metrics = {}
            for kind in CATEGORIES:
                ours = {x["pair"] for x in profile["interactions"][kind]}
                reference = plip_pairs(xml, kind)
                common = ours & reference
                metrics[kind] = {
                    "ours": len(ours),
                    "plip": len(reference),
                    "common": len(common),
                    "precision": len(common) / len(ours) if ours else None,
                    "recall": len(common) / len(reference) if reference else None,
                    "ours_only": sorted(ours - reference),
                    "plip_only": sorted(reference - ours),
                }
            item = {
                "candidate": case["candidate_id"],
                "source": case["structure_path"],
                "plip_version": version,
                "ours_pdb_median_ms": statistics.median(timings),
                "plip_docker_wall_ms": wall_ms,
                "agreement": metrics,
                "plip_log": run.stderr + run.stdout,
            }
            results.append(item)
            print(case["candidate_id"], "ours", round(item["ours_pdb_median_ms"], 1), "ms; PLIP", round(wall_ms), "ms")
            for kind, values in metrics.items():
                print(kind, {k: values[k] for k in ("ours", "plip", "common", "precision", "recall")})
    args.output.write_text(
        json.dumps(
            {
                "image_id": image_id,
                "comparison": "unique residue-pair agreement, not ground-truth accuracy",
                "limitations": "3 predicted structures, one PLIP run each; default protonation may vary. Docker wall time includes startup. PDB conversion not timed.",
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    print("Report:", args.output)


if __name__ == "__main__":
    main()
