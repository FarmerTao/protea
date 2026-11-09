# Protein design Docker environments

Status: preparation only; scientific trials remain disabled.

## OpenDDE
Reuse the existing zkln-08 image `il6-mv2-preflight:prody-2.6.1`, verified image ID:
`sha256:e8e9cf6f002d535145dff6cafc9aebb42506f566d4fcbfaf192f8b8f68ce604f`.
This compute image still needs its existing code/model mounts; an image alone is not a standalone Harness runner.

## BoltzGen
Official source: https://github.com/HannesStark/boltzgen
Pinned checkout: `6472b44e8072187e6eaa51271ae6838245206013` (package 0.3.2).
Remote source: `vendor/boltzgen`.
Official Dockerfile uses CUDA 12.2.2 / Ubuntu 22.04 and Python 3.11.
Build initiated with `DOWNLOAD_WEIGHTS=false`, tag `protea-benchmark/boltzgen:6472b44`.
Log: `validation/boltzgen-build.log`.
Build completion, dependency import checks, GPU compatibility, model weights and Harbor integration remain unverified. Do not interpret the existence of the Dockerfile or this note as readiness.
Official README supports building an image; no author-published prebuilt image was verified in this review.
Weights use a separate `/cache` volume; output uses separate per-trial `/workdir`. Do not share writable trial outputs or memory banks.

## Evaluation separation
Treat `Pi + BoltzGen` as a separate tool-stack stratum. Compare memory on/off within that stack using matched inputs, model, tool versions, scoring and budgets. Do not attribute OpenDDE-vs-BoltzGen differences to memory.
Pi must control individual scientific tools, not invoke a complete OpenDDE agent as a single tool.

## Harbor
Installed in the benchmark-specific `.venv`: Harbor 0.25.0.
All 12 existing task.toml files validated with its actual TaskConfig model.
This validates schema only. Existing campaign matrix is not yet a launch-ready native Harbor JobConfig; trusted scoring and adapters are still pending.
