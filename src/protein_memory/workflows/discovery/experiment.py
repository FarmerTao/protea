"""H34 phase controller and evaluator. Scientific outputs stay under server /data.

The private panel bank owns full tables. Learners receive only original queries,
committed probe feedback, then explicitly revealed training panels. Policies
receive one committed action result at a time; summaries run after episodes.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.discovery"


import argparse
import copy
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

from .common import append, digest, exclusive, read, sha, utcnow, verify_sources, Journal, audit_journal
from ..protein.infrastructure import native
from ..protein.features import runtime_index
from .learning import learn_study, snapshot_advice
from .replay import ARMS, run_episode, evaluate_episode, baseline_curves, mean, observation, finite
from protein_memory.memory.falsifiable import validate_query
from protein_memory.storage.cards import EvidenceCardStore
from ..protein.storage_pipeline import H34StoragePipeline
from ..protein.structure_3di import ThreeDiExtractor
from .scheduler import run_phase, verify_learning


COHORT = {"PDL1": "seen_target", "HER2": "seen_target", "IL7RA": "seen_target",
          "EGFR": "homologous_new_target", "TNF": "distant_new_target"}
FACT_CONTROL="card_store_exact_fact_control"
NO_ADVICE=dict(decision="abstain",predictions={},ranked_actions=[],reasons=["exact_fact_control_no_learned_advice"])


class IncompleteStudyError(RuntimeError):
    def __init__(self, report):
        self.report=report
        super().__init__(report['reason'])


def incomplete_study(root, config, phase, identity, receipt, reason):
    report=dict(schema="protein-memory-incomplete-study-v2",status="incomplete",native_phase=phase,
        input_id=identity,source_panel=copy.deepcopy(receipt),reason=reason,
        config_sha256=digest(config),replacement_inputs=[],refilled_actions=[],rerun_requested=False,
        downstream_learning_and_evaluation_stopped=True,recorded_at=utcnow())
    exclusive(Path(root)/"reports"/"INCOMPLETE_STUDY.json",report)
    return report


class ExactFactCardControl:
    """Lossless persisted facts only; no coordinate recall or learned advice."""
    def __init__(self, root):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
        self.store=EvidenceCardStore(self.root/'cards.sqlite',scope='protein-memory-exact-fact-control-v1',
                                    trusted_producers={'protein-memory-exact-fact-control':'v1'})
        self.events=[]

    def roundtrip(self, payload, *, kind):
        if kind=='query':
            payload=validate_query(payload)
            measurements={'reference_utility':dict(pointer='/payload/condition/reference_utility',tier='scored',unit='1')}
            expected=payload['condition']['reference_utility']
        elif kind=='observation':
            payload=observation(payload,action=payload['action_id'],group=payload['group'],context_id=payload['context_id'])
            measurements={'utility':dict(pointer='/payload/utility',tier=payload['tier'],unit='1')}
            expected=payload['utility']
        else:raise ValueError('Unknown exact-fact control payload kind')
        document=dict(kind=kind,payload=copy.deepcopy(payload),exact_payload=native.canonical(payload))
        identity=digest(document);path=self.root/'receipts'/(identity+'.json')
        if path.exists():
            if read(path)!=document:raise ValueError('Exact-fact control source changed')
        else:exclusive(path,document)
        card=self.store.ingest_receipt(path,expected_sha256=sha(path),producer='protein-memory-exact-fact-control',
            object_id=kind+':'+digest(payload),context=dict(context_id=payload['context_id'],kind=kind),
            group_id=payload['group'],measurement_fields=measurements,text_fields={'exact_payload':'/exact_payload'},
            l0=dict(control=FACT_CONTROL,kind=kind,lossy_geometry_used=False))
        saved=self.store.get(card['id'])
        for asset in saved['l2']:self.store.read_asset(asset)
        text=[item for item in saved['text'] if item['label']=='exact_payload' and item['kind']=='observed']
        if len(text)!=1:raise ValueError('Exact-fact card payload missing or ambiguous')
        recovered=json.loads(text[0]['text'])
        facts=saved['measurements']
        if (recovered!=payload or len(facts)!=1 or facts[0]['value']!=expected or
                facts[0]['status']!=('missing' if expected is None else 'measured')):
            raise ValueError('Exact-fact card roundtrip changed observed facts')
        self.events.append(dict(kind=kind,card_id=card['id'],payload_sha256=digest(payload),
                                source_receipt=native.ref(path),status='identical'))
        return recovered

    def summary(self):
        with sqlite3.connect('file:'+str(self.store.path)+'?mode=ro',uri=True) as db:
            cards,card_bytes=db.execute('SELECT count(*),COALESCE(sum(length(CAST(payload AS BLOB))),0) FROM evidence_cards').fetchone()
            assets=[json.loads(row[0]) for row in db.execute('SELECT payload FROM card_assets')]
        assets_bytes=sum(asset['size'] for asset in assets)
        receipt_bytes=sum(path.stat().st_size for path in (self.root/'receipts').glob('*.json'))
        sqlite_bytes=Path(self.store.path).stat().st_size
        return dict(label=FACT_CONTROL,card_count=cards,roundtrip_count=len(self.events),
            serialized_card_json_bytes=card_bytes,sqlite_file_bytes=sqlite_bytes,l1_bytes=0,l2_asset_bytes=assets_bytes,
            source_receipt_file_bytes=receipt_bytes,physical_bytes=sqlite_bytes+assets_bytes+receipt_bytes,
            geometry_recall_claim=False,learned_advice_used=False,
            accounting='physical bytes include SQLite, deduplicated L2 exact-fact assets and their source receipt files; exclude episode journals and shared native assets; serialized card JSON is inside SQLite, not additional bytes')


def assert_base_equivalence(base, control):
    for key in ('query_sha256','feedback','logical_calls','reference_utility'):
        if base[key]!=control[key]:raise ValueError('Base policy identity changed: '+key)
    if len(base['decisions'])!=len(control['decisions']):raise ValueError('Base policy identity changed: decision count')
    for before,after in zip(base['decisions'],control['decisions']):
        for key in ('step','action_id','predicted_utility','scores','predictions','novelty_bonus'):
            if before[key]!=after[key]:raise ValueError('Base policy identity changed: '+key)
    if control['exposure_count'] or any(a['decision']!='abstain' for a in control['advice'].values()):
        raise ValueError('Base policy identity control exposed learned advice')
    return dict(status='identical',steps=len(control['decisions']),observed_facts_identical=True,
                query_identical=True,actions_scores_predictions_novelty_identical=True,geometry_recall_claim=False)


def configuration(path):
    value = read(path)
    root = Path(value["root"])
    if value.get("schema") not in ("protein-memory-experiment-v3", "h34-experiment-v2") or not str(root).startswith("/data/"):
        raise ValueError("Registered H34 server-only experiment required")
    verify_sources(value["sources"])
    for key in ("native_registration", "scheduler", "features", "storage"):
        native.verify(value[key])
    reg = read(value["native_registration"]["path"])
    if reg["inputs"] != native.study_inputs() or reg["limits"] != native.STUDY_LIMITS:
        raise ValueError("Prospective revised schedule differs")
    if reg["root"] != str(root):
        raise ValueError("Experiment root mismatch")
    return value, reg


class PanelBank:
    def __init__(self, config, registration):
        self.root, self.config, self.reg = Path(config["root"]), config, registration
        self.index = runtime_index(read(config["features"]["path"]))
        storage = read(config["storage"]["path"])
        self.storage = H34StoragePipeline(storage["root"],
            native_registration_receipt=config["native_registration"], foldcomp=storage["foldcomp"],
            three_di_extractor=ThreeDiExtractor(Path(storage["root"]) / "3di", foldseek=storage["foldseek"]))
        self.panels, self.queries, self.summaries = {}, {}, {}

    def load_phase(self, phase):
        result = read(self.root / "scheduler" / phase / "phase-result.json")
        if result["status"] != "complete" or not result["all_resources_released"]:
            raise ValueError("Native phase incomplete or resources remain owned")
        expected = {s["id"]: s for s in self.reg["inputs"] if s["split"] == phase}
        rows = result["completed_inputs"]
        if len(rows) != len(expected) or {r["input_id"] for r in rows} != set(expected):
            raise ValueError("Scheduler panel inventory differs")
        for row in rows:
            identity, receipt = row["input_id"], row["panel"]
            raw = read(native.verify(receipt))
            if raw["input"] != expected[identity]:
                raise ValueError("Native panel input changed")
            if raw["status"] != "complete" or not raw.get("original"):
                raise IncompleteStudyError(incomplete_study(self.root,self.config,phase,identity,receipt,'missing_or_unusable_original'))
            reference=raw.get('actions',{}).get('reference',{})
            if reference.get('status')!='completed' or not finite(reference.get('utility')) or not 0<=reference['utility']<=1:
                raise IncompleteStudyError(incomplete_study(self.root,self.config,phase,identity,receipt,'missing_measured_reference_utility'))
            native.verify_saved(raw)
            prepared = self.index.prepare_panel(raw, support_receipt=receipt)
            query = self.index.prepare_query(native.preaction_query(raw))
            ingestion = self.storage.ingest_panel(raw, receipt["path"], prepared,
                                                 expected_panel_sha256=receipt["sha256"])
            prepared["observations"] = copy.deepcopy(ingestion["observations"])
            self.panels[identity], self.queries[identity] = prepared, query
            self.summaries[identity] = self.storage.summary(ingestion)

    def query(self, identity):
        return copy.deepcopy(self.queries[identity])

    def reveal(self, identity):
        if self.panels[identity]["input"]["split"] != "training":
            raise ValueError("Final panel cannot be revealed to learning")
        return copy.deepcopy(self.panels[identity])

    def observe(self, identity, action):
        if action not in native.ACTIONS:
            raise ValueError("Unknown action lookup")
        return copy.deepcopy(self.panels[identity]["observations"][action])


def train(config, reg, bank):
    root = Path(config["root"])
    exclusive(root / "learning-claim.json", dict(started_at=utcnow(), config_sha256=digest(config)))
    plans = {f"lineage-{lineage}": [[s["id"] for s in reg["inputs"] if s["split"] == "training"
             and s["lineage"] == lineage and s["round"] == r] for r in range(1, 6)] for lineage in (0, 1)}
    committed = defaultdict(list)

    def commit(event):
        if event.get("event_id") != native_digest({k: v for k, v in event.items() if k != "event_id"}):
            raise ValueError("Learning event hash mismatch")
        append(root / "learning" / (event["lineage_id"] + ".jsonl"), event)
        if event["event"] == "probe_plan_committed":
            committed[event["input_id"]].append(copy.deepcopy(event))
        if event["event"] == "round_snapshot_frozen":
            exclusive(root / "learning" / event["lineage_id"] / (f"round-{event['round_id']}.json"), event["snapshot"])
        return event["event_id"]

    def measure(identity, action):
        plans_for_input = committed[identity]
        if not plans_for_input:
            raise ValueError("Probe feedback requested without durable plan")
        # plan_probe stores its two actions under `actions`; schema changes fail closed.
        if not any(action in event["plan"]["actions"] for event in plans_for_input):
            raise ValueError("Probe action differs from durable plan")
        return bank.observe(identity, action)

    result = learn_study(plans, native.ACTIONS, open_query=bank.query, measure=measure,
                         reveal_panel=bank.reveal,
                         contextualize=lambda rows, excluded: bank.index.contextualize(rows, excluded, strict_family=False),
                         commit=commit)
    exclusive(root / "FROZEN_LEARNING.json", result)
    receipt = native.ref(root / "FROZEN_LEARNING.json")
    verify_learning(root, receipt)
    exclusive(root / "FROZEN_LEARNING_RECEIPT.json", receipt)
    return result


def native_digest(value):
    # Learning hashes use ensure_ascii=True; keep this contract explicit.
    import hashlib
    import json
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def local_estimates(panels, retrieval):
    """Retrieval-only ablation: equal means of context-component action gains."""
    selected = set(retrieval.get("selected_ids", []))
    components = {n["group_id"]: n["support_component_id"] for n in retrieval["neighbors"]
                  if n.get("evidence_id") in selected and n.get("raw_gate_pass") is True
                  and n.get("action_support_eligible") is True}
    if retrieval["decision"] != "use":
        return dict(decision="abstain", predictions={}, ranked_actions=[], reasons=["retrieval_abstained"])
    values = defaultdict(lambda: defaultdict(list))
    for panel in panels:
        if panel["group"] not in components:
            continue
        original = panel["observations"]["reference"]["utility"]
        for action in native.ACTIONS:
            y = panel["observations"][action]["utility"]
            if y is not None and original is not None:
                values[action][components[panel["group"]]].append(y - original)
    predictions = {a: mean([mean(v) for v in by_component.values()])
                   for a, by_component in values.items() if len(by_component) >= 2}
    if set(predictions) != set(native.ACTIONS):
        return dict(decision="abstain", predictions={}, ranked_actions=[], reasons=["incomplete_independent_local_estimates"])
    return dict(decision="use", predictions=predictions, ranked_actions=sorted(predictions, key=lambda a: (-predictions[a], a)),
                reasons=[], estimator="equal component means, no skill learning")


def evaluate(config, reg, bank, learning):
    root = Path(config["root"])
    training = [p for p in bank.panels.values() if p["input"]["split"] == "training"]
    current = {p["group"]: p for p in training}
    for result in learning["lineages"].values():
        for snapshot in result["snapshots"]:
            if any(group not in current or native_digest(current[group]) != expected
                   for group, expected in snapshot["source_panel_hashes"].items()):
                raise ValueError("Training panel differs from the frozen learning corpus")
    exclusive(root / "evaluation-claim.json", dict(started_at=utcnow(), learning=native.ref(root / "FROZEN_LEARNING.json")))
    final = [s for s in reg["inputs"] if s["split"] == "heldout"]
    train_groups, train_contexts = {p["group"] for p in training}, {p["context_id"] for p in training}
    if any(bank.query(s["id"])["group"] in train_groups or bank.query(s["id"])["context_id"] in train_contexts for s in final):
        raise ValueError("Final evaluation reuses training acquisition or original artifact")
    rows, baselines, retrievals = [], {}, []
    exact_facts=ExactFactCardControl(root/'evaluation'/FACT_CONTROL)
    for lineage, lineage_result in sorted(learning["lineages"].items()):
        for snapshot in lineage_result["snapshots"]:
            panels = [p for p in training if p["group"] in set(snapshot["training_groups"])]
            if {p["group"] for p in panels} != set(snapshot["training_groups"]):
                raise ValueError("Frozen training panels unavailable")
            for scope in ("within_parent", "strict_family"):
                _, retrieve = bank.index.contextualize(panels, [], strict_family=scope == "strict_family")
                for spec in final:
                    identity, query = spec["id"], bank.query(spec["id"])
                    retrieval, discovery = retrieve(query, mode="exploit"), retrieve(query, mode="explore")
                    advice = snapshot_advice(snapshot, query, retrieval, discovery_retrieval=discovery)
                    tag = dict(lineage=lineage, round=snapshot["round_id"], scope=scope,
                               input_id=identity, target=spec["target"], cohort=COHORT[spec["target"]])
                    retrievals.append(dict(tag, exploit=retrieval, explore=discovery))
                    variants = [(arm, arm, advice) for arm in ARMS]
                    variants.append(("retrieval_only", "p", dict(p=local_estimates(panels, retrieval), d=advice["d"])))
                    variants.append((FACT_CONTROL,"base",dict(p=copy.deepcopy(NO_ADVICE),d=copy.deepcopy(NO_ADVICE))))
                    base_record=None
                    for label, arm, priors in variants:
                        folder = root / "evaluation" / lineage / f"round-{snapshot['round_id']}" / scope / identity / label
                        journal = Journal(folder / "events.jsonl")
                        committed = {}
                        control_start=len(exact_facts.events)
                        actor_query=exact_facts.roundtrip(query,kind='query') if label==FACT_CONTROL else query

                        def commit(event):
                            event_id = journal(event)
                            if event["event"] == "decision":
                                committed[event_id] = (event["action_id"], event["step"])
                            return event_id

                        def measure(action, step, event_id):
                            if committed.get(event_id) != (action, step):
                                raise ValueError("Episode feedback lacks exact durable decision")
                            observed=bank.observe(identity, action)
                            return exact_facts.roundtrip(observed,kind='observation') if label==FACT_CONTROL else observed

                        episode = run_episode(actor_query, native.ACTIONS, priors, arm, measure, commit, steps=8)
                        # Full table only enters post-episode evaluation.
                        table = bank.panels[identity]["observations"]
                        scores = evaluate_episode(episode, table)
                        baseline = baseline_curves(table, native.ACTIONS)
                        baselines[identity] = dict(input=spec, values=baseline)
                        record = dict(tag, arm=label, episode=episode, scores=scores)
                        if label=='base':base_record=record
                        if label==FACT_CONTROL:
                            identity_check=assert_base_equivalence(base_record['episode'],episode)
                            if scores['curve']!=base_record['scores']['curve']:
                                raise ValueError('Base policy identity changed: evaluated curve')
                            record['exact_fact_control']=dict(label=FACT_CONTROL,identity_check=identity_check,
                                roundtrips=copy.deepcopy(exact_facts.events[control_start:]),
                                learned_advice_used=False,lossy_geometry_recall_tested=False)
                        exclusive(folder / "result.json", record)
                        audit_journal(folder / "events.jsonl")
                        rows.append(record)
    value = dict(schema="protein-memory-evaluation-v3",status="complete",rows=rows, baselines=baselines, retrievals=retrievals,
                 storage=bank.summaries, completed_at=utcnow(), native_limits=reg["limits"],
                 exact_fact_control_storage=exact_facts.summary(),
                 primary_metric="nine_action_oracle_minus_best_selected_action_reference_excluded",primary_budgets=[1,2],
                 secondary_metric="retained_incumbent_regret_including_original",
                 final_input_count=10, lineage_count=2, rounds=5, steps=8, provider_calls=0,
                 inference="descriptive computational proxy; repeated checkpoints share final inputs",
                 external_benchmarks={"BioDesignBench": "not_run_dataset_unavailable",
                                      "EvoAgentBench": "not_run_no_validated_general_agent_adapter"},
                 unavailable_baselines={'legacy_text_memory':dict(status='unavailable_not_run',
                    reason='no_validated_frozen_legacy_text_adapter',performance=None)})
    value["summary"] = summarize(rows)
    exclusive(root / "reports" / "EVALUATION.json", value)
    return value


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        for item in row["scores"]["curve"]:
            groups[(row["scope"], row["lineage"], row["round"], row["arm"], row["cohort"], item["step"])].append((row, item))
    result = []
    for (scope, lineage, round_id, arm, cohort, step), pairs in sorted(groups.items()):
        regrets = [p[1]["regret"] for p in pairs if p[1]["regret"] is not None]
        selected=[p[1]['best_selected_utility'] for p in pairs if p[1]['best_selected_utility'] is not None]
        retained_regrets=[p[1]['retained_incumbent_regret'] for p in pairs if p[1]['retained_incumbent_regret'] is not None]
        result.append(dict(scope=scope, lineage=lineage, round=round_id, arm=arm, cohort=cohort, step=step,
            inputs=len(pairs), mean_retained_utility=mean([p[1]["retained_utility"] for p in pairs]),
            primary_endpoint=step in {1,2},mean_best_selected_utility=mean(selected),best_selected_available=len(selected),
            selected_prefix_complete_inputs=sum(p[1]['selected_prefix_complete'] for p in pairs),
            oracle_complete_inputs=sum(p[0]['scores']['oracle_complete'] for p in pairs),
            mean_regret=mean(regrets), regret_available=len(regrets),
            mean_retained_incumbent_regret=mean(retained_regrets),retained_incumbent_regret_available=len(retained_regrets),
            mean_gain=mean([p[1]['best_selected_utility']-p[0]['episode']['reference_utility'] for p in pairs if p[1]['best_selected_utility'] is not None]),
            mean_retained_incumbent_gain=mean([p[1]["retained_utility"] - p[0]["episode"]["reference_utility"] for p in pairs]),
            exposed_episodes=sum(p[0]["episode"]["exposure_count"] > 0 for p in pairs),
            mean_step_prediction_error=mean([p[1]["squared_prediction_error"] for p in pairs
                                           if p[1]["squared_prediction_error"] is not None])))
    return result


def run(config_path, phase):
    config, reg = configuration(config_path)
    root = Path(config["root"])
    incomplete_path=root/'reports'/'INCOMPLETE_STUDY.json'
    if incomplete_path.exists():
        previous=read(incomplete_path)
        if previous['config_sha256']!=digest(config):raise ValueError('Incomplete study belongs to a different registration')
        return previous
    if phase in {"acquire-training", "acquire-heldout"}:
        native_phase = phase.removeprefix("acquire-")
        receipt = native.ref(root / "FROZEN_LEARNING.json") if native_phase == "heldout" else None
        result = run_phase(read(config["scheduler"]["path"]), native_phase, receipt)
        for row in result.get('completed_inputs',[]):
            if row.get('native_status')=='original_unavailable':
                return incomplete_study(root,config,native_phase,row['input_id'],row['panel'],'missing_or_unusable_original')
        if result["status"] != "complete":
            raise RuntimeError("Native phase ended: " + result["status"])
        return result
    bank = PanelBank(config, reg)
    try:
        bank.load_phase("training")
        if phase == "learn":
            return train(config, reg, bank)
        learning = verify_learning(root, native.ref(root / "FROZEN_LEARNING.json"))
        bank.load_phase("heldout")
        return evaluate(config, reg, bank, learning)
    except IncompleteStudyError as exc:
        return exc.report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("phase", choices=("acquire-training", "learn", "acquire-heldout", "evaluate"))
    args = parser.parse_args()
    result = run(args.config, args.phase)
    status='incomplete' if result.get('status')=='incomplete' else 'complete'
    print(native.canonical(dict(phase=args.phase, status=status, schema=result.get("schema"))))
    if status!='complete':raise SystemExit(2)
