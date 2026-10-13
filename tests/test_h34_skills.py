"""Behavioral tests use labelled synthetic evaluator fixtures, never biological data."""
import copy
import importlib.util
import unittest

from protein_memory.memory import discovery


CATALOG = {
    "a1": dict(temperature=.1, strength=0, site_scope="all_cdr", mode="none"),
    "a2": dict(temperature=.2, strength=.5, site_scope="contact_cdr", mode="plausible_alternative"),
    "a3": dict(temperature=.3, strength=1, site_scope="all_cdr", mode="plausible_alternative"),
}


def receipt(groups, *, use=True, components=None, similarity=.9):
    components = components or groups
    return dict(query_id="fresh", query_hash="a" * 64, corpus_hash="b" * 64,
                config_hash="c" * 64, scaler_hash="d" * 64,
                decision="use" if use else "abstain", reasons=[],
                independent_support_count=len(set(components)),
                features=dict(retrieval_interface_similarity=similarity,
                              retrieval_embedding_distance=.1,
                              retrieval_effective_support=len(set(components))),
                neighbors=[dict(group_id=g, evidence_id=g + ":reference", support_component_id=c,
                                role_verified=True, raw_gate_pass=True, action_support_eligible=True)
                           for g, c in zip(groups, components)])


def observation(group, action, value):
    return dict(evidence_id=group + ":" + action, origin="evaluator", text_kind="observed",
                tier="scored", status="missing" if value is None else "measured", utility=value,
                receipt_sha256="e" * 64, group=group, action_id=action, context_id="ctx-" + group)


def panel(group, values, neighbors=None, similarity=.9):
    return dict(group=group, context_id="ctx-" + group, scope="synthetic", protocol="fixture-v1",
                condition={"reference_utility": .5},
                retrieval=dict(receipt(neighbors or ["g1", "g2", "g3"], similarity=similarity), query_id=group),
                observations={a: observation(group, a, v)
                              for a, v in zip(["reference", *CATALOG], [.5, *values])})


def query(group="fresh"):
    return dict(id=group, group=group, context_id="ctx-" + group, scope="synthetic",
                protocol="fixture-v1", condition={"reference_utility": .5})


def hierarchy(parent="parent-a", family="family-a", cluster="cluster-a", scope="within_parent"):
    return dict(parent_id=parent, antigen_family=family, context_cluster_id=cluster, support_scope=scope)


def partition(query_id, query_hierarchy, assignments):
    from protein_memory.memory import falsifiable as f
    rows = {"query:" + query_id: (query_id, query_hierarchy["context_cluster_id"]), **assignments}
    value = dict(schema="h34-context-clusters-v1", parent_id=query_hierarchy["parent_id"],
                 cluster_by_evidence={e: value[1] for e, value in rows.items()},
                 group_by_evidence={e: value[0] for e, value in rows.items()})
    value["cluster_receipt_sha256"] = f._hash(value)
    return value


def hierarchical_panel(group, *, scope="within_parent", family="family-a", cluster=None, assignments=None):
    value = panel(group, [.7, .6, .5])
    value["homology_group"] = family  # Preserve truthful homology identity.
    value["hierarchy"] = hierarchy(family=family, cluster=cluster or "cluster-" + group, scope=scope)
    value["retrieval"] = dict(receipt([], use=False), query_id=group, query_hierarchy=value["hierarchy"])
    if scope == "within_parent":
        value["retrieval"]["context_clusters"] = partition(group, value["hierarchy"], assignments or {})
    return value


def hierarchical_probe_receipt(group, *, cluster="query-cluster", family="family-a",
                               scope="within_parent", assignments=None):
    value = receipt(["support-1", "support-2"])
    qh = hierarchy(family=family, cluster=cluster, scope=scope)
    value.update(query_id=group, query_hierarchy=qh)
    members = dict(assignments or {})
    for index, neighbor in enumerate(value["neighbors"], 1):
        neighbor["hierarchy"] = hierarchy(family="support-family-" + str(index),
                                           cluster="support-cluster-" + str(index), scope=scope)
        members[neighbor["evidence_id"]] = (neighbor["group_id"], neighbor["hierarchy"]["context_cluster_id"])
    if scope == "within_parent":
        value["context_clusters"] = partition(group, qh, members)
    return value


def contextual_method(*, scope="within_parent", family="family-a", assignments=None):
    h = discovery.candidate(dict(id="contextual-d", phenomenon="synthetic contrast", new_relative_to="fixture",
        competing_explanation="reverse", falsification="paired error", scope="synthetic", program="strength",
        competitor=["neg", "strength"], evidence_ids=["old:a1"]),
        known_evidence={"old:a1"}, conditions=[{}], catalog=CATALOG)
    qh = hierarchy(family=family, cluster="training-cluster", scope=scope)
    training = dict(group="old", context_id="ctx-old", query_hierarchy=qh)
    if scope == "within_parent":
        training["context_clusters"] = partition("old", qh, assignments or {})
    h.update(training_groups=["old"], training_dependence=[training], protocol="fixture-v1")
    return h


class AvailabilityTests(unittest.TestCase):
    def test_executable_evidence_skill_module_exists(self):
        self.assertIsNotNone(importlib.util.find_spec("protein_memory.memory.falsifiable"))


class SkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from protein_memory.memory import falsifiable
        cls.f = falsifiable

    def test_statistics_preserve_adverse_and_missing_without_result_based_clustering(self):
        rows = [panel("g1", [.8, .3, None]), panel("g2", [.2, .6, .9])]
        bundle = self.f.consolidate(rows, CATALOG, lineage_id="L1", round_id=2)
        stats = bundle["skills"][0]["action_evidence"]
        self.assertAlmostEqual(stats["a1"]["mean_delta"], 0.)
        self.assertEqual(stats["a1"]["counterexample_ids"], ["g2:a1"])
        self.assertEqual(stats["a3"]["missing"], 1)
        self.assertEqual(stats["a3"]["measured"], 1)
        changed = copy.deepcopy(rows)
        changed[0]["observations"]["a1"]["utility"] = .01
        other = self.f.consolidate(changed, CATALOG)
        self.assertEqual(bundle["skills"][0]["evidence_groups"], other["skills"][0]["evidence_groups"])
        self.assertEqual(bundle["status"], "candidate")

    def test_unobserved_text_cannot_supply_evidence(self):
        row = panel("g1", [.8, .2, .3])
        row["observations"]["a1"]["text_kind"] = "claimed"
        with self.assertRaises(ValueError):
            self.f.consolidate([row], CATALOG)
        row["observations"]["a1"]["text_kind"] = "observed"
        row["observations"]["a1"]["receipt_sha256"] = "unbound"
        with self.assertRaises(ValueError):
            self.f.consolidate([row], CATALOG)

    def test_retrieval_components_and_selected_groups_control_support(self):
        rows = [panel("g1", [.9, .1, .2]), panel("g2", [.8, .2, .3]),
                panel("g3", [.0, 1., 1.])]
        bundle = self.f.consolidate(rows, CATALOG)
        advice = self.f.predict_practice(bundle, query(), receipt(["g1", "g2"]), development=True)
        self.assertEqual(advice["ranked_actions"][0], "a1")
        self.assertAlmostEqual(advice["predictions"]["a1"], .35)
        collapsed = receipt(["g1", "g2"], components=["same", "same"])
        self.assertEqual(self.f.predict_practice(bundle, query(), collapsed, development=True)["decision"], "abstain")
        self.assertEqual(self.f.predict_practice(bundle, query(), receipt(["g1", "g2"]))["decision"], "abstain")
        remaining = self.f.predict_practice(bundle, query(), receipt(["g1", "g2"]),
                                            development=True, available_actions=["a2", "a3"], limit=1)
        self.assertEqual(remaining["ranked_actions"], ["a3"])
        bounded = receipt(["g1", "g2", "g3"])
        bounded["selected_ids"] = ["g1:reference", "g2:reference"]
        bounded["neighbors"][-1]["support_component_id"] = None
        bounded["independent_support_count"] = 2
        bounded["features"]["retrieval_effective_support"] = 2
        got = self.f.predict_practice(bundle, query(), bounded, development=True)
        self.assertEqual(got["ranked_actions"][0], "a1")

    def test_tiers_cannot_be_silently_pooled_into_one_skill(self):
        rows = [panel("g1", [.9, .2, .3]), panel("g2", [.8, .3, .4])]
        for obs in rows[1]["observations"].values():
            obs["tier"] = "assayed"
        with self.assertRaises(ValueError):
            self.f.consolidate(rows, CATALOG)

    def test_queries_reject_nested_outcomes_and_wrong_scope(self):
        bundle = self.f.consolidate([panel("g1", [.8, .2, .3])], CATALOG)
        bad = query()
        bad["condition"]["changed_utility"] = .9
        with self.assertRaises(ValueError):
            self.f.predict_practice(bundle, bad, receipt(["g1"]), development=True)
        wrong_receipt = receipt(["g1"])
        wrong_receipt["query_id"] = "some-other-input"
        with self.assertRaises(ValueError):
            self.f.predict_practice(bundle, query(), wrong_receipt, development=True)
        tampered = copy.deepcopy(bundle)
        tampered["skills"][0]["action_evidence"]["a1"]["records"][0]["delta"] = 1.
        with self.assertRaises(ValueError):
            self.f.predict_practice(tampered, query(), receipt(["g1"]), development=True)
        bad = query()
        bad["scope"] = "other"
        with self.assertRaises(ValueError):
            self.f.predict_practice(bundle, bad, receipt(["g1"]), development=True)

    def test_crossvalidation_rebuild_excludes_homology_groups_and_all_abstain_is_inconclusive(self):
        rows = [panel("g1", [.9, .2, .3]), panel("g2", [.8, .3, .4]), panel("g3", [.7, .4, .5])]
        rows[0]["homology_group"] = rows[1]["homology_group"] = "family-a"
        rows[2]["homology_group"] = "family-b"
        def rebuild(training, excluded):
            self.assertFalse(set(excluded) & {p["group"] for p in training})
            return self.f.consolidate(training, CATALOG), lambda q: dict(receipt([], use=False), query_id=q["id"])
        report = self.f.crossvalidate(rows, CATALOG, rebuild)
        self.assertEqual(len(report["folds"]), 2)
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(report["exposed"], 0)
        self.assertFalse(self.f.practice_gate(report)["admitted"])
        bad = self.f.consolidate(rows, CATALOG)
        with self.assertRaises(ValueError):
            self.f.crossvalidate(rows, CATALOG, lambda training, excluded: (bad, lambda q: receipt([])))

    def test_retrieval_variables_have_explicit_missing_masks(self):
        self.assertEqual(discovery.predict(["if_lt", "missing:retrieval_interface_similarity", .5, 1, -1], {}, CATALOG["a1"]), -1)
        self.assertEqual(discovery.predict(["mul", "retrieval_interface_similarity", "strength"],
                                          {"retrieval_interface_similarity": .8}, CATALOG["a2"]), .4)

    def test_procedural_admission_requires_positive_independent_replay_advantage(self):
        def run(values):
            rows = [panel("g" + str(i + 1), [value] * 3) for i, value in enumerate(values)]
            def rebuild(training, excluded):
                return (self.f.consolidate(training, CATALOG),
                        lambda q: dict(receipt([p["group"] for p in training]), query_id=q["id"]))
            return self.f.crossvalidate(rows, CATALOG, rebuild)
        good = run([.7, .7, .7])
        gate = self.f.practice_gate(good)
        self.assertTrue(gate["admitted"])
        self.assertEqual(gate["independent_components"], 3)
        self.assertAlmostEqual(gate["error_advantage"], .04)
        self.assertEqual(gate["status"], "development_supported")
        bad = self.f.practice_gate(run([.1, .9, .9]))
        self.assertFalse(bad["admitted"])
        self.assertLess(bad["error_advantage"], 0)

    def test_fresh_probe_records_receipts_and_lifecycle_preserves_small_n(self):
        proposal = dict(id="h", phenomenon="synthetic contrast", new_relative_to="fixture",
                        competing_explanation="reverse", falsification="paired error",
                        scope="synthetic", program="strength", competitor=["neg", "strength"],
                        evidence_ids=["old:a1"])
        h = discovery.candidate(proposal, known_evidence={"old:a1"}, conditions=[{}], catalog=CATALOG)
        h.update(training_groups=["old"], protocol="fixture-v1")
        with self.assertRaises(ValueError):
            self.f.plan_probe(h, query("old"), CATALOG, receipt(["g1", "g2"]))
        plan = self.f.plan_probe(h, query(), CATALOG, receipt(["g1", "g2"]))
        result = self.f.evaluate_probe(plan, lambda a: observation("fresh", a, {"a1": 0., "a3": 1.}[a]))
        self.assertEqual(result["status"], "supports_hypothesis")
        self.assertEqual(result["error_advantage"], 4.)
        self.assertEqual(len(result["evidence_ids"]), 2)
        first = self.f.lifecycle_event(h, [], probe=result)
        self.assertEqual(first["status"], "probe_supported")
        self.assertEqual(h["status"], "candidate")
        with self.assertRaises(ValueError):
            self.f.lifecycle_event(h, [first], probe=result)
        reg = dict(stage="independent_confirmation", method=h, catalog=CATALOG, protocol="fixture-v1",
                   comparator_id="baseline", alpha=.05, margin=.02, fixed_n=4, excluded_groups=["old", "fresh"])
        measured = [dict(origin="evaluator", scope="synthetic", group="c" + str(i), method_utility=1.,
                         comparator_utility=0., method_id="h", method_version=1, program="strength",
                         protocol="fixture-v1", comparator_id="baseline") for i in range(4)]
        event = self.f.lifecycle_event(h, [first], registration=reg, confirmation_rows=measured)
        self.assertEqual(event["status"], "probe_supported")
        self.assertEqual(event["confirmation"]["status"], "not_validated")

    def test_counterexamples_downgrade_only_distinct_fresh_groups(self):
        h = dict(id="h", version=1, origin="discovery", status="candidate", training_groups=[])
        events = []
        for n in range(3):
            p = dict(candidate_id="h", version=1, origin="evaluator", group=str(n),
                     status="supports_alternative", error_advantage=-.1, evidence_ids=[str(n)],
                     plan_sha256="a" * 64, receipts_sha256="b" * 64)
            events.append(self.f.lifecycle_event(h, events, probe=p, counterexample_threshold=3))
        self.assertEqual(events[-1]["status"], "downgraded")
        self.assertEqual(events[0]["status"], "candidate")

    def test_cross_cluster_dream_has_programs_and_measured_source_ids(self):
        rows = [panel("g1", [.2, .5, .9], ["g1", "g2"], .9),
                panel("g2", [.3, .6, .8], ["g1", "g2"], .85),
                panel("g3", [.9, .5, .1], ["g3", "g4"], .5),
                panel("g4", [.8, .4, .2], ["g3", "g4"], .55)]
        bundle = self.f.consolidate(rows, CATALOG)
        dreams = self.f.dream_candidates(bundle, rows, CATALOG)
        self.assertGreater(len(dreams["candidates"]), 0)
        for h in dreams["candidates"]:
            self.assertNotEqual(h["program"], h["competitor"])
            self.assertEqual(h["status"], "candidate")
            self.assertTrue(set(h["evidence_ids"]) <= {o["evidence_id"] for p in rows for o in p["observations"].values()})
            self.assertEqual({r["group"]: r["context_id"] for r in h["training_dependence"]},
                             {p["group"]: p["context_id"] for p in rows})
        text = self.f.render_card(self.f.predict_practice(bundle, query(), receipt(["g1", "g2"]), development=True))
        self.assertIn("candidate", text)
        self.assertIn("a3", text)

    def test_discovery_rankings_require_explicit_exploration_and_competitor_predictions(self):
        proposal = dict(id="h", phenomenon="synthetic contrast", new_relative_to="fixture",
                        competing_explanation="reverse", falsification="paired error",
                        scope="synthetic", program="strength", competitor=["neg", "strength"],
                        evidence_ids=["old:a1"])
        h = discovery.candidate(proposal, known_evidence={"old:a1"}, conditions=[{}], catalog=CATALOG)
        h.update(training_groups=["old"], protocol="fixture-v1", lineage_id="L1", round_id=1)
        got = self.f.predict_discovery(h, query(), CATALOG, receipt(["g1", "g2"]),
                                       development=True, available_actions=["a1", "a2"])
        self.assertEqual(got["ranked_actions"], ["a2", "a1"])
        self.assertEqual(got["competing_predictions"]["a2"], -.5)
        self.assertEqual(got["predictions"]["a2"], .5)
        self.assertEqual(self.f.predict_discovery(h, query(), CATALOG, receipt(["g1", "g2"]))["decision"], "abstain")

    def test_surprise_is_out_of_group_prediction_error(self):
        replay = {"folds": [{"training_groups": ["g1"], "excluded_groups": ["g2"],
                             "predictions": [{"group": "g2", "errors": {"a1": .04, "a2": .16, "a3": None}}]}]}
        self.assertAlmostEqual(self.f.mine_surprises(replay)[0]["prediction_mse"], .1)
        replay["folds"][0]["training_groups"].append("g2")
        with self.assertRaises(ValueError):
            self.f.mine_surprises(replay)

    def test_probe_contract_errors_are_fatal_and_missing_receipts_stay_missing(self):
        h = discovery.candidate(dict(id="h", phenomenon="x", new_relative_to="y", competing_explanation="z",
                                     falsification="w", scope="synthetic", program="strength", competitor=["neg", "strength"],
                                     evidence_ids=["old"]), known_evidence={"old"}, conditions=[{}], catalog=CATALOG)
        h.update(training_groups=["old"], protocol="fixture-v1")
        plan = self.f.plan_probe(h, query(), CATALOG, receipt(["g1", "g2"]))
        with self.assertRaises(ValueError):
            self.f.evaluate_probe(plan, lambda a: observation("another", a, .5))
        missing = self.f.evaluate_probe(plan, lambda a: observation("fresh", a, None))
        self.assertEqual(missing["status"], "missing")
        self.assertIsNone(missing["error_advantage"])

    def test_within_parent_distinct_contexts_keep_truthful_family_and_distinct_votes(self):
        rows = [hierarchical_panel("g1"), hierarchical_panel("g2"), hierarchical_panel("g3")]
        bundle = self.f.consolidate(rows, CATALOG)
        self.assertEqual(len(set(bundle["independent_components"].values())), 3)
        self.assertTrue(all(p["homology_group"] == "family-a" for p in rows))
        def rebuild(training, excluded):
            return self.f.consolidate(training, CATALOG), lambda q: dict(receipt([], use=False), query_id=q["id"])
        report = self.f.crossvalidate(rows, CATALOG, rebuild)
        self.assertEqual(len(report["folds"]), 3)

    def test_within_parent_cv_joins_receipt_local_clusters_and_transitive_acquisitions(self):
        rows = [hierarchical_panel("g1", cluster="a", assignments={"g2:reference": ("g2", "a")}),
                hierarchical_panel("g2", cluster="b", assignments={"g3:reference": ("g3", "b")}),
                hierarchical_panel("g3", cluster="c"), hierarchical_panel("g4", cluster="a")]
        # Reusing label 'a' in another receipt does not imply a shared context.
        components = self.f.consolidate(rows, CATALOG)["independent_components"]
        self.assertEqual(components["g1"], components["g3"])
        self.assertNotEqual(components["g1"], components["g4"])
        def rebuild(training, excluded):
            return self.f.consolidate(training, CATALOG), lambda q: dict(receipt([], use=False), query_id=q["id"])
        report = self.f.crossvalidate(rows, CATALOG, rebuild)
        self.assertEqual(sorted(f["excluded_groups"] for f in report["folds"]), [["g1", "g2", "g3"], ["g4"]])

    def test_strict_family_counts_one_unit_per_family(self):
        rows = [hierarchical_panel("g1", scope="strict_family"),
                hierarchical_panel("g2", scope="strict_family"),
                hierarchical_panel("g3", scope="strict_family", family="family-b")]
        components = self.f.consolidate(rows, CATALOG)["independent_components"]
        self.assertEqual(components["g1"], components["g2"])
        self.assertNotEqual(components["g1"], components["g3"])

    def test_revised_hierarchy_missing_mapping_and_mixed_scope_fail_closed(self):
        for mutation in ("missing_fact", "missing_partition", "changed_partition", "mismatched_panel"):
            row = hierarchical_panel("g1")
            if mutation == "missing_fact": del row["hierarchy"]["antigen_family"]
            if mutation == "missing_partition": del row["retrieval"]["context_clusters"]
            if mutation == "changed_partition": row["retrieval"]["context_clusters"]["group_by_evidence"] = {}
            if mutation == "mismatched_panel": row["hierarchy"] = dict(row["hierarchy"], parent_id="another")
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.f.consolidate([row], CATALOG)
        with self.assertRaisesRegex(ValueError, "Mixed hierarchy support scopes"):
            self.f.consolidate([hierarchical_panel("g1"), hierarchical_panel("g2", scope="strict_family")], CATALOG)

    def test_retrieval_components_cannot_split_declared_context_or_family(self):
        for scope in ("within_parent", "strict_family"):
            qh = hierarchy(family="query-family", cluster="query-cluster", scope=scope)
            r = dict(receipt(["g1", "g2"]), query_hierarchy=qh)
            for neighbor in r["neighbors"]:
                neighbor["hierarchy"] = hierarchy(family="source-family", cluster="source-cluster", scope=scope)
            if scope == "within_parent":
                r["context_clusters"] = partition("fresh", qh, {
                    "g1:reference": ("g1", "source-cluster"), "g2:reference": ("g2", "source-cluster")})
            with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, "Dependent source groups"):
                self.f._retrieval(r)
            for neighbor in r["neighbors"]: neighbor["support_component_id"] = "shared"
            r["independent_support_count"] = r["features"]["retrieval_effective_support"] = 1
            self.assertEqual(set(self.f._retrieval(r).values()), {"shared"})
            del r["neighbors"][0]["hierarchy"]
            with self.assertRaisesRegex(ValueError, "explicit evidence hierarchy"):
                self.f._retrieval(r)

    def contextual_result(self, method, group, *, history=(), supports=False, **retrieval_options):
        r = hierarchical_probe_receipt(group, **retrieval_options)
        plan = self.f.plan_probe(method, query(group), CATALOG, r, history=history)
        values = {"a1": 0., "a3": 1.} if supports else {"a1": 1., "a3": 0.}
        result = self.f.evaluate_probe(plan, lambda action: observation(group, action, values[action]))
        return plan, result

    def test_probe_rejects_training_cluster_and_exact_context_before_measurement(self):
        method = contextual_method()
        r = hierarchical_probe_receipt("fresh", assignments={"old:reference": ("old", "query-cluster")})
        with self.assertRaisesRegex(self.f.ProbeContextOverlap, "training evidence"):
            self.f.plan_probe(method, query(), CATALOG, r)
        q = dict(query(), context_id="ctx-old")
        with self.assertRaises(self.f.ProbeContextOverlap):
            self.f.plan_probe(method, q, CATALOG, hierarchical_probe_receipt("fresh"))

    def test_probe_plan_and_result_retain_bound_context_partition(self):
        method = contextual_method()
        plan, result = self.contextual_result(method, "fresh", supports=True)
        self.assertEqual(result["probe_dependence"], plan["probe_dependence"])
        event = self.f.lifecycle_event(method, [], probe=result)
        self.assertEqual(event["status"], "probe_supported")
        self.assertEqual(event["probe_component_by_group"], {"fresh": "fresh"})
        for mutation in ("missing", "wrong_context", "changed_partition"):
            changed = copy.deepcopy(result)
            if mutation == "missing": del changed["probe_dependence"]
            if mutation == "wrong_context": changed["probe_dependence"]["context_id"] = "ctx-other"
            if mutation == "changed_partition":
                changed["probe_dependence"]["context_clusters"]["group_by_evidence"]["query:fresh"] = "other"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.f.lifecycle_event(method, [], probe=changed)

    def test_dependent_probe_counterexamples_join_across_receipts_through_unprobed_groups(self):
        method, history = contextual_method(), []
        cases = [("p1", "local-1", {"bridge:reference": ("unprobed-bridge", "local-1")}),
                 ("p2", "local-2", {"bridge:reference": ("unprobed-bridge", "local-2")}),
                 ("p3", "local-3", {"p2:reference": ("p2", "local-3")})]
        for group, cluster, assignments in cases:
            _, result = self.contextual_result(method, group, history=history, cluster=cluster, assignments=assignments)
            history.append(self.f.lifecycle_event(method, history, probe=result))
        last = history[-1]
        self.assertEqual(last["counterexample_groups"], ["p1", "p2", "p3"])
        self.assertEqual(last["independent_counterexample_components"], 1)
        self.assertEqual(len(set(last["probe_component_by_group"].values())), 1)
        self.assertEqual(last["status"], "candidate")

    def test_same_local_cluster_label_in_unrelated_receipts_does_not_join_probes(self):
        method, history = contextual_method(), []
        for group in ("p1", "p2", "p3"):
            _, result = self.contextual_result(method, group, history=history, cluster="same-local-label")
            history.append(self.f.lifecycle_event(method, history, probe=result))
        self.assertEqual(history[-1]["independent_counterexample_components"], 3)
        self.assertEqual(history[-1]["status"], "downgraded")

    def test_probe_planning_composes_frozen_training_and_prior_receipt_edges(self):
        method = contextual_method(assignments={"bridge1:reference": ("bridge1", "training-cluster")})
        _, prior = self.contextual_result(method, "prior", supports=True, assignments={
            "bridge1:reference": ("bridge1", "bridge-local"), "bridge2:reference": ("bridge2", "bridge-local")})
        history = [self.f.lifecycle_event(method, [], probe=prior)]
        current = hierarchical_probe_receipt("fresh", assignments={"bridge2:reference": ("bridge2", "query-cluster")})
        self.f.plan_probe(method, query(), CATALOG, current)
        with self.assertRaises(self.f.ProbeContextOverlap):
            self.f.plan_probe(method, query(), CATALOG, current, history=history)

    def test_strict_family_probe_freshness_and_counterexamples_use_families(self):
        method = contextual_method(scope="strict_family", family="training-family")
        with self.assertRaises(self.f.ProbeContextOverlap):
            self.f.plan_probe(method, query(), CATALOG,
                hierarchical_probe_receipt("fresh", scope="strict_family", family="training-family"))
        history = []
        for group in ("p1", "p2", "p3"):
            _, result = self.contextual_result(method, group, history=history,
                                               scope="strict_family", family="new-family")
            history.append(self.f.lifecycle_event(method, history, probe=result))
        self.assertEqual(history[-1]["independent_counterexample_components"], 1)
        self.assertEqual(history[-1]["status"], "candidate")
        with self.assertRaisesRegex(ValueError, "Mixed D dependence scopes"):
            self.f.plan_probe(method, query(), CATALOG, hierarchical_probe_receipt("fresh"))

    def test_newly_revealed_training_connection_removes_development_support(self):
        method = contextual_method()
        _, first = self.contextual_result(method, "p1", supports=True)
        history = [self.f.lifecycle_event(method, [], probe=first)]
        self.assertEqual(history[-1]["status"], "probe_supported")
        _, second = self.contextual_result(method, "p2", history=history, assignments={
            "old:reference": ("old", "merged-old"), "p1:reference": ("p1", "merged-old")})
        last = self.f.lifecycle_event(method, history, probe=second)
        self.assertEqual(last["training_connected_probe_groups"], ["p1"])
        self.assertEqual(last["status"], "candidate")
        self.assertEqual(last["independent_counterexample_components"], 1)


if __name__ == "__main__":
    unittest.main()
