# Actual diffusion execution handoff

Engineering GPU smoke **passed** at `smoke-v5`; fixed calibration completed4/8/8. Scientific none is running under continuation2484824/child2484825; text/full queued. Do not execute the example commands again. Never rerun earlier smoke/calibration/launcher directories.

## Actual environment (host zkln-05)

```sh
cd /data/tyy/dev/protein_memory/benchmarks/diffusion_loop
export PYTHONPATH=/data/tyy/dev/protein_memory/src:/data/tyy/dev/release/OpenDDE-Harness
export OPENDDE_HARNESS_NODE=/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=8
```

User permits shared GPUs. Before each acquired lease, require3fresh UUID samples with >=24000MiB free, record other occupancy, take our own root/leases lock. Never kill others or access machine10. Shared load means wall time is not evidence of algorithmic speedup.

## Completed preparation (do not repeat)

`frozen-v5/backend.json` pins actual BoltzGen, corrected ProteinMPNN ABI wrapper, generic OpenDDE checkpoint and independent sequence-only evaluator. `smoke-v5/status.json` and `strict-smoke-validation.log` confirm real three-stage chain. Earlier failed engineering attempts remain. v5 reused v4 generation with original generation source/config/receipts; successful MPNN/refold were new. The smoke is engineering evidence, not scientific efficacy.

Fixed calibration already launched once: PID2437744, `calibration-launch.json`, `calibration-launch.log`, outputs `calibration/calibration.json`. Budget4backbones/8MPNN/8refold. Follow original process; retain all failures/unattempted slots, no replenishment.

## Once calibration completes

05-local production memory is `http://127.0.0.1:18821` (memoryPID2428221; CPU Laya8093/PID2405274). It no longer depends on Mac SSH relay. Old18801/18811 failures remain as history. Actual client+scientific empty-scope binding: `/data/tyy/protea-diffusion-loop-20261003/connectivity-engineering/from05-local-service.json`. Recheck service health before import/launch; do not silently downgrade full memory.

The following are once-only commands, executed only when their output is absent and prior stage is terminal success:

```sh
/data/tyy/protea-diffusion-loop-20261003/controller-venv/bin/python freeze_history.py --calibration /data/tyy/protea-diffusion-loop-20261003/calibration/calibration.json --memory-url http://127.0.0.1:18821 --output /data/tyy/protea-diffusion-loop-20261003/historical-memory
/data/tyy/protea-diffusion-loop-20261003/controller-venv/bin/python freeze_plans.py --root /data/tyy/protea-diffusion-loop-20261003 --gpu-uuid GPU-6c8be731-9da3-9bec-7c19-f96f1fd36159 --memory-preflight /data/tyy/protea-diffusion-loop-20261003/connectivity-engineering/from05-local-service.json --config /home/zkln/.opendde_harness/config.json --preparation /data/tyy/protea-diffusion-loop-20261003/frozen-v6 --smoke /data/tyy/protea-diffusion-loop-20261003/smoke-v6-revalidation
/data/tyy/protea-diffusion-loop-20261003/controller-venv/bin/python launch_registered.py --root /data/tyy/protea-diffusion-loop-20261003 --config /home/zkln/.opendde_harness/config.json
```

Frozen source, actual backend, strict smoke, calibration/P0/H, service and scope bindings must pass mechanical registration checks. A partial freeze error is not permission to overwrite its records. Scientific dispatch is none/text/full sequential on one acquired sharedGPU, each4rounds with8/16/16slots. All failures count. Strong text/full use the same native history; full uses official procedure-v6 Laya/Dream. Natural hold is valid, errors are errors, and Agent may reject every suggestion.

Actual startup exception/continuation details are in REPORT-LIVE-20261003.md. v6 only updates the case-import preparation source and manifest pointer; actual GPU stage receipts fromv4/v5 are preserved and strictly revalidated, zero new inference.
