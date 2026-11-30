"""Validate repository contracts without importing the runtime or downloading models."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import os
import re
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def source_manifest():
    package = ROOT / "src/protea"
    # Vendored MV2 source (the Rust crate and its Python binding) never enters the manifest.
    paths = []
    for directory, children, names in os.walk(package):
        children[:] = [name for name in children if name not in {"mv2", "__pycache__"}]
        paths.extend(Path(directory) / name for name in names if name.endswith(".py"))
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def check(write_manifest=False):
    errors = []
    manifest = source_manifest()
    path = ROOT / "docs/SOURCE_FILES.json"
    if write_manifest:
        path.write_text(json.dumps(manifest, indent=2) + "\n")
    if json.loads(path.read_text()) != manifest:
        errors.append("Source inventory differs; run --write-manifest after reviewing source changes")
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text())
    for legacy in ("vendor", "src/protea/_vendor"):
        if (ROOT / legacy).exists():
            errors.append(f"Legacy source directory must not exist: {legacy}")
    mv2_sources = metadata["tool"]["uv"]["sources"]["protea-mv2"]
    source_entries = mv2_sources if isinstance(mv2_sources, list) else [mv2_sources]
    has_local_source = any(entry.get("path") == "src/protea/storage/mv2" for entry in source_entries)
    unexpected_entries = [
        entry
        for entry in source_entries
        if entry.get("path") != "src/protea/storage/mv2"
        and not str(entry.get("url", "")).startswith("https://github.com/FarmerTao/protea/releases/download/")
    ]
    if not has_local_source or unexpected_entries:
        errors.append(
            "Native storage must resolve from src/protea/storage/mv2 or official FarmerTao/protea release wheels"
        )
    version = metadata["project"]["version"]
    plugin = tomllib.loads((ROOT / "opendde-harness-plugin.toml").read_text())
    init = ast.parse((ROOT / "src/protea/__init__.py").read_text())
    runtime_version = next(
        ast.literal_eval(n.value)
        for n in init.body
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__version__" for t in n.targets)
    )
    if version != runtime_version or version != plugin["plugin"]["version"]:
        errors.append("Package, runtime and plugin versions differ")
    if metadata["project"]["license"] != "Apache-2.0":
        errors.append("Unexpected main-project license")
    for name in metadata["project"]["license-files"]:
        if not (ROOT / name).is_file():
            errors.append(f"Missing license file: {name}")
    for name in manifest:
        p = ROOT / name
        package = ".".join(p.relative_to(ROOT / "src").with_suffix("").parts[:-1])
        for node in ast.walk(ast.parse(p.read_text())):
            targets = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                target = ("." * node.level) + (node.module or "")
                targets = [importlib.util.resolve_name(target, package) if node.level else target]
            for target in targets:
                if not target.startswith("protea"):
                    continue
                module = ROOT / "src" / target.replace(".", "/")
                if not module.with_suffix(".py").is_file() and not module.is_dir():
                    errors.append(f"{name}:{node.lineno}: missing module {target}")
    documents = list(ROOT.glob("*.md")) + list((ROOT / "docs").rglob("*.md")) + list((ROOT / "scripts").glob("*.md"))
    for p in documents:
        if "archive" in p.relative_to(ROOT).parts:
            continue
        for target in re.findall(r"\[[^\]]*\]\(([^\s)]+)\)", p.read_text()):
            parsed = urlsplit(target.strip("<>"))
            if parsed.scheme or not parsed.path:
                continue
            if not (p.parent / unquote(parsed.path)).exists():
                errors.append(f"{p.relative_to(ROOT)}: missing link {target}")
    upstream = json.loads((ROOT / "docs/provenance/everalgo.json").read_text())
    for entry in upstream["files"]:
        if hashlib.sha256((ROOT / entry["local"]).read_bytes()).hexdigest() != entry["fork_sha256"]:
            errors.append(f"Integrated source hash differs: {entry['local']}")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Repository checks passed ({len(manifest)} Python source files)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-manifest", action="store_true")
    check(parser.parse_args().write_manifest)
