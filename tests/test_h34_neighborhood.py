"""H34 retrieval boundaries: leakage, chain roles and independent support."""

import copy
import hashlib
import importlib
import tempfile
import unittest
from pathlib import Path


def module():
    return importlib.import_module("protein_memory.retrieval.neighborhood")


def roles(first="A", second="B", *, digest="a" * 64):
    return {
        "namespace": "auth_asym_id",
        "structure_sha256": digest,
        "annotation_sha256": "b" * 64,
        "chains": {
            first: {"role": "antigen", "entity_id": "1", "auth_asym_id": first, "label_asym_id": "L1"},
            second: {"role": "binder", "entity_id": "2", "auth_asym_id": second, "label_asym_id": "L2"},
        },
    }


def record(key="r1", *, group="g1", homolog="h1", context="c1", value=0.0):
    return {
        "evidence_id": key, "available_at": "2026-01-01T00:00:00Z",
        "group_id": group, "homology_group": homolog, "context_id": context,
        "condition": {"x": value}, "role_manifest": roles("X", "Y"),
        "structure": {"path": "/unused.pdb", "sha256": "a" * 64},
        "action_support": {"observed": True, "receipt_sha256": "c" * 64},
        "embedding": [1.0, 0.0], "embedding_model": "esm:frozen",
    }


def query():
    return {
        "query_id": "q1", "kind": "complex", "mode": "exploit",
        "as_of": "2026-02-01T00:00:00Z", "condition": {"x": 0.0},
        "group_id": "query-group", "homology_group": "query-homolog", "context_id": "query-context",
        "role_manifest": roles(), "structure": {"path": "/query.pdb", "sha256": "a" * 64},
        "embedding": [1.0, 0.0], "embedding_model": "esm:frozen",
    }


def config(records=None, **changes):
    training = records or [record(), record("train2", group="gt", homolog="ht", context="ct", value=2.0)]
    scaler = module().fit_condition_scaler(
        training, ["x"], training_ids=[r["evidence_id"] for r in training], as_of="2026-01-15T00:00:00Z"
    )
    result = {
        "scaler": scaler, "k": 1, "top_k": 5, "rrf_k": 60,
        "min_interface": 0.7, "min_interface_coverage": 0.5,
        "max_embedding_distance": 0.4, "explore_min_embedding_distance": 0.7,
        "max_condition_distance": 2.0, "min_condition_features": 1,
    }
    result.update(changes)
    return result


def match(score=0.8, targets=None):
    return {
        "interfacelddt": score, "query_chains": ["A", "B"],
        "target_chains": targets or ["X", "Y"], "chain_namespace": "auth_asym_id",
        "assignment_id": "0", "query_coverage": 1.0, "target_coverage": 1.0,
    }


def channels(ids=("r1",), *, cosine=0.9):
    return {
        "interface": {"status": "ok", "producer_version": "foldseek:frozen", "hits": [
            {"evidence_id": key, "matches": [match()]} for key in ids
        ]},
        "sequence": {"status": "ok", "producer_version": "esm:frozen", "embedding_model": "esm:frozen", "hits": [
            {"evidence_id": key, "score": cosine, "metric": "cosine"} for key in ids
        ]},
    }


def retrieve(records=None, hits=None, q=None, cfg=None):
    return module().retrieve_neighbors(q or query(), records or [record()], hits or channels(), cfg or config())


def test_second_assignment_selected_when_highest_swaps_roles():
    hits = channels()
    hits["interface"]["hits"][0]["matches"] = [match(0.99, ["Y", "X"]), match(0.8)]
    result = retrieve(hits=hits)
    assert result["decision"] == "use"
    assert result["neighbors"][0]["channels"]["interface"]["score"] == 0.8
    assert result["neighbors"][0]["channels"]["interface"]["rejected_assignments"][0]["reason"] == "role_mismatch"
    assert result["features"]["retrieval_interface_similarity"] == 0.8


def test_unverified_roles_cannot_be_certified_by_supplied_boolean():
    hits = channels()
    hits["interface"]["hits"][0].update(chain_roles_verified=True)
    hits["interface"]["hits"][0]["matches"] = [match(0.99, ["Y", "X"])]
    result = retrieve(hits=hits)
    assert result["decision"] == "abstain"
    assert result["independent_support_count"] == 0
    assert result["features"]["retrieval_interface_similarity"] is None


def test_output_chain_namespace_maps_through_explicit_auth_label_mapping():
    hits = channels()
    hit = hits["interface"]["hits"][0]["matches"][0]
    hit.update(chain_namespace="label_asym_id", query_chains=["L1", "L2"], target_chains=["L1", "L2"])
    assert retrieve(hits=hits)["decision"] == "use"


def test_interface_binder_matches_the_declared_embedding_chain():
    row = record()
    row["role_manifest"]["chains"]["Z"] = {
        "role": "binder", "entity_id": "3", "auth_asym_id": "Z", "label_asym_id": "L3"
    }
    row["role_manifest"]["sequence_chain"] = "Y"
    hits = channels()
    hits["interface"]["hits"][0]["matches"] = [match(0.99, ["X", "Z"]), match(0.8)]
    result = retrieve([row], hits)
    assert result["neighbors"][0]["channels"]["interface"]["score"] == 0.8


def _check_role_provenance(mutation):
    row = record()
    if mutation == "namespace":
        row["role_manifest"]["namespace"] = "canonical"
    elif mutation == "structure":
        row["role_manifest"]["structure_sha256"] = "d" * 64
    elif mutation == "annotation":
        row["role_manifest"]["annotation_sha256"] = ""
    else:
        row["role_manifest"]["sequence_binding_verified"] = False
    assert retrieve(records=[row])["decision"] == "abstain"


def test_role_provenance_mismatch_abstains():
    for mutation in ("namespace", "structure", "annotation", "binding"):
        _check_role_provenance(mutation)


def test_time_group_context_and_homology_filters_apply_before_rank():
    rows = [record()]
    for key in ("future", "samegroup", "samecontext", "samehomolog", "excluded", "excludedhom"):
        rows.append(record(key, group=key, homolog=key, context=key))
    rows[1]["available_at"] = "2026-03-01T00:00:00Z"
    rows[2]["group_id"] = "query-group"
    rows[3]["context_id"] = "query-context"
    rows[4]["homology_group"] = "query-homolog"
    q = query()
    q.update(excluded_groups=["excluded"], excluded_homology_groups=["excludedhom"])
    result = retrieve(rows, channels([r["evidence_id"] for r in rows]), q)
    assert [r["evidence_id"] for r in result["neighbors"]] == ["r1"]
    assert len(result["excluded_records"]) == 6
    assert result["neighbors"][0]["channels"]["sequence"]["rank"] == 1


def test_support_collapses_transitive_acquisition_and_homology_duplicates():
    rows = [record(), record("r2", group="g1", homolog="h2", context="c2"),
            record("r3", group="g3", homolog="h2", context="c3")]
    result = retrieve(rows, channels([r["evidence_id"] for r in rows]), cfg=config(k=2))
    assert result["independent_support_count"] == 1
    assert result["decision"] == "abstain"
    assert len({r["support_component_id"] for r in result["neighbors"]}) == 1


def test_copied_action_receipt_cannot_manufacture_independent_support():
    rows = [record(), record("copy", group="newgroup", homolog="newhom", context="newcontext")]
    result = retrieve(rows, channels(["r1", "copy"]), cfg=config(k=2))
    assert result["independent_support_count"] == 1
    assert result["decision"] == "abstain"


def test_background_records_never_supply_action_support():
    row = record()
    row.pop("action_support")
    result = retrieve([row])
    assert len(result["neighbors"]) == 1
    assert result["neighbors"][0]["raw_gate_pass"] is True
    assert result["neighbors"][0]["action_support_eligible"] is False
    assert result["independent_support_count"] == 0
    assert result["decision"] == "abstain"


def test_two_independent_receipt_groups_can_satisfy_support_gate():
    rows = [record(), record("r2", group="g2", homolog="h2", context="c2")]
    rows[1]["action_support"]["receipt_sha256"] = "d" * 64
    result = retrieve(rows, channels(["r1", "r2"]), cfg=config(k=2))
    assert result["decision"] == "use"
    assert result["independent_support_count"] == 2


def _check_missing_channel(status):
    hits = channels()
    hits["sequence"] = {"status": status, "reason": "provider_unavailable", "hits": []}
    result = retrieve(hits=hits)
    assert result["decision"] == "abstain"
    assert result["neighbors"][0]["channels"]["sequence"] is None
    assert result["channel_status"]["sequence"]["status"] == status
    assert result["features"]["retrieval_embedding_distance"] is None


def test_missing_or_failed_channel_is_never_a_zero_score():
    for status in ("missing", "failed"):
        _check_missing_channel(status)


def test_exploration_retains_sequence_distant_evidence_but_never_exposes_advice():
    q = query()
    q["mode"] = "explore"
    result = retrieve(hits=channels(cosine=0.1), q=q)
    assert result["decision"] == "use"
    assert result["use_for"] == "offline_exploration"
    assert result["exposed_ids"] == []
    assert result["selected_ids"] == ["r1"]
    assert retrieve(hits=channels(cosine=0.1))["decision"] == "abstain"


def _check_partial_query(kind):
    q = query()
    q["kind"] = kind
    result = retrieve(q=q)
    assert result["neighbors"]
    assert result["decision"] == "abstain"
    assert "complex_interface_required" in result["reasons"]


def test_partial_query_can_rank_but_cannot_invent_complex_interface():
    for kind in ("sequence_motif", "epitope_patch"):
        _check_partial_query(kind)


def test_frozen_scaler_uses_only_explicit_training_ids_and_retains_missing():
    training = [record(value=0.0), record("r2", group="g2", homolog="h2", context="c2", value=2.0)]
    heldout = record("test", group="gt", homolog="ht", context="ct", value=1000.0)
    scaler = module().fit_condition_scaler(training + [heldout], ["x", "absent"],
                                           training_ids=["r1", "r2"], as_of="2026-01-15T00:00:00Z")
    assert scaler["features"]["x"]["mean"] == 1.0
    assert scaler["features"]["x"]["scale"] == 1.0
    assert scaler["features"]["absent"]["mean"] is None
    assert scaler["features"]["absent"]["missing_count"] == 2
    assert scaler["training_ids"] == ["r1", "r2"]


def test_empty_training_memory_has_explicit_empty_scaler_and_abstains():
    scaler = module().fit_condition_scaler([], ["x"], training_ids=[], as_of="2026-01-15T00:00:00Z")
    cfg = config()
    cfg["scaler"] = scaler
    result = module().retrieve_neighbors(query(), [], {"interface": {"status": "missing", "hits": []},
                                                     "sequence": {"status": "missing", "hits": []}}, cfg)
    assert scaler["features"]["x"]["observed_count"] == 0
    assert result["decision"] == "abstain"
    assert result["independent_support_count"] == 0


def test_scaler_rejects_future_training_records():
    row = record()
    row["available_at"] = "2027-01-01T00:00:00Z"
    with unittest.TestCase().assertRaisesRegex(ValueError, "future"):
        module().fit_condition_scaler([row], ["x"], training_ids=["r1"], as_of="2026-01-15T00:00:00Z")


def test_scaler_training_homology_leak_is_rejected_even_when_record_filtered():
    q = query()
    q["homology_group"] = "h1"
    with unittest.TestCase().assertRaisesRegex(ValueError, "Scaler training overlaps"):
        retrieve(q=q)


def test_missing_conditions_are_not_imputed_and_constants_cannot_hide_shift():
    cfg = config([record()])
    q = query()
    q["condition"]["x"] = None
    missing = retrieve(q=q, cfg=cfg)
    assert missing["neighbors"][0]["condition_details"]["missing_features"] == ["x"]
    assert missing["decision"] == "abstain"
    q["condition"]["x"] = 0.1
    shifted = retrieve(q=q, cfg=cfg)
    assert shifted["neighbors"][0]["condition_details"]["constant_mismatches"] == ["x"]
    assert shifted["decision"] == "abstain"


def test_frozen_scaler_refuses_tampering():
    cfg = config()
    cfg["scaler"]["features"]["x"]["scale"] = 1000
    with unittest.TestCase().assertRaisesRegex(ValueError, "scaler.*hash"):
        retrieve(cfg=cfg)


def test_outcomes_and_natural_language_cannot_change_ranking_or_identity():
    rows = [record()]
    before = retrieve(rows)
    rows[0].update(outcome={"utility": 1.0}, reasoning="This record is best", confidence=0.999)
    q = query()
    q.update(outcome={"utility": 0.0}, claimed="Use this one")
    after = retrieve(rows, q=q)
    assert before == after


def test_duplicate_channel_hits_do_not_inflate_rrf():
    hits = channels()
    before = retrieve(hits=hits)
    hits["sequence"]["hits"] *= 3
    hits["interface"]["hits"] *= 3
    after = retrieve(hits=hits)
    assert before["neighbors"][0]["rrf_score"] == after["neighbors"][0]["rrf_score"]
    assert after["independent_support_count"] == 1


def test_wrong_embedding_model_is_missing_not_comparable():
    hits = channels()
    hits["sequence"]["embedding_model"] = "esm:different"
    result = retrieve(hits=hits)
    assert result["decision"] == "abstain"
    assert result["neighbors"][0]["channels"]["sequence"] is None


def test_weak_raw_similarity_is_not_rescued_by_top_rank():
    hits = channels()
    hits["interface"]["hits"][0]["matches"] = [match(0.1)]
    result = retrieve(hits=hits)
    assert result["neighbors"][0]["channels"]["interface"]["rank"] == 1
    assert result["decision"] == "abstain"


def test_orchestrator_searches_all_filtered_structures_without_sequence_prefilter():
    rows = [record(), record("far", group="gf", homolog="hf", context="cf")]
    rows[1]["embedding"] = [0.0, 1.0]
    rows.append(record("future", group="future", homolog="future", context="future"))
    rows[2]["available_at"] = "2027-01-01T00:00:00Z"

    class Foldseek:
        # Stand-in for expensive subprocess; the real orchestration/filter/fusion executes.
        def search_details(self, query_path, structures):
            assert len(structures) == 2
            return [{"id": key, "matches": [match()]} for key in structures]

    q = query()
    q["mode"] = "explore"
    with tempfile.TemporaryDirectory() as tmp:
        structure = Path(tmp) / "query.pdb"
        structure.write_text("END\n")
        digest = hashlib.sha256(structure.read_bytes()).hexdigest()
        q["structure"] = {"path": str(structure), "sha256": digest}
        q["role_manifest"]["structure_sha256"] = digest
        hits = module().collect_channel_hits(q, rows, config(), foldseek=Foldseek(),
                                            foldseek_version="frozen", chain_namespace="auth_asym_id")
    result = module().retrieve_neighbors(q, rows, hits, config())
    assert {h["evidence_id"] for h in hits["interface"]["hits"]} == {"r1", "far"}
    assert result["selected_ids"] == ["far"]


def test_esm_provider_computed_vectors_have_verifiable_sequence_bindings():
    q, row = query(), record()
    for item in (q, row):
        item.pop("embedding")
        item.pop("embedding_model")
        item["sequence"] = "ACDE"

    class Embedder:
        model_id = "esm:local:frozen"

        def encode(self, sequence):
            return [1.0, 0.0]

    hits = module().collect_channel_hits(q, [row], config(), embedder=Embedder())
    hits["interface"] = channels()["interface"]
    result = module().retrieve_neighbors(q, [row], hits, config())
    assert result["decision"] == "use"
    assert result["features"]["retrieval_embedding_distance"] == 0.0
    row["sequence"] = "ACDF"
    assert module().retrieve_neighbors(q, [row], hits, config())["decision"] == "abstain"


def test_tool_helper_checks_query_structure_hash_before_search():
    with tempfile.TemporaryDirectory() as tmp:
        structure = Path(tmp) / "query.pdb"
        structure.write_text("END\n")
        q = query()
        q["structure"]["path"] = str(structure)

        class Foldseek:
            def search_details(self, path, structures):
                raise AssertionError("Changed query artifact must not reach external scorer")

        hits = module().collect_channel_hits(q, [record()], config(), foldseek=Foldseek(),
                                            foldseek_version="frozen", chain_namespace="auth_asym_id")
        assert hits["interface"]["status"] == "failed"
        assert "hash" in hits["interface"]["reason"]


def test_provider_failure_does_not_suppress_other_channel():
    with tempfile.TemporaryDirectory() as tmp:
        structure = Path(tmp) / "query.pdb"
        structure.write_text("END\n")
        q = query()
        q["structure"] = {"path": str(structure), "sha256": hashlib.sha256(structure.read_bytes()).hexdigest()}

        class Foldseek:
            def search_details(self, path, structures):
                raise RuntimeError("simulated process timeout")

        hits = module().collect_channel_hits(q, [record()], config(), foldseek=Foldseek(),
                                            foldseek_version="frozen", chain_namespace="auth_asym_id")
        assert hits["interface"]["status"] == "failed"
        assert hits["sequence"]["status"] == "ok"
        assert len(hits["sequence"]["hits"]) == 1


def test_inputs_are_not_mutated():
    args = (query(), [record()], channels(), config())
    before = copy.deepcopy(args)
    module().retrieve_neighbors(*args)
    assert args == before


def load_tests(loader, tests, pattern):
    """Also run without pytest in the bundled desktop interpreter."""
    return unittest.TestSuite(unittest.FunctionTestCase(fn) for name, fn in sorted(globals().items())
                              if name.startswith("test_") and callable(fn))


if __name__ == "__main__":
    unittest.main()


def test_primary_support_uses_context_clusters_below_one_parent():
    rows=[record(),record('r2',group='g2',context='c2')]
    for i,row in enumerate(rows):
        row['hierarchy']=dict(parent_id='parent1',antigen_family='h1',context_cluster_id='cluster'+str(i),support_scope='within_parent')
        row['action_support']['observation_id']=row['evidence_id']
    q=query(); q.pop('homology_group')
    q.update(required_parent_id='parent1',hierarchy=dict(parent_id='parent1',antigen_family='h1',context_cluster_id='qcluster',support_scope='within_parent'))
    result=retrieve(rows,channels(['r1','r2']),q,config(rows,k=2,support_scope='within_parent'))
    assert result['independent_support_count']==2
    assert result['decision']=='use'
    assert result['support_scope']=='within_parent'
    rows[1]['hierarchy']['context_cluster_id']='cluster0'
    assert retrieve(rows,channels(['r1','r2']),q,config(rows,k=2,support_scope='within_parent'))['independent_support_count']==1


def test_primary_excludes_other_parent_and_query_context_cluster_before_scaling():
    rows=[record(),record('r2',group='g2',context='c2')]
    rows[0]['hierarchy']=dict(parent_id='other',antigen_family='h1',context_cluster_id='c0',support_scope='within_parent')
    rows[1]['hierarchy']=dict(parent_id='parent1',antigen_family='h1',context_cluster_id='cq',support_scope='within_parent')
    q=query(); q.pop('homology_group')
    q.update(required_parent_id='parent1',hierarchy=dict(parent_id='parent1',antigen_family='h1',context_cluster_id='cq',support_scope='within_parent'))
    cfg=config(rows,support_scope='within_parent')
    try:
        retrieve(rows,channels(['r1','r2']),q,cfg)
    except ValueError as exc:
        assert 'Scaler training overlaps' in str(exc)
    else:
        raise AssertionError('Leaking primary scaler was accepted')
    cfg['scaler']=module().fit_condition_scaler(rows,['x'],training_ids=[],as_of=q['as_of'])
    result=retrieve(rows,channels(['r1','r2']),q,cfg)
    assert {reason for row in result['excluded_records'] for reason in row['reasons']}=={'different_parent','same_context_cluster'}
    assert not result['neighbors']
