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
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class ProteaClient:
    def __init__(self, url, token, project, agent_id, *, timeout=180):
        if urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Protea client only talks to a loopback service")
        self.url, self.token, self.project, self.agent_id, self.timeout = (
            url.rstrip("/"),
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
        )

    def call(self, operation, **arguments):
        payload = dict(
            project=self.project, owner_type="agent", owner_id=self.agent_id, operation=operation, arguments=arguments
        )
        request = Request(
            self.url + "/rpc",
            data=json.dumps(payload, allow_nan=False).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.token},
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.load(response)["result"]
        except HTTPError as exc:
            detail = json.loads(exc.read() or b"{}").get("error", exc.reason)
            raise RuntimeError(f"Protea {operation} failed ({exc.code}): {detail}") from None

    def status(self):
        return self.call("status")

    def recall(self, **kwargs):
        return self.call(
            "recall",
            query=kwargs.get("query", ""),
            top_k=kwargs.get("top_k", 10),
            target=kwargs.get("target"),
            protocol=kwargs.get("protocol"),
        )

    def get(self, memory_id):
        return self.call("get", id=memory_id)

    def consult(self, **kwargs):
        evaluation = kwargs.get("evaluation") or {}
        skills = self.call(
            "skills",
            protocol=evaluation.get("provenance"),
            target=kwargs.get("target"),
            limit=kwargs.get("top_k", 5),
        )
        return {"evidence_status": "advisory" if skills else "unknown", "items": skills}

    def export_skill(self, memory_id):
        return self.call("get", id=memory_id)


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


if __name__ == "__main__":
    main()
