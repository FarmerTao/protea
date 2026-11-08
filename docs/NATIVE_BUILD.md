# Native builds

The Rust storage engine lives in `src/protea/storage/mv2`; its Python binding is imported
as `memvid_sdk`. The root locked build resolves `protea-mv2` from this local source
path. Python memory algorithms are integrated into `src/protea` directly.
Use Python 3.12, uv, Rust/rustup and a C/C++ build toolchain. The fork pins Rust
in `src/protea/storage/mv2/rust-toolchain.toml` and maturin in its Python metadata.
Linux is the currently tested development target.

```bash
uv sync --locked --extra mcp
make check
make test
make build
```

The first build needs network access for Python packages, Rust crates and the
ONNX Runtime binaries selected by the fork. Provision those downloads in a trusted
build environment. There is no machine-specific cargo source replacement in the
checkout. Offline builds require you to supply your own cached crates, toolchain
and ONNX Runtime configuration; a warm developer cache is not a clean-build test.

The source distribution includes the native fork. A standalone Python wheel does
not embed the native extension: install the matching fork separately before using
that wheel. The recommended supported installation is the locked source checkout.

Text embeddings additionally require the verified model assets described in the
[README](../README.md). MMseqs2 and Foldseek are separate executables; configure
their paths when using biological search. Core storage and synthetic example tests
do not require those executables or model assets.
