"""Synthetic integration checks only; outputs use pytest temporary directories."""
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

from protein_memory.workflows.h34 import h34_experiment as experiment
from protein_memory.workflows.h34 import h34_native as native
from protein_memory.workflows.h34.h34_common import digest, exclusive, read
from test_h34_learning import SealedFixture


class BankFixture:
    def __init__(self):
        source = SealedFixture()
        self.panels, self.queries, self.summaries = {}, {}, {}
        specs = native.study_inputs()
        for i, spec in enumerate(specs, 1):
            identity = spec["id"]
            query = dict(id=identity, group=identity, context_id="ctx-" + identity,
                scope=native.SCOPE, protocol=native.PROTOCOL,
                condition=dict(reference_utility=.5, pre_pair_iptm=.3 if i % 2 else .9))
            observations = {}
            for action in ("reference", *native.ACTIONS):
                value = .5 if action == "reference" else .5 + (1 if i % 2 else -1) * .4 * native.ACTIONS[action]["strength"]
                observations[action] = dict(evidence_id=identity+":"+action, origin="evaluator", text_kind="observed",
                    tier="scored", status="measured", utility=value, receipt_sha256=digest([identity, action]),
                    group=identity, action_id=action, context_id=query["context_id"])
            self.queries[identity] = query
            self.panels[identity] = dict(input=spec, **{k: query[k] for k in query if k != "id"}, observations=observations)
        source.query = self.query
        self.index = SimpleNamespace(contextualize=lambda rows, excluded, strict_family=False:
            source.contextualize([{k: v for k, v in row.items() if k != "input"} for row in rows], excluded))
        self.query_calls, self.observation_calls, self.reveals = [], [], []

    def query(self, identity):
        self.query_calls.append(identity)
        return copy.deepcopy(self.queries[identity])

    def observe(self, identity, action):
        self.observation_calls.append((identity, action))
        return copy.deepcopy(self.panels[identity]["observations"][action])

    def reveal(self, identity):
        assert self.panels[identity]["input"]["split"] == "training"
        self.reveals.append(identity)
        return copy.deepcopy(self.panels[identity])


def test_driver_commits_training_and_all_checkpoints_before_final_episode_access(tmp_path):
    bank = BankFixture()
    reg = dict(inputs=native.study_inputs(), limits=native.STUDY_LIMITS)
    learning = experiment.train(dict(root=str(tmp_path)), reg, bank)
    assert len(bank.reveals) == 30
    assert all(x.startswith("train-") for x in bank.query_calls)
    assert all(x.startswith("train-") for x, _ in bank.observation_calls)
    assert all(len(v["snapshots"]) == 5 for v in learning["lineages"].values())
    result = experiment.evaluate(dict(root=str(tmp_path)), reg, bank, learning)
    assert len(result["rows"]) == 2 * 5 * 2 * 10 * 6
    assert all(row["episode"]["logical_calls"] == 8 for row in result["rows"])
    assert len({r["input_id"] for r in result["rows"]}) == 10
    assert result["provider_calls"] == 0
    controls=[row for row in result['rows'] if row['arm']==experiment.FACT_CONTROL]
    assert len(controls)==200 and all(row['exact_fact_control']['identity_check']['status']=='identical' for row in controls)
    assert all(len(row['exact_fact_control']['roundtrips'])==9 for row in controls)
    assert result['primary_budgets']==[1,2]
    assert result['unavailable_baselines']['legacy_text_memory']['performance'] is None
    assert result['exact_fact_control_storage']['geometry_recall_claim'] is False
    assert len(bank.reveals) == 30
    assert read(tmp_path / "FROZEN_LEARNING.json") == learning
    for lineage in learning["lineages"]:
        assert len(list((tmp_path / "learning" / lineage).glob("round-*.json"))) == 5
    with pytest.raises(FileExistsError):
        experiment.train(dict(root=str(tmp_path)), reg, bank)


def test_failed_training_event_write_stops_before_feedback(tmp_path, monkeypatch):
    bank = BankFixture()
    original = experiment.append
    def fail(path, event):
        if event["event"] == "probe_plan_committed":
            raise OSError("synthetic durable-write failure")
        original(path, event)
    monkeypatch.setattr(experiment, "append", fail)
    with pytest.raises(OSError):
        experiment.train(dict(root=str(tmp_path)), dict(inputs=native.study_inputs()), bank)
    assert bank.observation_calls == []
    assert not (tmp_path / "FROZEN_LEARNING.json").exists()


def test_local_estimates_do_not_inflate_duplicate_component_support():
    bank = BankFixture()
    panels = list(bank.panels.values())[:3]
    neighbors = [dict(evidence_id=p["group"], group_id=p["group"], support_component_id="same",
                      raw_gate_pass=True, action_support_eligible=True) for p in panels]
    receipt = dict(decision="use", selected_ids=[p["group"] for p in panels], neighbors=neighbors)
    assert experiment.local_estimates(panels, receipt)["decision"] == "abstain"
    for i, row in enumerate(neighbors):
        row["support_component_id"] = str(i)
    assert experiment.local_estimates(panels, receipt)["decision"] == "use"


def test_changed_training_corpus_is_rejected_before_any_final_feedback(tmp_path):
    bank = BankFixture()
    reg = dict(inputs=native.study_inputs(), limits=native.STUDY_LIMITS)
    learning = experiment.train(dict(root=str(tmp_path)), reg, bank)
    bank.panels["train-l0-r1-s0"]["observations"]["a1"]["utility"] = .123
    bank.observation_calls.clear()
    with pytest.raises(ValueError, match="frozen learning corpus"):
        experiment.evaluate(dict(root=str(tmp_path)), reg, bank, learning)
    assert bank.observation_calls == []
    assert not (tmp_path / "evaluation-claim.json").exists()


def test_real_card_roundtrip_preserves_base_actions_scores_and_missing_facts(tmp_path):
    import sqlite3
    from test_h34_replay import QUERY,CAT,EMPTY,table,observed,execute
    from protein_memory.workflows.h34.h34_replay import run_episode
    facts=table();facts['a1']=observed('a1',None)
    base,_,_=execute(data=facts)
    control=experiment.ExactFactCardControl(tmp_path/'card-control')
    query=control.roundtrip(QUERY,kind='query')
    recovered=run_episode(query,CAT,{'p':EMPTY,'d':EMPTY},'base',
        lambda action,step,event:control.roundtrip(facts[action],kind='observation'),lambda row:'event')
    check=experiment.assert_base_equivalence(base,recovered)
    assert check['status']=='identical' and check['steps']==8
    assert recovered['feedback'][0]['utility'] is None
    assert recovered['feedback']==base['feedback']
    assert len(control.events)==9
    with sqlite3.connect(control.store.path) as db:
        assert db.execute('SELECT count(*) FROM evidence_cards').fetchone()[0]==9
    summary=control.summary()
    assert summary['l1_bytes']==0 and summary['l2_asset_bytes']>0 and summary['sqlite_file_bytes']>0
    assert summary['geometry_recall_claim'] is False
    changed=copy.deepcopy(recovered);changed['decisions'][0]['scores']['a1']+=.01
    with pytest.raises(ValueError,match='Base policy identity'):experiment.assert_base_equivalence(base,changed)


def test_exact_fact_control_cannot_roundtrip_an_outcome_contaminated_query(tmp_path):
    from test_h34_replay import QUERY,table
    control=experiment.ExactFactCardControl(tmp_path/'card-control')
    with pytest.raises(ValueError):control.roundtrip(dict(QUERY,future_outcomes=table()),kind='query')


@pytest.mark.parametrize('missing',['original','reference'])
def test_missing_original_writes_incomplete_report_and_stops_before_learning(tmp_path,monkeypatch,missing):
    spec=native.study_inputs()[0]
    raw={'input':spec,'status':'original_unavailable' if missing=='original' else 'complete',
         'original':None if missing=='original' else {'preaction_at':'synthetic'},
         'actions':{'reference':{'status':'missing','utility':None}}}
    path=tmp_path/'synthetic-panel.json';exclusive(path,raw)
    phase=tmp_path/'scheduler'/'training'/'phase-result.json'
    exclusive(phase,{'status':'complete','all_resources_released':True,
                     'completed_inputs':[{'input_id':spec['id'],'panel':native.ref(path)}]})
    bank=object.__new__(experiment.PanelBank);bank.root=tmp_path;bank.reg={'inputs':[spec]}
    bank.config={'root':str(tmp_path)};bank.panels={};bank.queries={};bank.summaries={}
    bank.index=SimpleNamespace(prepare_panel=lambda *a,**k:pytest.fail('Missing original must never reach feature extraction'))
    monkeypatch.setattr(experiment,'configuration',lambda path:(bank.config,bank.reg))
    monkeypatch.setattr(experiment,'PanelBank',lambda config,reg:bank)
    report=experiment.run('synthetic-config','learn')
    assert report['status']=='incomplete' and report['replacement_inputs']==[]
    assert report['input_id']==spec['id'] and report['native_phase']=='training'
    assert read(tmp_path/'reports'/'INCOMPLETE_STUDY.json')==report
    assert not (tmp_path/'learning-claim.json').exists()
    assert not (tmp_path/'FROZEN_LEARNING.json').exists()


def test_summary_keeps_primary_secondary_and_missingness_denominators_separate():
    from test_h34_replay import CAT,observed,execute
    from protein_memory.workflows.h34.h34_replay import evaluate_episode
    values={a:observed(a,.05 if a=='a1' else .15) for a in CAT}|{'reference':observed('reference',.2)}
    episode,_,_=execute(data=values)
    missing=copy.deepcopy(values);missing['a1']=observed('a1',None)
    failed,_,_=execute(data=missing)
    rows=[dict(scope='within_parent',lineage='synthetic',round=1,arm='base',cohort='seen_target',
               episode=run,scores=evaluate_episode(run,data)) for run,data in ((episode,values),(failed,missing))]
    first=experiment.summarize(rows)[0]
    assert first['inputs']==2 and first['best_selected_available']==first['regret_available']==1
    assert first['oracle_complete_inputs']==first['selected_prefix_complete_inputs']==1
    assert first['mean_best_selected_utility']==.05 and first['mean_retained_utility']==.2
    assert first['mean_regret']==pytest.approx(.1) and first['mean_retained_incumbent_regret']==0
    assert first['mean_gain']==pytest.approx(-.15) and first['mean_retained_incumbent_gain']==0
    assert first['primary_endpoint'] is True
