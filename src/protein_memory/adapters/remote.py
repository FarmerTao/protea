"""Thin agent client: all persistence, protein retrieval and governance live in EverOS."""

import inspect

from protein_memory.adapters.agent_tools import OPERATIONS
from protein_memory.storage.everos import EverOSClient, EverOSMemory, safe_id


class RemoteMemoryStore:
    def __init__(
        self,
        *,
        base_url,
        scope,
        app_id="protein-design",
        agent_id="protein-agent",
        method="keyword",
        api_key=None,
        timeout=360,
        client=None,
    ):
        self.scope = safe_id(scope, "project_id")
        self.identity = {
            "project_id": self.scope,
            "app_id": safe_id(app_id, "app_id"),
            "agent_id": safe_id(agent_id, "agent_id"),
        }
        self.method = method
        self.client = client or EverOSClient(base_url, api_key=api_key, timeout=timeout)

    def __getattr__(self, name):
        if name not in OPERATIONS:
            raise AttributeError(name)

        def call(*args, **kwargs):
            bound = inspect.signature(getattr(EverOSMemory, name)).bind(None, *args, **kwargs)
            payload = {k: v for k, v in bound.arguments.items() if k != "self"}
            for variadic in ("fields", "protein_query", "data"):
                payload.update(payload.pop(variadic, {}))
            response = self.client.request(
                "/api/v2/memory/protein/" + name, {**self.identity, "method": self.method, "payload": payload}
            )
            if "data" not in response:
                raise RuntimeError("EverOS protein extension returned no data")
            return response["data"]

        return call
