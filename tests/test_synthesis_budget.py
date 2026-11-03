import asyncio
from types import SimpleNamespace

import pytest

from protein_memory.integrations.harness import HarnessBackend


@pytest.mark.parametrize("finish,content", [("length", ""), ("length", '{"steps":["partial"]}'), ("error", "")])
def test_incomplete_response_is_preserved_never_published_or_retried(tmp_path, finish, content):
    b, records, calls = make_backend(tmp_path, finish, content)
    with pytest.raises(RuntimeError, match="Incomplete synthesis"):
        asyncio.run(b.consolidate(provider=calls, model="fixture"))
    assert not records["published"]
    receipt = records["results"][0]["provider_receipt"]
    assert receipt["finish_reason"] == finish
    assert receipt["content"] == content
    assert receipt["usage"] == {"completion_tokens": 2000}
    assert calls.count == 1
    asyncio.run(b.consolidate(provider=calls, model="fixture"))
    assert calls.count == 1


def make_backend(
    tmp_path, finish="stop", content='{"title":"Observed", "steps":["Compare"], "limitations":"Single cohort"}'
):
    token = tmp_path / "token"
    token.write_text("x" * 48)
    b = HarnessBackend(
        SimpleNamespace(
            config=dict(project_id="p", base_url="http://127.0.0.1:18815", token_file=str(token)),
            services=SimpleNamespace(user_id="u", agent_id="a"),
        )
    )
    records = dict(results=[], published=[], claims=set())

    def rpc(op, args=None, **kw):
        if op == "cluster":
            return dict(groups=[dict(case_ids=["a", "b"])], biological_comparisons=[])
        if op == "cases":
            return [dict(id=i, target="IL6", protocol="p") for i in ["a", "b"]]
        if op == "skills":
            return []
        if op == "claim_job":
            if args["id"] in records["claims"]:
                return dict(claimed=False, status="failed")
            records["claims"].add(args["id"])
            return dict(claimed=True)
        if op in {"job_result", "job_progress"}:
            records["results"].append(args)
            return args
        if op == "publish_advisory":
            records["published"].append(args)
            return dict(id="skill")
        raise AssertionError(op)

    b._rpc = rpc

    class Provider:
        count = 0

        async def chat(self, **kw):
            self.count += 1
            assert kw["max_tokens"] == 8192
            assert kw["reasoning_effort"] == "low"
            return SimpleNamespace(
                content=content, finish_reason=finish, tool_calls=[], usage={"completion_tokens": 2000}
            )

    return b, records, Provider()


def test_complete_response_publishes_with_usage_receipt(tmp_path):
    b, records, provider = make_backend(tmp_path)
    asyncio.run(b.consolidate(provider=provider, model="fixture"))
    assert len(records["published"]) == 1
    assert records["results"][0]["status"] == "completed"
    assert records["results"][0]["provider_receipt"]["max_tokens"] == 8192


def test_no_supported_lesson_stays_skipped(tmp_path):
    b, records, provider = make_backend(tmp_path, content='{"steps":[]}')
    asyncio.run(b.consolidate(provider=provider, model="fixture"))
    assert not records["published"]
    assert records["results"][0]["reason"] == "no_supported_lesson"
