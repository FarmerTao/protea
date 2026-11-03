"""Loopback-only single-writer service. No hosted Memvid API or Laya service."""

from __future__ import annotations

import argparse
import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .memory.text_embeddings import TextEmbeddings
from .protein_memory import ProteinMemory
from .storage.mv2 import MV2Archive, digest, safe_id


class LocalService:
    def __init__(self, root, *, project, user_id, agent_id, embedder, artifact_roots=()):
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
        self.lock = threading.RLock()
        for memory in self.memories.values():
            memory.write_lock = self.lock

    def call(self, payload):
        if payload.get("project") != self.project:
            raise ValueError("Project mismatch")
        owner = payload.get("owner_type")
        if owner not in self.identities or payload.get("owner_id") != self.identities[owner]:
            raise ValueError("Owner mismatch")
        memory = self.memories[owner]
        op = payload.get("operation")
        args = payload.get("arguments", {})
        if op in {"recall", "search_multi_modal"}:
            from .storage.evidence_cards import prompt_hit

            hits = memory.search_by_text(**args) if op == "recall" else memory.search_multi_modal(**args)
            return [prompt_hit(h) for h in hits]
        if op == "cluster":
            ids = args.get("case_ids")
            rows = None
            if ids is not None:
                if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
                    raise ValueError("Unique non-empty case_ids required")
                rows = [memory.get_case(i) for i in ids]
                if any(row is None for row in rows):
                    raise ValueError("Unknown cluster case")
            return memory.cluster_cases(cases=rows, text_min=args.get("text_min", 0.8))
        # Native tools and blob verification must not hold the queue/state lock.
        if op == "rebuild_structure_view":
            return dict(path=str(memory.rebuild_structure_view()))
        if op == "refresh_interface_cases":
            return memory.refresh_interface_cases(**args)
        if op == "cluster_design_cases":
            return memory.cluster_design_cases(**args)
        if op == "create_design_family":
            record = memory.create_design_family(**args)
            return dict(id=record["id"], record=record)
        with self.lock:
            if isinstance(op, str) and op.startswith("dream_"):
                if owner != "agent":
                    raise ValueError("Dream is agent-scoped")
                operations = {
                    "dream_submit": self.dream.submit,
                    "dream_claim": self.dream.claim,
                    "dream_finish": self.dream.finish,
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
                catalogs = self.archive.records(owner, self.identities[owner], "interface_catalog")
                latest_catalogs = {}
                for catalog in catalogs:
                    scope = (catalog["target"], catalog["protocol"])
                    if catalog["generation"] > latest_catalogs.get(scope, {}).get("generation", 0):
                        latest_catalogs[scope] = catalog
                stats["interface_case_catalogs"] = list(latest_catalogs.values())
                stats["active_interface_case_count"] = sum(len(c["case_ids"]) for c in latest_catalogs.values())
                stats["design_observation_count"] = sum(c.get("case_kind") == "protein_design" for c in memory.cases())
                if owner == "agent":
                    stats["dream_jobs"] = self.dream.status()
                    latest = {}
                    for r in self.dream.rows("result", where=lambda r: r["status"] == "completed"):
                        if r.get("revision", 0) > latest.get(r["key"], {}).get("revision", 0):
                            latest[r["key"]] = r
                    stats["dream_skill_count"] = sum(len(r.get("skills") or []) for r in latest.values())
                    stats["cluster_skill_count"] = sum(
                        r.get("lane") == "embedding-cluster"
                        for r in self.archive.records(owner, self.identities[owner], "skill")
                    )
                    stats["total_skills"] += stats["dream_skill_count"]
                    stats["cluster_jobs"] = [
                        dict(
                            id=j["id"],
                            source_case_ids=j["source_case_ids"],
                            status=(self.archive.get(owner, self.identities[owner], "job_result", j["id"]) or {}).get(
                                "status", "running_or_interrupted"
                            ),
                        )
                        for j in self.archive.records(owner, self.identities[owner], "job")
                    ]
                return stats
            if op == "remember":
                ident = memory.add_case(args["case"])
                return dict(id=ident, record=memory.get_case(ident))
            if op == "get":
                # Skill IDs are exported through the same lookup; cases win on collision.
                return memory.get_case(args["id"]) or memory.get_skill(args["id"])
            if op == "publish_advisory":
                ident = memory.publish_advisory(args["skill"])
                return dict(id=ident)
            if op == "skills":
                limit = args.get("limit", 4)
                dream = self.dream.skills(args.get("protocol"), args.get("target"), limit) if owner == "agent" else []
                advisory = [
                    r
                    for r in self.archive.records(owner, self.identities[owner], "skill")
                    if r.get("status") == "advisory"
                    and r.get("source") != "dream"
                    and r.get("lane") != "dream"
                    and r.get("protocol") == args.get("protocol")
                    and (args.get("target") is None or r.get("target") == args["target"])
                ]
                # Both learning lanes remain visible when the prompt budget is small.
                combined = []
                for index in range(max(len(dream), len(advisory))):
                    for lane in (dream, advisory):
                        if index < len(lane):
                            combined.append(lane[index])
                return combined[:limit]
            if op == "claim_job":
                if owner != "agent":
                    raise ValueError("Learning jobs belong to agents")
                ident = safe_id(args["id"])
                if any(memory.get_case(i) is None for i in args["source_case_ids"]):
                    raise ValueError("Job references unknown cases")
                old = self.archive.get(owner, self.identities[owner], "job", ident)
                if old is not None:
                    if old != args:
                        raise ValueError("Job ID reused for different inputs")
                    result = self.archive.get(owner, self.identities[owner], "job_result", ident)
                    return {
                        "claimed": False,
                        "status": result["status"] if result else "running_or_interrupted",
                    }
                self.archive.put(
                    owner,
                    self.identities[owner],
                    "job",
                    ident,
                    args,
                    text="Learning job inputs",
                )
                return {"claimed": True}
            if op == "job_progress":
                if owner != "agent" or args.get("phase") not in {"correcting_rejected_policy", "policy_audited"}:
                    raise ValueError("Invalid learning job progress")
                if self.archive.get(owner, self.identities[owner], "job", args["id"]) is None:
                    raise ValueError("Job has not been claimed")
                # Progress and final receipts are distinct immutable records.
                self.archive.put(
                    owner,
                    self.identities[owner],
                    "job_progress",
                    "progress-" + digest(args)[:24],
                    args,
                    text="Learning job intermediate receipt",
                )
                return args
            if op == "job_result":
                if owner != "agent" or args.get("status") not in {
                    "completed",
                    "failed",
                    "skipped",
                }:
                    raise ValueError("Invalid learning job result")
                if self.archive.get(owner, self.identities[owner], "job", args["id"]) is None:
                    raise ValueError("Job has not been claimed")
                self.archive.put(
                    owner,
                    self.identities[owner],
                    "job_result",
                    args["id"],
                    args,
                    text="Learning job result",
                )
                return args
            if op == "case_catalog":
                return [
                    {k: row.get(k) for k in ("id", "target", "protocol", "task_id", "case_kind")}
                    for row in memory.cases()
                ]
            if op == "cases":
                ids = args.get("case_ids")
                if ids is None:
                    return memory.cases()
                rows = [memory.get_case(i) for i in ids]
                if any(row is None for row in rows):
                    raise ValueError("Unknown case")
                return rows
            raise ValueError("Unsupported operation")

    def close(self):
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
            self.reply(
                200,
                dict(
                    status="ok",
                    schema="protea-local-mv2-v1",
                    capabilities={
                        "storage": True,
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
