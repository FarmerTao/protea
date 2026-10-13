"""Bounded attempt ledger; failures and unattempted slots never reduce denominators.

Callers finalize only after their tool coroutines have ended/cancelled. Successful
execution is not scientific success: evaluation must supply the latter separately.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field


@dataclass
class ToolBudget:
    backbone_limit: int = 8
    sequence_limit: int = 16
    refold_limit: int = 16
    calls: list[dict] = field(default_factory=list)
    artifacts: dict[str, str] = field(default_factory=dict)
    _finalized: bool = field(default=False, init=False)

    def __post_init__(self):
        if any(type(n) is not int or n <= 0 for n in self.limits.values()):
            raise ValueError("Attempt limits must be positive integers")

    @property
    def limits(self) -> dict[str, int]:
        return {
            "generate_backbone": self.backbone_limit,
            "design_sequence": self.sequence_limit,
            "refold_sequence": self.refold_limit,
        }

    def _call(self, call_id: str) -> dict:
        call = next((x for x in self.calls if x["id"] == call_id), None)
        if call is None:
            raise ValueError("Unknown call identity")
        return call

    def status(self, call_id: str) -> str:
        """Lookup the exact call, independent of concurrent completion order."""
        return self._call(call_id)["status"]

    def reserve(self, tool: str, call_id: str, parent: str | None = None) -> dict:
        if self._finalized:
            raise ValueError("Finalized budget cannot be restarted")
        if tool not in self.limits:
            raise ValueError("Unknown scientific tool")
        if not call_id or any(x["id"] == call_id for x in self.calls):
            raise ValueError("Call identity must be new")
        index = sum(x["tool"] == tool for x in self.calls)
        if index >= self.limits[tool]:
            raise ValueError("Tool quota exhausted; failed calls are not refunded")
        needs = {"design_sequence": "backbone", "refold_sequence": "sequence"}
        if tool in needs and self.artifacts.get(parent) != needs[tool]:
            raise ValueError("Missing completed parent artifact in this arm")
        record = {"id": call_id, "tool": tool, "parent": parent, "slot": index, "status": "reserved"}
        self.calls.append(record)
        return dict(record)

    def finish(self, call_id: str, success: bool) -> None:
        call = self._call(call_id)
        if self._finalized or call["status"] != "reserved":
            raise ValueError("Only a reserved call can complete once")
        if type(success) is not bool:
            raise ValueError("Explicit boolean execution result required")
        call["status"] = "completed" if success else "failed"
        if success:
            self.artifacts[call_id] = {
                "generate_backbone": "backbone",
                "design_sequence": "sequence",
                "refold_sequence": "refold",
            }[call["tool"]]

    def fail_if_reserved(self, call_id: str, reason: str = "tool_exception") -> bool:
        """Settle only this call; never alter another call or refund an attempt."""
        call = self._call(call_id)
        if call["status"] != "reserved":
            return False
        self.finish(call_id, False)
        call["failure_reason"] = reason
        return True

    def snapshot(self) -> dict:
        """Every registered slot is explicit, including missing/not-attempted slots."""
        slots, counts = {}, {}
        for tool, limit in self.limits.items():
            actual = [deepcopy(x) for x in self.calls if x["tool"] == tool]
            slots[tool] = actual + [
                {"id": None, "tool": tool, "parent": None, "slot": i, "status": "not_attempted"}
                for i in range(len(actual), limit)
            ]
            counts[tool] = {
                s: sum(x["status"] == s for x in slots[tool])
                for s in ("completed", "failed", "reserved", "not_attempted")
            }
        return {
            "finalized": self._finalized,
            "limits": self.limits,
            "sequence_slot_denominator": self.sequence_limit,
            "slots": slots,
            "counts": counts,
            "execution_completed_is_not_evaluation_success": True,
        }

    def finalize(self) -> dict:
        """Seal once all coroutines ended; unfinished reservations become failures."""
        if not self._finalized:
            for call in self.calls:
                if call["status"] == "reserved":
                    self.fail_if_reserved(call["id"], "unfinished_at_run_end")
            self._finalized = True
        return self.snapshot()
