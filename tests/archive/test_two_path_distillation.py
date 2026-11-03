
import pytest
from protein_memory.memory.two_path_distillation import (
    ACTIONS,
    applicable,
    cluster_interfaces,
    interface_similarity,
    make_requests,
    replay_skill,
    smoke,
    validate_responses,
)


def test_spine(tmp_path):
    value = smoke(tmp_path / "synthetic_smoke.json")
    assert value["status"] == "synthetic_smoke"
    assert value["new_native_calls"] == 0


def record(identity="t1", round_id=1, offset=0.):
    return dict(id=identity, split="training", round=round_id, target="PDL1",
                interface=dict(source_id="source", distances={str(i): 7.+offset for i in range(20)}),
                pre_action=dict(reference_utility=.1, reference_iptm=.2, reference_recall=.5,
                                reference_plddt=80., contact_fraction=.3),
                trajectory_text="Actual observed sibling alternatives; rationale not recorded.",
                actions=[dict(action_id=a, utility=.2 if a == "a1" else .1, status="completed") for a in ACTIONS])


def skill(identity="s1"):
    return dict(id=identity, title="Testable candidate", when_to_use="PDL1",
                hypothesis="a2,a3 priority exceeds fixed a1,a9", falsification="Nonpositive replay gain",
                steps=["Use a2 then a3"], evidence_ids=["t1:a2"], counterexample_ids=["t1:a1"],
                targets=["PDL1"], conditions=[], action_order=["a2", "a3"], limitations="Synthetic fixture")


def responses():
    return ({"text_clusters": [dict(id="text1", interface_cluster_id="interface-01",
            trajectory_ids=["t1", "t2"], pattern="Shared response pattern", skills=[skill()])]},
            {"skills": [skill("d1")]})


def test_interface_unknown_does_not_connect_and_outcomes_do_not_change_clusters():
    a, b, c = record(), record("t2", offset=.1), record("t3")
    c["interface"]["distances"] = {}
    x = cluster_interfaces([a, b, c])
    assert [len(g["trajectory_ids"]) for g in x["clusters"]] == [2, 1]
    b["actions"][0]["utility"] = .99
    b["trajectory_text"] = "Entirely different text"
    assert cluster_interfaces([a, b, c]) == x
    assert interface_similarity(a["interface"], c["interface"])["score"] is None


def test_complete_link_does_not_join_through_a_bridge():
    # Adjacent distance difference 1.5 -> agreement .5; endpoints 3 -> .25.
    rows = [record("t1"), record("t2", offset=1.5), record("t3", offset=3.)]
    assert [len(c["trajectory_ids"]) for c in cluster_interfaces(rows)["clusters"]] == [2, 1]


def test_source_correspondence_is_required():
    a, b = record(), record("t2")
    b["interface"]["source_id"] = "other"
    assert interface_similarity(a["interface"], b["interface"])["status"] == "incomparable_source"


def test_agent_payload_keeps_trajectory_but_excludes_geometry_and_holdout():
    rows = [record(), record("t2")]
    requests = make_requests(rows, cluster_interfaces(rows), {})
    assert requests["dream"]["trajectories"][0]["actions"] == rows[0]["actions"]
    assert "interface" not in requests["dream"]["trajectories"][0]
    rows[1]["round"] = 4
    with pytest.raises(ValueError, match="discovery"):
        make_requests(rows, cluster_interfaces(rows), {})


def test_both_paths_accept_grounded_candidates_and_keep_generation_separate():
    rows = [record(), record("t2")]
    p, d = responses()
    values = validate_responses(p, d, rows, cluster_interfaces(rows))
    assert [v["path"] for v in values] == ["interface_then_text", "agent_trajectory_dream"]
    assert all(v["status"] == "candidate_generated" for v in values)


@pytest.mark.parametrize("mutation", ["foreign_evidence", "post_action_condition", "missing_member", "cross_interface"])
def test_agent_contract_rejects_leakage_and_cross_interface_clustering(mutation):
    rows = [record(), record("t2")]
    p, d = responses()
    clusters = cluster_interfaces(rows)
    if mutation == "foreign_evidence":
        d["skills"][0]["evidence_ids"] = ["backtest:a2"]
    elif mutation == "post_action_condition":
        d["skills"][0]["conditions"] = [dict(field="best_action_utility", op="gt", value=.5)]
    elif mutation == "missing_member":
        p["text_clusters"][0]["trajectory_ids"] = ["t1"]
    else:
        rows[1]["interface"]["source_id"] = "different"
        clusters = cluster_interfaces(rows)
    with pytest.raises(ValueError):
        validate_responses(p, d, rows, clusters)


def test_replay_reports_negative_and_missing_without_replacement():
    train = [record(), record("t2")]
    clusters = cluster_interfaces(train)
    p, d = responses()
    candidate = validate_responses(p, d, train, clusters)[1]
    test = [record("v1", 4), record("v2", 5)]
    value = replay_skill(candidate, test, train, clusters)
    assert value["status"] == "backtest_nonpositive"
    assert value["mean_budget2_gain_vs_fixed"] == pytest.approx(-.1)
    test[0]["actions"][1].update(status="failed", utility=None)
    value = replay_skill(candidate, test, train, clusters)
    assert value["status"] == "backtest_inconclusive"
    assert value["rows"][0]["curve"][1]["selected_actions"] == ["a2", "a3"]
    assert value["rows"][0]["curve"][1]["selected_utility"] is None


def test_interface_skill_cannot_apply_outside_geometric_scope():
    train = [record(), record("t2")]
    clusters = cluster_interfaces(train)
    p, d = responses()
    candidate = validate_responses(p, d, train, clusters)[0]
    row = record("v1", 4, offset=8.)
    assert applicable(candidate, row, train, clusters) == (False, "interface_scope_unmatched_or_unknown")


def test_final_holdout_and_discovery_cannot_be_replayed_as_backtest():
    train = [record(), record("t2")]
    p, d = responses()
    clusters = cluster_interfaces(train)
    candidate = validate_responses(p, d, train, clusters)[1]
    for row in [record(), dict(record("v", 4), split="heldout")]:
        with pytest.raises(ValueError, match="disjoint training"):
            replay_skill(candidate, [row], train, clusters)


def test_prediction_scope_uses_only_original_measurements():
    train = [record(), record("t2")]
    p, d = responses()
    clusters = cluster_interfaces(train)
    d["skills"][0]["conditions"] = [dict(field="reference_recall", op="lt", value=.8)]
    candidate = validate_responses(p, d, train, clusters)[1]
    row = record("v1", 4)
    assert applicable(candidate, row, train, clusters)[0]
    row["pre_action"]["reference_recall"] = None
    assert not applicable(candidate, row, train, clusters)[0]


def test_interface_source_is_the_shared_action_input_not_refold_feedback():
    # A reference prediction can be distant from the backbone consumed by actions.
    # Choosing retrieval_input.structure would recreate the singleton-cluster bug.
    import protein_memory.memory.two_path_distillation as module
    assert hasattr(module, "action_input_receipt"), "Missing actual-action-input binding"
    receipt = dict(path="/prepared/complex.pdb", sha256="input-sha")
    panel = dict(original=dict(geometry=dict(structure_sha256="input-sha"),
                               retrieval_input=dict(structure=dict(path="/prediction.cif", sha256="prediction-sha"))),
                 actions={a: dict(receipts=[receipt]) for a in ("reference", *ACTIONS)})
    mapping = dict(pdb_path="/prepared/complex.pdb")
    assert module.action_input_receipt(panel, mapping) == receipt
    panel["actions"]["a9"]["receipts"] = [dict(path="/another.pdb", sha256="other")]
    with pytest.raises(ValueError, match="shared action input"):
        module.action_input_receipt(panel, mapping)


def test_text_skill_keeps_adverse_evidence_from_other_text_groups_in_its_interface():
    rows = [record(), record('t2'), record('t3')]
    p,d = responses()
    p['text_clusters'].append(dict(id='text2',interface_cluster_id='interface-01',
                                  trajectory_ids=['t3'],pattern='Adverse pattern',skills=[]))
    p['text_clusters'][0]['skills'][0]['counterexample_ids'] = ['t3:a1']
    assert validate_responses(p,d,rows,cluster_interfaces(rows))[0]['counterexample_ids'] == ['t3:a1']
    p['text_clusters'][0]['skills'][0]['evidence_ids'] = ['t3:a2']
    with pytest.raises(ValueError,match='Positive evidence'):
        validate_responses(p,d,rows,cluster_interfaces(rows))
    p['text_clusters'][0]['skills'][0]['evidence_ids'] = ['t1:a2']
    rows[2]['interface']['source_id'] = 'other_source'
    p['text_clusters'][1]['interface_cluster_id'] = 'interface-02'
    with pytest.raises(ValueError,match='Evidence outside'):
        validate_responses(p,d,rows,cluster_interfaces(rows))
