import asyncio

import pytest

from tests.test_native_memory_flow import rpc, writer
from tests.test_native_memory_flow import service as service
from tests.test_unified_agent_case import ProteinProvider, messages, sequence_candidate


def test_native_skill_uses_extractor_without_second_review(service):
    """The native extractor gates skill operations; the case alone gets a narrative review."""
    provider = ProteinProvider()
    flow = writer(service, provider)
    event = messages([sequence_candidate()])[1:3]
    result = asyncio.run(flow.ingest("native-skill", event, metadata={"memory_type": "design_case"}))
    assert result["status"] == "completed"
    assert [name for name, _ in provider.calls].count("ProteinEvidenceReview") == 1  # Case only.
    cases = rpc(service, "memory_records", {"memory_type": "agent_case"})
    skills = rpc(service, "memory_records", {"memory_type": "agent_skill"})
    assert cases[0]["data"]["evidence_review"]["passed"]
    assert len(skills) == 1
    assert skills[0]["data"]["source_case_ids"] == [cases[0]["data"]["id"]]
    data = skills[0]["data"]
    assert "evidence_review" not in data
    assert data["skill_origin"] == dict(
        extractor="AgentSkillExtractor",
        job_id=result["id"],
        case_id=cases[0]["logical_id"],
        source_case_count=1,
        operation_index=0,
    )


def test_altered_native_output_cannot_publish(service):
    flow = writer(service, ProteinProvider())
    original = flow.rpc

    async def tamper(op, args=None, **kwargs):
        if op == "memory_commit":
            next(i for i in args["outputs"] if i["memory_type"] == "agent_skill")["data"]["content"] = "fabricated"
        return await original(op, args, **kwargs)

    flow.rpc = tamper
    with pytest.raises(ValueError, match="matching accepted"):
        asyncio.run(
            flow.ingest("tampered", messages([sequence_candidate()])[1:3], metadata={"memory_type": "design_case"})
        )
    assert not rpc(service, "memory_records", {"memory_type": "agent_skill"})


def test_only_native_host_can_publish_over_http(service, tmp_path):
    import threading

    from protea.client import ProteaClient, RPCError
    from protea.server import http_server

    token, writer_token = "r" * 40, "w" * 40
    key = tmp_path / "writer"
    key.write_text(writer_token)
    server = http_server(service, token, 0, writer_token=writer_token)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        reader = ProteaClient(url, token, "p", "a")
        for op in ("memory_begin", "memory_commit"):
            with pytest.raises(RPCError) as denied:
                reader.call(op)
            assert denied.value.status == 403
        host = ProteaClient(url, token, "p", "a", user_id="u", writer_token_file=key)
        result = asyncio.run(
            host.extract_conversation(
                "http-native",
                messages([sequence_candidate()])[1:3],
                provider=ProteinProvider(),
                model="fixture",
                metadata={"memory_type": "design_case"},
            )
        )
        skills = reader.call("memory_records", memory_type="agent_skill")
        assert skills[0]["data"]["skill_origin"]["job_id"] == result["id"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
