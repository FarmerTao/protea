"""CPU-only synthetic fixtures. Passing does not establish GPU/tool-chain use."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from artifact_validation import (
    ArtifactValidationError,
    kabsch_rmsd,
    manifest_digest,
    sha256_file,
    validate_refold,
    validate_refold_request,
    validate_sequence_artifact,
    validate_stage_artifact,
    verify_smoke_receipt,
)


class ArtifactFixtures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cpu-artifact-fixture-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        t = np.arange(100)
        self.coords = np.column_stack((np.cos(t * 0.6) * 4, np.sin(t * 0.6) * 4, t * 1.5))
        self.sequence = "A" * 100
        self.backbone = self.pdb("generated.pdb", self.coords, residue="GLY", bfactor=0)
        self.refold = self.pdb("refold.pdb", self.coords + [10, -7, 3], bfactor=90)
        self.fasta = self.write("selected.fasta", ">sample_1\n" + self.sequence + "\n")
        self.request = self.write("sequence-only.yaml", "version: 1\nsequences:\n  - protein:\n      id: A\n      sequence: " + self.sequence + "\n      msa: empty\n")
        self.fold_manifest = {
            "backbone": self.ref(self.backbone), "refold": self.ref(self.refold),
            "sequence": self.ref(self.fasta),
            "request": dict(self.ref(self.request), format="boltz2_sequence_yaml"),
            "input_artifacts": [dict(self.ref(self.fasta), role="sequence")],
            "confidence": {"quantity": "plddt", "source": "ca_b_iso", "native_scale": "0_100",
                           "artifact": self.ref(self.refold)},
        }

    def write(self, name, content):
        path = self.root / name
        path.write_text(content)
        return path

    def ref(self, path):
        return {"path": str(path), "sha256": sha256_file(path)}

    def pdb(self, name, coords, residue="ALA", bfactor=90, chain="A", missing_ca=None):
        rows = []
        for index, (x, y, z) in enumerate(coords, 1):
            atom = "N" if index == missing_ca else "CA"
            element = "N" if atom == "N" else "C"
            rows.append(f"ATOM  {index:5d} {atom:^4s} {residue:>3s} {chain}{index:4d}    {x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{bfactor:6.2f}          {element:>2s}\n")
        return self.write(name, "".join(rows) + "TER\nEND\n")

    def smoke(self):
        run_id = "cpu-fixture-only"
        outputs = {
            "generate_backbone": [dict(self.ref(self.backbone), role="backbone")],
            "design_sequence": [dict(self.ref(self.fasta), role="sequence")],
            "refold_sequence": [dict(self.ref(self.refold), role="refold")],
        }
        stages, frozen_stages, stage_refs = {}, {}, []
        for name in outputs:
            call_id = run_id + ":" + name
            checkpoint = self.write(name + ".checkpoint", "CPU fixture checkpoint: " + name)
            source = self.write(name + ".py", "# CPU fixture; no model computation\n")
            config = self.write(name + ".config.json", json.dumps({"fixture": True, "stage": name}))
            model = {"backend": "cpu_fixture", "name": name, "checkpoint": self.ref(checkpoint),
                     "source_files": [self.ref(source)]}
            if name == "generate_backbone":
                inputs = []
            elif name == "design_sequence":
                inputs = [dict(outputs["generate_backbone"][0], producer_call_id=run_id + ":generate_backbone")]
            else:
                inputs = [dict(outputs["design_sequence"][0], producer_call_id=run_id + ":design_sequence")]
            request = self.fold_manifest["request"] if name == "refold_sequence" else self.ref(self.write(name + ".request.json", json.dumps({"inputs": inputs})))
            stage = {"schema_version": 1, "run_id": run_id, "call_id": call_id, "stage": name,
                     "status": "completed", "model": model, "config": self.ref(config), "request": request,
                     "input_artifacts": inputs, "output_artifacts": outputs[name]}
            if name == "refold_sequence":
                stage["confidence"] = self.fold_manifest["confidence"]
            execution = {"run_id": run_id, "call_id": call_id, "stage": name, "status": "completed", "exit_code": 0,
                         "request_sha256": request["sha256"], "config_sha256": stage["config"]["sha256"],
                         "model_digest": manifest_digest(model), "input_artifacts": inputs, "output_artifacts": outputs[name],
                         "argv": ["fixture-only", request["path"]], "device": {"type": "cpu"}}
            execution_path = self.write(name + ".execution.json", json.dumps(execution))
            stage["execution"] = self.ref(execution_path)
            stage_path = self.write(name + ".manifest.json", json.dumps(stage))
            stages[name] = {"path": stage_path, "value": stage}
            stage_refs.append(self.ref(stage_path))
            frozen_stages[name] = {"model": model, "config": stage["config"]}
        expected = {"schema_version": 1, "run_id": run_id, "length": 100, "stages": frozen_stages,
                    "confidence": {key: value for key, value in self.fold_manifest["confidence"].items() if key != "artifact"}}
        receipt = {"schema_version": 1, "kind": "cpu_fixture_tool_chain", "status": "passed", "run_id": run_id,
                   "frozen_manifest_sha256": manifest_digest(expected), "stage_manifests": stage_refs}
        path = self.write("smoke.json", json.dumps(receipt))
        return path, expected, stages

    def change_stage(self, receipt_path, stages, name, change):
        entry = stages[name]
        change(entry["value"])
        entry["path"].write_text(json.dumps(entry["value"]))
        receipt = json.loads(receipt_path.read_text())
        receipt["stage_manifests"] = [self.ref(item["path"]) for item in stages.values()]
        receipt_path.write_text(json.dumps(receipt))

    def test_complete_monomer_and_cif_round_trip(self):
        result = validate_stage_artifact(self.refold, sha256_file(self.refold), self.sequence)
        self.assertEqual((result["length"], result["ca_count"], result["chain"]), (100, 100, "A"))
        import gemmi
        cif = self.root / "refold.cif"
        gemmi.read_structure(str(self.refold)).make_mmcif_document().write_file(str(cif))
        self.assertEqual(validate_stage_artifact(cif, sha256_file(cif))["sequence"], self.sequence)

    def test_tampered_structure_hash_rejected(self):
        digest = sha256_file(self.refold)
        self.refold.write_text(self.refold.read_text() + "REMARK changed\n")
        with self.assertRaisesRegex(ArtifactValidationError, "SHA-256 mismatch"):
            validate_stage_artifact(self.refold, digest)

    def test_missing_ca_and_wrong_length_rejected(self):
        for filename, coords, missing in (("missing.pdb", self.coords, 51), ("short.pdb", self.coords[:-1], None)):
            path = self.pdb(filename, coords, missing_ca=missing)
            with self.assertRaises(ArtifactValidationError):
                validate_stage_artifact(path, sha256_file(path))

    def test_multiple_chains_and_duplicate_ca_rejected(self):
        chain_b = self.pdb("chain-b.pdb", self.coords, chain="B").read_text()
        path = self.write("two.pdb", self.refold.read_text().replace("END\n", "") + chain_b)
        with self.assertRaisesRegex(ArtifactValidationError, "one non-water chain"):
            validate_stage_artifact(path, sha256_file(path))
        lines = self.refold.read_text().splitlines(True)
        path = self.write("duplicate.pdb", lines[0] + "".join(lines))
        with self.assertRaises(ArtifactValidationError):
            validate_stage_artifact(path, sha256_file(path))

    def test_coordinate_sequence_mismatch_rejected(self):
        with self.assertRaisesRegex(ArtifactValidationError, "Coordinate sequence"):
            validate_stage_artifact(self.refold, sha256_file(self.refold), "G" * 100)

    def test_fasta_ambiguity_requires_selection(self):
        path = self.write("mpnn.fa", ">native\n" + "G" * 100 + "\n>sample\n" + self.sequence)
        with self.assertRaisesRegex(ArtifactValidationError, "record_index"):
            validate_sequence_artifact(path, sha256_file(path))
        self.assertEqual(validate_sequence_artifact(path, sha256_file(path), record_index=1)["sequence"], self.sequence)

    def test_kabsch_rigid_motion_and_correct_denominator(self):
        points = np.array([[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]], dtype=float)
        rotation = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
        self.assertLess(kabsch_rmsd(points @ rotation + [20, -5, 9], points), 1e-12)
        # Uniform scale cannot be removed by rigid fitting; expected RMSD=sqrt(3).
        self.assertAlmostEqual(kabsch_rmsd(points * 2, points), np.sqrt(3), places=12)

    def test_kabsch_does_not_accept_reflections(self):
        points = np.array([[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]], dtype=float)
        mirror = points * [-1, 1, 1]
        self.assertAlmostEqual(kabsch_rmsd(mirror, points), 2.0, places=12)

    def test_degenerate_and_nonfinite_coordinates_rejected(self):
        with self.assertRaises(ArtifactValidationError):
            kabsch_rmsd(np.zeros((100, 3)), np.zeros((100, 3)))
        bad = self.coords.copy()
        bad[5, 0] = np.nan
        with self.assertRaises(ArtifactValidationError):
            kabsch_rmsd(bad, self.coords)

    def test_refold_recomputes_metrics(self):
        result = validate_refold(self.sequence, self.backbone, self.refold, self.fold_manifest)
        self.assertLess(result["ca_rmsd_angstrom"], 1e-5)
        self.assertEqual(result["plddt_mean_0_100"], 90.0)
        self.assertTrue(result["independent_input"]["template_input_absent"])

    def test_actual_refold_sequence_mismatch_rejected(self):
        wrong = self.pdb("wrong.pdb", self.coords, residue="GLY")
        self.fold_manifest["refold"] = self.ref(wrong)
        self.fold_manifest["confidence"]["artifact"] = self.ref(wrong)
        with self.assertRaisesRegex(ArtifactValidationError, "Actual refold coordinate sequence"):
            validate_refold(self.sequence, self.backbone, wrong, self.fold_manifest)

    def test_sequence_only_request_rejects_template_even_if_flag_false(self):
        self.request.write_text(self.request.read_text() + "templates: []\n")
        self.fold_manifest["request"].update(self.ref(self.request))
        self.fold_manifest["template_used"] = False
        with self.assertRaisesRegex(ArtifactValidationError, "templates/constraints"):
            validate_refold(self.sequence, self.backbone, self.refold, self.fold_manifest)

    def test_request_rejects_wrong_sequence_or_nonempty_msa(self):
        original = self.request.read_text()
        for content in (original.replace(self.sequence, "G" * 100), original.replace("msa: empty", "msa: other.a3m")):
            self.request.write_text(content)
            request = dict(self.ref(self.request), format="boltz2_sequence_yaml")
            with self.assertRaises(ArtifactValidationError):
                validate_refold_request(request, self.sequence)

    def test_opendde_sequence_request_requires_actual_disabled_options(self):
        options = self.write("fold-options.json", json.dumps({"use_templates": False, "enable_msa_search": False, "use_msa": False}))
        content = {"name": "fixture", "modelSeeds": [42], "sequences": [{"proteinChain": {
            "id": ["A"], "sequence": self.sequence, "count": 1}}], "covalent_bonds": []}
        path = self.write("opendde-request.json", json.dumps(content))
        request = dict(self.ref(path), format="opendde_sequence_json", options=self.ref(options))
        self.assertTrue(validate_refold_request(request, self.sequence)["template_input_absent"])
        options.write_text(json.dumps({"use_templates": True, "enable_msa_search": False, "use_msa": False}))
        request["options"] = self.ref(options)
        with self.assertRaisesRegex(ArtifactValidationError, "disable templates"):
            validate_refold_request(request, self.sequence)

    def test_native_confidence_json_requires_actual_source_field(self):
        path = self.write("native-confidence.json", json.dumps({"mean_plddt": 83.0, "confidence_score": 0.99}))
        self.fold_manifest["confidence"] = {"quantity": "plddt", "source": "native_json", "native_scale": "0_100",
                                            "key": "mean_plddt", "aggregation": "scalar", "artifact": self.ref(path)}
        self.assertEqual(validate_refold(self.sequence, self.backbone, self.refold, self.fold_manifest)["plddt_mean_0_100"], 83)
        self.fold_manifest["confidence"]["native_scale"] = "0_1"
        with self.assertRaisesRegex(ArtifactValidationError, "outside the declared scale"):
            validate_refold(self.sequence, self.backbone, self.refold, self.fold_manifest)

    def test_generation_backbone_cannot_be_model_input(self):
        self.fold_manifest["input_artifacts"].append(dict(self.ref(self.backbone), role="template"))
        with self.assertRaisesRegex(ArtifactValidationError, "only the selected sequence"):
            validate_refold(self.sequence, self.backbone, self.refold, self.fold_manifest)

    def test_explicit_npz_scale_and_json_scale(self):
        path = self.root / "plddt.npz"
        np.savez(path, plddt=np.full(100, 0.9))
        self.fold_manifest["confidence"] = {"quantity": "plddt", "source": "npz", "native_scale": "0_1",
                                            "key": "plddt", "artifact": self.ref(path)}
        result = validate_refold(self.sequence, self.backbone, self.refold, self.fold_manifest)
        self.assertAlmostEqual(result["plddt_mean_0_100"], 90)
        path = self.write("confidence.json", json.dumps({"complex_plddt": 0.82, "confidence_score": 0.97}))
        self.fold_manifest["confidence"] = {"quantity": "plddt", "source": "boltz_confidence_json", "native_scale": "0_1",
                                            "key": "complex_plddt", "artifact": self.ref(path)}
        self.assertAlmostEqual(validate_refold(self.sequence, self.backbone, self.refold, self.fold_manifest)["plddt_mean_0_100"], 82)

    def test_no_automatic_confidence_rescaling(self):
        path = self.pdb("low.pdb", self.coords, bfactor=0.8)
        self.fold_manifest["refold"] = self.ref(path)
        self.fold_manifest["confidence"]["artifact"] = self.ref(path)
        result = validate_refold(self.sequence, self.backbone, path, self.fold_manifest)
        self.assertAlmostEqual(result["plddt_mean_0_100"], 0.8, places=5)
        del self.fold_manifest["confidence"]["native_scale"]
        with self.assertRaisesRegex(ArtifactValidationError, "scale must be explicit"):
            validate_refold(self.sequence, self.backbone, path, self.fold_manifest)

    def test_confidence_wrong_range_shape_and_quantity_rejected(self):
        path = self.root / "bad-plddt.npz"
        for values in (np.full(100, 90), np.full(99, 0.9), np.full(100, np.nan)):
            np.savez(path, plddt=values)
            self.fold_manifest["confidence"] = {"quantity": "plddt", "source": "npz", "native_scale": "0_1",
                                                "key": "plddt", "artifact": self.ref(path)}
            with self.assertRaises(ArtifactValidationError):
                validate_refold(self.sequence, self.backbone, self.refold, self.fold_manifest)
        self.fold_manifest["confidence"]["quantity"] = "confidence_score"
        with self.assertRaisesRegex(ArtifactValidationError, "not pLDDT"):
            validate_refold(self.sequence, self.backbone, self.refold, self.fold_manifest)

    def test_full_cpu_receipt_explicitly_stays_fixture(self):
        receipt, expected, _ = self.smoke()
        result = verify_smoke_receipt(receipt, expected, require_real_gpu=False)
        self.assertEqual(result["kind"], "cpu_fixture_tool_chain")
        self.assertFalse(result["scientific_inference_performed_by_validator"])
        with self.assertRaisesRegex(ArtifactValidationError, "real_gpu_tool_chain"):
            verify_smoke_receipt(receipt, expected)

    def test_duplicate_stages_and_legacy_three_paths_rejected(self):
        receipt, expected, _ = self.smoke()
        value = json.loads(receipt.read_text())
        value["stage_manifests"] = [value["stage_manifests"][0]] * 3
        receipt.write_text(json.dumps(value))
        with self.assertRaisesRegex(ArtifactValidationError, "unique manifest"):
            verify_smoke_receipt(receipt, expected, require_real_gpu=False)
        receipt.write_text(json.dumps({"kind": "real_gpu_tool_chain", "status": "passed", "artifacts": [self.ref(self.backbone)] * 3}))
        with self.assertRaises(ArtifactValidationError):
            verify_smoke_receipt(receipt, expected)

    def test_frozen_source_and_checkpoint_tamper_rejected(self):
        receipt, expected, _ = self.smoke()
        model = expected["stages"]["design_sequence"]["model"]
        Path(model["source_files"][0]["path"]).write_text("# changed source\n")
        with self.assertRaisesRegex(ArtifactValidationError, "model source: disk"):
            verify_smoke_receipt(receipt, expected, require_real_gpu=False)

    def test_upstream_dependency_mismatch_rejected(self):
        receipt, expected, stages = self.smoke()
        def alter(stage):
            stage["input_artifacts"][0]["producer_call_id"] = "other-run:generate"
            execution = json.loads(Path(stage["execution"]["path"]).read_text())
            execution["input_artifacts"] = stage["input_artifacts"]
            Path(stage["execution"]["path"]).write_text(json.dumps(execution))
            stage["execution"] = self.ref(Path(stage["execution"]["path"]))
        self.change_stage(receipt, stages, "design_sequence", alter)
        with self.assertRaisesRegex(ArtifactValidationError, "Stage dependency"):
            verify_smoke_receipt(receipt, expected, require_real_gpu=False)

    def test_execution_request_and_confidence_contract_mismatch_rejected(self):
        receipt, expected, stages = self.smoke()
        self.change_stage(receipt, stages, "refold_sequence", lambda stage: stage["confidence"].update(native_scale="0_1"))
        with self.assertRaisesRegex(ArtifactValidationError, "frozen producer contract"):
            verify_smoke_receipt(receipt, expected, require_real_gpu=False)

    def test_different_frozen_manifest_rejected(self):
        receipt, expected, _ = self.smoke()
        changed = copy.deepcopy(expected)
        changed["run_id"] = "another-run"
        with self.assertRaisesRegex(ArtifactValidationError, "independently frozen manifest"):
            verify_smoke_receipt(receipt, changed, require_real_gpu=False)


if __name__ == "__main__":
    unittest.main()
