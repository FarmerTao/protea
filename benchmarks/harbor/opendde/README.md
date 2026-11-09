# OpenDDE external-agent adapter

Source migrated from the live 30-cycle pilot; its frozen run directory is unchanged.
This directory contains no credentials, archive, model weights or experiment results.
It is not a one-command fresh-environment provisioner.

Set `PROTEA_BENCHMARK_RUN_ROOT` to a **new, fully provisioned** run directory.
The driver requires frozen Harness/Protea source, source-manifest.json, seed-46 arm configs,
GPU assignments, runtime dependencies, successful preflight.json and independent witness.json.
Copy these adapter files into that run root before launch; driver.py is invoked from it.
Never point a new launch at an existing experiment: exclusive launch markers intentionally reject it.

`make_job.py --run-root PATH --output FILE` renders a native Harbor JobConfig.
Stage `tasks/` under the run root first. Arm provider configs must remain private (0600).
Use the already validated external Harbor environment, or independently provision Harbor 0.25.0.
The two task environments are verifier containers; their GPU=0 does not disable external
GPU scientific services. Timeout is 24 hours per agent; attempts=1, retries=0.

After provisioning and independent validation:
```bash
export PROTEA_BENCHMARK_RUN_ROOT=/absolute/path/to/new-run
export PYTHONPATH="$PROTEA_BENCHMARK_RUN_ROOT"
harbor run -c "$PROTEA_BENCHMARK_RUN_ROOT/job.json"
```

The verifier reads actual Harness result metadata; it does not independently refold candidates.
Costs and full learning curves require analysis of the retained provider receipts and traces.
