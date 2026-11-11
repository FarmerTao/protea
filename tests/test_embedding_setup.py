import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from protea.memory.text_embeddings import TextEmbeddings


def source(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    for name in ("model_optimized.onnx", "tokenizer.json", "config.json"):
        (root / name).write_bytes(b"fixture")
    return root


def test_auto_download_is_cached_verified_and_stable(tmp_path, monkeypatch):
    monkeypatch.delenv("PROTEA_EMBEDDING_DIR", raising=False)
    src = source(tmp_path)
    calls = []

    def download(cls, cache):
        calls.append(cache)
        return src

    monkeypatch.setattr(TextEmbeddings, "_download", classmethod(download))
    cache = tmp_path / "cache"
    with ThreadPoolExecutor(max_workers=2) as pool:
        values = list(pool.map(lambda _: TextEmbeddings(cache_dir=cache), range(2)))
    assert len(calls) == 1
    assert values[0].model_name == values[1].model_name
    manifest = json.loads((values[0].model_dir / "manifest.json").read_text())
    assert manifest["model"] == TextEmbeddings.base_model
    (values[0].model_dir / "config.json").write_text("tampered")
    with pytest.raises(ValueError, match="checksum"):
        TextEmbeddings(cache_dir=cache)
    assert len(calls) == 1


def test_failed_install_does_not_publish_partial_model(tmp_path, monkeypatch):
    monkeypatch.delenv("PROTEA_EMBEDDING_DIR", raising=False)
    src = source(tmp_path)
    (src / "tokenizer.json").unlink()
    monkeypatch.setattr(TextEmbeddings, "_download", classmethod(lambda cls, cache: src))
    with pytest.raises(RuntimeError, match="setup failed"):
        TextEmbeddings(cache_dir=tmp_path / "cache")
    assert not (tmp_path / "cache" / "bge-small-en-v1.5").exists()


def test_explicit_invalid_directory_never_silently_downloads(tmp_path, monkeypatch):
    def forbidden(*args):
        raise AssertionError("must not download")

    monkeypatch.setattr(TextEmbeddings, "_download", forbidden)
    with pytest.raises(FileNotFoundError):
        TextEmbeddings(model_dir=tmp_path / "missing")
