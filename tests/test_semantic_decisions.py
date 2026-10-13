"""Mock-only tests; also runnable with unittest without a pytest dependency."""

import unittest

from protein_memory.memory import semantic_decisions as semantic
from protein_memory.memory.procedure_skills import DISPLAY_FIELDS


class Audit:
    def __init__(self, choices=None, provider="laya", raises=False):
        self.choices = choices or {}
        self.provider = provider
        self.raises = raises
        self.calls = []

    def audit(self, point, state, questions):
        self.calls.append((point, state, questions))
        if self.raises:
            raise RuntimeError("offline")
        return dict(
            provider=self.provider, context_complete=True, answers={key: dict(choice=self.choices.get(key, "unassigned")) for key in questions}
        )


def observations(n=3):
    return [dict(case=i + 1, parent=0, position=i + 1, delta=(-1) ** i) for i in range(n)]


def method():
    return {key: "bounded condition" for key in DISPLAY_FIELDS}


class SemanticDecisionsTest(unittest.TestCase):
    def test_groups_contrasting_outcomes_without_dropping_any_fact(self):
        rows = observations()
        audit = Audit(dict(case_1="new_episode", case_2="case_1", case_3="new_episode"))
        result = semantic.group_evidence(audit, rows)
        self.assertEqual([entry["cases"] for entry in result["episodes"]], [[1, 2], [3]])
        self.assertEqual(result["observations"], rows)
        self.assertEqual(result["unassigned"], [])
        self.assertEqual(audit.calls[0][1]["observations"], semantic.compact(rows[:1]))

    def test_thirty_facts_all_comparisons_bounded(self):
        class Bounded(Audit):
            def audit(self, point, state, questions):
                key = next(iter(questions))
                self.choices[key] = next((c for c in questions[key]["criteria"] if c.startswith("case_")), "new_episode")
                return super().audit(point, state, questions)
        audit = Bounded()
        result = semantic.group_evidence(audit, observations(30))
        self.assertEqual(result["episodes"][0]["cases"], list(range(1, 31)))
        self.assertTrue(all(len(call[2]) == 1 for call in audit.calls))
        self.assertTrue(all(len(call[1]["observations"]["rows"]) <= 6 for call in audit.calls))
        self.assertEqual(result["observations"], observations(30))

    def test_future_reference_cannot_assign_but_later_valid_match_can(self):
        result = semantic.group_evidence(Audit(dict(case_1="case_3", case_2="case_1", case_3="case_2")), observations())
        self.assertEqual(result["episodes"], [])
        self.assertEqual(result["unassigned"], [1, 2, 3])
        first = semantic.group_evidence(Audit(dict(case_1="case_3")), observations(1))
        self.assertEqual(first["episodes"], [])
        self.assertEqual(first["unassigned"], [1])

    def test_non_laya_and_failures_do_not_assign(self):
        for audit in [Audit(dict(case_1="new_episode"), provider="rules"), Audit(raises=True)]:
            result = semantic.group_evidence(audit, observations(1))
            self.assertEqual(result["unassigned"], [1])

    def test_oversize_state_fails_closed_without_audit_or_truncation(self):
        audit = Audit()
        rows = [dict(case=1, data="x" * 24001)]
        result = semantic.group_evidence(audit, rows)
        self.assertEqual(result["observations"], rows)
        self.assertEqual(result["unassigned"], [1])
        self.assertEqual(audit.calls, [])

    def test_too_many_or_duplicate_cases_fail_closed(self):
        for rows in [observations(31), [dict(case=1), dict(case=1)], [dict(case=True)]]:
            audit = Audit()
            result = semantic.group_evidence(audit, rows)
            self.assertEqual(result["episodes"], [])
            self.assertEqual(result["observations"], rows)
            self.assertEqual(audit.calls, [])

    def test_existing_family_ids_are_exact_choices_and_extra_metadata_omitted(self):
        family = "root/" + "long-id" * 20
        audit = Audit(dict(decision="existing_" + family))
        result = semantic.method_relation(
            audit, observations(), method(), [dict(id=family, method=method(), private_source="must not reach state")]
        )
        self.assertEqual(result["method_id"], family)
        self.assertEqual(result["decision"], "existing_" + family)
        self.assertNotIn("private_source", audit.calls[0][1]["existing_methods"][0])

    def test_new_method_and_hold_have_no_family(self):
        for choice in ["new_method", "hold", "invented_family"]:
            result = semantic.method_relation(Audit(dict(decision=choice)), observations(), method(), [])
            self.assertIsNone(result["method_id"])
            self.assertEqual(result["decision"], choice if choice != "invented_family" else "hold")

    def test_duplicate_or_excess_families_and_state_budget_hold(self):
        entries = [dict(id="family", method=method())] * 2
        for existing in [entries, [dict(id=str(i), method=method()) for i in range(31)]]:
            audit = Audit(dict(decision="new_method"))
            self.assertEqual(semantic.method_relation(audit, [], method(), existing)["decision"], "hold")
            self.assertEqual(audit.calls, [])
        audit = Audit(dict(decision="new_method"))
        oversized = {**method(), "steps": "x" * 24001}
        result = semantic.method_relation(audit, observations(), oversized, [])
        self.assertEqual(result["decision"], "hold")
        self.assertEqual(audit.calls, [])

    def test_applicability_uses_context_and_all_facts(self):
        rows, context = observations(), dict(actual_sequence="ACD", parent=0)
        audit = Audit(dict(decision="applicable"))
        result = semantic.applicability(audit, context, method(), rows)
        self.assertEqual(result["decision"], "applicable")
        self.assertEqual(audit.calls[0][1]["parent_context"], context)
        self.assertEqual(audit.calls[0][1]["observations"], semantic.compact(rows[:2]))

    def test_applicability_defaults_uncertain(self):
        for audit in [
            Audit(raises=True),
            Audit(dict(decision="hold")),
            Audit(dict(decision="applicable"), provider="rules"),
        ]:
            self.assertEqual(semantic.applicability(audit, {}, method(), [])["decision"], "uncertain")
        self.assertEqual(
            semantic.applicability(Audit(dict(decision="not_applicable")), {}, method(), [])["decision"],
            "not_applicable",
        )

    def test_malformed_answers_are_fail_closed(self):
        for response in [
            None,
            [],
            {},
            dict(provider="laya", answers=None),
            dict(provider="laya", answers={"decision": {"choice": []}}),
        ]:

            class Malformed:
                def audit(self, *args):
                    return response

            self.assertEqual(semantic.applicability(Malformed(), {}, method(), [])["decision"], "uncertain")


if __name__ == "__main__":
    unittest.main()
