# Source organization

Implementation files live in six directories:

- storage: evidence and memory backends
- memory: governance, evolution, Dream and loss trials
- retrieval: representations and search indexes
- judging: judgment client and Laya service
- adapters: Agent tools, Harness, HTTP and EverOS integration
- diagnostics: telemetry and experiment manifests

Root module symlinks preserve existing imports and frozen experiment source hashes. They are links to the implementation files, not duplicated source. Group imports resolve to the same module objects, preserving monkeypatch compatibility. Keep these links while existing frozen experiments reference them. Editing a grouped file also changes its root compatibility path: do not edit runtime behavior during a frozen experiment.
