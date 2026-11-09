"""Verify source fidelity and required content in a built wheel and sdist."""

from __future__ import annotations

import hashlib
import json
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(directory):
    manifest = json.loads((ROOT / "docs/SOURCE_FILES.json").read_text())
    wheels = list(directory.glob("protea-*.whl"))
    sdists = list(directory.glob("protea-*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise SystemExit("Expected exactly one protea wheel and sdist; clean old outputs first")
    with zipfile.ZipFile(wheels[0]) as archive:
        wheel = {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
    with tarfile.open(sdists[0]) as archive:
        source = {
            member.name.split("/", 1)[1]: archive.extractfile(member).read()
            for member in archive.getmembers()
            if member.isfile()
        }
    if any(name.startswith("protea/storage/mv2/") for name in wheel):
        raise SystemExit("Native build sources must be in the sdist, not the Python wheel")
    for name in (
        "protea/data/plugins/claude-code/.claude-plugin/plugin.json",
        "protea/data/plugins/claude-code/.mcp.json",
        "protea/data/opendde-harness-plugin.toml",
        "protea/data/examples/mcp/mcp.json",
    ):
        if name not in wheel:
            raise SystemExit(f"Missing installed integration resource: {name}")
    for name, digest in manifest.items():
        for files, key in ((wheel, name.removeprefix("src/")), (source, name)):
            if key not in files or hashlib.sha256(files[key]).hexdigest() != digest:
                raise SystemExit(f"Missing or changed packaged source: {key}")
    for name in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"):
        if name not in source or not any(key.endswith("/licenses/" + name) for key in wheel):
            raise SystemExit(f"Missing distribution license: {name}")
    for name in (
        "src/protea/storage/mv2/Cargo.toml",
        "src/protea/storage/mv2/Cargo.lock",
        "src/protea/storage/mv2/pyproject.toml",
        "src/protea/storage/mv2/NOTICE",
        "uv.lock",
        "licenses/everalgo/LICENSE",
        "docs/provenance/everalgo.json",
        "docs/assets/protea-logo.png",
        "SECURITY.md",
        "CHANGELOG.md",
    ):
        if name not in source:
            raise SystemExit(f"Missing source build input or provenance: {name}")
    for files in (wheel, source):
        for name in files:
            parts = Path(name).parts
            if any(
                part in {".env", ".venv", "__pycache__", "target", "cargo-vendor", ".git", "vendor", "_vendor"}
                for part in parts
            ):
                raise SystemExit(f"Unexpected local/build file: {name}")
            if name.endswith((".cargo/config.toml", ".cargo/config.toml.offline")):
                raise SystemExit(f"Machine-local Cargo configuration in distribution: {name}")
            if name.endswith((".mv2", ".pem", ".key", ".pyc", ".a", ".so", ".dylib", ".dll")):
                raise SystemExit(f"Unexpected runtime file: {name}")
    print(f"Distribution checks passed: {len(wheel)} wheel files, {len(source)} sdist files")


if __name__ == "__main__":
    verify(Path(sys.argv[1] if len(sys.argv) > 1 else "dist"))
