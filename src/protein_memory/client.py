"""Minimal loopback client for the local Protea service, usable by any agent.

Python:
    c = ProteaClient.from_env()
    s = c.call("trajectory_open", target="IL6", objective={...}, root={"sequence": "..."}, root_utility=3.1)
    c.call("trajectory_record", session_id=s["session_id"], tool="mpnn", inputs=[{"sequence": "..."}],
           output={"sequence": "..."}, utility=2.4, cost=12.0)

Shell (arguments as one JSON object on stdin or --json):
    echo '{"session_id": "...", ...}' | python -m protein_memory.client trajectory_record

Environment: PROTEA_URL (default http://127.0.0.1:18805), PROTEA_TOKEN_FILE, PROTEA_PROJECT,
PROTEA_AGENT_ID. Only loopback URLs are accepted; data never leaves the machine.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class ProteaClient:
    def __init__(self, url, token, project, agent_id, *, user_id=None, timeout=180):
        self.user_id = user_id
        self.url, self.token, self.project, self.agent_id, self.timeout = (
            loopback_url(url),
            token,
            project,
            agent_id,
            timeout,
        )

    @classmethod
    def from_env(cls):
        missing = [k for k in ("PROTEA_TOKEN_FILE", "PROTEA_PROJECT", "PROTEA_AGENT_ID") if not os.environ.get(k)]
        if missing:
            raise ValueError("Set " + ", ".join(missing))
        return cls(
            os.environ.get("PROTEA_URL", "http://127.0.0.1:18805"),
            Path(os.environ["PROTEA_TOKEN_FILE"]).read_text().strip(),
            os.environ["PROTEA_PROJECT"],
            os.environ["PROTEA_AGENT_ID"],
            user_id=os.environ.get("PROTEA_USER_ID"),
        )

    def call(self, operation, **arguments):
        return rpc_call(
            self.url, self.token, self.project, "agent", self.agent_id, operation, arguments, timeout=self.timeout
        )

    def memory_call(self, operation, *, owner="agent", **arguments):
        if owner not in {"user", "agent"}:
            raise ValueError("Invalid owner")
        ident = self.user_id if owner == "user" else self.agent_id
        if not ident:
            raise ValueError("Configure the bound user identity for user memory")
        return rpc_call(self.url, self.token, self.project, owner, ident, operation, arguments, timeout=self.timeout)

    def search_memory(self, *, owner, **arguments):
        return self.memory_call("memory_search", owner=owner, **arguments)

    def memory_profile(self, *, owner):
        return self.memory_call("memory_profile", owner=owner)

    def get_memory(self, *, owner, memory_id):
        return self.memory_call("memory_get", owner=owner, memory_id=memory_id)

    async def extract_conversation(self, session_id, messages, *, provider, model, metadata=None, settings=None):
        from .memory.extraction import MemoryWriter

        async def rpc(op, args=None, *, owner="agent"):
            return await asyncio.to_thread(self.memory_call, op, owner=owner, **(args or {}))

        return await MemoryWriter(
            rpc, user_id=self.user_id, agent_id=self.agent_id, provider=provider, model=model, settings=settings
        ).ingest(session_id, messages, metadata=metadata)

    def status(self):
        return self.call("status")

    def recall(self, **kwargs):
        mode = kwargs.get("mode", "text")
        return self.call(
            "memory_case_search",
            text=kwargs.get("query"),
            sequence=kwargs.get("sequence") if mode in {"sequence", "multi_modal"} else None,
            structure_path=kwargs.get("structure_path") if mode in {"structure", "multi_modal"} else None,
            chain_roles=kwargs.get("chain_roles"),
            top_k=kwargs.get("top_k", 10),
            target=kwargs.get("target"),
            protocol=kwargs.get("protocol"),
            conditions=kwargs.get("conditions"),
            include_skills=kwargs.get("include_skills", False),
        )

    def get(self, memory_id):
        return self.memory_call("memory_get", memory_id=memory_id)

    def consult(self, **kwargs):
        evaluation = kwargs.get("evaluation") or {}
        hits = self.call(
            "memory_case_search",
            text=kwargs.get("query") or kwargs.get("intervention"),
            sequence=kwargs.get("sequence"),
            structure_path=kwargs.get("structure_path"),
            chain_roles=kwargs.get("chain_roles"),
            target=kwargs.get("target"),
            protocol=kwargs.get("protocol") or evaluation.get("provenance"),
            conditions=kwargs.get("conditions"),
            include_skills=True,
            top_k=kwargs.get("top_k", 5),
        )
        skills = [h for h in hits if h["memory_type"] == "agent_skill"]
        return {"evidence_status": "advisory" if skills else "unknown", "items": skills}

    def export_skill(self, memory_id):
        row = self.get(memory_id)
        if row is None:
            return None
        if row["memory_type"] != "agent_skill":
            raise ValueError("Export requires an active AgentSkill ID")
        data = row["data"]
        return dict(
            memory_id=row["logical_id"],
            name=data["name"],
            markdown=data["content"],
            applicability=data.get("applicability", {}),
            evidence_status="advisory",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("operation")
    parser.add_argument("--json", help="arguments object; read from stdin when omitted")
    args = parser.parse_args()
    raw = args.json if args.json is not None else sys.stdin.read()
    arguments = json.loads(raw) if raw.strip() else {}
    if not isinstance(arguments, dict):
        raise SystemExit("arguments must be a JSON object")
    print(json.dumps(ProteaClient.from_env().call(args.operation, **arguments), ensure_ascii=False))


# ---- rpc: one loopback transport, one retry policy ----


class RPCError(RuntimeError):
    def __init__(self, operation, status, detail, *, code=None):
        self.operation, self.status, self.code = operation, status, code
        super().__init__(f"Protea {operation} failed ({status}): {detail}")


def loopback_url(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Protea requires a loopback HTTP endpoint without credentials, query or fragment")
    return url.rstrip("/")


def call(url, token, project, owner_type, owner_id, operation, arguments=None, *, timeout=180, opener=None):
    if owner_type not in {"agent", "user"}:
        raise ValueError("Invalid RPC owner type")
    payload = dict(
        project=project, owner_type=owner_type, owner_id=owner_id, operation=operation, arguments=arguments or {}
    )
    request = Request(
        loopback_url(url) + "/rpc",
        data=json.dumps(payload, allow_nan=False).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    try:
        with (opener or urlopen)(request, timeout=timeout) as response:
            return json.load(response)["result"]
    except HTTPError as exc:
        raw = exc.read()
        code = None
        try:
            body = json.loads(raw or b"{}")
            detail = body.get("error", exc.reason) if isinstance(body, dict) else exc.reason
            code = body.get("code") if isinstance(body, dict) else None
        except (ValueError, UnicodeError):
            detail = exc.reason
        raise RPCError(operation, exc.code, detail, code=code) from exc


def retryable(error):
    if isinstance(error, RPCError):
        return error.status >= 500
    if isinstance(error, HTTPError):
        return error.code >= 500
    return isinstance(error, (OSError, URLError, HTTPException))


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int | None = 3
    initial_delay: float = 1
    multiplier: float = 2
    max_delay: float = 30

    def __post_init__(self):
        if self.attempts is not None and (type(self.attempts) is not int or self.attempts < 1):
            raise ValueError("Retry attempts must be positive or None")
        if not 0 <= self.initial_delay <= self.max_delay or self.multiplier < 1:
            raise ValueError("Invalid retry delays")

    def delay(self, error, attempt):
        if not retryable(error) or (self.attempts is not None and attempt >= self.attempts):
            return None
        return min(self.initial_delay * self.multiplier ** min(attempt - 1, 30), self.max_delay)


def retry_call(call, *, policy=RetryPolicy(), sleep=time.sleep, on_retry=None):
    attempt = 0
    while True:
        attempt += 1
        try:
            return call()
        except Exception as exc:
            delay = policy.delay(exc, attempt)
            if delay is None:
                raise
            if on_retry:
                on_retry(exc, delay)
            sleep(delay)


async def retry_call_async(call, *, policy=RetryPolicy(), sleep=asyncio.sleep):
    attempt = 0
    while True:
        attempt += 1
        try:
            return await asyncio.to_thread(call)
        except Exception as exc:
            delay = policy.delay(exc, attempt)
            if delay is None:
                raise
            await sleep(delay)


# Local alias kept so the client reads as a transport call at each call site.
rpc_call = call


if __name__ == "__main__":
    main()
