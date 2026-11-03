"""Protein memory MCP server: a thin client of the protein-memory service.

The service owns storage, retrieval and lifecycle workers; this process opens no
local database. Tools come from :mod:`protein_memory.mcp.spec`, which is the
single contract shared with the injected-store host.

Transport: ``stdio`` (default) or ``streamable-http``. Identity is read from the
process environment and is never a tool argument.
"""

from __future__ import annotations

import asyncio
import json
import os
from copy import deepcopy
from urllib.parse import urlsplit

import mcp.server.stdio
import mcp.types as types
from mcp.server import Server

from protein_memory import roles
from protein_memory.mcp import spec

app = Server("protein-memory")
store = None

URL_ENV = ("PROTEIN_BASE_URL",)
PROJECT_ENV = ("PROTEIN_SCOPE", "PROTEIN_PROJECT_ID")


def _require(names):
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise RuntimeError("Required identity configuration: " + ", ".join(missing))


def validate_env_scope():
    if not os.environ.get("PROTEIN_SCOPE") and not os.environ.get("PROTEIN_PROJECT_ID"):
        raise RuntimeError("Required identity configuration: PROTEIN_SCOPE (or PROTEIN_PROJECT_ID)")


def init_store():
    """Build the service client from the environment. Never opens a local DB."""
    global store
    if store is None:
        from protein_memory.client import ProteaClient

        _require(URL_ENV)
        validate_env_scope()
        project = next(
            (os.environ[name] for name in PROJECT_ENV if os.environ.get(name)), None
        )
        if not project:
            raise RuntimeError(
                "Required identity configuration: PROTEIN_SCOPE (or PROTEIN_PROJECT_ID)"
            )
        token = os.environ.get("PROTEIN_API_KEY") or (
            open(os.environ["PROTEA_TOKEN_FILE"]).read().strip()
            if os.environ.get("PROTEA_TOKEN_FILE")
            else ""
        )
        store = ProteaClient(
            url=os.environ["PROTEIN_BASE_URL"],
            token=token,
            project=project,
            agent_id=os.environ.get("PROTEIN_AGENT_ID", roles.DEFAULT),
            timeout=float(os.environ.get("PROTEIN_TIMEOUT", "360")),
        )
    return store


def set_store(external_store):
    global store
    store = external_store
    return store


@app.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name=item["name"],
            description=item["description"],
            inputSchema=deepcopy(item["parameters"]),
            annotations=types.ToolAnnotations(
                readOnlyHint=item["read_only"], destructiveHint=False
            ),
        )
        for item in spec.definitions()
    ]


async def invoke(name: str, arguments: dict):
    return await asyncio.to_thread(spec.invoke, name, arguments, init_store())


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> types.CallToolResult:
    try:
        result = await invoke(name, arguments)
        payload = result if isinstance(result, dict) else {"result": result}
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text", text=json.dumps(payload, ensure_ascii=False)
                )
            ],
            structuredContent=payload,
            isError=False,
        )
    except Exception as exc:
        # Never echo credentials, response bodies or evidence content into prompts.
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text",
                    text=f"{name} failed ({type(exc).__name__}); check arguments and service configuration.",
                )
            ],
            isError=True,
        )


@app.list_resources()
async def list_resources() -> list[types.Resource]:
    resources = [
        types.Resource(
            uri="protein://memory/status",
            name="Memory status",
            mimeType="application/json",
        )
    ]
    for target in filter(
        None, (s.strip() for s in os.environ.get("PROTEIN_TARGETS", "").split(","))
    ):
        resources.append(
            types.Resource(
                uri=f"protein://{target}/history",
                name=f"{target} history",
                mimeType="application/json",
            )
        )
    return resources


@app.read_resource()
async def read_resource(uri) -> str:
    parsed = urlsplit(str(uri))
    if parsed.scheme != "protein":
        raise ValueError("Unknown resource scheme")
    if parsed.netloc == "memory" and parsed.path == "/status":
        result = await invoke("protein_check_status", {})
    elif parsed.netloc and parsed.path == "/history":
        result = await invoke(
            "protein_search_history",
            {"target": parsed.netloc, "query": f"target={parsed.netloc}", "top_k": 50},
        )
    else:
        raise ValueError(
            "Unscoped case/skill resources are not exposed; cases need an "
            "evaluation context and skills need an exact protocol."
        )
    return json.dumps(result, ensure_ascii=False)


@app.list_prompts()
async def list_prompts() -> list[types.Prompt]:
    return [
        types.Prompt(
            name="design_with_cases",
            description="Evidence-aware instructions; no hidden query or invented cases.",
            arguments=[
                types.PromptArgument(name="target", required=True),
                types.PromptArgument(name="objective", required=True),
            ],
        )
    ]


@app.get_prompt()
async def get_prompt(name: str, arguments: dict) -> types.GetPromptResult:
    if name != "design_with_cases":
        raise ValueError("Unknown prompt")
    text = (
        f"Design target {arguments['target']} for objective {arguments['objective']}. "
        "Search history when useful and expand evidence IDs before relying on claims. "
        "Consult design cases only with exact evaluation context supplied by the host. "
        "Distinguish predictions, retrospective skills and independently validated evidence. "
        "Do not invent settings or force unnecessary tool calls. "
        "This server cannot record evidence; ask the host to store completed runs."
    )
    return types.GetPromptResult(
        messages=[
            types.PromptMessage(
                role="user", content=types.TextContent(type="text", text=text)
            )
        ]
    )


async def _run_stdio():
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream, write_stream, app.create_initialization_options()
        )


async def _run_streamable_http(host: str, port: int):
    import contextlib

    import uvicorn
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Mount, Route

    manager = StreamableHTTPSessionManager(app=app, stateless=True)

    async def handle_mcp(scope, receive, send):
        await manager.handle_request(scope, receive, send)

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        async with manager.run():
            yield

    async def health(_request):
        # Liveness only: do not touch the upstream service on every probe.
        return JSONResponse({"status": "ok"})

    application = Starlette(
        routes=[Route("/health", health), Mount("/mcp", app=handle_mcp)],
        lifespan=lifespan,
    )
    # Use the async server API: uvicorn.run() would try to start a second loop.
    server = uvicorn.Server(
        uvicorn.Config(application, host=host, port=port, log_level="warning")
    )
    await server.serve()


async def run(
    external_store=None,
    *,
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 18793,
):
    if external_store is not None:
        set_store(external_store)
    else:
        init_store()
    if transport == "stdio":
        await _run_stdio()
        return
    if transport == "streamable-http":
        await _run_streamable_http(host, port)
        return
    raise ValueError("transport must be stdio or streamable-http")


async def main() -> None:
    await run()


if __name__ == "__main__":
    asyncio.run(main())
