"""Applicability validation for evidence-backed skills.

Validates skills before use by checking evidence chain integrity and
applicability to the current context, then generates evidence-enriched
injection content.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from protein_memory.storage.skill_with_evidence import SkillWithEvidence


class ApplicabilityValidator:
    """Validates skill applicability before injection into agent context.

    Implements the three-step validation process:
    1. Verify evidence chain integrity
    2. Check applicability to current parent
    3. Generate evidence-enriched injection content
    """

    def __init__(
        self,
        *,
        min_applicability_rate: float = 0.5,
        min_similarity: float = 0.7,
        max_evidence_to_show: int = 3,
    ):
        """
        Args:
            min_applicability_rate: Minimum fraction of evidence that must be applicable
            min_similarity: Minimum sequence similarity for applicability
            max_evidence_to_show: Maximum evidence examples to include in injection
        """
        self.min_applicability_rate = min_applicability_rate
        self.min_similarity = min_similarity
        self.max_evidence_to_show = max_evidence_to_show

    def validate_before_use(
        self,
        skill: SkillWithEvidence,
        context: Dict,
    ) -> Dict:
        """Validate skill and generate injection content if applicable.

        Args:
            skill: Skill with evidence references
            context: Current context including "parent_sequence"

        Returns:
            Validation result with injection content or rejection reason
        """
        if skill.status not in {"advisory", "validated", "active"}:
            return {
                "should_use": False,
                "reason": "inactive_skill",
                "skill_id": skill.id,
            }
        declarations = skill.applicability or {}
        if declarations.get("requirements"):
            return {
                "should_use": False,
                "reason": "unverified_text_requirements",
                "skill_id": skill.id,
            }
        conditions = declarations.get(
            "conditions",
            {
                k: v
                for k, v in declarations.items()
                if k not in {"requirements", "limitations"}
            },
        )
        if not isinstance(conditions, dict):
            return {
                "should_use": False,
                "reason": "invalid_conditions",
                "skill_id": skill.id,
            }
        contexts = [conditions] + [
            {
                k: ref.context[k]
                for k in ("target", "protocol", "evaluation")
                if k in ref.context
            }
            for ref in skill.evidence_refs
        ]
        for required in contexts:
            for key, expected in required.items():
                actual = context.get(key)
                if key == "sequence_length":
                    actual = len(context.get("parent_sequence", ""))
                if isinstance(expected, dict) and set(expected) == {"min", "max"}:
                    matches = (
                        type(actual) in (int, float)
                        and expected["min"] <= actual <= expected["max"]
                    )
                else:
                    matches = actual is not None and actual == expected
                if not matches:
                    return {
                        "should_use": False,
                        "reason": "incompatible_condition:" + key,
                        "skill_id": skill.id,
                    }
        # Step 1: Verify evidence chain integrity
        chain_validation = skill.validate_evidence_chain()

        if not chain_validation["valid"]:
            return {
                "should_use": False,
                "reason": "evidence_chain_broken",
                "skill_id": skill.id,
                "details": chain_validation,
            }

        # Step 2: Check applicability to current context
        applicability = skill.check_applicability(
            context,
            min_applicability_rate=self.min_applicability_rate,
            min_similarity=self.min_similarity,
        )

        if not applicability["applicable"]:
            return {
                "should_use": False,
                "reason": "not_applicable",
                "skill_id": skill.id,
                "applicability_rate": applicability["applicability_rate"],
                "details": applicability,
            }

        # Step 3: Generate evidence-enriched injection
        injection = self._generate_injection(skill, context, applicability)

        return {
            "should_use": True,
            "skill_id": skill.id,
            "evidence_level": skill.evidence_level.value,
            "applicability_rate": applicability["applicability_rate"],
            "applicable_evidence_count": len(applicability["applicable_evidence"]),
            "injection": injection,
        }

    def _generate_injection(
        self,
        skill: SkillWithEvidence,
        context: Dict,
        applicability: Dict,
    ) -> str:
        """Generate evidence-enriched injection content.

        Args:
            skill: Validated skill
            context: Current context
            applicability: Applicability check results

        Returns:
            Formatted injection text
        """
        lines = []

        # Header
        lines.append(f"# Skill: {skill.description}")
        lines.append("")

        # Evidence level
        lines.append(f"## Evidence Level: {skill.evidence_level.value}")
        lines.append(
            f"Supported by {len(applicability['applicable_evidence'])} "
            f"applicable evidence references."
        )
        lines.append("")

        # Historical observations
        lines.append("## Historical Observations")
        lines.append("")

        applicable_refs = skill.get_applicable_evidence(context)

        # Show top N most relevant evidence
        for ref in applicable_refs[: self.max_evidence_to_show]:
            lines.append(f"- Case {ref.case_id}: Edit {self._format_edit(ref.edit)}")

            # Show sequence context
            pos = ref.edit.get("position")
            if pos is not None and ref.parent_sequence:
                context_start = max(0, pos - 5)
                context_end = min(len(ref.parent_sequence), pos + 6)
                seq_context = ref.parent_sequence[context_start:context_end]
                lines.append(f"  Parent: ...{seq_context}...")

            # Show outcome
            outcome = ref.outcome
            if outcome:
                outcome_str = ", ".join(f"{k}={v}" for k, v in outcome.items())
                lines.append(f"  Outcome: {outcome_str}")

            lines.append(f"  Kind: {ref.kind.value}")
            lines.append("")

        if len(applicable_refs) > self.max_evidence_to_show:
            lines.append(
                f"_(Plus {len(applicable_refs) - self.max_evidence_to_show} "
                f"more applicable cases)_"
            )
            lines.append("")

        # Why relevant to current parent
        lines.append("## Why Relevant to Current Parent")
        lines.append("")

        current_parent = context.get("parent_sequence", "")

        # Check specific positions mentioned in evidence
        positions_checked = set()
        for ref in applicable_refs:
            pos = ref.edit.get("position")
            if pos is not None and pos not in positions_checked:
                positions_checked.add(pos)
                if pos < len(current_parent):
                    current_res = current_parent[pos]
                    from_res = ref.edit.get("from")
                    if current_res == from_res:
                        # Stored positions are 0-based; residues are counted from 1.
                        lines.append(
                            f"- Your position {pos + 1} is '{current_res}' "
                            f"(matches historical evidence)"
                        )

        # Sequence similarity
        if applicable_refs:
            similarities = []
            for ref in applicable_refs:
                if ref.parent_sequence and current_parent:
                    sim = self._calculate_similarity(
                        ref.parent_sequence, current_parent
                    )
                    similarities.append(sim)

            if similarities:
                min_sim = min(similarities)
                max_sim = max(similarities)
                lines.append(
                    f"- Sequence similarity: {min_sim:.2f}-{max_sim:.2f} "
                    f"(all above threshold {self.min_similarity})"
                )

        # Applicability rate
        lines.append(
            f"- Applicable evidence: {applicability['applicability_rate']:.0%}"
        )
        lines.append("")

        # Uncertainties
        lines.append("## Uncertainties")
        lines.append("")

        # Evidence level warning
        if skill.evidence_level.value != "reusable_skill":
            lines.append(
                f"- This is {skill.evidence_level.value} level "
                f"(not fully validated as reusable_skill)"
            )

        # Non-applicable evidence
        non_applicable = len(skill.evidence_refs) - len(applicable_refs)
        if non_applicable > 0:
            lines.append(
                f"- {non_applicable} evidence refs not applicable to your sequence"
            )

        # Counterexamples
        counter_refs = [
            ref for ref in applicable_refs if ref.kind.value == "counterexample"
        ]
        if counter_refs:
            lines.append(
                f"- {len(counter_refs)} applicable counterexamples exist "
                f"(cases where similar edits failed)"
            )

        # Validation status
        if skill.evidence_level.value in ("single_observation", "robust_observation"):
            lines.append("- Independent validation: needed")

        lines.append("")

        # Actual skill content
        lines.append("## Recommended Approach")
        lines.append("")
        lines.append(skill.content)

        return "\n".join(lines)

    def _format_edit(self, edit: Dict) -> str:
        """Format edit dictionary as human-readable string."""
        if not edit:
            return "general"

        pos = edit.get("position")
        from_res = edit.get("from")
        to_res = edit.get("to")

        if pos is not None and from_res and to_res:
            return f"{from_res}{pos + 1}{to_res}"  # stored 0-based, printed 1-based
        elif pos is not None:
            return f"position {pos + 1}"
        else:
            return str(edit)

    def _calculate_similarity(self, seq1: str, seq2: str) -> float:
        """Calculate simple sequence identity."""
        if not seq1 or not seq2:
            return 0.0

        min_len = min(len(seq1), len(seq2))
        if min_len == 0:
            return 0.0

        matches = sum(1 for a, b in zip(seq1[:min_len], seq2[:min_len]) if a == b)
        return matches / min_len


def validate_skills_for_context(
    skills: List[SkillWithEvidence],
    context: Dict,
    validator: Optional[ApplicabilityValidator] = None,
) -> List[Dict]:
    """Validate multiple skills and return applicable ones with injections.

    Args:
        skills: List of skills to validate
        context: Current context
        validator: Optional validator instance (creates default if None)

    Returns:
        List of validation results for applicable skills only
    """
    if validator is None:
        validator = ApplicabilityValidator()

    results = []

    for skill in skills:
        result = validator.validate_before_use(skill, context)

        if result["should_use"]:
            results.append(result)

    return results


def filter_and_enrich_skills(
    skills: List[Dict],
    context: Dict,
    evidence_loader,
) -> List[Dict]:
    """Filter skills by applicability and enrich with evidence.

    This is a convenience function for integration with existing code
    that works with skill dictionaries rather than SkillWithEvidence objects.

    Args:
        skills: List of skill dictionaries
        context: Current context with parent_sequence
        evidence_loader: Function that loads evidence refs for a skill_id

    Returns:
        List of enriched skill dictionaries with injection content
    """
    from protein_memory.storage.skill_with_evidence import SkillWithEvidence

    validator = ApplicabilityValidator()
    enriched_skills = []

    for skill_dict in skills:
        # Load evidence references
        evidence_refs = evidence_loader(skill_dict["id"])

        if not evidence_refs:
            # No evidence - skip validation, use as-is
            enriched_skills.append(skill_dict)
            continue

        # Create SkillWithEvidence
        skill_with_evidence = SkillWithEvidence(
            id=skill_dict["id"],
            name=skill_dict.get("name", ""),
            description=skill_dict["description"],
            content=skill_dict["content"],
            evidence_level=skill_dict.get("evidence_level", "single_observation"),
            evidence_refs=evidence_refs,
            applicability=skill_dict.get("applicability", {}),
            source_case_ids=skill_dict.get("source_case_ids", []),
        )

        # Validate
        result = validator.validate_before_use(skill_with_evidence, context)

        if result["should_use"]:
            # Add injection content to skill
            enriched_skill = {
                **skill_dict,
                "injection": result["injection"],
                "evidence_level": result["evidence_level"],
                "applicability_rate": result["applicability_rate"],
                "applicable_evidence_count": result["applicable_evidence_count"],
            }
            enriched_skills.append(enriched_skill)

    return enriched_skills
