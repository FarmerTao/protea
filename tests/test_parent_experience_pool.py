"""Boundary and outcome-preservation tests for the inactive pool helper."""

import copy
import hashlib
import importlib.util
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "integrations/opendde/parent_experience_pool.py"
SPEC = importlib.util.spec_from_file_location("parent_experience_pool", SOURCE)
pool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pool)


def observation(parent="ACD", child="AED", parent_loss=2.0, child_loss=1.8):
    return {
        "target": "CRLF2",
        "source_task_id": "source",
        "parent_sequence_sha256": hashlib.sha256(parent.encode()).hexdigest(),
        "child_sequence_sha256": hashlib.sha256(child.encode()).hexdigest(),
        "structure_sha256": "a" * 64,
        "edit": [2, parent[1], child[1]],
        "parent_loss": parent_loss,
        "child_loss": child_loss,
        "loss_delta": child_loss - parent_loss,
    }


class ParentExperiencePoolTests(unittest.TestCase):
    def query(self, rows, **kwargs):
        return pool.context_for_parent(
            rows,
            expected_sha256=pool.digest_pool(rows),
            target=kwargs.pop("target", "CRLF2"),
            parent_sequence=kwargs.pop("parent_sequence", "ACD"),
            **kwargs,
        )

    def test_retains_success_failure_and_conflicting_repeat(self):
        rows = [observation(), observation(child="AFD", child_loss=2.2), observation(child_loss=2.1)]
        result = self.query(rows)
        self.assertEqual(result["observations"], rows)
        self.assertFalse(result["action_override"])
        self.assertFalse(result["evaluation_protocol_verified"])
        self.assertFalse(result["production_publication"])

    def test_other_parent_and_already_inherited_child_have_no_match(self):
        for parent in ("ACE", "AED"):
            with self.subTest(parent=parent):
                self.assertIsNone(self.query([observation()], parent_sequence=parent))

    def test_target_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "target boundary"):
            self.query([observation()], target="OTHER")
        with self.assertRaisesRegex(ValueError, "explicit target"):
            self.query([], target=None)

    def test_seen_child_excluded_without_hiding_other_outcomes(self):
        rows = [observation(), observation(child="AFD", child_loss=2.2)]
        result = self.query(rows, seen_child_sha256=[rows[0]["child_sequence_sha256"]])
        self.assertEqual(result["observations"], [rows[1]])
        self.assertIsNone(self.query(rows, seen_child_sha256=[r["child_sequence_sha256"] for r in rows]))

    def test_full_pool_tampering_is_rejected(self):
        rows = [observation()]
        before = pool.digest_pool(rows)
        rows[0]["loss_delta"] = -1.0
        with self.assertRaisesRegex(ValueError, "frozen evidence"):
            pool.context_for_parent(rows, expected_sha256=before, target="CRLF2", parent_sequence="ACD")

    def test_inconsistent_loss_or_child_or_edit_is_rejected(self):
        for field, value in (
            ("loss_delta", 1.0),
            ("child_sequence_sha256", "b" * 64),
            ("edit", [1, "C", "E"]),
            ("edit", [9, "C", "E"]),
            ("edit", [True, "C", "E"]),
            ("edit", [2, "C", "C"]),
            ("parent_loss", True),
        ):
            with self.subTest(field=field, value=value):
                row = observation()
                row[field] = value
                with self.assertRaises(ValueError):
                    self.query([row])

    def test_result_mutation_cannot_modify_frozen_pool(self):
        rows = [observation()]
        before = copy.deepcopy(rows)
        result = self.query(rows)
        result["observations"][0]["edit"][0] = 3
        self.assertEqual(rows, before)

    def test_empty_pool_and_invalid_sequence_identity(self):
        self.assertIsNone(self.query([]))
        with self.assertRaisesRegex(ValueError, "amino-acid"):
            self.query([observation()], parent_sequence="ACX")
        with self.assertRaisesRegex(ValueError, "previously evaluated"):
            self.query([observation()], seen_child_sha256=["bad-hash"])


if __name__ == "__main__":
    unittest.main()
