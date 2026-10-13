"""Configuration fingerprints for controlled memory experiments; never export secrets."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def public_config(value):
    if isinstance(value, dict):
        return {
            key: public_config(item)
            for key, item in value.items()
            if key.lower() not in {"api_key", "password", "access_token", "secret", "authorization"}
        }
    if isinstance(value, list):
        return [public_config(item) for item in value]
    return value


def source_digest(root):
    root = Path(root)
    files = sorted(root.rglob("*.py"))
    if not files:
        raise ValueError(f"No Python source found: {root}")
    return digest({str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files})


def build_manifest(config, *, host_source, memory_source, arm, run_id, seed, family, split):
    if split not in {"dev", "test"} or not family.strip():
        raise ValueError("Declare split and target family")
    config = public_config(config)
    design = dict(config["design"])
    design.pop("output_path", None)
    memory = dict(design.pop("memory", {}))
    # Identity varies for isolation; retrieval limits and other shared settings
    # remain in the agent fingerprint so accidental changes cannot be hidden.
    for key in ("enabled", "task_id", "root_dir"):
        memory.pop(key, None)
    host_digest = source_digest(host_source)
    return {
        "schema_version": 1,
        "run_id": run_id,
        "arm": arm,
        "seed": seed,
        "family": family,
        "split": split,
        "task_id": config["target"]["name"],
        "round_budget": design["n_cycles"],
        "agent_digest": digest(
            {
                "host_source": host_digest,
                "llm": config.get("llm"),
                "agent": config.get("agent"),
                "design": design,
                "memory_settings": memory,
            }
        ),
        "tool_digest": digest({"host_source": host_digest, "fold": config.get("fold")}),
        "initial_state_digest": digest({"target": config["target"], "binders": config["initial_binders"]}),
        "memory_source_digest": source_digest(memory_source),
        "status": "prepared",
        "limitations": [
            "Environment, model weights and remote service versions not fingerprinted yet.",
            "Matching configuration does not certify family independence or scientific validity.",
        ],
    }
