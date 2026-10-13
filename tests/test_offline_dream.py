import unittest
from protein_memory.offline_dream import replay


class OfflineDreamTest(unittest.TestCase):
    def rows(self):
        return [dict(candidate_id="root", parent_id=None, cycle=-1, objective=3.0),
                dict(candidate_id="left", parent_id="root", cycle=0, objective=2.0),
                dict(candidate_id="sibling", parent_id="root", cycle=1, objective=1.0),
                dict(candidate_id="leaf", parent_id="left", cycle=2, objective=1.5)]

    def test_chronological_reproduces_observations(self):
        result = replay(self.rows(), "chronological", 3)
        self.assertEqual([r["candidate_id"] for r in result["trace"]], ["left", "sibling", "leaf"])
        self.assertAlmostEqual(result["mean_best_so_far"], 4/3)

    def test_selector_cannot_peek_at_unvisited_child_scores(self):
        rows = self.rows()
        first = replay(rows, "best_parent", 3)
        rows[1]["objective"] = 99.0
        rows[2]["objective"] = -99.0
        second = replay(rows, "best_parent", 3)
        self.assertEqual(first["trace"][0]["candidate_id"], second["trace"][0]["candidate_id"])
        # A child of left is selected only after left has been observed.
        self.assertEqual(first["trace"][1]["candidate_id"], "leaf")

    def test_exhausted_history_does_not_fabricate_score(self):
        result = replay(self.rows(), "chronological", 10)
        self.assertTrue(result["frontier_exhausted"])
        self.assertIsNone(result["mean_best_so_far"])
        self.assertEqual(result["observed_calls"], 3)

    def test_orphan_rejected_and_local_gain_is_not_incumbent_gain(self):
        rows = self.rows()
        result = replay(rows, "chronological", 3)
        self.assertLess(result["trace"][-1]["parent_delta"], 0)
        self.assertGreater(result["trace"][-1]["incumbent_delta"], 0)
        rows[-1]["parent_id"] = "unknown"
        with self.assertRaises(ValueError):
            replay(rows, "chronological", 3)

    def test_cli_is_offline_and_only_writes_requested_report(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from protein_memory.offline_dream import main

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root / "history.json", root / "report.json"
            source.write_text(json.dumps([dict(task_id="synthetic-boundary-test", rows=self.rows())]))
            before = source.read_bytes()
            with patch("sys.argv", ["offline_dream", str(source), "--out", str(output)]), patch(
                "socket.socket", side_effect=AssertionError("No network in offline dream")
            ):
                main()
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual({p.name for p in root.iterdir()}, {"history.json", "report.json"})
            report = json.loads(output.read_text())
            self.assertFalse(report["publication"]["automatic_promotion"])
            self.assertEqual(report["new_fold_calls"], 0)
