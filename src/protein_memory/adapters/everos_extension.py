"""Protein modality extension hosted inside EverOS, using its native service layer.

The native engine retains extraction/search. Existing domain evidence and five-layer
policies run on the server, once, for every agent client. No loopback HTTP engine.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from protein_memory.adapters.agent_tools import OPERATIONS
from protein_memory.retrieval.protein import ESMEmbedder, FoldseekSearch
from protein_memory.storage.everos import EverOSMemory, safe_id


class NativeServices:
    async def memory(self, operation, body):
        from everos import service

        if operation in {"add", "flush"}:
            from everos.entrypoints.api.routes.memorize import MemorizeAddRequest, MemorizeFlushRequest

            if operation == "add":
                payload = MemorizeAddRequest.model_validate(body).model_dump()
                result = await service.memorize(payload)
                return {"message_count": result.message_count, "status": result.status}
            payload = MemorizeFlushRequest.model_validate(body).model_dump()
            result = await service.memorize({**payload, "messages": []}, is_final=True)
            return {"status": "extracted" if result.status == "extracted" else "no_extraction"}
        if operation == "search":
            from everos.memory.search import SearchRequest

            response = await service.search(SearchRequest.model_validate(body))
        elif operation == "get":
            from everos.memory.get import GetRequest

            response = await service.get(GetRequest.model_validate(body))
        else:
            raise ValueError("Unsupported native operation")
        return response.model_dump(mode="json")["data"]


class InProcessClient:
    """Run native async services on the EverOS loop from FastAPI worker threads."""

    def __init__(self, services):
        self.services = services

    def memory(self, operation, body):
        import anyio

        return anyio.from_thread.run(self.services.memory, operation, body)

    def request(self, endpoint, body=None):
        if endpoint != "/health":
            raise ValueError("Unsupported internal request")
        # This is transport identity, not a fabricated claim of extraction readiness.
        return {"runtime": "everos-in-process", "index_readiness": "check individual records"}


def install(
    app, *, root, artifact_roots, services=None, embedder=None, foldseek=None, protein_index=None, judgment=None
):
    """Mount on an existing EverOS FastAPI app, preserving its lifespan/middleware."""
    from fastapi import APIRouter, HTTPException
    from pydantic import BaseModel, ConfigDict, Field

    if getattr(app.state, "protein_memory_extension", False):
        raise ValueError("Protein extension already installed")
    from protein_memory.retrieval.native_index import NativeProteinIndex

    protein_index = protein_index if protein_index is not None else NativeProteinIndex()
    root = Path(root).resolve()
    allowed = [Path(p).resolve() for p in artifact_roots]
    client = InProcessClient(services or NativeServices())
    providers, guard = {}, threading.Lock()

    class RequestBody(BaseModel):
        model_config = ConfigDict(extra="forbid")
        app_id: str = "protein-design"
        project_id: str
        agent_id: str = "protein-agent"
        method: str = "keyword"
        payload: dict = Field(default_factory=dict)

    def validate_artifact(payload):
        path = payload.get("structure_path")
        if path is not None:
            resolved = Path(path).expanduser().resolve(strict=True)
            if not any(resolved.is_relative_to(base) for base in allowed):
                raise ValueError("Structure path is outside server artifact roots")

    router = APIRouter(prefix="/api/v2/memory/protein", tags=["protein-modalities"])

    @router.get("/capabilities")
    def capabilities():
        from protein_memory.adapters.agent_tools import API_VERSION, tool_definitions

        return {
            "data": {
                "api_version": API_VERSION,
                "operations": sorted(OPERATIONS),
                "tools": tool_definitions(),
                "identity_fields": ["app_id", "project_id", "agent_id"],
                "transport": "http-json",
                "authentication": "inherited_from_everos",
            }
        }

    # Assign the local type explicitly: FastAPI resolves annotations against module globals.
    def dispatch(operation, req):
        if operation not in OPERATIONS:
            raise HTTPException(404, "Unknown protein-memory operation")
        try:
            identity = tuple(
                safe_id(v, k)
                for k, v in (("app_id", req.app_id), ("project_id", req.project_id), ("agent_id", req.agent_id))
            )
            validate_artifact(req.payload)
            if operation == "consult" and isinstance(req.payload.get("retrieval"), dict):
                validate_artifact(req.payload["retrieval"])
            key = (*identity, req.method)
            with guard:
                if key not in providers:
                    providers[key] = EverOSMemory(
                        root / "protein" / "evidence.sqlite3",
                        scope=req.project_id,
                        base_url="http://everos-in-process",
                        app_id=req.app_id,
                        agent_id=req.agent_id,
                        method=req.method,
                        client=client,
                        embedder=embedder,
                        foldseek=foldseek,
                        protein_index=protein_index,
                        judgment=judgment,
                    )
                store = providers[key]
            result = getattr(store, operation)(**req.payload)
            if operation == "status":
                result["architecture"] = "everos-native-extension"
                result["protein_capabilities"] = {
                    "sequence_configured": embedder is not None,
                    "vector_storage": "everos_lancedb",
                    "structure_pipeline": "lancedb_then_foldseek",
                    "structure_configured": foldseek is not None,
                }
            return {"data": result}
        except (ValueError, TypeError, KeyError, FileNotFoundError) as exc:
            raise HTTPException(422, type(exc).__name__ + ": invalid protein-memory request") from exc

    dispatch.__annotations__ = {"operation": str, "req": RequestBody}
    router.add_api_route("/{operation}", dispatch, methods=["POST"])
    app.include_router(router)
    app.state.protein_memory_extension = True
    return app


def create_app():
    """uvicorn protein_memory.everos_extension:create_app --factory ..."""
    from everos.config.settings import resolve_root
    from everos.entrypoints.api.app import create_app as native_app

    root = resolve_root()
    embedder = None
    model = os.getenv("PROTEIN_MEMORY_ESM_MODEL")
    if model:
        revision = os.environ["PROTEIN_MEMORY_ESM_REVISION"]
        embedder = ESMEmbedder(model, model_id=revision, device=os.getenv("PROTEIN_MEMORY_DEVICE", "cpu"))
    return install(
        native_app(),
        root=root,
        artifact_roots=os.getenv("PROTEIN_MEMORY_ARTIFACT_ROOTS", str(root)).split(os.pathsep),
        embedder=embedder,
        foldseek=FoldseekSearch(os.getenv("PROTEIN_MEMORY_FOLDSEEK", "foldseek")),
    )
