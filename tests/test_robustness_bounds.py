import asyncio
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from protea.memory import model_io
from protea.retrieval import foldseek, mmseqs
from protea.storage.extracted_memory import VERSION
from tests.test_operational_regressions import service


def test_recovery_preserves_original_when_cleanup_fails(tmp_path, monkeypatch):
    import protea.server as module

    s = service(tmp_path)
    real = module.MV2Archive

    class Broken:
        def get(self, *args):
            raise ValueError("original binding failure")

        def close(self):
            raise OSError("cleanup failure")

    monkeypatch.setattr(module, "MV2Archive", lambda *a, **k: Broken())
    with pytest.raises(ValueError, match="original binding failure"):
        s.reopen()
    monkeypatch.setattr(module, "MV2Archive", real)
    # The real original archive was closed before the stub was constructed.


def test_mmseqs_budget_before_subprocess(monkeypatch):
    monkeypatch.setattr(mmseqs, "MAX_SEQUENCE_BYTES", 4)
    monkeypatch.setattr(mmseqs, "_which", lambda *a: pytest.fail("binary probed before validation"))
    with pytest.raises(ValueError, match="byte budget"):
        mmseqs.MMseqsSearch().search_details("AC", {"x": "ACD"})
    monkeypatch.setattr(mmseqs, "MAX_TARGETS", 1)
    with pytest.raises(ValueError, match="count"):
        mmseqs.MMseqsSearch().search_details("A", {"x": "A", "y": "A"})


def test_foldseek_file_limit_before_read(tmp_path, monkeypatch):
    p = tmp_path / "x.cif"
    p.write_bytes(b"x" * 5)
    monkeypatch.setattr(foldseek, "MAX_STRUCTURE_BYTES", 4)
    with pytest.raises(ValueError, match="byte budget"):
        foldseek.FoldseekSearch()._write_targets({"a" * 64: {"path": str(p), "sha256": "unused"}}, tmp_path / "targets")


def test_full_request_schema_counts_before_provider(monkeypatch):
    class Reply(BaseModel):
        value: str

    class Provider:
        async def chat(self, **kw):
            pytest.fail("over-budget request reached provider")

    monkeypatch.setattr(model_io, "MODEL_REQUEST_MAX_BYTES", 1000)
    receipt = {}
    client = model_io.ExtractionProvider(
        Provider(),
        "test",
        receipt,
        timeout=1,
        max_tokens=10,
        effort="low",
        emit_name="emit",
        schema={"description": "x" * 1001},
    )
    with pytest.raises(ValueError, match="extraction request exceeds budget"):
        asyncio.run(client.achat([SimpleNamespace(role="user", content="short")], response_format=Reply))
    assert receipt["error_classification"] == "request_byte_budget_exceeded"


def test_interrupted_extraction_survives_service_restart(tmp_path):
    s = service(tmp_path)
    request = dict(version=VERSION, session_id="session-one")
    claim = s.extracted.begin(request=request)
    s.close()
    s = service(tmp_path)
    try:
        again = s.extracted.begin(request=request)
        assert not again["claimed"] and again["status"] == "running_or_interrupted"
        with pytest.raises(RuntimeError, match="running or interrupted"):
            s.extracted.begin(request=dict(version=VERSION, session_id="session-two"))
        s.extracted.fail(job_id=claim["id"], error="operator acknowledged uncertain outcome", receipts=[])
        with pytest.raises(ValueError, match="Failed extraction cannot publish"):
            s.extracted.commit(job_id=claim["id"], outputs=[], tail=[], receipts=[], diagnostics={})
        assert s.extracted.begin(request=dict(version=VERSION, session_id="session-two"))["claimed"]
    finally:
        s.close()


def test_full_skill_context_budget_does_not_hide_existing_skills():
    from protea.errors import RequestBudgetExceeded
    from protea.memory.agent.skill_ops import _format_existing_skills
    from protea.schemas import AgentSkill

    skill = AgentSkill(
        id="test",
        name="existing",
        description="bounded evidence",
        content="Steps\nretain the counterexample",
        confidence=0.5,
    )
    with pytest.raises(RequestBudgetExceeded):
        _format_existing_skills([skill], [], max_description_tokens=400, max_content_tokens=5000, max_bytes=10)
