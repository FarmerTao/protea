"""Canonical MCP tool surface for external agents.

One spec, one dispatch table. Both the environment-configured stdio/HTTP server
and the injected-store compatibility host build their tools from this module, so
the two cannot drift.

Contract rules:

* External agents get read/consult tools only. Scientific evidence is written by
  the trusted Harness path, never through MCP.
* Identity (user/agent/app/project/scope) is bound by the process configuration.
  It is never a tool argument, so a model cannot address another partition.
* ``protein_get_recommendations`` may consolidate design cases and records a
  consultation receipt; it is not advertised as read-only.
"""

from __future__ import annotations

import os
from copy import deepcopy
from dataclasses import dataclass

VOCABULARY = (
    "add_disulfide",
    "change_hotspot",
    "swap_scaffold",
    "adjust_loop",
    "tune_mpnn_temp",
    "truncate_tail",
    "rigidify_hinge",
    "change_length",
    "resample",
    "other",
)

# Moved here from the removed adapters/agent_tools.py; this module is its only user.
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

CORE_TOOLS = (
    "protein_check_status",
    "protein_search_history",
    "protein_get_evidence",
    "protein_get_recommendations",
)
OPTIONAL_TOOLS = ("protein_export_skill",)
ADMIN_TOOLS = ("protein_distillation_status", "protein_distillation_skills")

PROFILES = {
    "core": CORE_TOOLS,
    "standard": CORE_TOOLS + OPTIONAL_TOOLS,
    "admin": CORE_TOOLS + OPTIONAL_TOOLS + ADMIN_TOOLS,
}
DEFAULT_PROFILE = "standard"

_ACTIVE_PROFILE: str | None = None

# Never accepted from a model. Rejected explicitly before JSON-schema validation
# so the error names the offending field instead of "additional properties".
FORBIDDEN_ARGUMENTS = frozenset(
    {"user_id", "agent_id", "app_id", "project_id", "scope", "tenant", "dataset"}
)

# Operations that must not be reachable through an external MCP surface.
WRITE_OPERATIONS = frozenset(
    {
        "remember",
        "evolve",
        "observe",
        "manage",
        "checkpoint",
        "context",
        "sync",
        "maintain",
        "consolidate",
        "delete",
    }
)


def schema(properties: dict, required=()) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


TEXT = {"type": "string", "minLength": 1}


@dataclass(frozen=True)
class ToolSpec:
    description: str
    parameters: dict
    read_only: bool


TOOL_SPECS: dict[str, ToolSpec] = {
    "protein_check_status": ToolSpec(
        "Check identity, health, evidence counts and available skills. Identity is fixed "
        "by the server configuration and cannot be selected by arguments.",
        schema({}),
        True,
    ),
    "protein_search_history": ToolSpec(
        "Search recorded protein evidence by text, sequence or structure. Returns content, "
        "IDs, provenance and governance state. Retrieval similarity is not biological "
        "success; expand relevant IDs with protein_get_evidence before relying on them.",
        schema(
            {
                "target": TEXT,
                "query": TEXT,
                "mode": {
                    "type": "string",
                    "enum": ["text", "sequence", "structure"],
                    "default": "text",
                },
                "sequence": TEXT,
                "sequence_role": TEXT,
                "structure_path": TEXT,
                "structure_role": TEXT,
                "chain_roles": {
                    "type": "object",
                    "minProperties": 1,
                    "propertyNames": TEXT,
                    "additionalProperties": {"type": "string", "enum": ["antigen", "binder"]},
                },
                "conditions": {"type": "object"},
                "protocol": TEXT,
                "top_k": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 5,
                },
            },
            ("target", "query"),
        ),
        True,
    ),
    "protein_get_evidence": ToolSpec(
        "Expand one returned evidence ID, including full content and governance. "
        "Check the governance state before using any claim.",
        schema({"memory_id": TEXT}, ("memory_id",)),
        True,
    ),
    "protein_get_recommendations": ToolSpec(
        "Consult validated design cases and skills for the exact target, conditions, intervention and "
        "evaluation protocol supplied by the host. This is NOT read-only: it may "
        "consolidate cases and always records a consultation receipt. Empty advice is "
        "valid; never invent settings.",
        schema(
            {
                "target": TEXT,
                "conditions": {"type": "object"},
                "intervention": {"type": "string", "enum": list(VOCABULARY)},
                "evaluation": deepcopy(EVALUATION_SCHEMA),
                "top_k": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "default": 5,
                },
            },
            ("target", "conditions", "intervention", "evaluation"),
        ),
        False,
    ),
    "protein_export_skill": ToolSpec(
        "Export one active validated legacy skill as markdown. May consolidate cases and "
        "is therefore not read-only. Requires a real skill ID; zero skills is valid.",
        schema({"memory_id": TEXT}, ("memory_id",)),
        False,
    ),
    "protein_distillation_status": ToolSpec(
        "Read cluster/Dream job and publication states for one exact protocol. "
        "Does not enqueue or retry work. Admin profile only.",
        schema({"protocol": TEXT}, ("protocol",)),
        True,
    ),
    "protein_distillation_skills": ToolSpec(
        "Read advisory cluster/Dream skill revisions for one exact protocol. "
        "Publication is historical replay, not prospective or biological validation. "
        "Admin profile only.",
        schema({"protocol": TEXT}, ("protocol",)),
        True,
    ),
}


def resolve_profile(name: str | None = None) -> str:
    value = (
        name
        or _ACTIVE_PROFILE
        or os.environ.get("PROTEA_MCP_PROFILE")
        or DEFAULT_PROFILE
    ).strip().lower()
    if value not in PROFILES:
        raise ValueError(
            "Unknown MCP profile; expected one of: " + ", ".join(sorted(PROFILES))
        )
    return value


def set_profile(name: str | None) -> None:
    """Pin the profile for this process (None restores environment/default resolution)."""
    global _ACTIVE_PROFILE
    _ACTIVE_PROFILE = resolve_profile(name) if name else None


def tool_names(profile: str | None = None) -> tuple[str, ...]:
    return PROFILES[resolve_profile(profile)]


def definitions(profile: str | None = None) -> list[dict]:
    """Tool definitions without any MCP-library types, so both hosts can consume them."""
    result = []
    for name in tool_names(profile):
        spec = TOOL_SPECS[name]
        result.append(
            {
                "name": name,
                "description": spec.description,
                "parameters": deepcopy(spec.parameters),
                "read_only": spec.read_only,
            }
        )
    return result


def validate_arguments(name: str, arguments: dict) -> None:
    import jsonschema

    if name not in TOOL_SPECS:
        raise ValueError("Unknown tool: " + str(name))
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be a JSON object")
    forbidden = sorted(FORBIDDEN_ARGUMENTS.intersection(arguments))
    if forbidden:
        raise ValueError(
            "Identity/partition arguments are not accepted from tools: "
            + ", ".join(forbidden)
        )
    try:
        jsonschema.validate(arguments, TOOL_SPECS[name].parameters)
    except jsonschema.ValidationError as exc:
        # Keep a bounded, value-free message: tool arguments may contain evidence text.
        field = ".".join(str(part) for part in exc.absolute_path) or "arguments"
        raise ValueError(
            f"Invalid arguments for {name}: {field} {exc.validator}"
        ) from None


def _native_request(store, operation: str, payload: dict):
    client = getattr(store, "client", None)
    if client is None:
        raise ValueError(
            "This tool requires a service-backed store; the injected store has no client"
        )
    response = client.request(
        "/api/v2/memory/protein/" + operation,
        {
            **store.identity,
            "source": getattr(store, "source", "mcp"),
            "method": store.method,
            "payload": payload,
        },
    )
    if "data" not in response:
        raise RuntimeError("Protein extension returned no data")
    return response["data"]


def invoke(name: str, arguments: dict, store):
    """Dispatch one validated tool call against a service client store."""
    validate_arguments(name, arguments)

    if name == "protein_check_status":
        return store.status()
    if name == "protein_search_history":
        payload = dict(arguments)
        mode = payload.get("mode", "text")
        if mode == "text" and any(
            key in payload for key in ("sequence", "sequence_role", "structure_path", "structure_role", "chain_roles")
        ):
            raise ValueError("Text search cannot accept sequence or structure inputs")
        if mode == "sequence" and (
            not payload.get("sequence") or any(key in payload for key in ("structure_path", "structure_role", "chain_roles"))
        ):
            raise ValueError("Sequence mode requires sequence only")
        if mode == "structure" and (
            not payload.get("structure_path") or any(key in payload for key in ("sequence", "sequence_role"))
        ):
            raise ValueError("Structure mode requires structure_path only")
        return {"results": store.recall(**payload)}
    if name == "protein_get_evidence":
        return store.get(arguments["memory_id"])
    if name == "protein_get_recommendations":
        return store.consult(**arguments)
    if name == "protein_export_skill":
        return store.export_skill(arguments["memory_id"])
    if name == "protein_distillation_status":
        return _native_request(store, "distillation_status", arguments)
    if name == "protein_distillation_skills":
        return _native_request(store, "distillation_skills", arguments)
    raise ValueError("Unknown tool: " + str(name))
