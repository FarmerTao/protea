"""H7 real MPNN soft-bias backend; inherited generator/evaluator are frozen."""
import ast
import json
import re
from pathlib import Path
from benchmarks.antibody_panel.panel_backend import MODEL_PY, MPNN_WEIGHTS, AA, run_exact, sha
from benchmarks.antibody_panel_h5.backend_h5 import PanelBackendH5
from benchmarks.agent_bias_trigger.bias import make_matrix
class LocalBiasBackend(PanelBackendH5):
    async def design_sequence(self, call_id: str, *, backbone_id: str,
                              temperature: float, seed: int, positions: list, strength: float):
        if temperature not in {.1, .2, .3}:
            raise ValueError("Unregistered MPNN temperature")
        backbone = self.artifacts[backbone_id]
        input_root = Path(backbone["mpnn_input_path"])
        prep = json.loads((input_root / "input.json").read_text())
        folder = self.folder(call_id)
        folder.mkdir(parents=True, exist_ok=False)
        bias = make_matrix(positions, prep, temperature, strength)
        bias_path = folder / 'bias.json'
        bias_path.write_text(json.dumps(bias))
        receipt_path = folder / 'sampler-receipt.json'
        cmd = ['env', 'PROTEA_BIAS_SAMPLER_RECEIPT='+str(receipt_path), MODEL_PY, Path('/data/tyy/protea-structure-factorial-h12b-20261007/runtime-science-v1/benchmarks/agent_bias_trigger/mpnn_worker.py'), "--pdb_path", prep["pdb_path"],
               "--pdb_path_chains", " ".join(prep["designed_chains"]),
               "--fixed_positions_jsonl", input_root / "fixed.json",
               "--out_folder", folder / "mpnn", "--num_seq_per_target", "1",
               "--sampling_temp", str(temperature), "--seed", str(seed),
               "--path_to_model_weights", MPNN_WEIGHTS,
               "--model_name", "solublempnn_v_48_020", "--bias_by_res_jsonl", bias_path, "--save_probs", "1"]
        await run_exact(cmd, folder, "mpnn", self.gpu_uuid, timeout=600)
        import numpy as np
        probabilities = folder / 'mpnn/probs/complex.npz'
        native = np.load(probabilities)
        order_actual = native['chain_order'][0].tolist()
        expected = np.concatenate([np.asarray(bias['complex'][c], dtype=np.float32) for c in order_actual])
        receipt = json.loads(receipt_path.read_text())
        actual = np.asarray(receipt['actual_bias'][0], dtype=np.float32)
        if actual.shape != expected.shape or not np.allclose(actual, expected, rtol=0, atol=1e-7):
            raise ValueError('Actual sampled bias differs from Agent proposal')
        if not receipt['probs_finite'] or not np.isfinite(native['probs']).all():
            raise ValueError('Invalid actual probabilities')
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
        # A no-change sample is a real spent local trial, not retried.
        allowed = {tuple(x) for x in prep.get("local_edit_positions", [])}
        if not allowed or any(tuple(x) not in allowed for x in changes):
            raise ValueError("Local child changed a locked parent residue")
        design = folder / "design.json"
        design.write_text(json.dumps({"sequences": sequences, "cdr_changes": changes,
                                      "backbone_id": backbone_id,
                                      "temperature": temperature, "seed": seed, "positions": positions, "strength": strength, "bias_sha256": sha(bias_path)}, indent=2))
        out = {"status": "completed", "call_id": call_id,
               "sequences": sequences, "design_path": str(design),
               "design_sha256": sha(design), "fasta_path": str(fasta),
               "fasta_sha256": sha(fasta), "backbone_id": backbone_id,
               "temperature": temperature, "seed": seed,
               "mpnn_input_path": str(input_root), "cdr_changes": changes,
               "positions": positions, "strength": strength,
               "bias_path": str(bias_path), "bias_sha256": sha(bias_path),
               "sampler_receipt_path": str(receipt_path), "sampler_receipt_sha256": sha(receipt_path),
               "probabilities_path": str(probabilities), "probabilities_sha256": sha(probabilities)}
        self.artifacts[call_id] = out
        return out

