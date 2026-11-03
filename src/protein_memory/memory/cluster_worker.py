"""Checkpoint-triggered Cluster learning from bounded, score-independent MV2 cohorts."""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import time
from pathlib import Path
from types import SimpleNamespace

from protein_memory.storage.mv2 import digest


def write_receipt(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    temporary.replace(path)


def abandon_batch(root, batch_id, *, reason):
    """Explicit diagnosis acknowledgement; keep the original receipt and consumed cases."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("Diagnosis reason required")
    from protein_memory.storage.mv2 import safe_id
    root = Path(root)
    batch_id = safe_id(batch_id)
    with (root / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        receipt = json.loads((root / (batch_id + ".json")).read_text())
        if receipt["id"] != batch_id or receipt["status"] not in {"failed", "running"}:
            raise ValueError("Only failed/interrupted batches can be abandoned")
        path = root / ("ack-" + batch_id + ".json")
        if path.exists():
            old = json.loads(path.read_text())
            if old["reason"] != reason or old["receipt_digest"] != digest(receipt):
                raise ValueError("Abandon acknowledgement is immutable")
            return old
        row = dict(batch_id=batch_id, reason=reason, receipt_digest=digest(receipt),
                   acknowledged_at=time.time(), action="abandon_without_retry")
        write_receipt(path, row)
        return row


async def run_once(backend, root, *, batch_size=8):
    """Each source case belongs to one cohort; startup never repeats ambiguous paid work."""
    if type(batch_size) is not int or not 2 <= batch_size <= 16:
        raise ValueError("cluster batch_size must be 2..16")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    prior = [json.loads(p.read_text()) for p in root.glob("batch-*.json")]
    def acknowledged(receipt):
        path = root / ("ack-" + receipt["id"] + ".json")
        if not path.exists():
            return False
        row = json.loads(path.read_text())
        return (row.get("batch_id") == receipt["id"] and row.get("receipt_digest") == digest(receipt)
                and row.get("action") == "abandon_without_retry" and bool(row.get("reason")))

    if any(p["status"] in {"running", "failed"} and not acknowledged(p) for p in prior):
        raise RuntimeError("Cluster has interrupted/failed work; inspect before restarting")
    used = {i for p in prior for i in p["case_ids"]}
    jobs = await asyncio.to_thread(backend._rpc, "dream_status")
    if not jobs:
        return {"status": "waiting_for_checkpoint"}
    scopes = {(j["target"], j["protocol"]) for j in jobs}
    catalog = await asyncio.to_thread(backend._rpc, "case_catalog")
    for target, protocol in sorted(scopes):
        ids = sorted(
            r["id"]
            for r in catalog
            if r["id"] not in used
            and (r["target"], r["protocol"]) == (target, protocol)
            and r["case_kind"] == "protein_design"
        )
        if len(ids) < 2:
            continue
        ids = ids[:batch_size]
        ident = "batch-" + digest(ids)[:24]
        path = root / (ident + ".json")
        receipt = dict(
            id=ident,
            status="running",
            case_ids=ids,
            target=target,
            protocol=protocol,
            started=time.time(),
            selection="stable_id_order_not_outcome",
        )
        write_receipt(path, receipt)
        try:
            result = await backend.consolidate(target=target, protocol=protocol, case_ids=ids)
            receipt["report"] = result
            blocked = [p for p in result["published"] if p.get("status") in {"deferred", "failed", "running"}]
            if blocked:
                raise RuntimeError("Cluster synthesis blocked: " + json.dumps(blocked))
            published = [p["id"] for p in result["published"] if "id" in p]
            receipt.update(
                status="completed" if published else "no_skill",
                finished=time.time(),
                published_skill_ids=published,
                report=result,
            )
            write_receipt(path, receipt)
            return {k: v for k, v in receipt.items() if k != "report"}
        except Exception as exc:
            receipt.update(status="failed", finished=time.time(), error_type=type(exc).__name__, error=str(exc))
            write_receipt(path, receipt)
            raise
    return {"status": "waiting_for_cases"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    parser.add_argument("--abandon-batch")
    parser.add_argument("--reason")
    parser.add_argument("--state", required=True)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.abandon_batch:
        print(json.dumps(abandon_batch(args.state, args.abandon_batch, reason=args.reason)))
        return
    if not args.config:
        parser.error("--config is required for worker execution")
    from opendde_harness.config.loader import load_config, set_config_path

    from protein_memory.integrations.harness import HarnessBackend

    set_config_path(Path(args.config))
    config = load_config()
    backend = HarnessBackend(
        SimpleNamespace(
            config=config.plugins.config["protea"],
            services=SimpleNamespace(user_id=config.memory.user_id, agent_id=config.memory.agent_id),
        )
    )
    root = Path(args.state)
    root.mkdir(parents=True, exist_ok=True)
    with (root / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with asyncio.Runner() as runner:
            while True:
                result = runner.run(
                    run_once(backend, root, batch_size=int(backend.settings.get("cluster_batch_size", 8)))
                )
                if not result["status"].startswith("waiting"):
                    print(json.dumps(result), flush=True)
                if args.once:
                    break
                time.sleep(5)


if __name__ == "__main__":
    main()
