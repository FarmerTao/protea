from types import SimpleNamespace

from protein_memory.integrations.harness import HarnessBackend


def make_backend(tmp_path):
    token = tmp_path / "token"
    token.write_text("x" * 48)
    backend = HarnessBackend(
        SimpleNamespace(
            config=dict(project_id="p", base_url="http://127.0.0.1:18815", token_file=str(token)),
            services=SimpleNamespace(user_id="u", agent_id="a"),
        )
    )
    return backend, {}, None
