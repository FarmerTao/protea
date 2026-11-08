from types import SimpleNamespace

from protea.integrations.harness import HarnessBackend


class Fixture:
    """Deterministic, non-semantic embedder every service-level test shares."""

    model_name = "fixture-not-semantic"
    dimension = 3

    def __init__(self):
        self.calls = 0

    def embed_documents(self, texts):
        self.calls += len(texts)
        return [[1.0, 0.0, 0.0] for _ in texts]

    def embed_query(self, text):
        return [1.0, 0.0, 0.0]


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
