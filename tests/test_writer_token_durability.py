"""Writer credentials must be durable before the RPC service is published."""

import sys
from types import SimpleNamespace

import pytest

from protea import client, server


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("sync_fails", [False, True])
def test_startup_syncs_writer_directory_before_serving(tmp_path, monkeypatch, existing, sync_fails):
    token = tmp_path / "token"
    token.write_text("r" * 40)
    writer = tmp_path / "credentials" / "writer"
    if existing:
        writer.parent.mkdir()
        writer.write_text("w" * 40)
        writer.chmod(0o600)
    monkeypatch.setattr(client, "native_writer_path", lambda _: writer)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "protea.server",
            "--root",
            str(tmp_path / "archive"),
            "--project",
            "p",
            "--user-id",
            "u",
            "--agent-id",
            "a",
            "--model-dir",
            str(tmp_path / "model"),
            "--token-file",
            str(token),
        ],
    )
    monkeypatch.setattr(server, "TextEmbeddings", lambda **kw: SimpleNamespace(embed_query=lambda _: None))
    monkeypatch.setattr(server, "LocalService", lambda *a, **kw: SimpleNamespace(close=lambda: None))
    events = []

    def sync(path):
        assert path == writer.parent
        assert len(writer.read_text()) >= 32
        assert writer.stat().st_mode & 0o077 == 0
        if existing:
            assert writer.read_text() == "w" * 40
        events.append("sync")
        if sync_fails:
            raise OSError("injected directory fsync failure")

    def http(*args, **kwargs):
        assert events == ["sync"]
        assert kwargs["writer_token"] == writer.read_text().strip()
        events.append("http")
        return SimpleNamespace(serve_forever=lambda: events.append("serve"), server_close=lambda: None)

    monkeypatch.setattr(server, "fsync_directory", sync)
    monkeypatch.setattr(server, "http_server", http)
    if sync_fails:
        with pytest.raises(OSError, match="directory fsync"):
            server.main()
        assert events == ["sync"]
    else:
        server.main()
        assert events == ["sync", "http", "serve"]
