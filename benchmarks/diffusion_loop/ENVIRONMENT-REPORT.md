# Diffusion agent loop environment check

Checked 2026-10-02 13:22–13:35 UTC. No new scientific inference or benchmark task was launched.

## Completed
- Read OpenDDE-Harness AGENTS.md and run-experiment workflow. No protein_memory AGENTS or compute ledger found at inspected paths.
- Read-only resource inventory machines01–09; machine10 not contacted. 09 GPU1–7 were 4MiB/0%; GPU0 has resident vLLM. Other machines have resident workloads; GPU6 on08 belongs to separate full-system experiment.
- Located MPNN source/checkpoint and OpenDDE/refold runtime images. Existing09 benchmark services were not modified or repurposed.
- Official RFdiffusion repository and RosettaCommons DockerHub documentation inspected; BSD license identified. No matching RFdiffusion local image/code/checkpoint found in scoped checks.
- Proposed fair 3-arm real-agent tool experiment in PROTOCOL-DRAFT.md. Scientific task: de novo100aa monomer, independent refold self-consistency. Budget includes history collection, not hidden extra sampling.
- Added tool-boundary quota/dependency enforcement in authoritative main repo benchmarks/diffusion_loop/tool_budget.py. Four CPU tests passed locally and on08. This is scaffolding, not a complete runner or efficacy evidence.

## Concrete environment blockers
- 09 direct DockerHub metadata GET timed out at20s.
- 09 direct official UW checkpoint HEAD timed out at20s.
- 09 GitHub git ls-remote timed out at45s (exit124). Receipt: /data/tyy/protea-diffusion-loop-20261002/setup/source-access.log and rfdiffusion-head.txt (empty).
- Docker root /var/lib/docker lies on root filesystem with only24GB free; /data has7.1TB free. A large unmeasured image pull could exhaust root. No blind download/build was attempted.
- Dedicated RFdiffusion environment and complete seeded generator→MPNN→refold smoke therefore not established. No fake substitution with mutation-only workflow.

Next: obtain reachable official source/checkpoint route or identify a pre-staged RFdiffusion installation, prepare dedicated environment on /data, pin revision/checkpoint/image, run one charged smoke, finish true agent dispatch/memory interfaces and register before launching. Seven available GPUs suffice; no need to commandeer the occupied eighth card. Recheck leases and occupancy at launch; current snapshot is not reservation.

## Follow-up13:44UTC
- Official-source local transfer attempted once: checkpoint600s bounded download timed out after6,389,724/483,616,107 bytes; source90s transfer timed out after1,953,797 bytes. Partial files explicitly remain .part and cannot be loaded. No active transfer remains, no retry was started.
- Alternative BoltzGen0.3.1 CLI actually runs on09 from read-only /home/zhangjx/anaconda3/envs/boltzgen/bin/boltzgen. Its owner's ~/.cache is permission denied; this boundary was respected, no bypass. A publicly accessible generation checkpoint/molecule cache was not yet found. CLI existence does not establish usable weights.
- Added actual Harness StructuredSession tool-registry dispatch, per-round quotas, no arbitrary options, fixed per-call seeds, parent dependency and attempt logs, future memory/Dream adapter interfaces. Eight mocked/CPU tests pass locally; no claim of real provider/tool end-to-end execution. Scientific backend and full memory adapter remain to bind/validate before launch.
