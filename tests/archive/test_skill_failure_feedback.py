from protein_memory.memory.skill_feedback import feedback_record, from_trees, review_due, summarize


def row(loss=2, parent_loss=1, skill="s", version="v", candidate="c"):
    edit = {"chain_id": "D", "position": 1, "from_aa": "A", "to_aa": "V"}
    return {
        "candidate_id": candidate,
        "parent_id": "p",
        "cycle": 2,
        "objective": loss,
        "metadata": {
            "parent_objective": parent_loss,
            "actual_sequence_changes": [edit],
            "learned_skill_execution": [
                {
                    "status": "mutation_match",
                    "skill_id": skill,
                    "skill_sha256": version,
                    "step": "edit",
                    "claimed_mutations": [edit],
                }
            ],
        },
    }


def test_version_loss_and_mixed_changes():
    r = row()
    e = feedback_record(r)[0]
    assert e["loss_delta"] == 1 and e["attribution"] == "single_skill_edit_match"
    r["metadata"]["actual_sequence_changes"].append({"position": 2})
    assert feedback_record(r)[0]["attribution"] == "mixed"
    r["objective"] = None
    assert feedback_record(r) == []


def test_checkpoints_do_not_double_count_and_versions_do_not_merge():
    def tree(name, version="v"):
        return {"id": name, "nodes": [{"id": "c", "action": {"skill_feedback": feedback_record(row(version=version))}}]}

    e = from_trees([tree("run@c001"), tree("run@c002")])
    assert len(e) == 1
    assert len(from_trees([tree("run@c001"), tree("run@c002", "v2")])) == 2


def test_review_threshold_and_watermark():
    e = from_trees(
        [
            {
                "id": "run",
                "nodes": [
                    {"id": str(i), "action": {"skill_feedback": feedback_record(row(candidate=str(i)))}}
                    for i in range(2)
                ],
            }
        ]
    )
    assert review_due(e, [])
    assert not review_due(e, [x["event_id"] for x in e])


def test_success_and_failure_preserved_same_parent_first():
    e = [feedback_record(row(loss=loss, candidate=str(i)))[0] for i, loss in enumerate([0.5, 2, 3])]
    for r in e:
        r["parent_sequence_sha256"] = "other"
    import hashlib

    e[0]["parent_sequence_sha256"] = hashlib.sha256(b"AAA").hexdigest()
    s = summarize(e, "AAA")[0]
    assert s["lower_loss"] == 1 and s["higher_loss"] == 2
    assert any(x["same_parent"] for x in s["examples"])
    assert {x["loss_delta"] < 0 for x in s["examples"]} == {True, False}
