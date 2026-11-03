import asyncio
import json
import threading
from types import SimpleNamespace

import pytest
from test_local_mv2 import Fixture

pytest.importorskip("opendde_harness")

from protein_memory.integrations.harness import HarnessBackend  # noqa: E402
from protein_memory.server import LocalService, http_server


def test_harness_routes_design_and_user_tracks(tmp_path):
    service = LocalService(tmp_path / "data", project="p", user_id="u", agent_id="a", embedder=Fixture())
    server = http_server(service, "x" * 32, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token = tmp_path / "token"
    token.write_text("x" * 32)
    backend = HarnessBackend(
        SimpleNamespace(
            config=dict(
                project_id="p",
                base_url=f"http://127.0.0.1:{server.server_port}",
                token_file=str(token),
            ),
            services=SimpleNamespace(user_id="u", agent_id="a"),
        )
    )

    async def run():
        await backend.start()
        assert await backend.store(
            "s",
            [
                {"role": "user", "content": "my preference"},
                {"role": "assistant", "content": "agent work"},
            ],
        )
        users = service.memories["user"].cases()
        agents = service.memories["agent"].cases()
        assert len(users) == len(agents) == 1
        assert users[0]["messages"][0]["role"] == "user"
        assert agents[0]["messages"][0]["role"] == "assistant"
        assert await backend.store(
            "task",
            [{"role": "user", "content": "synthetic design prompt"}],
            metadata={"memory_type": "design_case", "target": "IL6"},
        )
        assert len(service.memories["user"].cases()) == 1
        assert (await backend.recall("preference", user_id="u", top_k=1))[0].metadata["owner_type"] == "user"
        assert (
            await backend.recall_scoped(
                "design",
                agent_id="a",
                app_id="protea",
                project_id="p",
                target="IL6",
                top_k=2,
            )
        )[0].metadata["record"]["target"] == "IL6"
        await backend.stop()

    try:
        asyncio.run(run())
    finally:
        server.shutdown()
        server.server_close()
        service.close()


def test_harness_advisory_generation_uses_supplied_provider(tmp_path):
    service = LocalService(tmp_path / "data", project="p", user_id="u", agent_id="a", embedder=Fixture())
    for id in ["one", "two"]:
        service.memories["agent"].add_case(
            dict(
                id=id,
                content="Check missing files before retry",
                case_kind="general",
                protocol="workflow",
            )
        )
    server = http_server(service, "x" * 32, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token = tmp_path / "token"
    token.write_text("x" * 32)
    backend = HarnessBackend(
        SimpleNamespace(
            config=dict(
                project_id="p",
                base_url=f"http://127.0.0.1:{server.server_port}",
                token_file=str(token),
            ),
            services=SimpleNamespace(user_id="u", agent_id="a"),
        )
    )

    class Provider:
        async def chat(self, **kwargs):
            assert kwargs["model"] == "fixture-model"
            return SimpleNamespace(
                content=json.dumps(
                    dict(
                        title="Check files",
                        steps=["Verify missing files before retry"],
                        when_to_use="Missing files",
                        counterexamples=[],
                        limitations="Two observations only",
                    )
                )
            )

    try:
        report = asyncio.run(backend.consolidate(protocol="workflow", provider=Provider(), model="fixture-model"))
        assert len(report["published"]) == 1
        skills = asyncio.run(backend.distilled_skills(protocol="workflow"))
        assert skills[0]["status"] == "advisory" and not skills[0]["online_benefit_established"]
        repeat = asyncio.run(backend.consolidate(protocol="workflow", provider=Provider(), model="fixture-model"))
        assert repeat["published"] == []
    finally:
        server.shutdown()
        server.server_close()
        service.close()
