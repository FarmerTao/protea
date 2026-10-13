"""Framework-neutral tool descriptions and dispatcher with a fixed server identity.

Use definitions() with OpenAI-style tool registries, or parameters directly with
another registry. This adapter never creates storage or silently switches scopes.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import types
from typing import Union, get_args, get_origin, get_type_hints

from .everos import EverOSMemory

API_VERSION = "1.0"
OPERATIONS = frozenset(
    {
        "remember",
        "recall",
        "get",
        "sync",
        "status",
        "manage",
        "checkpoint",
        "context",
        "maintain",
        "evolve",
        "consult",
        "export_skill",
    }
)
DESCRIPTIONS = {
    "remember": "Save immutable original evidence; cite sources and preserve failed results.",
    "recall": "Retrieve text, ESM sequence or Foldseek interface hits; similarity is not biological success.",
    "get": "Expand an evidence ID and check its current governance state before use.",
    "sync": "Retry saved evidence delivery; submitted is not the same as indexed.",
    "status": "Inspect service capabilities and optional evidence delivery/index readiness.",
    "manage": "Govern facts, skills and lifecycle using explicit evidence; candidate skills are not executable.",
    "checkpoint": "Read or CAS-update goal, constraints, progress, next_step and evidence_ids before compaction.",
    "context": "Restore governed memory within a UTF-8 byte budget.",
    "maintain": "Sweep expiry, refresh lessons, and review due advice with Laya; original evidence remains auditable.",
    "evolve": "Observe structured runs, normalize interventions, consolidate, report adherence or validate skills. See data schema.",
    "consult": "Get same-target advice. Optional retrieval uses ESM/Foldseek sources then Laya applicability; only applicable items are returned. Unknown does not mean safe.",
    "export_skill": "Return SKILL.md only for an active validated skill; check live status before each use.",
}


EVALUATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["provenance", "metric", "direction", "min_delta", "pose_max", "basis", "settings"],
    "properties": {
        "provenance": {"type": "string", "description": "Evaluator and immutable version"},
        "metric": {"type": "string"},
        "direction": {"type": "string", "enum": ["higher", "lower"]},
        "min_delta": {"type": "number", "exclusiveMinimum": 0},
        "pose_max": {"type": "number", "minimum": 0},
        "basis": {"type": "string", "enum": ["predicted", "measured"]},
        "settings": {"type": "object", "description": "Exact evaluator configuration, seeds and aggregation"},
    },
}


def evolution_data_schema():
    text = {"type": "string"}
    observe = {
        name: dict(text)
        for name in (
            "run_id",
            "target",
            "experiment_group",
            "parent_id",
            "intervention_detail",
            "sequence",
            "structure_path",
            "notes",
        )
    }
    from .judgment import VOCABULARY

    observe.update(
        conditions={"type": "object"},
        evaluation=copy.deepcopy(EVALUATION_SCHEMA),
        scores={"type": "object", "additionalProperties": {"type": "number"}},
        intervention={"type": "string", "enum": list(VOCABULARY)},
        single_change={"type": "boolean"},
        irmsd_to_parent={"type": "number", "minimum": 0},
        procedure={"type": "array", "items": text},
        skill_trial={
            "type": "object",
            "required": ["skill_id", "success"],
            "additionalProperties": False,
            "properties": {"skill_id": text, "success": {"type": "boolean"}},
        },
    )

    def obj(description, properties, required):
        return {
            "type": "object",
            "description": description,
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }

    return {
        "description": "Choose the object matching action. All evidence comes from tools; never invent scores or validation outcomes.",
        "anyOf": [
            obj(
                "observe: a root needs experiment_group; a child needs parent_id. Paths are server-side.",
                observe,
                ["run_id", "target", "conditions", "evaluation", "scores"],
            ),
            obj("dream: completed task-local evidence only; creates unvalidated advisory procedures",
                {"task_id": text, "child_ids": {"type": "array", "items": text, "minItems": 1, "maxItems": 30},
                 "algorithm": {"type": "string", "enum": ["template-v2", "procedure-v3", "procedure-v4", "procedure-v5"], "description": "Default template-v2 supports 15 observations; procedure-v3/v4/v5 support 30; v4 adds Laya review/publication; v5 adds semantic episodes, method relations, and use-time applicability"},
                 "as_of": {"type": "string", "description": "Timezone-aware evidence cutoff, not in the future"}},
                ["task_id", "child_ids", "as_of"]),
            obj("procedural_advice: current registered parent; text only, no action override",
                {"parent_id": text, "intervention": {"type": "string", "enum": list(VOCABULARY)},
                 "max_bytes": {"type": "integer", "minimum": 0, "maximum": 24000}},
                ["parent_id", "intervention"]),
            obj("normalize", {"description": text}, ["description"]),
            obj("trial_skills", {"target": text, "sequence": text, "evaluation": EVALUATION_SCHEMA, "conditions": {"type": "object"}, "limit": {"type": "integer", "minimum": 1, "maximum": 10}}, ["target", "sequence", "evaluation", "conditions"]),
            obj(
                "consolidate",
                {
                    "retry_pending": {
                        "type": "boolean",
                        "description": "Re-evaluate pending/held decisions without new evidence",
                    }
                },
                [],
            ),
            obj(
                "feedback: first register the executed run",
                {
                    "consult_id": text,
                    "run_id": text,
                    "decisions": {
                        "type": "object",
                        "additionalProperties": {"type": "string", "enum": ["follow", "override", "unused"]},
                    },
                },
                ["consult_id", "run_id", "decisions"],
            ),
            obj(
                "validate: registered independent test evidence",
                {"skill_id": text, "evidence_id": text},
                ["skill_id", "evidence_id"],
            ),
        ],
    }


def _schema(annotation):
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        return {"anyOf": [_schema(arg) for arg in get_args(annotation)]}
    if annotation is type(None):
        return {"type": "null"}
    return {
        "type": {str: "string", int: "integer", float: "number", bool: "boolean", dict: "object", list: "array"}.get(
            origin or annotation, "object"
        )
    }


def operation_schema(operation):
    method = getattr(EverOSMemory, operation)
    hints = get_type_hints(method)
    properties, required = {}, []
    for name, parameter in inspect.signature(method).parameters.items():
        if name == "self" or parameter.kind == inspect.Parameter.VAR_KEYWORD:
            continue
        properties[name] = _schema(hints.get(name, str))
        if parameter.default is inspect.Parameter.empty:
            required.append(name)
    if operation in {"manage", "evolve"}:
        properties["data"] = {
            "type": "object",
            "description": "Operation-specific arguments; identity is fixed by the host.",
        }
        required.append("data")
    if operation == "evolve":
        properties["action"]["enum"] = ["observe", "normalize", "consolidate", "feedback", "validate", "trial_skills", "dream", "procedural_advice"]
        properties["data"] = evolution_data_schema()
    if operation == "consult":
        properties["evaluation"] = copy.deepcopy(EVALUATION_SCHEMA)
        properties["retrieval"] = {"anyOf": [{"type": "null"}, {
            "type": "object", "required": ["mode"], "additionalProperties": False,
            "properties": {
                "mode": {"type": "string", "enum": ["sequence", "structure"]},
                "sequence": {"type": "string"}, "structure_path": {"type": "string"},
                "embedding": {"type": "array", "items": {"type": "number"}},
                "embedding_model": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                "candidate_k": {"type": "integer", "minimum": 1, "maximum": 10000},
            }}]}

    if operation == "remember":
        for name, kind in {
            "kind": "string",
            "target": "string",
            "conditions": "object",
            "outcome": "object",
            "sources": "array",
            "sequence": "string",
            "structure_path": "string",
            "metadata": "object",
            "embedding": "array",
            "embedding_model": "string",
        }.items():
            properties[name] = {"type": kind}
    if operation == "recall":
        properties.update(
            sequence={"type": "string"},
            structure_path={"type": "string"},
            embedding={"type": "array", "items": {"type": "number"}},
            embedding_model={"type": "string"},
            candidate_k={"type": "integer", "minimum": 1, "maximum": 10000},
        )
        properties["mode"]["enum"] = ["text", "sequence", "structure"]
    for name, schema in properties.items():
        if schema.get("type") == "array" and "items" not in schema:
            schema["items"] = {"type": "number" if name == "embedding" else "string"}
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def tool_definitions():
    return [
        {
            "type": "function",
            "function": {
                "name": "memory_" + name,
                "description": DESCRIPTIONS[name],
                "parameters": operation_schema(name),
            },
        }
        for name in sorted(OPERATIONS)
    ]


class AgentTools:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def definitions():
        return copy.deepcopy(tool_definitions())

    def call(self, name: str, arguments: dict):
        operation = name.removeprefix("memory_")
        if not name.startswith("memory_") or operation not in OPERATIONS:
            raise ValueError("Unknown memory tool")
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be a JSON object")
        schema = operation_schema(operation)
        if set(arguments) - set(schema["properties"]) or set(schema["required"]) - set(arguments):
            raise ValueError("Unexpected or missing tool arguments")
        payload = dict(arguments)
        if operation in {"manage", "evolve"}:
            data = payload.pop("data")
            if not isinstance(data, dict) or "action" in data:
                raise ValueError("data must be an object without an action override")
            payload.update(data)
        return getattr(self.store, operation)(**payload)

    async def acall(self, name: str, arguments: dict):
        return await asyncio.to_thread(self.call, name, arguments)
