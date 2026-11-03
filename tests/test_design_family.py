import pytest
from conftest import FakeSequenceSearch
from test_local_mv2 import Fixture

from protein_memory import ProteinMemory
from protein_memory.storage.design_family import build_family, family_card


def pdb(path, distance):
    path.write_text(
        f"ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nATOM      2  CA  ALA D   1    {distance:8.3f}   0.000   0.000  1.00 20.00           C  \nEND\n"
    )


@pytest.fixture
def memory(tmp_path, monkeypatch):
    # Controlled native-cluster receipt: these tests isolate summarization/retrieval.
    # Command execution and rejected native membership are tested separately.
    from protein_memory.storage.mv2 import digest

    def clustered(mem, ids, **kw):
        if len(set(ids)) != len(ids) or any(mem.get_case(i) is None for i in ids):
            raise ValueError("Invalid members")
        return dict(
            method="foldseek-easy-interfacecluster-v1",
            foldseek_version="fixture",
            binary_sha256="fixture",
            parameters={},
            cluster_tsv_sha256="fixture",
            source_record_hashes={i: digest(mem.get_case(i)) for i in ids},
            excluded=[],
            groups=[
                dict(
                    case_ids=sorted(ids),
                    representative_interface_id="fixture_A_D",
                    member_interface_ids=["fixture_A_D"],
                )
            ],
        )

    monkeypatch.setattr("protein_memory.retrieval.interface_clustering.cluster_records", clustered)
    with ProteinMemory(tmp_path / "archive", embedder=Fixture(), artifact_roots=[tmp_path]) as mem:
        for i, distance in enumerate([3.0, 10.0, 3.0]):
            path = tmp_path / f"{i}.pdb"
            pdb(path, distance)
            mem.add_case(
                dict(
                    id=f"m{i}",
                    case_kind="protein_design",
                    target="T",
                    protocol="p",
                    sequence="AAAA" if i != 1 else "CCCC",
                    child_sequence="AAAA" if i != 1 else "CCCC",
                    outcome=dict(objective=i, direction="lower", gate_passed=i != 1),
                    structure_path=str(path),
                    chain_roles={"A": "antigen", "D": "binder"},
                )
            )
            path.unlink()  # Family construction must resolve archived blobs, not original paths.
        yield mem


def test_family_multiple_structures_variation_failures_and_dedup(memory):
    family = memory.create_design_family(
        ["m0", "m1", "m2"], title="Same strategy", definition="Explicit cohort", residue_mapping_confirmed=True
    )
    a = family["structure_analysis"]
    assert a["member_count"] == 3 and a["unique_structures"] == 2
    assert a["analyzed_unique_structures"] == 2
    assert a["geometry_ranges"]["binder_interface_residues"] == dict(n=2, min=0, median=0.5, max=1)
    assert a["target_contact_occupancy"][0]["structures"] == 1
    assert a["target_contact_occupancy"][0]["denominator"] == 2
    assert a["counterexample_member_ids"] == ["m1"]
    assert len(family["_artifacts"]) == 2
    assert memory.get_case(family["id"])["members"] == family["members"]
    assert "3 members" in family_card(family) and len(family_card(family)) <= 1800
    assert (
        memory.create_design_family(
            ["m2", "m1", "m0"], title="Same strategy", definition="Explicit cohort", residue_mapping_confirmed=True
        )["id"]
        == family["id"]
    )


def test_missing_evidence_and_mapping_remain_explicit(memory):
    memory.add_case(dict(id="missing", case_kind="protein_design", target="T", protocol="p", outcome={}))
    f = build_family(memory, ["m0", "missing"], title="x", definition="y")
    assert f["structure_analysis"]["missing_structure_members"] == ["missing"]
    assert f["structure_analysis"]["gate_groups"]["unknown"] == ["missing"]
    assert f["structure_analysis"]["target_contact_occupancy"] == []
    assert f["structure_analysis"]["geometry_ranges"]["binder_interface_residues"]["n"] == 1


def test_invalid_members_and_scopes(memory):
    for ids in [["m0", "m0"], ["absent"]]:
        with pytest.raises(ValueError):
            build_family(memory, ids, title="x", definition="y")
    memory.add_case(dict(id="other", case_kind="protein_design", target="different", protocol="p"))
    with pytest.raises(ValueError, match="one explicit target"):
        build_family(memory, ["m0", "other"], title="x", definition="y")


def test_multi_member_retrieval_deduplicates_family(memory, monkeypatch, tmp_path):
    f = memory.create_design_family(["m0", "m1", "m2"], title="x", definition="y")
    monkeypatch.setattr("protein_memory.retrieval.mmseqs.MMseqsSearch", lambda *a, **kw: FakeSequenceSearch())
    hits = memory.search_by_sequence("CCCC")
    assert sum(h["case_id"] == f["id"] for h in hits) == 1
    assert next(h for h in hits if h["case_id"] == f["id"])["identity"] == 1

    class Search:
        def __init__(self, *a, **kw):
            pass

        def search_details(self, path, targets, query_roles):
            assert len(targets) == 2
            return [dict(id=k, score=0.9) for k in targets]

    monkeypatch.setattr("protein_memory.retrieval.foldseek.FoldseekSearch", Search)
    query = tmp_path / "q.pdb"
    pdb(query, 3)
    hits = memory.search_by_structure(query, chain_roles={"A": "antigen", "D": "binder"})
    assert sum(h["case_id"] == f["id"] for h in hits) == 1
    assert memory.search_by_sequence("CCCC", target="unrelated") == []


def test_scope_and_residue_numbering_checks(memory, tmp_path):
    path = tmp_path / "numbering.pdb"
    pdb(path, 3)
    path.write_text(path.read_text().replace("ALA A   1", "ALA A   2"))
    memory.add_case(
        dict(
            id="renumbered",
            case_kind="protein_design",
            target="T",
            protocol="p",
            structure_path=str(path),
            chain_roles={"A": "antigen", "D": "binder"},
        )
    )
    with pytest.raises(ValueError, match="numbering differs"):
        build_family(memory, ["m0", "renumbered"], title="x", definition="y", residue_mapping_confirmed=True)
    memory.add_case(
        dict(id="conditions", case_kind="protein_design", target="T", protocol="p", conditions={"hotspots": [5]})
    )
    with pytest.raises(ValueError, match="matching explicit design conditions"):
        build_family(memory, ["m0", "conditions"], title="x", definition="y")


def test_self_contained_family_card_keeps_actions_outcomes_and_counterexamples(memory):
    for ident, score, gate, parent in [
        ("best", 1.0, True, 2.0),
        ("bad-gate", 0.8, False, 2.0),
        ("worse", 3.0, True, 2.0),
        ("extra", 1.5, True, 2.0),
    ]:
        memory.add_case(
            dict(
                id=ident,
                candidate_id=ident,
                case_kind="protein_design",
                target="T",
                protocol="p",
                parent_candidate_id="parent",
                parent_sequence="ACDE",
                child_sequence="AYDE",
                lineage_status="verified_parent",
                outcome=dict(
                    objective=score,
                    parent_objective=parent,
                    objective_key="loss",
                    direction="lower",
                    gate_passed=gate,
                    gate_reason="contacted_hotspot" if gate else "cdr3_hotspot_gate_failed",
                ),
            )
        )
    family = memory.create_design_family(["best", "bad-gate", "worse", "extra"], title="x", definition="y")
    card = family_card(family)
    assert "best from parent: edits=C2Y" in card
    assert "loss 2.0000->1.0000, delta=-1.0000" in card
    assert "bad-gate from parent" in card and "cdr3_hotspot_gate_failed" in card
    assert "worse from parent" in card and "delta=1.0000" in card
    assert "3/4 members shown" in card and "3 improved/1 worsened" in card
    assert "memory_get" not in card and "joint edits do not isolate site effects" in card


def test_family_card_missing_parent_does_not_fabricate_delta(memory):
    family = memory.create_design_family(["m0"], title="x", definition="y")
    card = family_card(family)
    assert "sequence diff unavailable" in card and "delta=unavailable" in card
    assert "0 improved/0 worsened/0 tied; 1 unpaired" in card
