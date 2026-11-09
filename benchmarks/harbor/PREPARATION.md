# Harbor benchmark preparation — 2026-11-08

Remote root: `zkln-08:/data/tyy/dev/protein_memory/benchmarks/harbor/`.

**Status: environment checks passed; the scientific benchmark is not yet launch-ready.** The user has authorized launch after preparation passes. `LAUNCH_DISABLED` is an engineering readiness gate, not a request for renewed user approval.

## Verified components

| Component | Result | Evidence under remote root |
|---|---|---|
| Harbor 0.25.0 | Native Docker job creation, verifier reward and cleanup passed | `validation/harbor-jobs/docker-smoke/` |
| Pi 0.85.1 / Node 22.23.2 | Built image; native Harbor install-only integration passed, no model call | `validation/harbor-jobs/pi-runtime-install/` |
| OpenDDE compute image | Cached immutable image reused; seeded 8×8 CUDA witness passed | `validation/opendde-environment.json` |
| BoltzGen 0.3.2 | Official source pinned to `6472b44e8072187e6eaa51271ae6838245206013`; image built; CLI and CUDA checks passed | `validation/images-verified.json` |
| ESMFold2 | Isolated esm 3.4.1.post1 runtime, container import/CUDA checked; pinned model/ESMC/CCD hashes verified | `validation/esmfold2-container-check.json`, `weights-verified.json`, `ccd-verified.json` |
| Full BoltzGen tool pipeline | Seven stages completed in 516.44 seconds, 1 candidate, **0 passed filters** | `validation/boltzgen-pipeline-cache-fixed/` |
| Protea 0.5.0 | Fresh wheel and native protea-mv2 2.0.160+protea.2 packaged; `pip check` passed; container empty bank and reopen passed | `environments/protea/`, `validation/memory-container/receipt.json` |
| Existing memory contracts | 58 tests passed, 3 skipped | `validation/protea-contract-tests.log` |
| Benchmark verifier | 5 unit tests passed, including duplicate sequence acceptance, malformed records, failed/censored outcomes | `runtime/test_verify.py` |

No paid LLM calls were made in this preparation. GPU model inference was performed for environment validation and is excluded from the scientific benchmark. Preliminary failed attempts are retained. No existing scientific experiment was paused or hot-patched. Owned preflight containers were removed.

## Environment fixes and evaluation correction

1. BoltzGen's default UID could not write the host output mount. Use the host UID/GID for writable trial directories.
2. The host UID has no passwd entry inside the image; ESM/PyTorch compilation failed during `getpass.getuser()`. Set USER/LOGNAME plus explicit per-trial TORCHINDUCTOR_CACHE_DIR and TRITON_CACHE_DIR.
3. Existing ESM 3.3.0 and ESMC weights did not match the new BoltzGen runtime contract. Prepared a separate pinned runtime and checksum-verified weights; did not change the old environment.
4. Direct Hugging Face access failed. Asset preparation used hf-mirror.com with exact model revisions and metadata hashes. The validated model data remains separate from writable trial output.
5. **Ranked structure files do not imply filter success.** BoltzGen copied ranked structures even with 0 filter passes. `runtime/collect_boltzgen.py` checks the explicit filter verdict, evaluator input fingerprint, model revisions, structure hash and score agreement.
6. Harbor rewards now separate `record_valid`, `completed`, `failed`, `censored` and `improvement`; a valid failed record is not a successful experiment.

The one-candidate test used 10 design diffusion steps to validate execution, not the planned scientific protocol. Its score of zero is not evidence for or against memory. All later experiment settings must be independently frozen before launch.

## Still required before scientific launch

- Complete the OpenDDE Harbor agent adapter and Pi scientific-tool bridge. The native Pi installation adapter exists, but does not implement the protein tool bridge.
- Enforce round/candidate budgets and writable-data isolation at the scientific tool boundary; connect evaluator-owned observations to the verifier.
- Bind and test the memory arms end-to-end: empty-bank identities, ingestion, case/skill retrieval, actual agent injection, Dream and exposure logs. Current Boolean matrix fields are not proof these interventions work.
- Implement shared initial evaluation for the OpenDDE comparison. BoltzGen has a different scoring protocol and must use a separate benchmark stratum rather than inheriting the old objective silently.
- Test two-hour stop/censor behavior and exact resource ownership, freeze the native science JobConfig files, then perform an independent end-to-end acceptance check.

`campaigns/pilot.json` remains a project-specific draft matrix, not a ready-to-run native Harbor science JobConfig. The native configs in `validation/` are infrastructure checks only.
