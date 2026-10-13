"""Real CDR edit and BoltzGen→MPNN→sequence-only complex evaluation tools.

The two paradigms share the same evaluator and target source.  A generator
constraint is not called a parent; sequence edits do consume an actual parent.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path

import gemmi

from benchmarks.antibody_panel.complex_metrics import evaluate
from benchmarks.antibody_panel.complex_refold import ComplexRefold
from benchmarks.antibody_panel.prepare_mpnn_cropped import prepare
from benchmarks.antibody_panel.scoring import _quality


SOURCE = Path("/data/tyy/protea-antibody-panel-20261003")
ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
OLD = Path("/data/tyy/protea-diffusion-loop-20261003")
MODEL_PY = Path("/home/zhangjx/anaconda3/envs/boltzgen/bin/python")
MODEL_WORKER = Path("/data/tyy/dev/protein_memory/benchmarks/diffusion_loop/model_worker.py")
MPNN_WORKER = Path("/data/tyy/dev/protein_memory/benchmarks/diffusion_loop/mpnn_compat_worker.py")
MPNN_WEIGHTS = Path("/data/tyy/opendde-harness-v1-assets/weights/soluble_mpnn")
AA = set("ACDEFGHIKLMNPQRSTVWY")


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


async def run_exact(command: list[str | Path], folder: Path, name: str,
                    gpu_uuid: str, timeout: int = 1200):
    folder.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=gpu_uuid, WANDB_MODE="disabled",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    env["PATH"] = str(MODEL_PY.parent) + ":" + env.get("PATH", "")
    started = time.time()
    process = None
    status = "failed"
    try:
        with (folder / f"{name}.log").open("wb") as log:
            process = await asyncio.create_subprocess_exec(
                *map(str, command), stdout=log, stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            code = await asyncio.wait_for(process.wait(), timeout=timeout)
        if code != 0:
            raise RuntimeError(f"{name} exited {code}")
        status = "completed"
    except BaseException:
        if process and process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 10)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
        raise
    finally:
        (folder / f"{name}-execution.json").write_text(json.dumps({
            "argv": list(map(str, command)), "status": status,
            "exit_code": process.returncode if process else None,
            "started_at": started, "finished_at": time.time(),
            "gpu_uuid": gpu_uuid,
        }, indent=2))


class PanelBackend:
    def __init__(self, *, target: str, output: Path, gpu_uuid: str):
        self.target = target
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=True)
        self.gpu_uuid = gpu_uuid
        self.annotation = json.loads((SOURCE / "annotation-v3" / target / "mapping.json").read_text())
        self.pdb = self.annotation["pdb"]
        self.source_path = SOURCE / "sources" / self.pdb / (self.pdb + ".cif")
        self.cropped_path = ROOT / "cropped-source-v3" / target / (self.pdb + ".cif")
        self.generator_config = ROOT / "configure-cropped-v1" / target / "configured/config/design.yaml"
        self.history_prep = json.loads((ROOT / "mpnn-cropped-v1" / target / "input.json").read_text())
        self.refold_config = json.loads((OLD / "frozen-v6/backend.json").read_text())["opendde_refold"]
        self.artifacts = {}
        if sha(self.source_path) != self.annotation["source_sha256"]:
            raise ValueError("Source complex changed")
        if not self.cropped_path.is_file() or not self.generator_config.is_file():
            raise ValueError("Target-specific cropped source and CLI config required")
        self.original_sequences = self._original_sequences()
        self.binder_chains = set(self.history_prep["roles"])
        self.cdr_positions = {
            name: {row["index"] for row in self.history_prep["mapping"][name] if row["redesign"]}
            for name in self.binder_chains
        }

    def _original_sequences(self):
        source = gemmi.read_structure(str(self.source_path))
        residues = {(r.subchain, r.label_seq): r for chain in source[0] for r in chain
                    if r.label_seq is not None and r.find_atom("CA", "*") is not None}
        maps = self.history_prep.get("source_chain_map", {
            chain: chain for chain in self.history_prep["sequences"]
        })
        sequences = {}
        for chain, rows in self.history_prep["mapping"].items():
            source_chain = maps[chain]
            sequence = "".join(
                gemmi.find_tabulated_residue(residues[(source_chain, row["source_label_position"])].name).one_letter_code
                for row in rows
            )
            if not sequence or set(sequence) - AA:
                raise ValueError("Noncanonical original target sequence")
            sequences[chain] = sequence
        return sequences

    def folder(self, call_id: str):
        return self.output / "tool-artifacts" / hashlib.sha256(call_id.encode()).hexdigest()[:20]

    async def generate_backbone(self, call_id: str, *, steps: int, seed: int):
        if steps not in {350, 500}:
            raise ValueError("Unregistered BoltzGen sampling steps")
        folder = self.folder(call_id)
        folder.mkdir(parents=True, exist_ok=False)
        original = self.generator_config.read_text()
        cfg, count_output = re.subn(r"(?m)^output: .*?$", "output: " + str(folder / "generated"), original)
        cfg, count_steps = re.subn(r"(?m)^sampling_steps: [0-9]+$", f"sampling_steps: {steps}", cfg)
        if count_output != 1 or count_steps != 1:
            raise ValueError("Registered BoltzGen configuration shape changed")
        config = folder / "design.yaml"
        config.write_text(cfg)
        await run_exact([MODEL_PY, MODEL_WORKER, "generate", config, str(seed)],
                        folder, "generate", self.gpu_uuid, timeout=1200)
        structures = list((folder / "generated").glob("*.cif"))
        if len(structures) != 1:
            raise ValueError("Expected one real generated complex")
        prepared = prepare(self.target, generated_path=structures[0],
                           output_dir=folder / "mpnn-input")
        prep = json.loads((folder / "mpnn-input/input.json").read_text())
        out = {"status": "completed", "call_id": call_id,
               "structure_path": str(structures[0]), "structure_sha256": sha(structures[0]),
               "config_path": str(config), "config_sha256": sha(config),
               "condition_source_sha256": sha(self.cropped_path),
               "parameters": {"sampling_steps": steps, "seed": seed},
               "prepared": prepared, "mpnn_input_path": str(folder / "mpnn-input"),
               "designed_chains": prep["designed_chains"]}
        self.artifacts[call_id] = out
        return out

    async def design_sequence(self, call_id: str, *, backbone_id: str,
                              temperature: float, seed: int):
        if temperature not in {.1, .2, .3}:
            raise ValueError("Unregistered MPNN temperature")
        backbone = self.artifacts[backbone_id]
        input_root = Path(backbone["mpnn_input_path"])
        prep = json.loads((input_root / "input.json").read_text())
        folder = self.folder(call_id)
        folder.mkdir(parents=True, exist_ok=False)
        cmd = [MODEL_PY, MPNN_WORKER, "--pdb_path", prep["pdb_path"],
               "--pdb_path_chains", " ".join(prep["designed_chains"]),
               "--fixed_positions_jsonl", input_root / "fixed.json",
               "--out_folder", folder / "mpnn", "--num_seq_per_target", "1",
               "--sampling_temp", str(temperature), "--seed", str(seed),
               "--path_to_model_weights", MPNN_WEIGHTS,
               "--model_name", "solublempnn_v_48_020"]
        await run_exact(cmd, folder, "mpnn", self.gpu_uuid, timeout=600)
        fasta = folder / "mpnn/seqs/complex.fa"
        lines = fasta.read_text().splitlines()
        if len(lines) != 4 or not lines[0].startswith(">") or not lines[2].startswith(">"):
            raise ValueError("Ambiguous native MPNN sample count")
        match = re.search(r"designed_chains=(\[[^]]*\])", lines[0])
        if not match:
            raise ValueError("Missing native designed-chain order")
        order = ast.literal_eval(match[1])
        parts = lines[3].split("/")
        if sorted(order) != prep["designed_chains"] or len(parts) != len(order):
            raise ValueError("MPNN designed-chain labels differ")
        sequences = dict(prep["sequences"])
        changes = []
        for chain, sequence in zip(order, parts):
            if len(sequence) != len(sequences[chain]) or set(sequence) - AA:
                raise ValueError("Invalid MPNN sequence")
            for item in prep["mapping"][chain]:
                i = item["index"] - 1
                if sequence[i] != sequences[chain][i]:
                    if not item["redesign"]:
                        raise ValueError("MPNN modified fixed framework")
                    changes.append((chain, i + 1))
            sequences[chain] = sequence
        if not changes:
            raise ValueError("No CDR sequence redesign")
        design = folder / "design.json"
        design.write_text(json.dumps({"sequences": sequences, "cdr_changes": changes,
                                      "backbone_id": backbone_id,
                                      "temperature": temperature, "seed": seed}, indent=2))
        out = {"status": "completed", "call_id": call_id,
               "sequences": sequences, "design_path": str(design),
               "design_sha256": sha(design), "fasta_path": str(fasta),
               "fasta_sha256": sha(fasta), "backbone_id": backbone_id,
               "temperature": temperature, "seed": seed,
               "mpnn_input_path": str(input_root), "cdr_changes": changes}
        self.artifacts[call_id] = out
        return out

    async def evaluate_sequence(self, call_id: str, sequences: dict,
                                *, seed: int, design_path: Path,
                                mapping_input: Path):
        folder = self.folder(call_id)
        folder.mkdir(parents=True, exist_ok=True)
        if (folder / "evaluation").exists() or (folder / "metrics.json").exists():
            raise RuntimeError("Existing evaluation must not be restarted")
        input_root = folder / "mapping-input"
        input_root.mkdir()
        shutil.copy2(mapping_input, input_root / "input.json")
        predictor = ComplexRefold(self.refold_config, self.gpu_uuid)
        result = await predictor.predict(sequences, seed, folder / "evaluation")
        metrics = evaluate(SOURCE, self.target, source_root=SOURCE,
                           mpnn_dir=input_root, refold_dir=folder)
        quality, reason = _quality(metrics)
        metrics_path = folder / "metrics.json"
        metrics_path.write_text(json.dumps(metrics, indent=2))
        out = {"status": "completed", "call_id": call_id,
               "score": metrics["antigen_binder_pair_iptm_mean"],
               "quality_pass": quality, "quality_reason": reason,
               "metrics_path": str(metrics_path), "metrics_sha256": sha(metrics_path),
               "structure_path": result["structure_path"],
               "structure_sha256": result["structure_sha256"],
               "evaluation_request": str(folder / "evaluation/sequence-only.json"),
               "evaluation_request_sha256": sha(folder / "evaluation/sequence-only.json"),
               "design_path": str(design_path), "design_sha256": sha(design_path),
               "sequences": sequences, "seed": seed}
        self.artifacts[call_id] = out
        return out

    async def refold_sequence(self, call_id: str, *, design_id: str, seed: int):
        design = self.artifacts[design_id]
        return await self.evaluate_sequence(
            call_id, design["sequences"], seed=seed,
            design_path=Path(design["design_path"]),
            mapping_input=Path(design["mpnn_input_path"]) / "input.json",
        )

    async def edit_and_refold(self, call_id: str, *, parent_id: str,
                              parent_sequences: dict, chain: str,
                              position: int, amino_acid: str, seed: int):
        if chain not in self.binder_chains or position not in self.cdr_positions[chain]:
            raise ValueError("Edit must be within annotated binder CDR")
        if amino_acid not in AA or len(amino_acid) != 1:
            raise ValueError("Canonical target amino acid required")
        if parent_sequences[chain][position - 1] == amino_acid:
            raise ValueError("No-op edit spends a failed slot")
        sequences = dict(parent_sequences)
        old = sequences[chain][position - 1]
        sequences[chain] = sequences[chain][:position - 1] + amino_acid + sequences[chain][position:]
        if any(len(sequences[c]) != len(self.original_sequences[c]) for c in sequences):
            raise ValueError("Chain length changed")
        for name, sequence in sequences.items():
            for i, (actual, source) in enumerate(zip(sequence, self.original_sequences[name]), 1):
                if i not in self.cdr_positions.get(name, set()) and actual != source:
                    raise ValueError("Fixed source residue changed")
        folder = self.folder(call_id)
        folder.mkdir(parents=True, exist_ok=False)
        design = folder / "edit.json"
        design.write_text(json.dumps({"parent_id": parent_id,
                                      "edit": {"chain": chain, "position": position,
                                               "from": old, "to": amino_acid},
                                      "sequences": sequences, "seed": seed}, indent=2))
        return await self.evaluate_sequence(
            call_id, sequences, seed=seed, design_path=design,
            mapping_input=ROOT / "mpnn-cropped-v1" / self.target / "input.json",
        )
