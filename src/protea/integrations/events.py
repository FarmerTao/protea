"""Host-owned experiment events for harnesses other than OpenDDE.

Call from an evaluator/tool completion adapter, never from a model-facing write tool.
The existing extraction pipeline validates artifacts and publishes cases. The caller
owns background scheduling; this awaited function returns the actual ingestion receipt.
"""

from __future__ import annotations

from copy import deepcopy

from ..query import TEXT, encode, obj, validate

EVENT_SCHEMA = obj(
    {
        "event_id": TEXT,
        "experiment_id": TEXT,
        "timestamp": {"type": "integer", "minimum": 0},
        "tool_name": TEXT,
        "inputs": {"type": "object"},
        "target": TEXT,
        "protocol": TEXT,
        "conditions": {"type": "object"},
        "candidates": {
            "type": "array",
            "minItems": 1,
            "maxItems": 128,
            "items": obj(
                {
                    "candidate_id": TEXT,
                    "parent_id": TEXT,
                    "role": {"type": "string", "enum": ["input", "generated", "evaluated", "selected"]},
                    "sequences": {"type": "object", "minProperties": 1, "additionalProperties": TEXT},
                    "structure_path": TEXT,
                    "chain_roles": {
                        "type": "object",
                        "additionalProperties": {"enum": ["target", "binder", "protein"]},
                    },
                    "evaluation": {"type": "object"},
                },
                ("candidate_id", "role", "sequences", "evaluation"),
            ),
        },
    },
    ("event_id", "experiment_id", "timestamp", "tool_name", "inputs", "target", "protocol", "conditions", "candidates"),
)


async def record_experiment_event(client, event, *, provider, model):
    """Record an immutable tool event with stable retry identity and explicit evaluator scope."""
    import hashlib

    validate(event, EVENT_SCHEMA)
    encode(event)  # Reject non-finite JSON before creating any ingestion state.
    event = deepcopy(event)
    key = hashlib.sha256(encode([event["experiment_id"], event["event_id"]]).encode()).hexdigest()
    manifest = {k: event[k] for k in ("target", "protocol", "conditions", "candidates")}
    manifest["schema"] = "protein-artifacts-v1"
    stamp = event["timestamp"]
    messages = [
        {
            "role": "user",
            "content": "Record the host-observed protein experiment and its limitations.",
            "timestamp": stamp,
        },
        {
            "role": "assistant",
            "content": "Execute the recorded experimental operation.",
            "timestamp": stamp + 1,
            "tool_calls": [
                {
                    "id": key,
                    "type": "function",
                    "function": {
                        "name": event["tool_name"],
                        "arguments": encode(event["inputs"]),
                    },
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": key,
            "content": encode({"protein_artifacts": manifest}),
            "timestamp": stamp + 2,
        },
        {
            "role": "assistant",
            "content": "These are tool observations, not independent biological validation.",
            "timestamp": stamp + 3,
        },
    ]
    return await client.extract_conversation(
        "experiment-event-" + key,
        messages,
        provider=provider,
        model=model,
        metadata={
            "is_final": True,
            "immutable_event": True,
            "source_id": key,
            "memory_type": "design_case",
            "target": event["target"],
            "protocol": event["protocol"],
        },
    )
