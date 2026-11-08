# Third-party source

The main project is licensed under Apache-2.0. Bundled components retain their
own license terms and attribution; the project license does not replace them.

| Component | Location | License | Provenance |
| --- | --- | --- | --- |
| EverAlgo-derived native algorithms | `src/protea` (file map in provenance) | Apache-2.0 | [LICENSE](licenses/everalgo/LICENSE), [modifications](docs/provenance/everalgo.md), [file hashes and upstream commit](docs/provenance/everalgo.json) |
| protea-mv2 / Memvid fork | `src/protea/storage/mv2` | Apache-2.0 | [LICENSE](src/protea/storage/mv2/LICENSE), [modifications](src/protea/storage/mv2/NOTICE) |
| HNSW patch used by protea-mv2 | `src/protea/storage/mv2/third_party/hnsw` | MIT | [LICENSE](src/protea/storage/mv2/third_party/hnsw/LICENSE), [patch description](src/protea/storage/mv2/NOTICE) |

Other Python and Rust dependencies are resolved through `uv.lock` and the native
fork's `Cargo.lock`; they are not relicensed by this repository. Model weights,
Foldseek and MMseqs2 executables are not bundled. Review their licenses when
provisioning or distributing a deployment.

Changes to upstream-derived algorithms must retain upstream hashes, update fork hashes,
record the modification in the component notice, and pass its affected tests.
