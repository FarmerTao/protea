# Direct SSH environment ledger

### env: protein-diffusion@501e193a
how: self-owned /data/tyy/protea-diffusion-loop-20261003/controller-venv from standalone CPython3.12.13; installed controller-only dependencies, exact pip freeze stored alongside install log; existing public BoltzGen conda and OpenDDE Docker unchanged
spec_sha256: 501e193ae1375f4204f522301801b187732b9dafdd95a986dd1f3d02e50ba608
host: zkln-05 candidate; formal code zkln-08 /data/tyy/dev/protein_memory
tier: 8 CPUs, one currently unreserved GPU; eight GPUs is authorized ceiling
weights: public checkpoint paths in environment-spec.json; generic OpenDDE SHA independently verified on05/08
validated: CPU imports/configure and interface fixtures only. GPU kernel/whole-chain witness PENDING.
network: service08 127.0.0.1:18801;05 SSH tunnel and actual scientific scope binding being verified separately. No public bind.
artifacts: /data/tyy/protea-diffusion-loop-20261003 must be shared and visible to08 service; marker test pending.
gotcha: transient0% GPU is not free;02GPU1 and05GPU5/6 gained resident jobs before acquisition. No GPU lease or science PID.
gotcha: parent generation uses BoltzGen redesign; refold exclusively generic OpenDDE opendde_v1/opendde.pt. BoltzGen folding templates are NOT used.
gotcha: native OpenDDE plddt is atom average×100, raw scalar summary JSON; Harness normalization heuristic is not evidence.

## Verbatim CPU follow-doc
```sh
cd /data/tyy/dev/protein_memory/benchmarks/diffusion_loop
PYTHONPATH=/data/tyy/dev/protein_memory/src:/data/tyy/dev/release/OpenDDE-Harness PYTHONDONTWRITEBYTECODE=1 /data/tyy/protea-diffusion-loop-20261003/controller-venv/bin/python -m unittest -v test_registration_validation test_runner_guard test_integration_contract test_refold_contract
```
This command runs no GPU/model calls. It does not validate a scientific registration or environment readiness.

## Actual 05 provider/import/builder probe (no model call)
```sh
cd /data/tyy/dev/protein_memory/benchmarks/diffusion_loop
PYTHONPATH=/data/tyy/dev/protein_memory/src:/data/tyy/dev/release/OpenDDE-Harness /data/tyy/protea-diffusion-loop-20261003/controller-venv/bin/python environment_probe.py --config /home/zkln/.opendde_harness/config.json
```
No config/keys printed; pre-existing05 user configuration is used, not copied.

## Strict API receipt CPU fixtures
```sh
cd /data/tyy/dev/protein_memory/benchmarks/diffusion_loop
/home/zhangjx/anaconda3/envs/boltzgen/bin/python -m unittest -v test_api_receipt.ApiReceiptTests.test_api_correct test_api_receipt.ApiReceiptTests.test_api_extra_chain test_api_receipt.ApiReceiptTests.test_api_sequence_mismatch test_api_receipt.ApiReceiptTests.test_api_template
```

## Bounded real commands (DO NOT RUN without fresh GPU lease/frozen inputs)
- `smoke_chain.py --config <frozen-backend> --expected <frozen-stage-manifest> --gpu-uuid <free-UUID> --output <new-smoke-dir>`:2generation/1MPNN/1refold; preparation only, once-only.
- `calibrate.py --config <frozen-backend> --seeds calibration-seeds.json --gpu-uuid <free-UUID> --output <new-calibration-dir>`:4/8/8 including failures, once-only.
- `freeze_history.py --calibration <calibration.json> --memory-url <verified-endpoint> --output <new-H-dir>`:all8slots native factual memory, no fake typed parent edits.
- `run.py --registration <frozen-arm-registration> --config /home/zkln/.opendde_harness/config.json`:strict artifact/source/scope/shared-budget gates, once-only.
Actual GPU smoke/P0/H/science registration remain pending. Commands listed are prepared code, not evidence that any model kernel ran.
