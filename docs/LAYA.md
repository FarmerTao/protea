# Local Laya judgment backend

The four production judgment points (normalization, lesson sufficiency, consultation, governance) now use `LayaJudgment`. `JevJudgment` remains an import alias only; it also calls Laya. There is no TypeSafe cloud fallback. Existing evidence records and old audit history are not rewritten.

## Install and start on the memory host

```bash
python -m venv .venv-laya
.venv-laya/bin/python -m pip install -e '.[laya]'
LAYA_DEVICE=cpu .venv-laya/bin/protein-memory-laya
```

The optional extra pins Laya to Git commit `84ca7240348e6fb3b8145d2d9f6266d5125747d8` (metadata version 0.3.18). The guard uses private encoding helpers, so keep this source revision pinned and revalidate before upgrading. Source inspected: https://github.com/NandhaKishorM/laya/tree/84ca7240348e6fb3b8145d2d9f6266d5125747d8 . The memory client remains standard-library-only. Use an isolated inference environment to avoid changing the host agent's Torch installation. Install an appropriate Torch build first if needed.

The service binds `127.0.0.1:8092`, preloads the multilingual checkpoint, and exposes `GET /health` and `POST /v1/systemone`. First startup downloads model/tokenizer files from Hugging Face; inference is local. The service reports ready after preloading. `LAYA_DEVICE=cuda` or `mps` is optional; CPU is supported. `LAYA_MODELS=english,multilingual,typed-decisions` preloads more checkpoints when explicitly wanted.

## Memory process settings

| Variable | Default | Purpose |
|---|---|---|
| `PROTEIN_MEMORY_LAYA_URL` | `http://127.0.0.1:8092` | Loopback origin only; empty disables judgments |
| `PROTEIN_MEMORY_LAYA_MODEL` | `multilingual` | `english`, `multilingual`, `typed-decisions`, or `auto` |
| `PROTEIN_MEMORY_LAYA_TIMEOUT` | `10` | Request timeout in seconds, maximum 120 |
| `LAYA_API_KEY` | unset | Optional local bearer key, set consistently on both processes |

`TYPESAFE_API_KEY` and `PROTEIN_MEMORY_JEV_MODEL` are ignored. No proxy or redirect is followed. For a separate inference host, use an SSH tunnel into a loopback port. Do not place the optional local key in agent context.

## Semantics and safeguards

Laya implements choice / score / noul. We retain the existing confidence field and engineering threshold, rather than silently substituting `answer_confidence` (a different quantity). This does not establish calibration for proteins. The response audit records `provider=laya`, actual model ID, checkpoint routing, state hash, duration and usage. Cache fingerprints include backend identity so earlier cloud decisions are not mistaken for unchanged local decisions; normal consolidation/review recomputes them.

Laya may silently truncate inputs internally. The provided `protein-memory-laya` launcher checks actual versus uncapped token encoding before inference and rejects truncated state, instructions or options. It uses encoding helpers from the pinned version; test this wrapper before upgrading Laya. This behavior differs from running upstream `laya-serve` directly, which lacks this guard. Large groups may therefore remain pending; no evidence is discarded to force promotion. The client does not retry failures or change source evidence, identity isolation, validation rules, or governance eligibility.

## Checks

```bash
curl --fail http://127.0.0.1:8092/health
python -m pytest tests/test_laya.py tests/test_evolution.py
python benchmarks/evolution/run.py --output benchmark-results/laya/evolution.json
python benchmarks/governance/run.py --output benchmark-results/laya/governance.json
python benchmarks/laya/run.py --output benchmark-results/laya/live-smoke.json
```

Scripted replay is a lifecycle regression test, not a measurement of local model accuracy or protein-design benefit.

## Offline model directory

For hosts without Hub connectivity, copy the official `convaiinnovations/laya-multilingual` checkpoint (`model.safetensors`, `rl_agent_config.json`, `encoder/config.json`, `tokenizer/*`) to a local directory and set `LAYA_MULTILINGUAL_DIR=/absolute/path`. Record the upstream revision and verify large-file SHA-256 against the official manifest. Start with `HF_HUB_OFFLINE=1 LAYA_MULTILINGUAL_DIR=... LAYA_DEVICE=cpu protein-memory-laya`. The default multilingual selector then loads that directory without a network download. Other selectors require their own cached weights.

The validated server setup uses the official multilingual revision `e4e9ddf21a7b1903b7acffd8814ad4307bf63a67`. Weight SHA-256: `9d628fd971b700382ac6f65920a86f149777b2e748e0c955fb3b19695aa8f204`. Weights/tokenizer can be downloaded from `https://hf-mirror.com/convaiinnovations/laya-multilingual/resolve/<revision>/...` and verified against the official manifest. Some small-file mirror redirects may return 403; copy the verified official config files in that case.

## Current deployment (2026-09-24)

Host: `zkln-08`, project: `/data/tyy/dev/protein_memory`. Inference environment: `.venv-laya`; verified weights: `.runtime/laya/model`; service log: `.runtime/laya/server.log`. Start/restart with:

```bash
HF_HUB_OFFLINE=1 \
LAYA_MULTILINGUAL_DIR=/data/tyy/dev/protein_memory/.runtime/laya/model \
LAYA_DEVICE=cpu LAYA_THREADS=4 .venv-laya/bin/protein-memory-laya
```

The current process runs on loopback port 8092. No boot-time service was installed. Existing memory processes must reload the changed Python modules (restart by their owner) to use the new client. The inference wheel was built from the pinned Git revision and transferred because the remote Git fetch was unreliable. All inference dependencies are isolated from the memory runtime's `.venv`.

`benchmark-results/laya/live-smoke.json` contains three actual CPU inference responses and an oversized-input rejection. `adapter-contract-failure.json` preserves the earlier failed integration attempt (incorrect private helper name, fixed to `_check_question`); it was an adapter error, not a PyPI limitation. Synthetic evolution/governance reports test control flow with scripted decisions, not local model quality.

## Configurable context (2026-09-25)

The deployed multilingual checkpoint defaults to `max_len=1024`, while its
encoder declares `max_position_embeddings=8192`. The dedicated launcher now
accepts `LAYA_MAX_LEN`; zkln-08 uses **2048** via the user systemd service.
The override changes the loaded agent configuration only, not weight/config
files on disk. It must exceed the question-head budget and may not exceed the
encoder position limit. Unset retains the checkpoint default. The complete-input
encoding check remains mandatory; oversized inputs still return HTTP 422.

The unchanged ten-round sufficiency request (1609 tokens) succeeded at 2048 in
about 1.7 seconds and returned `hold`. A larger repeated-evidence request was
still rejected. The live memory consolidation retry now reports `hold` from
Laya instead of a transport-budget `pending`. This is an inference/transport
validation, not evidence that judgment quality is calibrated beyond the
checkpoint default length. 8192 is an architecture limit, not a recommendation
or tested deployment setting. No evidence compression or skill-gate change was
needed for this request.
