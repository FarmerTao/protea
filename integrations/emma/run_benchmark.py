"""Opt-in isolated host launcher. Does not alter the original design repository."""

import argparse
import inspect
import json
import sys
from pathlib import Path

from protein_memory.__main__ import configured_store
from protein_memory.design_bridge import DesignMemoryBridge, design_runner_class
from protein_memory.experiment_manifest import build_manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--arm", choices=["none", "text", "sequence", "structure", "dual"], required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--family", required=True, help="Declared biological target family, not an invented split ID")
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.host_root.resolve(strict=True)))
    from src.config import load_config
    from src.runner import ProteinDesignRunner

    config = load_config(str(args.config.resolve(strict=True)))
    # Reject incompatible hosts rather than depending on implicit monkey patches.
    required = ["_start_long_term_memory", "_close_long_term_memory", "_record_long_term_memory_cycle", "run_design"]
    for method in required:
        if not hasattr(ProteinDesignRunner, method):
            raise RuntimeError(f"Unsupported host: missing {method}")
    if "parent_binder" not in inspect.signature(ProteinDesignRunner.run_design).parameters:
        raise RuntimeError("Unsupported host run_design signature")
    if args.cycles < 1:
        raise ValueError("cycles must be positive")
    if args.output.exists():
        raise ValueError("Use a new, isolated output directory")
    config.design.output_path = str(args.output.resolve())
    config.design.n_cycles = args.cycles
    config.design.enable_design_speculation = False
    config.design.memory.enabled = args.arm != "none"
    config.design.memory.fail_open = False
    config.design.memory.task_id = args.run_id
    if args.check_only:
        print(
            json.dumps(
                {
                    "status": "host_interface_ready",
                    "arm": args.arm,
                    "target": config.target.name,
                    "cycles": args.cycles,
                    "note": "No models/services invoked; not an end-to-end readiness guarantee",
                }
            )
        )
        return
    audit = args.output.resolve() / "memory-benchmark.jsonl"

    def factory():
        store = configured_store(str(args.output.resolve() / "memory-evidence.sqlite3"), args.run_id)
        if args.arm in {"sequence", "dual"}:
            if hasattr(store, "evidence"):
                available = store.evidence.embedder is not None
            else:
                available = store.status()["protein_capabilities"]["sequence_configured"]
            if not available:
                raise RuntimeError("ESM must be configured in EverOS for the sequence/dual arm")
        return DesignMemoryBridge(store, arm=args.arm, audit_path=audit)

    runner_class = design_runner_class(
        ProteinDesignRunner,
        memory_factory=None if args.arm == "none" else factory,
        audit_path=audit,
        run_id=args.run_id,
        telemetry_path=args.output.resolve() / "cost-ledger.jsonl",
    )
    runner = runner_class(config, seed=args.seed)
    manifest = build_manifest(
        config.model_dump(mode="json"),
        host_source=args.host_root / "src",
        memory_source=Path(__file__).resolve().parents[2] / "src",
        arm=args.arm,
        run_id=args.run_id,
        seed=args.seed,
        family=args.family,
        split=args.split,
    )
    manifest_path = args.output / "experiment-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))
    try:
        manifest["status"] = "running"
        manifest_path.write_text(json.dumps(manifest, indent=2))
        runner.run()
        manifest["status"] = "host_returned"
    except BaseException as exc:
        manifest["status"] = "error"
        manifest["error_type"] = type(exc).__name__
        raise
    finally:
        manifest_path.write_text(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
