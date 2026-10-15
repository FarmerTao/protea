"""Sealed synthetic panels exercise chronology without native/model calls."""
import copy
import hashlib
import importlib.util
import json
import unittest
from unittest.mock import patch


CATALOG = {
    f"a{i + 1}": dict(temperature=.1 + i * .02, strength=i / 8,
                     site_scope="contact_cdr" if i % 2 else "all_cdr",
                     mode="plausible_alternative" if i else "none")
    for i in range(9)
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def round_inputs(lineage):
    return [[f"{lineage}-{3 * r + slot + 1}" for slot in range(3)] for r in range(5)]


class SealedFixture:
    def __init__(self):
        self.events = []
        self.calls = []
        self.planned_groups = set()
        self.revealed = set()

    def query(self, identity):
        n = int(identity.rsplit("-", 1)[-1])
        return dict(id=identity, group=identity, context_id="ctx-" + identity,
                    scope="human-antibody-panel-v1", protocol="H34-v1",
                    condition={"reference_utility": .5, "pre_pair_iptm": .3 if n % 2 else .9})

    def observation(self, identity, action):
        n = int(identity.rsplit("-", 1)[-1])
        value = .5 if action == "reference" else .5 + (1 if n % 2 else -1) * .4 * CATALOG[action]["strength"]
        return dict(evidence_id=identity + ":" + action, origin="evaluator", text_kind="observed",
                    tier="scored", status="measured", utility=value, receipt_sha256=digest([identity, action, value]),
                    group=identity, action_id=action, context_id="ctx-" + identity)

    def commit(self, event):
        if event["event"] == "probe_plan_committed":
            self.planned_groups.add(event["query"]["group"])
        self.events.append(copy.deepcopy(event))

    def measure(self, identity, action):
        if identity not in self.planned_groups or identity in self.revealed:
            raise AssertionError("Lookup preceded committed prediction or followed full reveal")
        self.calls.append((identity, action))
        return self.observation(identity, action)

    def reveal(self, identity):
        self.revealed.add(identity)
        q = self.query(identity)
        return dict(**{k: q[k] for k in ("group", "context_id", "scope", "protocol", "condition")},
                    observations={a: self.observation(identity, a) for a in ["reference", *CATALOG]})

    def contextualize(self, rows, excluded):
        if {r["group"] for r in rows} & set(excluded):
            raise AssertionError("Training fold contains heldout input")
        groups = [r["group"] for r in rows]
        def retrieve(q, mode="exploit"):
            # Self-containing training receipts use disjoint preaction neighborhoods
            # so the fixture has two distinct conditional patterns to recombine.
            chosen = [q["group"]] if q["group"] in groups else groups
            return dict(query_id=q["id"], query_hash=digest(q), corpus_hash=digest(groups),
                        config_hash="c" * 64, scaler_hash=digest([groups, excluded]),
                        decision="use" if len(chosen) >= 2 else "abstain", reasons=[],
                        independent_support_count=len(chosen),
                        use_for="offline_exploration" if mode == "explore" else "actor_advice",
                        features=dict(retrieval_interface_similarity=q["condition"]["pre_pair_iptm"],
                                      retrieval_embedding_distance=.1,
                                      retrieval_effective_support=len(chosen)),
                        neighbors=[dict(evidence_id=g + ":reference", group_id=g, support_component_id=g,
                                        role_verified=True, raw_gate_pass=True, action_support_eligible=True) for g in chosen])
        prepared = []
        for row in rows:
            q = self.query(row["group"])
            prepared.append(dict(row, retrieval=retrieve(q)))
        return prepared, retrieve


class HierarchyFixture(SealedFixture):
    """Synthetic receipt-local clusters; no geometry or biological providers."""
    def facts(self, group, fitted=False):
        return dict(parent_id="synthetic-parent", antigen_family="synthetic-family",
                    context_cluster_id=("fitted:" if fitted else "unassigned:") + group,
                    support_scope="within_parent")

    def reveal(self, identity):
        return dict(super().reveal(identity), hierarchy=self.facts(identity), homology_group="synthetic-family")

    def contextualize(self, rows, excluded):
        from protein_memory.memory import falsifiable as skills
        _, original_retrieve = super().contextualize(rows, excluded)
        def retrieve(q, mode="exploit"):
            r = original_retrieve(q, mode=mode)
            r["neighbors"] = [n for n in r["neighbors"] if n["group_id"] != q["group"]]
            for n in r["neighbors"]: n["hierarchy"] = self.facts(n["group_id"], fitted=True)
            count = len(r["neighbors"])
            r["independent_support_count"] = count
            r["features"]["retrieval_effective_support"] = count
            r["decision"] = "use" if count >= 2 else "abstain"
            r["query_hierarchy"] = self.facts(q["group"], fitted=True)
            mapping = {row["group"] + ":reference": row["group"] for row in rows}
            mapping["query:" + q["id"]] = q["group"]
            partition = dict(schema="h34-context-clusters-v1", parent_id="synthetic-parent",
                             group_by_evidence=mapping,
                             cluster_by_evidence={key: "fitted:" + group for key, group in mapping.items()})
            partition["cluster_receipt_sha256"] = skills._hash(partition)
            r["context_clusters"] = partition
            return r
        prepared = []
        for row in rows:
            r = retrieve(self.query(row["group"]))
            prepared.append(dict(row, retrieval=r, hierarchy=r["query_hierarchy"]))
        return prepared, retrieve


class AvailabilityTests(unittest.TestCase):
    def test_learning_driver_exists(self):
        self.assertIsNotNone(importlib.util.find_spec("protein_memory.workflows.h34.h34_learning"))


class LearningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from protein_memory.workflows.discovery import learning
        cls.driver = h34_learning

    def test_five_rounds_commit_then_lookup_and_freeze_without_confirmation(self):
        source = SealedFixture()
        inputs = round_inputs("L1")
        result = self.driver.learn_lineage("L1", inputs, CATALOG, open_query=source.query,
                                          measure=source.measure, reveal_panel=source.reveal,
                                          contextualize=source.contextualize, commit=source.commit)
        self.assertEqual(len(result["snapshots"]), 5)
        self.assertEqual([s["training_count"] for s in result["snapshots"]], [3, 6, 9, 12, 15])
        self.assertEqual(result["source_count"], 15)
        self.assertEqual(len(source.revealed), 15)
        self.assertEqual(result["snapshots"][0]["probe_results"], [])
        self.assertGreater(len(source.calls), 0)
        self.assertLessEqual(len(source.calls), 16)
        for snap in result["snapshots"]:
            self.assertFalse(any(snap["method_statuses"][m["id"]] == "confirmed" for m in snap["d_methods"]))
            self.assertLessEqual(len(snap["probe_results"]), 2)
            for plan in snap["probe_plans"]:
                self.assertNotIn(plan["query"]["group"], plan["method"]["training_groups"])
        for r in range(2, 6):
            planned = [e for e in source.events if e["event"] == "probe_plan_committed" and e["round_id"] == r]
            revealed = [e for e in source.events if e["event"] == "source_panel_revealed" and e["round_id"] == r]
            if planned:
                self.assertLess(max(e["ordinal"] for e in planned), min(e["ordinal"] for e in revealed))
        self.assertEqual(result["status"], "learning_complete")

    def test_failed_commit_cannot_disclose_selected_outcomes(self):
        source = SealedFixture()
        def reject(event):
            if event["event"] == "probe_plan_committed":
                raise OSError("durable commit failed")
            source.commit(event)
        with self.assertRaises(OSError):
            self.driver.learn_lineage("L1", round_inputs("L1"), CATALOG,
                                       open_query=source.query, measure=source.measure,
                                       reveal_panel=source.reveal, contextualize=source.contextualize, commit=reject)
        self.assertEqual(source.calls, [])

    def test_snapshot_advisor_filters_unprobed_candidates_and_detects_tampering(self):
        source = SealedFixture()
        result = self.driver.learn_lineage("L1", round_inputs("L1"), CATALOG,
                                          open_query=source.query, measure=source.measure,
                                          reveal_panel=source.reveal, contextualize=source.contextualize, commit=source.commit)
        q = source.query("test-101")
        _, retrieve = source.contextualize([source.reveal(g) for g in result["training_groups"]], [])
        with self.assertRaises(ValueError):
            self.driver.snapshot_advice(result["snapshots"][0], q, retrieve(q))
        _, retrieve = source.contextualize([source.reveal(g) for g in result["snapshots"][0]["training_groups"]], [])
        initial = self.driver.snapshot_advice(result["snapshots"][0], q, retrieve(q))
        self.assertFalse(result["snapshots"][0]["p_gate"]["admitted"])
        self.assertEqual(initial["p"]["decision"], "abstain")
        self.assertEqual(initial["d"]["decision"], "abstain")
        self.assertEqual(initial["d_methods"], [])
        secondary = self.driver.snapshot_advice(result["snapshots"][0], q, retrieve(q), include_candidates=True)
        self.assertLessEqual(len(secondary["d_methods"]), 2)
        self.assertGreater(len(secondary["d_methods"]), 0)
        changed = copy.deepcopy(result["snapshots"][-1])
        changed["training_count"] = 1
        with self.assertRaises(ValueError):
            self.driver.snapshot_advice(changed, q, retrieve(q))

    def test_duplicate_or_wrong_round_plan_is_rejected_before_acquisition(self):
        source = SealedFixture()
        with self.assertRaises(ValueError):
            self.driver.learn_lineage("L1", [["same", "same", "same"]] * 5, CATALOG, open_query=source.query,
                                       measure=source.measure, reveal_panel=source.reveal,
                                       contextualize=source.contextualize, commit=source.commit)
        self.assertEqual(source.events, [])

    def test_two_lineages_have_disjoint_sources(self):
        source = SealedFixture()
        plans = {lineage: round_inputs(lineage) for lineage in ["L1", "L2"]}
        result = self.driver.learn_study(plans, CATALOG, open_query=source.query, measure=source.measure,
                                        reveal_panel=source.reveal, contextualize=source.contextualize, commit=source.commit)
        self.assertTrue(result["evaluation_ready"])
        self.assertFalse(set(result["lineages"]["L1"]["training_groups"]) & set(result["lineages"]["L2"]["training_groups"]))
        contexts = [context for lineage in result["lineages"].values()
                    for context in lineage["training_context_ids"]]
        self.assertEqual(len(contexts), 30)
        self.assertEqual(len(set(contexts)), 30)

    def test_forbidden_context_is_rejected_before_panel_disclosure(self):
        source = SealedFixture()
        inputs = round_inputs("L1")
        with self.assertRaisesRegex(ValueError, "original artifact was reused"):
            self.driver.learn_lineage("L1", inputs, CATALOG, open_query=source.query,
                                      measure=source.measure, reveal_panel=source.reveal,
                                      contextualize=source.contextualize, commit=source.commit,
                                      forbidden_contexts={"ctx-L1-1"})
        self.assertEqual(source.calls, [])
        self.assertEqual(source.revealed, set())

    def test_original_context_cannot_cross_lineages_under_distinct_groups(self):
        source = SealedFixture()
        original_query = source.query
        original_observation = source.observation
        def query(identity):
            value = original_query(identity)
            if identity == "L2-1":
                value["context_id"] = "ctx-L1-1"
            return value
        source.query = query
        def observation(identity, action):
            value = original_observation(identity, action)
            if identity == "L2-1":
                value["context_id"] = "ctx-L1-1"
            return value
        source.observation = observation
        plans = {lineage: round_inputs(lineage) for lineage in ["L1", "L2"]}
        with self.assertRaisesRegex(ValueError, "original artifact was reused"):
            self.driver.learn_study(plans, CATALOG, open_query=source.query, measure=source.measure,
                                    reveal_panel=source.reveal, contextualize=source.contextualize, commit=source.commit)
        self.assertTrue(source.revealed)
        self.assertTrue(all(identity.startswith("L1-") for identity in source.revealed))
        self.assertTrue(all(identity.startswith("L1-") for identity, _ in source.calls))

    def test_study_rechecks_completed_contexts_before_evaluation_ready(self):
        plans = {lineage: round_inputs(lineage) for lineage in ["L1", "L2"]}
        def invalid_result(name, *_args, **_kwargs):
            return dict(training_groups=[f"{name}-{i}" for i in range(15)],
                        training_context_ids=[f"shared-{i}" for i in range(15)], snapshots=[])
        with patch.object(self.driver, "learn_lineage", side_effect=invalid_result):
            with self.assertRaisesRegex(ValueError, "contexts cross memory lineages"):
                self.driver.learn_study(plans, CATALOG)

    def test_two_input_rounds_are_rejected_before_query_or_commit(self):
        source = SealedFixture()
        with self.assertRaisesRegex(ValueError, "exactly three"):
            self.driver.learn_lineage("L1", [r[:2] for r in round_inputs("L1")], CATALOG,
                open_query=source.query, measure=source.measure, reveal_panel=source.reveal,
                contextualize=source.contextualize, commit=source.commit)
        self.assertEqual(source.events, [])
        self.assertEqual(source.revealed, set())

    def test_third_input_context_is_checked_before_round_disclosure(self):
        source = SealedFixture()
        original_query = source.query
        def duplicate_third(identity):
            value = original_query(identity)
            if identity == "L1-3": value["context_id"] = "ctx-L1-1"
            return value
        with self.assertRaisesRegex(ValueError, "original artifact was reused"):
            self.driver.learn_lineage("L1", round_inputs("L1"), CATALOG,
                open_query=duplicate_third, measure=source.measure, reveal_panel=source.reveal,
                contextualize=source.contextualize, commit=source.commit)
        self.assertEqual(source.revealed, set())

    def test_hierarchy_facts_survive_learning_while_context_labels_are_refit(self):
        source = HierarchyFixture()
        raw = source.reveal("L1-1")
        self.assertEqual(self.driver._core_panel(raw)["hierarchy"], raw["hierarchy"])
        source.revealed.clear()
        result = self.driver.learn_lineage("L1", round_inputs("L1"), CATALOG,
            open_query=source.query, measure=source.measure, reveal_panel=source.reveal,
            contextualize=source.contextualize, commit=source.commit)
        self.assertEqual(result["source_count"], 15)
        self.assertEqual(len(set(result["snapshots"][-1]["p_bundle"]["independent_components"].values())), 15)
        self.assertTrue(all(len(e["queries"]) == 3 for e in source.events if e["event"] == "round_started"))

    def test_contextualizer_cannot_rewrite_parent_or_family_facts(self):
        source = HierarchyFixture()
        original = source.contextualize
        def tampered(rows, excluded):
            prepared, retrieve = original(rows, excluded)
            if prepared:
                prepared[0]["hierarchy"] = dict(prepared[0]["hierarchy"], parent_id="invented-parent")
            return prepared, retrieve
        with self.assertRaisesRegex(ValueError, "immutable source hierarchy"):
            self.driver.learn_lineage("L1", round_inputs("L1"), CATALOG,
                open_query=source.query, measure=source.measure, reveal_panel=source.reveal,
                contextualize=tampered, commit=source.commit)


if __name__ == "__main__":
    unittest.main()
