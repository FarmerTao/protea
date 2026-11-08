"""Contract tests for the external MCP surface.

These tests do not need EverOS, Laya or a network: they pin the tool surface,
identity rules and read/write separation that both MCP hosts must share.
"""

from __future__ import annotations

import pytest

from protea.mcp import spec


class FakeStore:
    method = "keyword"
    identity = {"app_id": "protea", "agent_id": "protein-design", "project_id": "p"}

    def __init__(self):
        self.calls = []

    def status(self):
        self.calls.append(("status", {}))
        return {"backend": "fake", "domain": "design"}

    def recall(self, **kwargs):
        self.calls.append(("recall", kwargs))
        return [{"id": "ev-1", "target": kwargs.get("target")}]

    def get(self, memory_id):
        self.calls.append(("get", {"memory_id": memory_id}))
        return {"id": memory_id, "content": "evidence"}

    def consult(self, **kwargs):
        self.calls.append(("consult", kwargs))
        return {"evidence_status": "unknown", "items": []}

    def export_skill(self, memory_id):
        self.calls.append(("export_skill", {"memory_id": memory_id}))
        return {"memory_id": memory_id, "content": "skill"}


class ClientStore(FakeStore):
    """Minimum surface the MCP tools are allowed to use: one RPC entry point."""

    def __init__(self):
        super().__init__()
        self.requests = []

    def call(self, operation, **arguments):
        self.requests.append((operation, arguments))
        if operation == "dream_status":
            return [
                {"id": "job-1", "protocol": "p"},
                {"id": "job-2", "protocol": "other"},
            ]
        if operation == "memory_records":
            return [
                {"id": "skill-1", "logical_id": "skill-1", "memory_type": "agent_skill", "protocol": "p"},
                {"id": "skill-2", "logical_id": "skill-2", "memory_type": "agent_skill", "protocol": "other"},
            ]
        raise AssertionError(operation)


EVAL = {
    "provenance": "contract-test:v1",
    "metric": "score",
    "direction": "higher",
    "min_delta": 0.1,
    "pose_max": 2.0,
    "basis": "predicted",
    "settings": {"seeds": [1], "aggregation": "mean"},
}


@pytest.fixture(autouse=True)
def _clear_profile(monkeypatch):
    monkeypatch.delenv("PROTEA_MCP_PROFILE", raising=False)
    spec.set_profile(None)
    yield
    spec.set_profile(None)


def names(profile=None):
    return {item["name"] for item in spec.definitions(profile)}


def test_profiles_are_explicit_and_small():
    assert spec.tool_names("core") == spec.CORE_TOOLS
    assert len(spec.CORE_TOOLS) == 4
    assert names() == set(spec.CORE_TOOLS) | set(spec.OPTIONAL_TOOLS)  # default standard
    assert names("standard") == names()
    assert names("admin") == names("standard") | set(spec.ADMIN_TOOLS)
    with pytest.raises(ValueError):
        spec.tool_names("everything")


def test_profile_can_come_from_environment(monkeypatch):
    monkeypatch.setenv("PROTEA_MCP_PROFILE", "core")
    assert names() == set(spec.CORE_TOOLS)
    monkeypatch.setenv("PROTEA_MCP_PROFILE", "admin")
    assert names() == names("admin")


def test_no_write_operation_is_exposed():
    for profile in spec.PROFILES:
        for name in names(profile):
            assert name.startswith("protein_"), name
            operation = name.removeprefix("protein_")
            assert operation not in spec.WRITE_OPERATIONS, (profile, name)
    assert not any(n.startswith("memory_") for n in names("admin"))


def test_no_identity_arguments_in_any_schema():
    for profile in spec.PROFILES:
        for item in spec.definitions(profile):
            properties = set(item["parameters"]["properties"])
            assert not properties & spec.FORBIDDEN_ARGUMENTS, item["name"]
            assert item["parameters"]["additionalProperties"] is False


def test_only_consult_and_export_are_not_read_only():
    by_name = {item["name"]: item["read_only"] for item in spec.definitions("admin")}
    assert by_name.pop("protein_get_recommendations") is False
    assert by_name.pop("protein_export_skill") is False
    assert all(by_name.values()), by_name


def test_definitions_are_copies():
    first = spec.definitions("core")
    first[0]["parameters"]["properties"]["injected"] = {"type": "string"}
    assert "injected" not in spec.TOOL_SPECS[first[0]["name"]].parameters["properties"]


def test_unknown_tool_and_identity_override_are_rejected():
    store = FakeStore()
    with pytest.raises(ValueError):
        spec.invoke("protein_remember", {}, store)
    with pytest.raises(ValueError, match="Identity/partition"):
        spec.invoke(
            "protein_search_history",
            {"target": "T", "query": "q", "project_id": "other"},
            store,
        )
    with pytest.raises(ValueError):
        spec.invoke("protein_search_history", {"query": "q"}, store)


def test_core_dispatch_matches_store_calls():
    store = FakeStore()
    assert spec.invoke("protein_check_status", {}, store) == {
        "backend": "fake",
        "domain": "design",
    }
    assert spec.invoke("protein_search_history", {"target": "T", "query": "q"}, store) == {
        "results": [{"id": "ev-1", "target": "T"}]
    }
    assert spec.invoke("protein_get_evidence", {"memory_id": "ev-1"}, store)["id"] == "ev-1"
    advice = spec.invoke(
        "protein_get_recommendations",
        {
            "target": "T",
            "conditions": {},
            "intervention": "other",
            "evaluation": EVAL,
        },
        store,
    )
    assert advice["evidence_status"] == "unknown"


def test_search_modes_reject_ambiguous_inputs():
    store = FakeStore()
    with pytest.raises(ValueError):
        spec.invoke(
            "protein_search_history",
            {"target": "T", "query": "q", "sequence": "ACDE"},
            store,
        )
    with pytest.raises(ValueError):
        spec.invoke(
            "protein_search_history",
            {"target": "T", "query": "q", "mode": "sequence"},
            store,
        )
    with pytest.raises(ValueError):
        spec.invoke(
            "protein_search_history",
            {"target": "T", "query": "q", "mode": "structure"},
            store,
        )


@pytest.mark.parametrize(
    "query",
    [
        dict(mode="sequence", sequence="ACDE"),
        dict(
            mode="structure",
            structure_path="complex.pdb",
            chain_roles={"A": "antigen", "B": "binder"},
        ),
    ],
)
def test_search_passes_supported_biological_inputs(query):
    store = FakeStore()
    args = dict(target="T", query="q", **query)
    spec.invoke("protein_search_history", args, store)
    assert store.calls == [("recall", args)]


@pytest.mark.parametrize(
    "query",
    [
        dict(mode="sequence", sequence="ACDE", sequence_role="designed_binder"),
        dict(mode="structure", structure_path="complex.pdb", structure_role="designed_complex"),
        dict(mode="sequence", sequence="ACDE", chain_roles={"A": "antigen"}),
        dict(mode="structure", structure_path="complex.pdb", sequence_role="designed_binder"),
        dict(chain_roles={"A": "antigen"}),
        dict(mode="structure", structure_path="complex.pdb", chain_roles={"A": "unknown"}),
        dict(mode="structure", structure_path="complex.pdb", chain_roles={"": "binder"}),
        dict(mode="structure", structure_path="complex.pdb", chain_roles={}),
    ],
)
def test_search_rejects_invalid_or_mismatched_biological_roles(query):
    store = FakeStore()
    with pytest.raises(ValueError):
        spec.invoke("protein_search_history", dict(target="T", query="q", **query), store)
    assert store.calls == []


def test_admin_tools_use_the_client_rpc_surface():
    store = ClientStore()
    status = spec.invoke("protein_distillation_status", {"protocol": "p"}, store)
    assert status == {"protocol": "p", "jobs": [{"id": "job-1", "protocol": "p"}]}
    skills = spec.invoke("protein_distillation_skills", {"protocol": "p"}, store)
    assert skills["protocol"] == "p" and skills["skills"][0]["id"] == "skill-1"
    assert store.requests == [
        ("dream_status", {}),
        ("memory_records", {"protocol": "p", "memory_type": "agent_skill", "limit": 50}),
    ]


def test_canonical_mcp_host_exposes_spec_tools():
    from protea.mcp import server as canonical_host

    assert canonical_host.app is not None
    assert canonical_host.set_store is not None
    assert not hasattr(canonical_host, "TOOL_SPECS")


@pytest.mark.parametrize("field", ["sequence_role", "structure_role"])
def test_direct_client_rejects_unsupported_roles_before_rpc(field, monkeypatch):
    from protea.client import ProteaClient

    client = ProteaClient("http://127.0.0.1:12345", "fixture", "p", "a")
    monkeypatch.setattr(client, "call", lambda *a, **kw: pytest.fail("unexpected RPC"))
    with pytest.raises(ValueError, match=field):
        client.recall(query="q", **{field: "design"})
