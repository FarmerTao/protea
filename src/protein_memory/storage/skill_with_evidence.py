"""Skills with evidence references for provenance and validation.

Extends the basic skill model with evidence chains, enabling validation,
applicability checking, and automatic evidence level determination.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from protein_memory.storage.evidence_reference import (
    EvidenceLevel,
    EvidenceReference,
)


class SkillWithEvidence:
    """Skill annotated with traceable evidence references.

    Each skill maintains:
    - Evidence references linking to source cases
    - Evidence level indicating claim strength
    - Validation status of evidence chain
    - Applicability conditions
    """

    def __init__(
        self,
        id: str,
        name: str,
        description: str,
        content: str,
        evidence_level: EvidenceLevel | str,
        evidence_refs: List[EvidenceReference],
        applicability: Dict,
        source_case_ids: List[str],
        status: str = "advisory",
        revision: int = 1,
    ):
        self.id = id
        self.name = name
        self.description = description
        self.content = content
        self.evidence_level = (
            EvidenceLevel(evidence_level)
            if isinstance(evidence_level, str)
            else evidence_level
        )
        self.evidence_refs = evidence_refs
        self.applicability = applicability
        self.source_case_ids = source_case_ids
        self.status = status
        self.revision = revision

    def validate_evidence_chain(self) -> Dict:
        """Validate evidence chain integrity and sufficiency.

        Returns:
            Validation report with issues and statistics
        """
        issues = []

        # Check 1: Evidence count meets level requirements
        min_required = {
            EvidenceLevel.SINGLE_OBSERVATION: 1,
            EvidenceLevel.ROBUST_OBSERVATION: 2,
            EvidenceLevel.CONDITIONAL_EXPERIENCE: 5,
            EvidenceLevel.REUSABLE_SKILL: 10,
        }

        required_count = min_required.get(self.evidence_level, 1)
        if len(self.evidence_refs) < required_count:
            issues.append(
                f"insufficient_evidence: need {required_count}, have {len(self.evidence_refs)}"
            )

        # Check 2: All evidence can reconstruct edits
        reconstruction_failures = []
        for ref in self.evidence_refs:
            try:
                edits = ref.reconstruct_edits()
                if not edits:
                    reconstruction_failures.append(f"{ref.id}: no_edits_found")
            except Exception as e:
                reconstruction_failures.append(f"{ref.id}: {str(e)}")

        if reconstruction_failures:
            issues.append(
                f"reconstruction_failures: {len(reconstruction_failures)} refs"
            )

        # Check 3: Evidence diversity
        unique_cases = len(set(ref.case_id for ref in self.evidence_refs))
        unique_parents = len(set(ref.parent_sequence for ref in self.evidence_refs))

        if self.evidence_level in (
            EvidenceLevel.CONDITIONAL_EXPERIENCE,
            EvidenceLevel.REUSABLE_SKILL,
        ):
            if unique_parents < 3:
                issues.append(
                    f"insufficient_diversity: only {unique_parents} unique parents"
                )

        # Check 4: Support vs counterexample ratio
        supporting = [r for r in self.evidence_refs if r.kind.value == "supporting"]
        counter = [r for r in self.evidence_refs if r.kind.value == "counterexample"]

        if supporting and counter:
            ratio = len(supporting) / len(counter)
            if ratio < 2.0:
                issues.append(f"weak_support_ratio: {ratio:.2f} (need >= 2.0)")
        elif not supporting:
            issues.append("no_supporting_evidence")

        return {
            "valid": len(issues) == 0,
            "issues": issues,
            "evidence_count": len(self.evidence_refs),
            "unique_cases": unique_cases,
            "unique_parents": unique_parents,
            "supporting_count": len(supporting),
            "counterexample_count": len(counter),
            "reconstruction_failures": reconstruction_failures,
        }

    def check_applicability(
        self, context: Dict, *, min_applicability_rate=0.5, min_similarity=0.7
    ) -> Dict:
        """Check if skill is applicable to current context.

        Args:
            context: Current context with "parent_sequence" and optional fields

        Returns:
            Applicability report with rate and reasons
        """
        current_parent = context.get("parent_sequence")
        if not current_parent:
            return {
                "applicable": False,
                "applicability_rate": 0.0,
                "reason": "no_parent_sequence_in_context",
                "applicable_evidence": [],
                "non_applicable_reasons": [],
            }

        # Check each evidence reference
        applicable_evidence = []
        non_applicable_reasons = []

        for ref in self.evidence_refs:
            is_applicable, reason = ref.is_applicable_to(
                current_parent, min_similarity=min_similarity
            )

            if is_applicable:
                applicable_evidence.append(
                    {
                        "evidence_id": ref.id,
                        "reason": reason,
                        "edit": ref.edit,
                    }
                )
            else:
                non_applicable_reasons.append(
                    {
                        "evidence_id": ref.id,
                        "reason": reason,
                        "edit": ref.edit,
                    }
                )

        # Calculate applicability rate
        applicability_rate = (
            len(applicable_evidence) / len(self.evidence_refs)
            if self.evidence_refs
            else 0.0
        )

        # Determine overall applicability (need >= 50% applicable)
        applicable = applicability_rate >= min_applicability_rate

        return {
            "applicable": applicable,
            "applicability_rate": applicability_rate,
            "applicable_evidence": applicable_evidence,
            "non_applicable_reasons": non_applicable_reasons,
            "threshold": min_applicability_rate,
        }

    def get_applicable_evidence(self, context: Dict) -> List[EvidenceReference]:
        """Get only the evidence references applicable to current context.

        Args:
            context: Current context with parent_sequence

        Returns:
            List of applicable evidence references
        """
        applicability = self.check_applicability(context)

        applicable_ids = {
            ev["evidence_id"] for ev in applicability["applicable_evidence"]
        }

        return [ref for ref in self.evidence_refs if ref.id in applicable_ids]

    def to_dict(self) -> Dict:
        """Serialize to dictionary for storage."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "content": self.content,
            "evidence_level": self.evidence_level.value,
            "evidence_refs": [ref.to_dict() for ref in self.evidence_refs],
            "applicability": self.applicability,
            "source_case_ids": self.source_case_ids,
            "status": self.status,
            "revision": self.revision,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> SkillWithEvidence:
        """Deserialize from dictionary."""
        evidence_refs = [
            EvidenceReference.from_dict(ref_data)
            for ref_data in data.get("evidence_refs", [])
        ]

        return cls(
            id=data["id"],
            name=data.get("name", ""),
            description=data["description"],
            content=data["content"],
            evidence_level=data.get("evidence_level", "single_observation"),
            evidence_refs=evidence_refs,
            applicability=data.get("applicability", {}),
            source_case_ids=data.get("source_case_ids", []),
            status=data.get("status", "advisory"),
            revision=data.get("revision", 1),
        )


def determine_evidence_level(
    evidence_refs: List[EvidenceReference],
    cases: Optional[List[Dict]] = None,
) -> EvidenceLevel:
    """Automatically determine evidence level based on reference quality.

    Args:
        evidence_refs: List of evidence references
        cases: Optional original case records for additional metadata

    Returns:
        Appropriate EvidenceLevel
    """
    if not evidence_refs:
        return EvidenceLevel.SINGLE_OBSERVATION

    # Count unique parents
    unique_parents = len(set(ref.parent_sequence for ref in evidence_refs))

    # Check for independent validation
    has_independent_test = False
    if cases:
        has_independent_test = any(
            case.get("metadata", {}).get("is_validation_run", False) for case in cases
        )

    # Check for repeated evaluations
    has_repeats = False
    if cases:
        has_repeats = any(
            case.get("metadata", {}).get("repeat_count", 1) > 1 for case in cases
        )

    # Determine level
    if has_independent_test and unique_parents >= 10:
        return EvidenceLevel.REUSABLE_SKILL
    elif unique_parents >= 5:
        return EvidenceLevel.CONDITIONAL_EXPERIENCE
    elif has_repeats or len(evidence_refs) >= 2:
        return EvidenceLevel.ROBUST_OBSERVATION
    else:
        return EvidenceLevel.SINGLE_OBSERVATION


def generate_applicability_conditions(evidence_refs: List[EvidenceReference]) -> Dict:
    """Generate applicability conditions from evidence patterns.

    Analyzes evidence to extract common conditions and constraints.

    Args:
        evidence_refs: List of evidence references

    Returns:
        Applicability conditions dictionary
    """
    if not evidence_refs:
        return {"requirements": [], "conditions": {}}

    conditions = {
        "requirements": [],
        "conditions": {},
        "limitations": [],
    }

    # Extract sequence length range
    seq_lengths = [len(ref.parent_sequence) for ref in evidence_refs]
    if seq_lengths:
        conditions["conditions"]["sequence_length"] = {
            "min": min(seq_lengths),
            "max": max(seq_lengths),
        }

    # Extract position ranges (where edits occur)
    positions = [
        ref.edit.get("position")
        for ref in evidence_refs
        if ref.edit.get("position") is not None
    ]
    if positions:
        conditions["conditions"]["edit_positions"] = {
            "min": min(positions),
            "max": max(positions),
        }

    # Extract common context requirements
    contexts = [ref.context for ref in evidence_refs if ref.context]
    if contexts:
        # Find common context keys
        common_keys = set(contexts[0].keys())
        for ctx in contexts[1:]:
            common_keys &= set(ctx.keys())

        for key in common_keys:
            values = [ctx[key] for ctx in contexts if key in ctx]
            # If all values are the same, it's a requirement
            if len(set(str(v) for v in values)) == 1:
                conditions["requirements"].append(f"{key}={values[0]}")

    # Extract limitations from counterexamples
    counterexamples = [
        ref for ref in evidence_refs if ref.kind.value == "counterexample"
    ]
    if counterexamples:
        conditions["limitations"].append(
            f"Observed {len(counterexamples)} failure cases - review before applying"
        )

    return conditions
