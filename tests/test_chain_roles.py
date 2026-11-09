import pytest

from protea.retrieval.chain_roles import extract_chain_roles, verify_interface_assignments


def assignment():
    return dict(
        query_chains="A,D",
        target_chains="A,D",
        assignment_id="0",
        interfacelddt=1.0,
        query_coverage=1.0,
        target_coverage=1.0,
    )


def test_target_binder_self_match_is_preserved():
    item = {"chain_roles": {"A": "target", "D": "binder"}}
    result, rejected = verify_interface_assignments(item, item, [assignment()])
    assert result["score"] == 1.0
    assert result["role_verified"] and not rejected


@pytest.mark.parametrize("role", ["antigen", "unknown"])
def test_noncanonical_role_is_rejected(role):
    assert extract_chain_roles({"chain_roles": {"A": role, "D": "binder"}}) == (None, "invalid_chain_role")


def test_target_binder_swap_is_rejected():
    query = {"chain_roles": {"A": "target", "D": "binder"}}
    target = {"chain_roles": {"A": "binder", "D": "target"}}
    result, rejected = verify_interface_assignments(query, target, [assignment()])
    assert result is None
    assert rejected[0]["reason"] == "role_mismatch"
