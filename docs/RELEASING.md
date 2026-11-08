# Release checklist

1. Review the working diff, third-party notices and `docs/provenance/everalgo.json`.
   Keep upstream hashes intact; update fork hashes only for reviewed local changes.
2. Run `uv sync --locked --extra mcp`, `make check`, `make test`, and
   `uv run --no-sync python examples/basic_usage.py` with Python 3.12.
3. Run the optional Harness and native MMseqs2/Foldseek integration checks in an
   environment containing those dependencies. Record skipped tests explicitly.
4. Run `make build`. Inspect the wheel and sdist with `scripts/check_distribution.py`.
   Confirm that native build sources are only in the sdist and no local runtime
   data, credentials, build caches or experimental artifacts are packaged.
5. Install the resulting wheel into an isolated environment with the matching
   `protea-mv2` build, and check imports and the `protea --help` entry point.
6. Record platform/runtime versions and limitations. Confirm package-index name
   ownership and repository hosting settings before publishing. No upload is
   performed by the checks above.

`docs/SOURCE_FILES.json` is a source inventory, not proof of correctness. Generate
it with `python scripts/check_repository.py --write-manifest` after source review.
