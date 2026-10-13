"""Small default tool surface; legacy evolution is deliberately opt-in.

This adapter reuses the existing identity-bound store, retrieval and governance.
It does not run a second memory database or infer an experiment configuration.
"""
from __future__ import annotations

import copy

from protein_memory.adapters.agent_tools import AgentTools as CompatibilityTools

# No maintenance-triggered consolidation, broad-class advice or version selector.
# Full-system research runners own explicit, registered Laya/Dream lifecycles.
OPERATIONS = frozenset({
    "remember", "recall", "get", "sync", "status", "manage",
    "checkpoint", "context", "export_skill", "dream", "dream_skills", "dream_status",
})


class AgentTools:
    def __init__(self, store):
        self._delegate = CompatibilityTools(store)
        self._store = store

    @staticmethod
    def definitions():
        return copy.deepcopy([
            item for item in CompatibilityTools.definitions()
            if item["function"]["name"].removeprefix("memory_") in OPERATIONS
        ]) + [{"type": "function", "function": {"name": "memory_" + name,
            "description": "Queue completed trajectories for Laya-triggered background Dream" if name=="dream" else "Read current Dream Skills or job status",
            "parameters": {"type": "object", "properties": {
                "protocol": {"type":"string"},
                **({"development": {"type":"array", "minItems":1, "items": {"type":"object",
                    "required":["id","scope","protocol","complete","direction","initial_utility","initial_observation","nodes"],
                    "properties": {"id":{"type":"string"},"scope":{"type":"string"},"protocol":{"type":"string"},
                        "complete":{"const":True},"direction":{"enum":["higher","lower"]},
                        "initial_utility":{"type":"number"},"initial_observation":{"type":"object"},
                        "nodes":{"type":"array","items":{"type":"object","required":["id","parent_id","status","utility","cost","action","observation"],
                            "properties":{"id":{"type":"string"},"parent_id":{"type":"string"},
                                "status":{"enum":["completed","failed"]},"utility":{"type":["number","null"]},
                                "cost":{"type":"number","minimum":0},"action":{"type":"object"},"observation":{"type":"object"}}}}}}},
                    "validation":{"type":"array","items":{"type":"object"}},
                    "budget":{"type":"integer","minimum":1,"maximum":100},
                    "candidates":{"type":"integer","minimum":1,"maximum":4},
                    "max_calls":{"type":"integer","minimum":1,"maximum":2000}} if name=="dream" else {})},
                "required":["protocol","development"] if name=="dream" else ["protocol"], "additionalProperties":False}}}
            for name in ("dream", "dream_skills", "dream_status")]

    def call(self, name: str, arguments: dict):
        if not isinstance(name, str) or name not in {"memory_" + x for x in OPERATIONS}:
            raise ValueError("Not in the current memory API; legacy evolution requires an explicit compatibility entry")
        if name in {"memory_dream", "memory_dream_skills", "memory_dream_status"}:
            return self._store.evolve(name.removeprefix("memory_"), **arguments)
        return self._delegate.call(name, arguments)

    async def acall(self, name: str, arguments: dict):
        import asyncio
        return await asyncio.to_thread(self.call, name, arguments)
