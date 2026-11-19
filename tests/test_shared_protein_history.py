import json
from types import SimpleNamespace

from protea.memory.protein_history import Links, corpus


def msg(n, text, title="Design shortlist"):
    return dict(id=str(n), content=json.dumps(dict(session=dict(title=title), message=dict(dia_id=str(n), text=text))))


def test_scoped_history_excludes_foreign_unknown_and_forgotten_sessions():
    jobs = {
        n: dict(request=dict(action="ingest", messages=[msg(n, t)]))
        for n, t in enumerate(["Project Delta", "Project Other", "No recorded project", "Project Delta"])
    }
    store = SimpleNamespace(
        commits=lambda: [dict(session_id=str(n), id=n) for n in jobs],
        _get=lambda _, n: jobs[n],
        _session_forgotten=lambda sid: sid == "3",
    )
    assert set(corpus(store, "delta")) == {"0"}


def test_alias_and_upload_order_select_distinct_candidates_without_matching_substrings():
    items = [
        (msg(n, t), t, {"title": "Cobalt shortlist"})
        for n, t in enumerate(
            ["A1, attached.", "A2, attached.", "A1 is now Lunar.", "Lunar is now Silver.", "A10, attached."]
        )
    ]
    cases = {
        "case": dict(
            session_id="upload",
            data=dict(
                protein=dict(
                    candidates=[
                        dict(
                            candidate_id="ref" + str(n),
                            source_message_id=str(n),
                            recorded_dialogue=[dict(text=items[n][1])],
                        )
                        for n in [4, 1, 0]
                    ]
                )
            ),
        )
    }
    links = Links({"upload": items}, cases, "Compare Silver and the second Cobalt upload")
    assert links.explicit == {("case", "ref0"): "name", ("case", "ref1"): "upload_order"}
    assert not Links({"upload": items}, cases, "Compare Silverware").explicit


def batch_store(*batches):
    return SimpleNamespace(
        commits=lambda: [dict(session_id="shared", id=i) for i in range(len(batches))],
        _get=lambda _, i: dict(request=dict(action="ingest", messages=batches[i])),
        _session_forgotten=lambda _: False,
    )


def test_mixed_projects_never_form_single_project_evidence():
    for mixed in (
        msg(2, "Project Alpha and Project Beta", "Project Alpha"),
        msg(2, "Update:\nProject Beta", "Project Alpha"),
        msg(2, "Project Alpha", "Project Alpha / Project Beta"),
        msg(2, "Project Beta"),
    ):
        store = batch_store([msg(1, "Project Alpha")], [mixed])
        assert corpus(store, "alpha") == {}
        assert corpus(store, "beta") == {}


def test_later_commits_supply_rename_and_measurement_without_replaying_upload():
    upload = msg(1, "A1, attached.", "Project Alpha")
    store = batch_store([upload], [upload, msg(2, "A1 is now Lunar.")], [msg(3, "Lunar assay result: 7.")])
    sessions = corpus(store, "alpha")
    assert [m["id"] for m, _, _ in sessions["shared"]] == ["1", "2", "3"]
    case = dict(
        session_id="shared",
        data=dict(
            protein=dict(
                candidates=[
                    dict(candidate_id="obj", source_message_id="1", recorded_dialogue=[dict(text="A1, attached.")])
                ]
            )
        ),
    )
    links = Links(sessions, {"case": case}, "Lunar assay result")
    assert links.explicit == {("case", "obj"): "name"}
    assert {m["id"] for m in links.evidence("case", ["obj"])} >= {"2", "3"}


def test_conflicting_replay_is_not_evidence():
    store = batch_store([msg(1, "Project Alpha")], [msg(1, "different observation", "Project Alpha")])
    assert corpus(store, "alpha") == {}
