"""Evidence references for skill provenance and applicability checking.

Each evidence reference traces a skill back to specific cases with complete
sequences, edits, and outcomes, enabling validation before use.
"""

from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional, Tuple


class EvidenceLevel(Enum):
    """Evidence strength levels determining decision confidence.

    Each level requires progressively more evidence and supports stronger claims.
    """

    SINGLE_OBSERVATION = "single_observation"
    # Supports: "In this parent, these mutations improved predicted loss"
    # Requires: Complete parent/child sequences, successful scoring, run records

    ROBUST_OBSERVATION = "robust_observation"
    # Supports: "This improvement persists across independent re-evaluations"
    # Requires: Independent re-evaluation with variance estimates

    CONDITIONAL_EXPERIENCE = "conditional_experience"
    # Supports: "For parents meeting these conditions, this edit type shows promise"
    # Requires: Multiple parents with supporting and counterexamples

    REUSABLE_SKILL = "reusable_skill"
    # Supports: "Within defined scope, this strategy reliably improves outcomes"
    # Requires: Independent tests and ablation studies


class EvidenceKind(Enum):
    """Classification of evidence role"""

    SUPPORTING = "supporting"
    COUNTEREXAMPLE = "counterexample"
    NEUTRAL = "neutral"


class EvidenceReference:
    """Single evidence reference linking a skill to a specific case observation.

    Preserves complete sequences and edits to enable reconstruction and
    applicability checking against new parents.
    """

    def __init__(
        self,
        id: str,
        case_id: str,
        kind: EvidenceKind | str,
        edit: Dict,  # {"position": 102, "from": "D", "to": "F", "chain": "H"}
        parent_sequence: str,
        child_sequence: str,
        outcome: Dict,  # {"loss_change": -2.3, "success": True, ...}
        artifacts: Optional[Dict] = None,  # {"structure": "path.pdb", "msa": ...}
        context: Optional[Dict] = None,  # {"cdr_region": "CDR3", "protocol": ...}
    ):
        self.id = id
        self.case_id = case_id
        self.kind = EvidenceKind(kind) if isinstance(kind, str) else kind
        self.edit = edit
        self.parent_sequence = parent_sequence
        self.child_sequence = child_sequence
        self.outcome = outcome
        self.artifacts = artifacts or {}
        self.context = context or {}

    def reconstruct_edits(self) -> List[Dict]:
        """Reconstruct all edits from parent/child sequence alignment.

        Returns:
            List of edit dicts: [{"position": 102, "from": "D", "to": "F"}, ...]

        Raises:
            ValueError: If sequences are missing or alignment fails
        """
        if not self.parent_sequence or not self.child_sequence:
            raise ValueError(f"Missing sequences in evidence {self.id}")

        if len(self.parent_sequence) != len(self.child_sequence):
            raise ValueError(
                f"Sequence length mismatch in evidence {self.id}: "
                f"parent={len(self.parent_sequence)}, child={len(self.child_sequence)}"
            )

        edits = []
        for pos, (parent_res, child_res) in enumerate(
            zip(self.parent_sequence, self.child_sequence)
        ):
            if parent_res != child_res:
                edits.append(
                    {
                        "position": pos,
                        "from": parent_res,
                        "to": child_res,
                    }
                )

        # Verify declared edit is present
        if self.edit:
            declared_pos = self.edit.get("position")
            declared_from = self.edit.get("from")
            declared_to = self.edit.get("to")

            if declared_pos is not None and declared_from and declared_to:
                found = any(
                    e["position"] == declared_pos
                    and e["from"] == declared_from
                    and e["to"] == declared_to
                    for e in edits
                )
                if not found:
                    raise ValueError(
                        f"Declared edit {declared_from}{declared_pos}{declared_to} "
                        f"not found in sequence alignment for evidence {self.id}"
                    )

        return edits

    def is_applicable_to(
        self, current_parent: str, *, min_similarity: float = 0.7
    ) -> Tuple[bool, str]:
        """Check if this evidence is applicable to a new parent sequence.

        Args:
            current_parent: Current parent sequence to check against

        Returns:
            (is_applicable, reason): Boolean and explanation string
        """
        if not current_parent:
            return False, "no_current_parent_sequence"

        if len(current_parent) != len(self.parent_sequence):
            return False, "positional_applicability_requires_equal_length"
        # Check 1: Position exists
        pos = self.edit.get("position")
        if pos is not None:
            if type(pos) is not int or pos < 0 or pos >= len(current_parent):
                return (
                    False,
                    f"position_{pos}_out_of_range(parent_length={len(current_parent)})",
                )

        # Check 2: Original residue matches
        from_res = self.edit.get("from")
        to_res = self.edit.get("to")

        if pos is not None and from_res:
            if pos >= len(current_parent):
                return False, f"position_{pos}_out_of_range"

            current_res = current_parent[pos]

            if current_res != from_res:
                # Special case: already mutated to target
                if to_res and current_res == to_res:
                    return False, f"already_{to_res}_at_{pos}"
                else:
                    return (
                        False,
                        f"different_residue_at_{pos}(expected={from_res},found={current_res})",
                    )

        # Check 3: Sequence similarity
        similarity = self._sequence_similarity(self.parent_sequence, current_parent)

        if similarity < min_similarity:
            return False, f"low_similarity({similarity:.2f})"

        # Check 4: Length compatibility
        len_diff = abs(len(self.parent_sequence) - len(current_parent))
        if len_diff > 10:
            return False, f"length_mismatch(diff={len_diff})"

        return True, f"applicable(similarity={similarity:.2f})"

    def _sequence_similarity(self, seq1: str, seq2: str) -> float:
        """Calculate simple sequence identity."""
        if not seq1 or not seq2:
            return 0.0

        min_len = min(len(seq1), len(seq2))
        if min_len == 0:
            return 0.0

        matches = sum(1 for a, b in zip(seq1[:min_len], seq2[:min_len]) if a == b)
        return matches / min_len

    def to_dict(self) -> Dict:
        """Serialize to dictionary for storage."""
        return {
            "id": self.id,
            "case_id": self.case_id,
            "kind": self.kind.value,
            "edit": self.edit,
            "parent_sequence": self.parent_sequence,
            "child_sequence": self.child_sequence,
            "outcome": self.outcome,
            "artifacts": self.artifacts,
            "context": self.context,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> EvidenceReference:
        """Deserialize from dictionary."""
        return cls(
            id=data["id"],
            case_id=data["case_id"],
            kind=data["kind"],
            edit=data["edit"],
            parent_sequence=data["parent_sequence"],
            child_sequence=data["child_sequence"],
            outcome=data["outcome"],
            artifacts=data.get("artifacts"),
            context=data.get("context"),
        )


def extract_evidence_from_case(case: Dict) -> List[EvidenceReference]:
    """Extract evidence references from a case record.

    Args:
        case: Case dictionary with sequences and outcomes

    Returns:
        List of EvidenceReference objects
    """
    from protein_memory.storage.agent_case import read_case

    evidence_refs = []

    # Read unified case format
    unified = read_case(case)
    if not unified:
        return evidence_refs

    # Extract parent/child sequences
    parent_seq = None
    child_seq = None

    # Try to extract from context or steps
    context = unified.get("context", {})
    if "parent_sequence" in context:
        parent_seq = context["parent_sequence"]
    if "child_sequence" in context:
        child_seq = context["child_sequence"]

    # Try to extract from result
    result = unified.get("result", {})
    if not parent_seq and "parent_sequence" in result:
        parent_seq = result["parent_sequence"]
    if not child_seq and "child_sequence" in result:
        child_seq = result["child_sequence"]

    # If no sequences found, can't create evidence
    if not parent_seq or not child_seq:
        return evidence_refs

    # Extract outcome
    outcome = {
        "goal_state": result.get("goal_state", "unknown"),
        "success": result.get("goal_state") == "achieved",
    }

    # Try to extract quantitative outcomes
    if "change" in result:
        outcome["change"] = result["change"]
    if "loss_change" in result:
        outcome["loss_change"] = result["loss_change"]

    # Extract artifacts
    artifacts = {}
    for ref in case.get("artifact_refs", []):
        if ref.get("kind") == "structure":
            artifacts["structure"] = ref.get("path")
        elif ref.get("kind") == "sequence":
            artifacts["sequence"] = ref.get("sequence")

    # Reconstruct edits
    try:
        edits = []
        if len(parent_seq) == len(child_seq):
            for pos, (p, c) in enumerate(zip(parent_seq, child_seq)):
                if p != c:
                    edits.append({"position": pos, "from": p, "to": c})
    except Exception:
        edits = []

    # Create evidence reference for each edit
    kind = (
        EvidenceKind.SUPPORTING
        if outcome.get("success")
        else EvidenceKind.COUNTEREXAMPLE
    )

    for i, edit in enumerate(edits):
        ref = EvidenceReference(
            id=f"ev_{case['id']}_{edit['position']}",
            case_id=case["id"],
            kind=kind,
            edit=edit,
            parent_sequence=parent_seq,
            child_sequence=child_seq,
            outcome=outcome,
            artifacts=artifacts,
            context=context,
        )
        evidence_refs.append(ref)

    # If no edits found but we have sequences, create a general reference
    if not edits:
        ref = EvidenceReference(
            id=f"ev_{case['id']}_general",
            case_id=case["id"],
            kind=kind,
            edit={},
            parent_sequence=parent_seq,
            child_sequence=child_seq,
            outcome=outcome,
            artifacts=artifacts,
            context=context,
        )
        evidence_refs.append(ref)

    return evidence_refs
