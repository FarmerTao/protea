"""Explicit HTTP test double; live EverOS validation is a separate benchmark."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


@pytest.fixture
def everos_server():
    state = {"requests": [], "rows": [], "episodes": [], "skills": [], "fail": None, "indexed": True}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, value, code=200):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(value).encode())

        def do_GET(self):
            self.respond({"status": "ok", "version": "test-double", "capabilities": {"embed": False}})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            op = self.path.rsplit("/", 1)[-1]
            state["requests"].append((op, body))
            if state["fail"] == op:
                self.respond({"error": "injected failure"}, 503)
                return
            if op == "add":
                record = None
                for message in body["messages"]:
                    content = message["content"]
                    if isinstance(content, str) and "{" in content:
                        try:
                            candidate = json.loads(content[content.index("{") :])
                        except ValueError:
                            continue
                        if isinstance(candidate, dict) and "available_at" in candidate and "id" in candidate:
                            record = candidate
                assert record is not None
                state["rows"].append(
                    {
                        "id": "case-" + record["id"],
                        "session_id": body["session_id"],
                        "agent_id": body["messages"][1]["sender_id"],
                        "app_id": body["app_id"],
                        "project_id": body["project_id"],
                        "task_intent": record["content"],
                        "approach": "original approach",
                        "key_insight": "test insight",
                        "quality_score": 0.2,
                        "timestamp": record["available_at"],
                        "score": 0.7,
                    }
                )
                state["episodes"].append(
                    {
                        "id": "episode-" + record["id"],
                        "session_id": body["session_id"],
                        "user_id": body["messages"][0]["sender_id"],
                        "app_id": body["app_id"],
                        "project_id": body["project_id"],
                        "subject": "Protein observation",
                        "summary": record["content"],
                        "episode": record["content"],
                        "timestamp": record["available_at"],
                        "type": "Conversation",
                        "score": 0.5,
                    }
                )
                data = {"status": "accumulated", "message_count": len(body["messages"])}
            elif op == "flush":
                data = {"status": "extracted"}
            elif "user_id" in body:
                episodes = [
                    r for r in state["episodes"] if all(r[k] == body[k] for k in ("app_id", "project_id", "user_id"))
                ]
                if op == "get":
                    episodes = [r for r in episodes if r["session_id"] == body["filters"]["session_id"]]
                if not state["indexed"]:
                    episodes = []
                data = {
                    "episodes": episodes,
                    "agent_cases": [],
                    "agent_skills": [],
                    "total_count": len(episodes),
                    "count": len(episodes),
                }
            else:
                rows = [r for r in state["rows"] if all(r[k] == body[k] for k in ("app_id", "project_id", "agent_id"))]
                if op == "get":
                    rows = [r for r in rows if r["session_id"] == body["filters"]["session_id"]]
                if not state["indexed"]:
                    rows = []
                data = {
                    "agent_cases": rows,
                    "agent_skills": state["skills"] if op == "search" else [],
                    "total_count": len(rows),
                    "count": len(rows),
                }
            self.respond({"request_id": "test-double", "data": data})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()
    thread.join()


class FakeSequenceSearch:
    """Deterministic MMseqs2 stand-in for tests: identity-derived bits, no vectors."""

    def search_details(self, query_sequence, sequences):
        query = "".join(str(query_sequence).split()).upper()
        hits = []
        for key, value in sequences.items():
            target = "".join(str(value).split()).upper()
            span = max(len(query), len(target))
            overlap = sum(1 for a, b in zip(query, target) if a == b)
            fident = overlap / span if span else 0.0
            hits.append(
                {
                    "id": key,
                    "score": round(fident * 100, 6),
                    "metric": "sequence_bits",
                    "fident": fident,
                    "qcov": 1.0,
                    "tcov": 1.0,
                    "alnlen": min(len(query), len(target)),
                    "evalue": 1e-3,
                    "bits": round(fident * 100, 6),
                }
            )
        hits.sort(key=lambda hit: (-hit["score"], hit["id"]))
        return hits
