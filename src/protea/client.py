"""Minimal loopback client for the local Protea service, usable by any agent.

Python:
    c = ProteaClient.from_env()
    s = c.call("trajectory_open", target="IL6", objective={...}, root={"sequence": "..."}, root_utility=3.1)
    c.call("trajectory_record", session_id=s["session_id"], tool="mpnn", inputs=[{"sequence": "..."}],
           output={"sequence": "..."}, utility=2.4, cost=12.0)

Shell (arguments as one JSON object on stdin or --json):
    echo '{"session_id": "...", ...}' | python -m protea.client trajectory_record

Environment: PROTEA_URL (default http://127.0.0.1:18805), PROTEA_TOKEN_FILE, PROTEA_PROJECT,
PROTEA_AGENT_ID. Only loopback URLs are accepted; data never leaves the machine.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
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

# A read/tool bearer must never be sufficient to impersonate native extraction.
NATIVE_WRITE_OPS = frozenset(
    {
        "memory_begin",
        "memory_commit",
        "memory_fail",
        "memory_prepare_protein",
        "memory_forget_mcp_session",
        "dream_submit",
        "dream_claim",
        "dream_finish",
        "dream_recover",
        "dream_abandon",
        "trajectory_open",
        "trajectory_record",
        "trajectory_close",
        "trajectory_submit",
        "trajectory_schedule",
        "trajectory_tick",
        "observation_record",
        "rebuild_structure_view",
        "reopen",
    }
)
READ_OPS = frozenset(
    {
        "status",
        "memory_search",
        "memory_list",
        "memory_records",
        "memory_get",
        "memory_profile",
        "memory_jobs",
        "memory_session",
        "memory_sessions",
        "dream_delivery_status",
        "dream_status",
        "dream_current",
        "dream_verify",
        "trajectory_tree",
        "observation_get",
    }
)


def native_writer_path(token_file: str | Path) -> Path:
    # Keep writer secrets outside experiment directories exposed as artifact roots.
    identity = str(Path(token_file).expanduser().resolve()).encode()
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return state / "protea" / "native-writers" / hashlib.sha256(identity).hexdigest()


class ProteaClient:
    def __init__(
        self,
        url: str,
        token: str,
        project: str,
        agent_id: str,
        *,
        user_id: str | None = None,
        timeout: int = 180,
        writer_token_file: str | None = None,
    ) -> None:
        self.writer_token_file = writer_token_file
        self.user_id = user_id
        self.url, self.token, self.project, self.agent_id, self.timeout = (
            loopback_url(url),
            token,
            project,
            agent_id,
            timeout,
        )

    @classmethod
    def from_env(cls) -> "ProteaClient":
        missing = [k for k in ("PROTEA_PROJECT", "PROTEA_AGENT_ID") if not os.environ.get(k)]
        if missing:
            raise ValueError("Set " + ", ".join(missing))
        token_path = os.environ.get("PROTEA_TOKEN_FILE")
        token = os.environ.get("PROTEA_API_KEY", "").strip() or (
            Path(token_path).expanduser().read_text().strip() if token_path else ""
        )
        if not token:
            raise ValueError("Set nonempty PROTEA_TOKEN_FILE or PROTEA_API_KEY")
        writer = os.environ.get("PROTEA_WRITER_TOKEN_FILE")
        if writer is None and token_path:
            writer = str(native_writer_path(token_path))
        return cls(
            os.environ.get("PROTEA_URL", "http://127.0.0.1:18805"),
            token,
            os.environ["PROTEA_PROJECT"],
            os.environ["PROTEA_AGENT_ID"],
            user_id=os.environ.get("PROTEA_USER_ID"),
            writer_token_file=writer,
            timeout=float(os.environ.get("PROTEA_TIMEOUT", "360")),
        )

    def call(self, operation: str, **arguments) -> dict:
        return rpc_call(
            self.url,
            self.token,
            self.project,
            "agent",
            self.agent_id,
            operation,
            arguments,
            timeout=self.timeout,
            writer_token_file=self.writer_token_file,
        )

    def memory_call(self, operation: str, *, owner: str = "agent", **arguments) -> dict:
        if owner not in {"user", "agent"}:
            raise ValueError("Invalid owner")
        ident = self.user_id if owner == "user" else self.agent_id
        if not ident:
            raise ValueError("Configure the bound user identity for user memory")
        return rpc_call(
            self.url,
            self.token,
            self.project,
            owner,
            ident,
            operation,
            arguments,
            timeout=self.timeout,
            writer_token_file=self.writer_token_file,
        )

    def search_memory(self, *, owner: str, **arguments) -> dict:
        return self.memory_call("memory_search", owner=owner, **arguments)

    def memory_profile(self, *, owner: str) -> dict:
        return self.memory_call("memory_profile", owner=owner)

    def get_memory(self, *, owner: str, memory_id: str, memory_type: str | None = None) -> dict:
        return self.memory_call("memory_get", owner=owner, memory_id=memory_id, memory_type=memory_type)

    async def extract_conversation(self, session_id, messages, *, provider, model, metadata=None, settings=None):
        from .memory.extraction import MemoryWriter

        async def rpc(op, args=None, *, owner="agent"):
            return await asyncio.to_thread(self.memory_call, op, owner=owner, **(args or {}))

        return await MemoryWriter(
            rpc, user_id=self.user_id, agent_id=self.agent_id, provider=provider, model=model, settings=settings
        ).ingest(session_id, messages, metadata=metadata)

    def status(self) -> dict:
        return self.call("status")

    def reopen(self) -> dict:
        """Recover an archive blocked by an uncertain commit; the documented way out of a 503."""
        return self.call("reopen")

    def recall(self, **kwargs) -> list:
        if "sequence_role" in kwargs or "structure_role" in kwargs:
            raise ValueError("Case search does not support sequence_role or structure_role filters")
        mode = kwargs.get("mode", "text")
        return self.call(
            "memory_search",
            query=kwargs.get("query"),
            memory_type="agent_case",
            sequence=kwargs.get("sequence") if mode in {"sequence", "multi_modal"} else None,
            structure_path=kwargs.get("structure_path") if mode in {"structure", "multi_modal"} else None,
            chain_roles=kwargs.get("chain_roles"),
            top_k=kwargs.get("top_k", 10),
            target=kwargs.get("target"),
            protocol=kwargs.get("protocol"),
            conditions=kwargs.get("conditions"),
            include_skills=kwargs.get("include_skills", False),
            case_filters=kwargs.get("case_filters"),
        )

    def search_history(self, **arguments) -> dict:
        from .query import search_history

        return search_history(self, **arguments)

    def get_evidence(self, **arguments) -> dict:
        from .query import get_evidence

        return get_evidence(self, **arguments)

    def get(self, memory_id: str) -> dict:
        return self.memory_call("memory_get", memory_id=memory_id)

    def consult(self, **kwargs) -> dict:
        evaluation = kwargs.get("evaluation") or {}
        hits = self.call(
            "memory_search",
            query=kwargs.get("query") or kwargs.get("intervention"),
            memory_type="agent_case",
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

    def export_skill(self, memory_id: str) -> dict | None:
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


def main() -> None:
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
    def __init__(self, operation: str, status: int, detail: str, *, code: str | None = None) -> None:
        self.operation, self.status, self.code = operation, status, code
        super().__init__(f"Protea {operation} failed ({status}): {detail}")


def loopback_url(url: str) -> str:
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


def call(
    url: str,
    token: str,
    project: str,
    owner_type: str,
    owner_id: str,
    operation: str,
    arguments: dict | None = None,
    *,
    timeout: int = 180,
    opener=None,
    writer_token_file: str | None = None,
) -> dict:
    if owner_type not in {"agent", "user"}:
        raise ValueError("Invalid RPC owner type")
    payload = dict(
        project=project, owner_type=owner_type, owner_id=owner_id, operation=operation, arguments=arguments or {}
    )
    if operation in NATIVE_WRITE_OPS and writer_token_file is not None:
        token = Path(writer_token_file).read_text().strip()
    request = Request(
        url + "/rpc",  # URL already validated by loopback_url() in ProteaClient.__init__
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


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int | None = 3
    initial_delay: float = 1
    multiplier: float = 2
    max_delay: float = 30

    def __post_init__(self):
        if self.attempts is not None and (type(self.attempts) is not int or self.attempts < 1):
            raise ValueError("Retry attempts must be positive")
        if not 0 <= self.initial_delay <= self.max_delay or self.multiplier < 1:
            raise ValueError("Invalid retry delays")

    @staticmethod
    def is_retryable(error):
        """Check if an error should be retried."""
        if isinstance(error, RPCError):
            return error.status >= 500
        if isinstance(error, HTTPError):
            return error.code >= 500
        return isinstance(error, (OSError, URLError, HTTPException))

    def delay(self, error, attempt):
        if not self.is_retryable(error) or (self.attempts is not None and attempt >= self.attempts):
            return None
        return min(self.initial_delay * self.multiplier ** min(attempt - 1, 30), self.max_delay)


def retry_call(call, *, policy: RetryPolicy = RetryPolicy(), sleep=time.sleep, on_retry=None):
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


async def retry_call_async(call, *, policy: RetryPolicy = RetryPolicy(), sleep=asyncio.sleep):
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
