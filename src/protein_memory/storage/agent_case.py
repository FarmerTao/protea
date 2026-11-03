"""One AgentCase content schema, shared by ingestion, projections and learning."""

from __future__ import annotations

import json

from protein_memory.storage.serialization import canonical

SCHEMA = "agent_case_v2"
FIELDS = ("goal", "context", "steps", "result", "checks", "evidence_refs", "evidence")


def read_case(record, identity=None):
    """Read explicit structured content only; historical formats remain untouched."""
    metadata = record.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise ValueError("AgentCase metadata must be an object")
    candidates = [metadata.get("case")]
    if str(record.get("schema", "")).startswith("agent_case_v"):
        candidates.append({k: v for k, v in record.items() if k != "id"})
    try:
        value = json.loads(record.get("content") or "")
    except (TypeError, ValueError):
        value = None
    if isinstance(value, dict) and str(value.get("schema", "")).startswith(
        "agent_case_v"
    ):
        candidates.append(value)
    selected = None
    for case in candidates:
        if case is None:
            continue
        if not isinstance(case, dict):
            raise ValueError("AgentCase content must be an object")
        if case.get("schema") in (None, "workflow_case_v1", "agent_case_v1"):
            continue
        if case.get("schema") != SCHEMA:
            raise ValueError("Unsupported AgentCase schema")
        validate_case(case, identity)
        if selected is not None and canonical(selected) != canonical(case):
            raise ValueError("Conflicting explicit AgentCase content")
        selected = case
    return selected


def validate_case(case, identity=None):
    if set(case) - {"schema", "case_ref", "task_id", "binding_ref", *FIELDS} or not set(
        FIELDS
    ) <= set(case):
        raise ValueError(
            "AgentCase requires the seven unified fields (evidence, not lesson)"
        )
    if any(
        not isinstance(case[k], dict) for k in ("goal", "context", "result", "evidence")
    ):
        raise ValueError("AgentCase goal/context/result/evidence must be objects")
    if any(not isinstance(case[k], list) for k in ("steps", "checks", "evidence_refs")):
        raise ValueError("AgentCase steps/checks/evidence_refs must be lists")
    ref = case.get("case_ref", {})
    if not isinstance(ref, dict) or (
        identity and any(ref.get(k, identity[k]) != identity[k] for k in identity)
    ):
        raise ValueError("AgentCase ownership differs from configured identity")
    for key in ("task_id", "binding_ref"):
        if key in case and (not isinstance(case[key], str) or not case[key].strip()):
            raise ValueError(f"AgentCase {key} must be a nonempty string")
    if case.get("task_id"):
        import re

        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:@-]{0,199}", case["task_id"]):
            raise ValueError("Invalid task_id")
    if case["result"].get("goal_state") not in ("achieved", "not_achieved", "unknown"):
        raise ValueError("Invalid AgentCase goal_state")
    conditions = case["context"].get("conditions", {})
    if not isinstance(conditions, dict) or not isinstance(
        conditions.get("target", ""), str
    ):
        raise ValueError("AgentCase conditions must be an object with a string target")
    applicability = case["evidence"].get("applicability", {})
    if not isinstance(applicability, (dict, str)):
        raise ValueError("AgentCase applicability must be an object or string")
    if (
        isinstance(applicability, dict)
        and "requires_biological_match" in applicability
        and type(applicability["requires_biological_match"]) is not bool
    ):
        raise ValueError("requires_biological_match must be boolean")

    ids = {}
    for key in ("steps", "checks", "evidence_refs"):
        values = case[key]
        if any(
            not isinstance(v, dict)
            or not isinstance(v.get("id"), str)
            or not v["id"].strip()
            for v in values
        ):
            raise ValueError(f"AgentCase {key} entries need nonempty IDs")
        ids[key] = {v["id"] for v in values}
        if len(ids[key]) != len(values):
            raise ValueError(f"Duplicate AgentCase {key} ID")
    for ref in case["evidence_refs"]:
        if not any(
            isinstance(ref.get(k), str) and ref[k].strip()
            for k in (
                "asset_ref",
                "tool_run_ref",
                "evaluation_ref",
                "bundle_ref",
                "derivation_ref",
                "artifact_id",
            )
        ):
            if ref.get("kind") not in ("sequence", "structure") or not any(
                isinstance(ref.get(k), str) and ref[k].strip()
                for k in ("sequence", "locator", "path")
            ):
                raise ValueError(
                    "AgentCase evidence references require an explicit source"
                )
    for item in case["steps"] + case["checks"] + [case["evidence"]]:
        refs = item.get("evidence_ref_ids", [])
        if not isinstance(refs, list) or any(
            not isinstance(r, str) or r not in ids["evidence_refs"] for r in refs
        ):
            raise ValueError("Unknown AgentCase evidence reference")
    checks = case["evidence"].get("check_ids", [])
    if not isinstance(checks, list) or any(
        not isinstance(c, str) or c not in ids["checks"] for c in checks
    ):
        raise ValueError("Unknown AgentCase check reference")
    criteria = case["goal"].get("acceptance_criteria_ref")
    if criteria is not None and (
        not isinstance(criteria, str) or criteria not in ids["evidence_refs"]
    ):
        raise ValueError("Unknown AgentCase acceptance criteria reference")
    for check in case["checks"]:
        if check.get("basis") not in (
            "execution",
            "computational",
            "prediction",
            "experiment",
        ):
            raise ValueError("Invalid AgentCase check basis")
        if check.get("status") not in (
            "passed",
            "failed",
            "unavailable",
            "not_checked",
        ):
            raise ValueError("Invalid AgentCase check status")
        if check["status"] == "passed" and not check.get("evidence_ref_ids"):
            raise ValueError("Passed AgentCase checks require evidence references")
    # shortcut: references are submitted claims, verify registered bindings when the archive/outbox is implemented.


def sections(case):
    """Lossless, deterministic EverOS projection; retain the full case for events."""
    return {
        "TaskIntent": canonical({k: case[k] for k in ("goal", "context")}),
        "Approach": canonical(case),
        "KeyInsight": canonical(case["evidence"]),
    }


def execution_case(messages):
    """Wrap observed messages without inventing a goal, outcome or validation."""
    return {
        "schema": SCHEMA,
        "goal": {"problem": "", "completion_criteria": []},
        "context": {},
        "steps": [
            {"id": f"step-{i}", "observed": message, "evidence_ref_ids": []}
            for i, message in enumerate(messages, 1)
        ],
        "result": {"goal_state": "unknown", "change": ""},
        "checks": [],
        "evidence_refs": [],
        "evidence": {
            "summary": "",
            "limits": ["Unassessed execution transcript"],
            "check_ids": [],
            "evidence_ref_ids": [],
        },
    }


def requires_biology(record):
    case = read_case(record)
    if case is None:
        from protein_memory.storage.artifacts import is_design

        return is_design(record)
    applicability = case["evidence"].get("applicability")
    return (
        applicability.get("requires_biological_match")
        if isinstance(applicability, dict)
        else None
    )
