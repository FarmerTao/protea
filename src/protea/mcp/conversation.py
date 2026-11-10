"""Process-bound conversation lifecycle over the existing native extraction API.

No second database. Native extraction persists inputs, receipts and products.
Background requests are explicitly queued, not prematurely called remembered.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

SECRET = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16})\b|"
    r'(?i:bearer\s+[A-Za-z0-9._~+/-]{12,}|(?:api[_-]?key|password|secret)\s*[=:]\s*["\']?[^\s"\']{8,})|'
    r"https?://[^\s/:]+:[^\s/@]+@"
)


def guard_payload(value, depth=0):
    """Inspect nested JSON strings as well as outer objects before extraction."""
    if depth > 12:
        raise ValueError("Memory input nesting exceeds limit")
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"protein_artifacts", "protein-artifact-manifest"}:
                raise ValueError("Scientific artifact envelopes require the trusted host adapter")
            if (
                key.lower().replace("-", "_") in {"password", "api_key", "authorization", "access_token", "secret"}
                and child
            ):
                raise ValueError("Credential field in memory input; save a reference instead")
            guard_payload(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            guard_payload(child, depth + 1)
    elif isinstance(value, str):
        if SECRET.search(value):
            raise ValueError("Possible credential in memory input; save a reference instead")
        if value.lstrip().startswith(("{", "[")):
            try:
                nested = json.loads(value)
            except (ValueError, RecursionError):
                return
            guard_payload(nested, depth + 1)


def normalize_messages(messages):
    if not isinstance(messages, list) or not 1 <= len(messages) <= 500:
        raise ValueError("Expected 1..500 messages")
    serialized = json.dumps(messages, ensure_ascii=False, allow_nan=False)
    if len(serialized.encode()) > 512_000:
        raise ValueError("Trajectory exceeds input byte budget")
    if SECRET.search(serialized):
        raise ValueError("Possible credential in memory input; save a reference instead")
    # The trusted host path verifies these artifact envelopes. An MCP model
    # cannot promote its own text/tool narrative to that evidence channel.
    if "protein_artifacts" in serialized or "protein-artifact-manifest" in serialized:
        raise ValueError("Verified scientific artifact envelopes require the host event adapter")
    guard_payload(messages)
    stamp = int(time.time() * 1000)
    result, pending, seen = [], set(), set()
    for index, row in enumerate(messages):
        if not isinstance(row, dict) or set(row) - {"role", "content", "tool_calls", "tool_call_id"}:
            raise ValueError("Unsupported message fields; identities and timestamps are host bound")
        role = row.get("role")
        if role not in {"user", "assistant", "tool"} or not isinstance(row.get("content", ""), str):
            raise ValueError("Expected user/assistant/tool with text content")
        item = dict(role=role, content=row.get("content", ""), timestamp=stamp + index)
        if role != "tool" and pending:
            raise ValueError("Tool calls require results before the next message")
        if row.get("tool_calls"):
            if role != "assistant" or not isinstance(row["tool_calls"], list):
                raise ValueError("Only assistant messages carry tool calls")
            calls = []
            for call in row["tool_calls"]:
                ident = call.get("id")
                fn = call.get("function") or {k: call[k] for k in ("name", "arguments") if k in call}
                if not isinstance(ident, str) or not ident or ident in seen or not isinstance(fn, dict):
                    raise ValueError("Unique tool-call IDs required")
                if not isinstance(fn.get("name"), str) or not fn["name"]:
                    raise ValueError("Tool name required")
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    json.loads(args)
                else:
                    args = json.dumps(args, ensure_ascii=False, allow_nan=False)
                calls.append(dict(id=ident, type="function", function=dict(name=fn["name"], arguments=args)))
                pending.add(ident)
                seen.add(ident)
            item["tool_calls"] = calls
        if role == "tool":
            ident = row.get("tool_call_id")
            if ident not in pending:
                raise ValueError("Orphan or duplicate tool result")
            pending.remove(ident)
            item["tool_call_id"] = ident
        elif row.get("tool_call_id"):
            raise ValueError("Only tool results carry tool_call_id")
        result.append(item)
    if pending:
        raise ValueError("Incomplete trajectory: missing tool results")
    return result


class ExtractionTransport:
    """Adapt native chat requests to the shared, validated JSON-text transport."""

    def __init__(self, config):
        self.config = config
        self._client = None
        self._usage = {}

    async def chat(self, **request):
        from pydantic import RootModel

        from protea.llm import LLMMessage
        from protea.llm.openai_compat import OpenAICompatClient

        if self._client is None:
            token = os.environ.get(self.config["api_key_env"], "")
            if not token:
                raise ValueError("Extraction API credential is not configured")

            async def capture_usage(response):
                await response.aread()
                try:
                    self._usage = response.json().get("usage", {})
                except ValueError:
                    self._usage = {}

            self._client = OpenAICompatClient(
                model=self.config["model"],
                api_key=token,
                base_url=self.config["base_url"],
                timeout=self.config.get("timeout", 120),
                response_format_mode="json_object",
                invalid_reply_retries=0,
                transport_retries=0,
                event_hooks={"response": [capture_usage]},
            )
        # Native FlowLLM already embeds its exact schema in the prompt. Use JSON
        # text here; FlowLLM and the operator still validate the actual schema.
        messages = [LLMMessage(**m) for m in request["messages"]]
        self._usage = {}
        extra = {
            k: v
            for k, v in request.items()
            if k not in {"messages", "tools", "tool_choice", "temperature", "max_tokens"} and v is not None
        }
        text = await self._client.achat(
            messages,
            response_format=RootModel[dict],
            temperature=request.get("temperature"),
            max_tokens=request.get("max_tokens"),
            **extra,
        )
        return SimpleNamespace(content=text, tool_calls=[], refusal=None, finish_reason="stop", usage=self._usage)

    async def aclose(self):
        if self._client is not None:
            await self._client.aclose()


def configured_provider():
    path = os.getenv("PROTEA_MCP_LLM_CONFIG")
    if not path:
        raise ValueError("Writes require PROTEA_MCP_LLM_CONFIG and a native writer credential")
    config = json.loads(Path(path).read_text())
    if not isinstance(config, dict) or set(config) - {"model", "base_url", "api_key_env", "timeout"}:
        raise ValueError("Invalid MCP extraction configuration")
    if any(not isinstance(config.get(k), str) or not config[k].strip() for k in ("model", "base_url", "api_key_env")):
        raise ValueError("MCP extraction requires model, base_url and api_key_env")
    if not os.getenv(config["api_key_env"]):
        raise ValueError("MCP extraction API credential is not configured")
    return ExtractionTransport(config), config["model"]


class Conversation:
    def __init__(self, store, *, provider=None, model=None):
        self.store, self.provider, self.model = store, provider, model
        self.session_id = "mcp-" + uuid.uuid4().hex
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="protea-mcp")
        self._lock = threading.RLock()
        self._pending = {}
        self._closed = False
        self._forgetting = False

    def _settings(self):
        if self.provider is not None:
            return self.provider, self.model
        if not getattr(self.store, "writer_token_file", None) or not getattr(self.store, "user_id", None):
            raise ValueError("Writes require configured user identity and private writer token file")
        if not Path(self.store.writer_token_file).is_file():
            raise ValueError("Private writer token file is unavailable")
        return configured_provider()

    def _save(self, session_id, wire, provider, model):
        async def run():
            try:
                return await self.store.extract_conversation(
                    session_id, wire, provider=provider, model=model, metadata={"is_final": True}
                )
            finally:
                if isinstance(provider, ExtractionTransport):
                    await provider.aclose()

        return asyncio.run(run())

    def receipts(self):
        receipts = []
        with self._lock:
            for ident, future in list(self._pending.items()):
                if not future.done():
                    continue
                receipts.append(self._receipt(ident, future))
                del self._pending[ident]
        return receipts

    @staticmethod
    def _receipt(ident, future):
        try:
            result = future.result()
            # Native ingestion reports completion explicitly, including replayed
            # jobs. Do not turn running_or_interrupted into a successful save.
            if not isinstance(result, dict) or result.get("status") != "completed":
                return dict(
                    write_id=ident,
                    status="failed" if isinstance(result, dict) and result.get("status") == "failed" else "unresolved",
                    extraction_id=result.get("id") if isinstance(result, dict) else None,
                    notice="Extraction is not confirmed complete; reconcile before resubmitting.",
                )
            pending = (result.get("diagnostics") or {}).get("budget_pending")
            return dict(
                write_id=ident,
                status="partial" if pending else "completed",
                extraction_id=result.get("id"),
                generation=result.get("generation"),
                product_count=len(result.get("records", [])),
                notice="Some extraction stages need reduced input."
                if pending
                else "Extraction completed; search visibility follows indexing. Zero products is valid.",
            )
        except Exception as exc:
            return dict(
                write_id=ident,
                status="failed",
                error_type=type(exc).__name__,
                notice="Extraction failed; do not claim this was remembered.",
            )

    def invoke(self, name, args):
        with self._lock:
            if self._closed:
                raise ValueError("MCP conversation is closed")
            if self._forgetting:
                raise ValueError("Session forgetting is in progress; retry after completion")
            if name == "forget_session":
                # Queue a barrier behind accepted writes. Reject new submissions
                # until it settles, but allow reads and receipt collection.
                if self.provider is None and not getattr(self.store, "writer_token_file", None):
                    raise ValueError("Forgetting requires the private writer credential")
                root = self.session_id
                future = self._executor.submit(
                    self.store.memory_call, "memory_forget_mcp_session", owner="agent", session_id=root
                )
                self._forgetting = True
            else:
                submitted = self._submit(name, args)
                future = None
        if future is None:
            if args.get("wait", False):
                ident, pending = submitted
                return self._receipt(ident, pending)
            return submitted
        try:
            result = future.result()
            with self._lock:
                self._pending.clear()
                self.session_id = "mcp-" + uuid.uuid4().hex
            return {**result, "new_session_started": True}
        finally:
            with self._lock:
                self._forgetting = False

    def _submit(self, name, args):
        provider, model = self._settings()
        if len(self._pending) >= 32:
            raise ValueError("Pending write limit reached; read receipts before submitting more")
        if name == "add_memory":
            messages = [
                dict(role=role, content=args.get(key, ""))
                for role, key in [("user", "user_message"), ("assistant", "assistant_message")]
            ]
            messages = [m for m in messages if m["content"].strip()]
        else:
            messages = args["messages"]
        wire = normalize_messages(messages)
        ident = self.session_id + "." + uuid.uuid4().hex
        future = self._executor.submit(self._save, ident, wire, provider, model)
        if args.get("wait", False):
            return ident, future
        self._pending[ident] = future
        return dict(
            write_id=ident,
            status="queued",
            searchable=False,
            notice="Extraction queued in this process; completion/failure appears in write_receipts.",
        )

    def close(self):
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=True)
