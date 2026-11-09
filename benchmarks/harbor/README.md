# Harbor evaluation framework

This directory is the maintained framework source. Runtime dependencies, model weights,
credentials and experiment results are external; they are not copied into Git.

- `opendde/`: online OpenDDE external-agent adapter used by the 30-cycle pilot.
  Harbor owns trials; the host runs Harness and dedicated Docker services run GPU computation.
  See `opendde/README.md` for deployment requirements.
- `tasks/`, `campaigns/`, `harnesses/`, `adapters/pi.py`: broader multi-arm/Pi design.
  These remain **incomplete and launch-blocked** by `LAUNCH_DISABLED` and `readiness.json`.
  The draft two-hour settings do not apply to the active 30-cycle trial.
- `runtime/`: trusted-observation verifier, tests and tool contracts.
- `environments/`: Docker build recipes; supply external build inputs before building.
  The Protea recipe now uses the current `protea` module; it has not been rebuilt as part of this move.

Historical preparation reports describe their original stage; they do not certify the entire
matrix as runnable. Readiness of the OpenDDE pilot does not imply Pi readiness.

Active immutable run: /data/tyy/protea/experiments/harbor-opendde-30-20261108
External runtime/cache: /data/tyy/protea-harbor-benchmark-20261108
The active run still uses its own source snapshot and the external Harbor virtual environment.
Do not relaunch its job or move its services while it is running.
