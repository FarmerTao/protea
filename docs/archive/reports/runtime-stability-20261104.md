# Runtime stability fixes — 2026-11-04

## Archive lifecycle

Every service RPC and health probe holds an operation lease across its complete
execution, including native work outside the write lock. Reopen/close serialize,
stop new admissions and drain leases before acquiring the write lock. Admission
while draining returns HTTP 503. Draining times out after 30 seconds by default;
that timeout leaves the archive untouched and re-enables normal requests.

Once closing begins, a failed recovery leaves the service unavailable. An explicit
agent-scoped `reopen` remains available for retry. Health returns 503 rather than
using a closed handle. A native close failure retains the archive's writer lease.
Reopen reconstructs and publishes all dependent objects together and checks the
persisted project identity. Direct users of LocalService internals must use
`service.operation()` when accessing its archive/memories; normal RPC callers do
not need to manage leases.

## Foldseek cache retention

The cache uses one metadata/build lock and a shared per-snapshot reader lock held
throughout the native search. Idle snapshots are evicted oldest-access-first when
more than 2 snapshots or 2 GiB remain. Python callers can set `cache_max_entries`
and `cache_max_bytes` on FoldseekSearch. Active snapshots may temporarily exceed
these limits; release triggers another pruning pass. An individually oversized
snapshot is usable during its search, then removed when idle. Crash leftovers in
`.build-*` are removed under the build lock on the next acquisition.

Deploy all users of a shared cache together, with older workers stopped: older
versions do not take reader leases. Legacy `current/` and old per-key `.lock`
files are not removed automatically. Corrupt immutable snapshots still require
explicit stopped-worker quarantine. The cache budget is not a quota for archive
blobs, retained diagnostics or active temporary search/build databases.

## RPC and build reproducibility

Stale summary publication returns HTTP 409 with `code=STALE_OBSERVATIONS`.
RPCError preserves that code. Harness retries preparation/publication once for
that code only, reusing completed request-ID-keyed generation/audit results.
Other validation or transport errors are not treated as stale observations.
The module CLI entry point now follows all helper definitions.

The patched hnsw source, Cargo manifest, license and referenced supporting files
are included in version control. `.gitignore` excludes other third-party inputs
without hiding `third_party/hnsw`. Offline registry mirrors remain external build
inputs; they are not substitutes for project source in version control.
