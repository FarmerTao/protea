"""Synthetic engineering fixtures only; no protein efficacy evidence."""
import copy
import hashlib
import importlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zlib


class CardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.assertIsNotNone(importlib.util.find_spec("protein_memory.storage.cards"), "H34 card storage is not implemented")
        self.api = importlib.import_module("protein_memory.storage.cards")
        self.store = self.api.EvidenceCardStore(self.root / "cards.db", scope="synthetic",
            trusted_producers={"fixture-evaluator": "v1"})

    def receipt(self, value=.4, suffix="", tier="scored", metric="utility", group="g1", unit="1"):
        path = self.root / ("receipt" + suffix + ".json")
        path.write_text(json.dumps({"result": value, "note": "Synthetic observation.", "run": suffix}))
        return self.store.ingest_receipt(path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            producer="fixture-evaluator", object_id="object-1", context={"assay": "synthetic"}, group_id=group,
            measurement_fields={metric: {"pointer": "/result", "tier": tier, "unit": unit}},
            text_fields={"summary": "/note"})

    def test_module_is_available(self):
        self.assertTrue(hasattr(self.api, "EvidenceCardStore"))

    def test_receipt_ingest_idempotence_relocation_and_missing(self):
        card = self.receipt(None)
        again = self.receipt(None)
        self.assertEqual(card["id"], again["id"])
        self.assertIsNone(card["measurements"][0]["value"])
        self.assertEqual(card["measurements"][0]["status"], "missing")
        moved = copy.deepcopy(card)
        moved["l2"][0]["locator"] = "/not/the/identity"
        self.assertEqual(self.api.card_id(moved), card["id"])
        self.assertEqual(self.store.get(card["id"]), card)

    def test_unbound_observed_text_and_modified_measurement_rejected(self):
        card = self.receipt()
        changed = copy.deepcopy(card)
        changed["measurements"][0]["value"] = .9
        with self.assertRaisesRegex(ValueError, "source"):
            self.store.append_card(changed)
        changed = copy.deepcopy(card)
        changed["text"].append({"kind": "observed", "label": "unbound", "text": "Model claim."})
        with self.assertRaisesRegex(ValueError, "source"):
            self.store.append_card(changed)
        changed = copy.deepcopy(card)
        changed["text"].append({"kind": "inferred", "label": "hypothesis", "text": "Synthetic hypothesis."})
        self.assertNotEqual(self.store.append_card(changed)["id"], card["id"])

    def test_untrusted_producer_or_source_hash_rejected(self):
        path = self.root / "receipt.json"
        path.write_text('{"result": 0.2}')
        kwargs = dict(expected_sha256="0" * 64, producer="fixture-evaluator", object_id="x", context={},
                      group_id="g", measurement_fields={"utility": {"pointer": "/result", "tier": "scored", "unit": "1"}})
        with self.assertRaisesRegex(ValueError, "hash"):
            self.store.ingest_receipt(path, **kwargs)
        kwargs["expected_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        kwargs["producer"] = "model-claimed-evaluator"
        with self.assertRaisesRegex(ValueError, "producer"):
            self.store.ingest_receipt(path, **kwargs)

    def test_support_counts_groups_and_rejects_rebinding_same_receipt(self):
        a = self.receipt()
        b = self.receipt(.5, suffix="b")
        c = self.receipt(.3, suffix="c", group="g2")
        self.assertEqual(self.store.support_count([a["id"], a["id"], b["id"], c["id"]]), 2)
        with self.assertRaisesRegex(ValueError, "binding"):
            self.receipt(group="fake-independent-group")

    def test_supersession_appends_and_preference_does_not_mix_metrics_context_or_units(self):
        a = self.receipt(.4, tier="predicted")
        b = self.receipt(.6, suffix="b", tier="assayed")
        c = self.receipt(12, suffix="c", tier="assayed", metric="Kd", unit="nM")
        changed = copy.deepcopy(b)
        changed["supersedes"] = [a["id"]]
        new = self.store.append_card(changed)
        self.assertEqual(self.store.get(a["id"])["measurements"][0]["value"], .4)
        resolved = self.store.resolve_measurements([a["id"], new["id"], c["id"]])
        self.assertEqual(len(resolved), 2)
        utility = next(r for r in resolved if r["metric"] == "utility")
        self.assertEqual(utility["preferred"]["value"], .6)
        self.assertEqual(len(utility["history"]), 2)
        with sqlite3.connect(self.store.path) as db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("UPDATE evidence_cards SET payload='{}'")

    def test_assets_are_copied_hash_checked_and_exact_geometry_requires_l2(self):
        path = self.root / "original.cif"
        raw = b"data_SYNTHETIC\n# exact bytes, not scientific structure\n"
        path.write_bytes(raw)
        ref = self.store.import_asset(path, level="L2", role="structure", media_type="chemical/x-mmcif")
        card = self.receipt()
        card["l2"].append(ref)
        card = self.store.append_card(card)
        path.write_bytes(b"changed source locator")
        self.assertEqual(self.store.exact_structure(card["id"]), raw)
        Path(ref["locator"]).write_bytes(b"tampered cold store")
        with self.assertRaisesRegex(ValueError, "hash"):
            self.store.exact_structure(card["id"])

    def test_derivations_append_and_render_does_not_relabel_predictions(self):
        card = self.receipt(tier="predicted")
        derivation = self.store.append_derivation(card["id"], "synthetic-index", {"version": "1", "source": card["id"]})
        self.assertEqual(derivation, self.store.append_derivation(card["id"], "synthetic-index", {"version": "1", "source": card["id"]}))
        text = self.store.render_markdown(card["id"])
        self.assertIn("predicted", text)
        self.assertIn("observed", text)
        self.assertIn(card["id"], text)

    def test_plddt_quantization_preserves_missing_and_bounds_error(self):
        packed = self.api.quantize_plddt([0., 100., None, 50.])
        self.assertEqual(packed["missing"], [False, False, True, False])
        self.assertEqual(packed["values"][:2], [0, 255])
        restored = self.api.dequantize_plddt(packed)
        self.assertIsNone(restored[2])
        self.assertLessEqual(abs(restored[3] - 50.), 100 / 510)
        for bad in ([101], [-1], [True], [float("nan")]):
            with self.assertRaises(ValueError):
                self.api.quantize_plddt(bad)

    def test_pae_preserves_direction_indices_and_missing(self):
        block = self.api.interface_pae([[0, 3, None], [7, 0, 8], [2, 9, 0]], [0, 2], [1],
                                       residue_map=[{"chain": "A", "index": 1}, {"chain": "B", "index": 1}, {"chain": "A", "index": 2}])
        self.assertEqual(block["forward"]["values"], [[3], [9]])
        self.assertEqual(block["reverse"]["values"], [[7, 8]])
        self.assertEqual(block["forward"]["row_indices"], [0, 2])
        self.assertIsNone(self.api.interface_pae(None, [0], [1], residue_map=[]))
        with self.assertRaises(ValueError):
            self.api.interface_pae([[0, 1], [2, 0]], [0], [0], residue_map=[{}, {}])

    def test_only_asset_locator_is_excluded_from_identity(self):
        card = self.receipt()
        changed = copy.deepcopy(card)
        changed["context"]["locator"] = "scientifically-relevant-context-field"
        self.assertNotEqual(self.api.card_id(changed), card["id"])

    def test_malformed_pae_and_cross_scope_reads_fail_closed(self):
        for matrix, left in ((4, [0]), ([[0, 1], [2, 0]], [[]]), ([[0, 1], [2, 0]], [True])):
            with self.assertRaises(ValueError):
                self.api.interface_pae(matrix, left, [1], residue_map=[{}, {}])
        card = self.receipt()
        other = self.api.EvidenceCardStore(self.store.path, scope="other")
        with self.assertRaises(KeyError):
            other.get(card["id"])
        with self.assertRaises(ValueError):
            other.read_asset(card["l2"][0])


class CompressionTests(unittest.TestCase):
    def test_decoded_wrong_sequence_is_rejected(self):
        from protein_memory.storage.compression import validate_decoded_mapping
        text = "ATOM      1  N   GLY A   1      10.000  20.000  30.000  1.00  0.00           N  \n"
        with self.assertRaisesRegex(ValueError, "residue"):
            validate_decoded_mapping(text, [{"codec_index": 1, "name": "ALA"}])

    def test_chainwise_global_frame_mapping_fidelity_and_exact_l2(self):
        self.assertIsNotNone(importlib.util.find_spec("protein_memory.storage.compression"), "H34 compression is not implemented")
        from protein_memory.storage.cards import EvidenceCardStore
        from protein_memory.storage.compression import ChainwiseFoldcomp

        class SyntheticCodec:
            metadata = {"name": "synthetic-zlib-fixture", "version": "1", "synthetic": True}

            def compress(self, text):
                return zlib.compress(text.encode())

            def decompress(self, raw):
                return zlib.decompress(raw).decode()

        chains = [{"auth_asym_id": "B", "label_asym_id": "A", "entity_id": "1", "residues": [
            {"auth_seq_id": 7, "label_seq_id": 1, "insertion_code": "A", "name": "ALA", "atoms": [
                {"name": "N", "xyz": [10., 20., 30.], "element": "N", "altloc": ""},
                {"name": "CA", "xyz": [11., 21., 31.], "element": "C", "altloc": ""},
                {"name": "C", "xyz": [12., 22., 32.], "element": "C", "altloc": ""},
                {"name": "O", "xyz": [13., 23., 33.], "element": "O", "altloc": ""}]}],
            "omitted": [{"reason": "hetero", "name": "HOH"}]}]
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source = root / "synthetic.cif"
            source.write_text("SYNTHETIC PARSER FIXTURE; NOT SCIENTIFIC STRUCTURE\n")
            store = EvidenceCardStore(root / "cards.db", scope="synthetic")
            codec = ChainwiseFoldcomp(codec=SyntheticCodec(), parser=lambda path: copy.deepcopy(chains))
            out = codec.compress_structure(store, source, expected_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                interface_residues=[{"auth_asym_id": "B", "auth_seq_id": 7, "insertion_code": "A"}])
            self.assertEqual(out["frame"], "source_global_absolute_angstrom")
            self.assertTrue(out["codec"]["synthetic"])
            self.assertEqual(out["chains"][0]["residue_map"][0]["insertion_code"], "A")
            self.assertEqual(out["chains"][0]["auth_asym_id"], "B")
            self.assertEqual(out["chains"][0]["label_asym_id"], "A")
            self.assertEqual(out["chains"][0]["fidelity"]["backbone_rmsd"], 0.)
            self.assertEqual(out["chains"][0]["fidelity"]["interface_rmsd"], 0.)
            decoded = codec.reconstruct_chains(store, out)[0]
            self.assertIn("  10.000  20.000  30.000", decoded["pdb"])
            self.assertEqual(store.read_asset(out["l2"][0]), source.read_bytes())
            self.assertEqual(out["chains"][0]["omitted"][0]["reason"], "hetero")

    def test_missing_backbone_is_not_filled_and_codec_failure_never_retries(self):
        self.assertIsNotNone(importlib.util.find_spec("protein_memory.storage.compression"), "H34 compression is not implemented")
        from protein_memory.storage.cards import EvidenceCardStore
        from protein_memory.storage.compression import ChainwiseFoldcomp

        class BrokenCodec:
            metadata = {"name": "synthetic-broken", "version": "1", "synthetic": True}
            calls = 0

            def compress(self, text):
                self.calls += 1
                raise RuntimeError("synthetic codec failure")

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            path = root / "synthetic.pdb"
            path.write_bytes(b"SYNTHETIC\n")
            store = EvidenceCardStore(root / "cards.db", scope="synthetic")
            broken = BrokenCodec()
            chain = {"auth_asym_id": "A", "label_asym_id": None, "entity_id": None, "omitted": [], "residues": [
                {"auth_seq_id": 1, "label_seq_id": None, "insertion_code": "", "name": "ALA", "atoms": []}]}
            adapter = ChainwiseFoldcomp(codec=broken, parser=lambda path: [copy.deepcopy(chain)])
            result = adapter.compress_structure(store, path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(result["chains"][0]["status"], "unavailable")
            self.assertIn("missing_backbone", result["chains"][0]["reason"])
            self.assertEqual(broken.calls, 0)
            chain["residues"][0]["atoms"] = [{"name": n, "element": n[0], "xyz": [i, 0., 0.], "altloc": ""}
                                                   for i, n in enumerate(["N", "CA", "C", "O"])]
            result = adapter.compress_structure(store, path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(result["chains"][0]["status"], "failed")
            self.assertEqual(broken.calls, 1)
            self.assertEqual(result["l1"], [])


if __name__ == "__main__":
    unittest.main()
