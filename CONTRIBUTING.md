# Contributing

Use Python 3.12 and uv. The native fork is part of the source tree; do not replace
it with upstream memvid-sdk while running the tests.

```bash
uv sync --locked --extra mcp
make check
make test
make build
```

The first native build needs Rust/rustup and network access. See
[Native builds](docs/NATIVE_BUILD.md). CI uses the same locked environment and
commands, following the [uv GitHub Actions guide](https://docs.astral.sh/uv/guides/integration/github/).

## Code boundaries

- Keep public integrations in `client.py`, `server.py`, `mcp/` and `integrations/`.
- `memory/extraction.py` orchestrates one canonical AgentCase; `model_io.py` owns
  provider transport, budgets and response framing for extraction and Dream.
- `storage/` owns persistence. Retrieval adapters do not publish inferred facts.
- Canonical extraction is the only Case write path. Do not add legacy readers,
  compatibility shims or a second Case model for a new modality.
- Treat hashes, source versions, scopes, publication gates and failed-job receipts
  as data contracts. Changes need a behavioral regression, not just a renamed fixture.
- Keep native subprocesses and model calls outside long-held storage locks.
  A transport failure must not automatically repeat paid work.
- Write code and comments in English. Keep comments for non-obvious constraints.

Run `make format` for first-party Python formatting. Vendored upstream code is
excluded from broad formatting; intentional fork changes require updated notices
and hashes. Refresh the first-party inventory after source changes:

```bash
uv run --no-sync python scripts/check_repository.py --write-manifest
make check
```

The checker validates file inventory, version consistency, current documentation
links, internal import targets and vendor provenance. It does not establish that
an implementation is correct; run the relevant tests too.

## Tests

The default suite runs against real MV2 storage with controlled model responses.
It does not download embedding models or call paid model APIs. Host-specific tests
skip when OpenDDE Harness is unavailable. Test that integration in a provisioned
host environment before changing its protocol, record or prompt wiring.

Real native-tool smoke checks require separately provisioned Foldseek/MMseqs2 and
representative local structures; mock-based tests are not a substitute for those
checks when changing the native adapters. Keep synthetic fixtures clearly labeled.

Do not report a passing software regression as better binding, biological transfer,
or model extraction quality. Those require their own evidence and evaluation.

## Changes and pull requests

Explain the user-visible problem, the final behavior, tests run, and any format or
migration implications. Keep operational reports, model weights, credentials,
experiment archives, local environments and generated distributions out of Git.
Do not silently rewrite historical evidence to match a new implementation.

Main-project contributions use Apache-2.0. Preserve the licenses and attribution
of bundled dependencies; see [third-party notices](THIRD_PARTY_NOTICES.md).
