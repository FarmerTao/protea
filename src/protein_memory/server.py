"""Loopback-only single-writer service. No hosted Memvid API or Laya service."""

from __future__ import annotations

import argparse
import hmac
import json
import os
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .errors import StaleObservations
from .memory.text_embeddings import TextEmbeddings
from .protein_memory import ProteinMemory
from .storage.mv2 import MV2Archive, safe_id


class LocalService:
    def __init__(self, root, *, project, user_id, agent_id, embedder, artifact_roots=()):
        self._operations = threading.Condition()
        self._lifecycle = threading.Lock()
        self._active = 0
        self._available = True
        self._transitioning = False
        self.project = safe_id(project)
        self.identities = {"user": safe_id(user_id), "agent": safe_id(agent_id)}
        self.archive = MV2Archive(root, embedder=embedder)
        marker = self.archive.get("agent", "system", "metadata", "project")
        if marker is not None and marker.get("project") != self.project:
            self.archive.close()
            raise ValueError("Archive belongs to a different project")
        if marker is None:
            if self.archive.stats()["records"]:
                self.archive.close()
                raise ValueError("Existing unbound archive needs explicit project migration")
            self.archive.put(
                "agent",
                "system",
                "metadata",
                "project",
                {"id": "project", "project": self.project},
                text="Project identity",
            )
        self.memories = {
            owner: ProteinMemory(
                root,
                owner_type=owner,
                owner_id=ident,
                archive=self.archive,
                artifact_roots=artifact_roots,
            )
            for owner, ident in self.identities.items()
        }
        from .memory.mv2_dream import DreamStore

        self.dream = DreamStore(self.archive, project, agent_id)
        from .memory.trajectory import TrajectoryStore

        self.trajectory = TrajectoryStore(self.archive, project, agent_id, self.dream)
        from .storage.extracted_memory import ExtractedMemoryStore

        self.extracted = ExtractedMemoryStore(self.archive, self.identities)
        from .memory.unified_cases import UnifiedCases

        self.unified_cases = UnifiedCases(self.memories["agent"], self.extracted)
        self.dream.case_products = self.unified_cases
        self.unified_cases.dream = self.dream
        self.lock = threading.RLock()
        for memory in self.memories.values():
            memory.write_lock = self.lock

    @contextmanager
    def operation(self):
        """Pin all service bindings until this request finishes, including native work."""
        with self._operations:
            if self._transitioning or not self._available:
                raise RuntimeError("Archive unavailable during recovery or after close")
            self._active += 1
        try:
            yield
        finally:
            with self._operations:
                self._active -= 1
                self._operations.notify_all()

    @contextmanager
    def _exclusive(self, timeout):
        deadline = time.monotonic() + timeout
        if not self._lifecycle.acquire(timeout=max(0, timeout)):
            raise TimeoutError("Another archive lifecycle operation is in progress")
        try:
            with self._operations:
                self._transitioning = True
                while self._active:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Archive users did not drain; archive left untouched")
                    self._operations.wait(remaining)
            with self.lock:
                yield
        finally:
            with self._operations:
                self._transitioning = False
                self._operations.notify_all()
            self._lifecycle.release()

    def health_stats(self):
        with self.operation():
            return self.archive.stats()

    def call(self, payload):
        # Authenticate recovery before taking the exclusive gate. It must not
        # count itself as an active reader and must remain usable after failure.
        if payload.get("operation") == "reopen":
            if (
                payload.get("project") != self.project
                or payload.get("owner_type") != "agent"
                or payload.get("owner_id") != self.identities["agent"]
            ):
                raise ValueError("Archive reopen is service-scoped")
            return self.reopen()
        with self.operation():
            return self._call(payload)

    def _call(self, payload):
        if payload.get("project") != self.project:
            raise ValueError("Project mismatch")
        owner = payload.get("owner_type")
        if owner not in self.identities or payload.get("owner_id") != self.identities[owner]:
            raise ValueError("Owner mismatch")
        memory = self.memories[owner]
        op = payload.get("operation")
        args = payload.get("arguments", {})
        if op in {"memory_case_search", "memory_prepare_protein"}:
            if owner != "agent":
                raise ValueError("Case products are agent-scoped")
            return (
                self.unified_cases.search(**args) if op == "memory_case_search" else self.unified_cases.prepare(**args)
            )
        # Native tools and blob verification must not hold the queue/state lock.
        if op == "rebuild_structure_view":
            return dict(path=str(memory.rebuild_structure_view()))
        with self.lock:
            if isinstance(op, str) and op.startswith("memory_"):
                if op == "memory_search":
                    return self.extracted.search(owner, **args)
                if op == "memory_records":
                    return self.extracted.records(owner, **args)
                if op == "memory_get":
                    return self.extracted.get(owner, **args)
                if op == "memory_profile":
                    kind = "user_profile" if owner == "user" else "agent_profile"
                    rows = self.extracted.records(owner, memory_type=kind, limit=1)
                    return rows[0] if rows else None
                if owner != "agent":
                    raise ValueError("Extraction orchestration is host/agent scoped")
                operations = {
                    "memory_begin": self.extracted.begin,
                    "memory_commit": self.extracted.commit,
                    "memory_fail": self.extracted.fail,
                    "memory_jobs": self.extracted.jobs,
                    "memory_session": self.extracted.state,
                    "memory_sessions": self.extracted.sessions,
                }
                if op not in operations:
                    raise ValueError("Unknown native memory operation")
                return operations[op](**args)
            if isinstance(op, str) and op.startswith("dream_"):
                if owner != "agent":
                    raise ValueError("Dream is agent-scoped")
                operations = {
                    "dream_submit": self.dream.submit,
                    "dream_claim": self.dream.claim,
                    "dream_finish": self.dream.finish,
                    "dream_delivery_status": self.dream.delivery_status,
                    "dream_recover": self.dream.recover,
                    "dream_abandon": self.dream.abandon,
                    "dream_status": self.dream.status,
                    "dream_current": self.dream.current,
                    "dream_verify": self.dream.verify,
                }
                if op not in operations:
                    raise ValueError("Unknown Dream operation")
                return operations[op](**args)
            if isinstance(op, str) and op.startswith("trajectory_"):
                # Tool-boundary recording for any agent; trees feed the same Dream queue.
                if owner != "agent":
                    raise ValueError("Attempts are agent-scoped")
                operations = {
                    "trajectory_open": self.trajectory.open,
                    "trajectory_record": self.trajectory.record,
                    "trajectory_close": self.trajectory.close,
                    "trajectory_tree": self.trajectory.tree,
                    "trajectory_submit": self.trajectory.submit,
                    "trajectory_schedule": self.trajectory.schedule,
                    "trajectory_tick": self.trajectory.tick,
                }
                if op not in operations:
                    raise ValueError("Unknown trajectory operation")
                return operations[op](**args)
            if op == "status":
                stats = memory.stats()
                from .storage.extracted_memory import PRODUCTS, VERSION

                stats["native_memory"] = dict(
                    version=VERSION,
                    products={
                        kind: len(self.extracted.records(owner, memory_type=kind, limit=1000))
                        for kind, (track, _) in PRODUCTS.items()
                        if track == owner
                    },
                )
                if owner == "agent":
                    stats["native_memory"]["jobs"] = self.extracted.jobs()
                if owner == "agent":
                    stats["dream_jobs"] = self.dream.status()
                    latest = {}
                    for r in self.dream.rows("result", where=lambda r: r["status"] == "completed"):
                        if r.get("revision", 0) > latest.get(r["key"], {}).get("revision", 0):
                            latest[r["key"]] = r
                    stats["dream_skill_count"] = sum(len(r.get("skills") or []) for r in latest.values())
                products = stats["native_memory"]["products"]
                stats["total_cases"] = products.get("agent_case", 0)
                stats["total_skills"] = products.get("agent_skill", 0) + stats.get("dream_skill_count", 0)
                return stats
            if op == "observation_record":
                if owner != "agent":
                    raise ValueError("Design observations are agent-scoped")
                ident = memory.record_observation(args["observation"])
                return dict(id=ident, record=memory.observation(ident))
            if op == "observation_get":
                if owner != "agent":
                    raise ValueError("Design observations are agent-scoped")
                return memory.observation(args["id"])
            raise ValueError("Unsupported operation")

    def reopen(self, *, timeout=30):
        """Drain requests, then atomically replace all archive-dependent bindings."""
        with self._exclusive(timeout):
            root, embedder = self.archive.root, self.archive.embedder
            artifact_roots = self.memories["agent"].artifact_roots
            self._available = False
            self.archive.close()
            archive = MV2Archive(root, embedder=embedder)
            try:
                marker = archive.get("agent", "system", "metadata", "project")
                if marker is None or marker.get("project") != self.project:
                    raise ValueError("Archive project identity changed during recovery")
                from .memory.mv2_dream import DreamStore
                from .memory.trajectory import TrajectoryStore

                memories = {
                    owner: ProteinMemory(
                        root, owner_type=owner, owner_id=ident, archive=archive, artifact_roots=artifact_roots
                    )
                    for owner, ident in self.identities.items()
                }
                for memory in memories.values():
                    memory.write_lock = self.lock
                dream = DreamStore(archive, self.project, self.identities["agent"])
                trajectory = TrajectoryStore(archive, self.project, self.identities["agent"], dream)
                stats = archive.stats()
            except BaseException:
                # Keep the new instance reachable if its close fails, retaining
                # its writer lease until an explicit recovery can close it.
                self.archive = archive
                archive.close()
                raise
            self.archive, self.memories, self.dream, self.trajectory = archive, memories, dream, trajectory
            from .storage.extracted_memory import ExtractedMemoryStore

            self.extracted = ExtractedMemoryStore(archive, self.identities)
            from .memory.unified_cases import UnifiedCases

            self.unified_cases = UnifiedCases(self.memories["agent"], self.extracted)
            self.dream.case_products = self.unified_cases
            self.unified_cases.dream = self.dream
            self._available = True
            return dict(status="reopened", write_blocked=stats.get("write_blocked"))

    def close(self, *, timeout=30):
        with self._exclusive(timeout):
            self._available = False
            self.archive.close()


def http_server(service, token, port):
    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, *args):
            pass

        def reply(self, code, data):
            raw = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path != "/health":
                return self.reply(404, {"error": "not found"})
            # A permanently blocked writer means every write fails; reporting "ok"
            # here would hide a dead memory behind a green probe.
            try:
                stats = service.health_stats()
            except Exception as exc:
                return self.reply(503, dict(status="unavailable", error=str(exc)))
            blocked = bool(stats.get("write_blocked"))
            self.reply(
                503 if blocked else 200,
                dict(
                    status="blocked" if blocked else "ok",
                    schema="protea-local-mv2-v1",
                    write_blocked=blocked,
                    records=stats.get("records"),
                    capabilities={
                        "storage": not blocked,
                        "local_embedding": True,
                        "llm": None,
                        "multimodal": None,
                    },
                ),
            )

        def do_POST(self):
            if self.path != "/rpc":
                return self.reply(404, {"error": "not found"})
            if not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
                return self.reply(401, {"error": "unauthorized"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16_000_000:
                    raise ValueError("Invalid body size")
                result = service.call(json.loads(self.rfile.read(size)))
                self.reply(200, {"result": result})
            except StaleObservations as exc:
                self.reply(409, {"error": str(exc), "code": exc.code})
            except (ValueError, KeyError, TypeError) as exc:
                self.reply(400, {"error": str(exc)})
            except Exception as exc:
                self.reply(503, {"error": type(exc).__name__ + ": " + str(exc)})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--user-id", required=True)
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--port", type=int, default=18805)
    parser.add_argument("--artifact-root", action="append", default=[])
    args = parser.parse_args()
    os.environ["MEMVID_TELEMETRY"] = "0"
    os.environ["HF_HUB_OFFLINE"] = "1"
    token = Path(args.token_file).read_text().strip()
    os.chmod(args.token_file, 0o600)
    if len(token) < 32:
        raise ValueError("Local service token must contain at least 32 characters")
    embedder = TextEmbeddings(model_dir=args.model_dir)
    embedder.embed_query("Local embedding startup check")
    service = LocalService(
        args.root,
        project=args.project,
        user_id=args.user_id,
        agent_id=args.agent_id,
        embedder=embedder,
        artifact_roots=args.artifact_root or [args.root],
    )
    server = http_server(service, token, args.port)
    try:
        server.serve_forever()
    finally:
        try:
            server.server_close()
        finally:
            service.close()


if __name__ == "__main__":
    main()
