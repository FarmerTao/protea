"""Five-round, receipt-bound learning over evaluator-owned sealed action panels.

The driver does not own native execution or see a full new panel before its
prior-round probe commitments. See LEARNING_ASSUMPTIONS.md for callback duties.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.discovery"


import copy
import hashlib
import json

from protein_memory.memory import falsifiable as skills


SCOPE = "human-antibody-panel-v1"
PROTOCOL = "H34-v1"
ROUNDS = 5
INPUTS_PER_ROUND = 3
QUERY_KEYS = {"group", "context_id", "scope", "protocol", "condition"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


class _Events:
    def __init__(self, lineage_id, commit):
        self.lineage_id = lineage_id
        self.commit = commit
        self.ordinal = 0
        self.previous = None

    def append(self, event, round_id, **payload):
        value = dict(schema="protein-memory-learning-event-v2", event=event, lineage_id=self.lineage_id,
                     round_id=round_id, ordinal=self.ordinal + 1, previous_event_id=self.previous,
                     **copy.deepcopy(payload))
        value["event_id"] = digest(value)
        # Failure aborts the driver. The state and selected feedback are not
        # advanced unless the caller acknowledges persistence by returning.
        persisted_id = self.commit(copy.deepcopy(value))
        if persisted_id is not None:
            if not isinstance(persisted_id, str) or len(persisted_id) != 64:
                raise ValueError("Durable event callback returned an invalid receipt ID")
            value["event_id"] = persisted_id
        self.ordinal += 1
        self.previous = value["event_id"]
        return value


def _plan(round_inputs, catalog):
    if not isinstance(round_inputs, list) or len(round_inputs) != ROUNDS:
        raise ValueError("H34 requires exactly five registered learning rounds")
    if any(not isinstance(r, list) or len(r) != INPUTS_PER_ROUND for r in round_inputs):
        raise ValueError("H34 requires exactly three registered inputs per round")
    inputs = [identity for r in round_inputs for identity in r]
    if any(not isinstance(i, str) or not i for i in inputs) or len(set(inputs)) != len(inputs):
        raise ValueError("Registered input identities must be distinct")
    if set(catalog) != {f"a{i}" for i in range(1, 10)}:
        raise ValueError("H34 requires the nine-action panel")
    skills._catalog(catalog)
    return inputs


def _query(value):
    query = skills.validate_query(value)
    if (query["scope"], query["protocol"]) != (SCOPE, PROTOCOL) or query["id"] != query["group"]:
        raise ValueError("H34 requires canonical group identity and frozen scope/protocol")
    return query


def _core_panel(raw):
    keys = {*QUERY_KEYS, "observations"}
    if not isinstance(raw, dict) or not keys <= set(raw):
        raise ValueError("Acquired panel lacks measured observations")
    if "hierarchy" in raw:
        skills._hierarchy(raw["hierarchy"])
    return {k: copy.deepcopy(raw[k]) for k in keys | ({"homology_group", "hierarchy"} & set(raw))}


def _snapshot(value):
    if value.get("snapshot_sha256") != digest({k: v for k, v in value.items() if k != "snapshot_sha256"}):
        raise ValueError("Learning snapshot changed after freeze")


def learn_lineage(lineage_id, round_inputs, catalog, *, open_query, measure, reveal_panel,
                  contextualize, commit, min_support=2, cluster_similarity=.5,
                  candidate_limit=4, max_probes_per_round=2, forbidden_groups=(),
                  forbidden_contexts=()):
    """Learn one frozen lineage without final-evaluation feedback.

    Callbacks:
      open_query(input_id) -> exact original query, id == group
      measure(input_id, action) -> observed evaluator receipt
      reveal_panel(input_id) -> complete source panel (reference + nine actions)
      contextualize(raw_panels, excluded_groups) -> (strict skill panels,
          retrieve(query, mode='exploit'|'explore'))
      commit(event) -> persist or raise; called before corresponding lookup
    """
    registered = _plan(round_inputs, catalog)
    if not isinstance(lineage_id, str) or not lineage_id:
        raise ValueError("Lineage identity required")
    if type(max_probes_per_round) is not int or not 0 <= max_probes_per_round <= 2:
        raise ValueError("At most two independent new probe groups per round")
    if type(candidate_limit) is not int or candidate_limit < 1:
        raise ValueError("Positive frozen candidate cap required")
    events = _Events(lineage_id, commit)
    events.append("lineage_registered", 0, input_ids=registered, catalog_sha256=digest(catalog),
                  min_support=min_support, cluster_similarity=cluster_similarity,
                  candidate_limit=candidate_limit, max_probes_per_round=max_probes_per_round,
                  interpretation="sealed-panel prospective probe replay; no extra native measurement")
    raw_sources, methods, histories, snapshots = [], {}, {}, []
    seen_groups, seen_contexts = set(forbidden_groups), set(forbidden_contexts)

    def build(raw, excluded, round_id):
        prepared, retrieve = contextualize(copy.deepcopy(raw), list(excluded))
        if {p["group"] for p in prepared} != {p["group"] for p in raw}:
            raise ValueError("Contextualizer changed the training partition")
        if set(excluded) & {p["group"] for p in prepared}:
            raise ValueError("Excluded group entered rebuilt memory")
        for before, after in ((r, next(p for p in prepared if p["group"] == r["group"])) for r in raw):
            original, rebuilt = _core_panel(before), _core_panel(after)
            if "hierarchy" in original or "hierarchy" in rebuilt:
                first = skills._hierarchy(original.pop("hierarchy", None))
                second = skills._hierarchy(rebuilt.pop("hierarchy", None))
                if any(first[k] != second[k] for k in ("parent_id", "antigen_family")):
                    raise ValueError("Contextualizer changed immutable source hierarchy facts")
                # Cluster labels and support scope belong to this refitted
                # analysis; the prepared panel is bound to its exact receipt.
                if second != skills._hierarchy(after.get("retrieval", {}).get("query_hierarchy")):
                    raise ValueError("Contextualizer hierarchy lacks a matching retrieval receipt")
            if original != rebuilt:
                raise ValueError("Contextualizer changed source observations or pre-action facts")
        bundle = skills.consolidate(prepared, catalog, min_support=min_support,
                                    cluster_similarity=cluster_similarity, lineage_id=lineage_id,
                                    version=round_id, round_id=round_id)
        return prepared, bundle, retrieve

    for round_id, identities in enumerate(round_inputs, 1):
        queries = {identity: _query(open_query(identity)) for identity in identities}
        groups = [q["group"] for q in queries.values()]
        contexts = [q["context_id"] for q in queries.values()]
        if (len(set(groups)) != INPUTS_PER_ROUND or set(groups) & seen_groups
                or len(set(contexts)) != INPUTS_PER_ROUND or set(contexts) & seen_contexts):
            raise ValueError("Learning input group or original artifact was reused")
        events.append("round_started", round_id, queries=queries,
                      prior_training_groups=sorted(p["group"] for p in raw_sources))
        probe_plans, probe_results = [], []
        if methods and max_probes_per_round:
            _, _, retrieve_prior = build(raw_sources, [], round_id - 1)
            used_methods = set()
            for identity, query in queries.items():
                if len(probe_plans) >= max_probes_per_round:
                    break
                eligible = [h for h in methods.values() if not histories[h["id"]]
                            or histories[h["id"]][-1]["status"] != "downgraded"]
                if not eligible:
                    break
                # Probe allocation is determined before current outcomes: prefer
                # distinct unprobed programs, then more recent frozen sources.
                eligible.sort(key=lambda h: (h["id"] in used_methods, len(histories[h["id"]]), -h["round_id"], h["id"]))
                method = eligible[0]
                retrieval = retrieve_prior(copy.deepcopy(query), mode="explore")
                if retrieval["decision"] != "use":
                    events.append("probe_abstained", round_id, input_id=identity, query=query,
                                  retrieval=retrieval, reason="unsupported_exploration_neighborhood")
                    continue
                try:
                    plan = skills.plan_probe(method, query, catalog, retrieval,
                                             history=histories[method['id']])
                except skills.ProbeContextOverlap as exc:
                    events.append("probe_abstained", round_id, input_id=identity, query=query,
                                  retrieval=retrieval, reason="probe_context_overlaps_training",
                                  detail=str(exc))
                    continue
                if plan["disagreement"] <= 1e-6:
                    events.append("probe_abstained", round_id, input_id=identity, query=query,
                                  retrieval=retrieval, reason="no_distinct_predictions_on_new_context")
                    continue
                registered_plan = dict(input_id=identity, method=copy.deepcopy(method), **plan)
                event = events.append("probe_plan_committed", round_id, input_id=identity,
                                      query=query, method=method, plan=plan, retrieval=retrieval)
                registered_plan["commit_event_id"] = event["event_id"]
                probe_plans.append(registered_plan)
                used_methods.add(method["id"])
        # Barrier: every pair/prediction for this round is immutable before the
        # first selected outcome is exposed, across all fresh inputs.
        events.append("probe_planning_barrier", round_id,
                      plan_hashes=[p["plan_sha256"] for p in probe_plans])
        for registered_plan in probe_plans:
            plan = {k: v for k, v in registered_plan.items() if k not in {"input_id", "method", "commit_event_id"}}
            identity, method = registered_plan["input_id"], registered_plan["method"]
            result = skills.evaluate_probe(plan, lambda action: measure(identity, action))
            events.append("probe_evaluated", round_id, input_id=identity, result=result,
                          commit_event_id=registered_plan["commit_event_id"])
            event = skills.lifecycle_event(method, histories[method["id"]], probe=result)
            events.append("skill_lifecycle_appended", round_id, lifecycle=event)
            histories[method["id"]].append(event)
            probe_results.append(result)

        for identity, query in queries.items():
            raw = reveal_panel(identity)
            core = _core_panel(raw)
            if {k: core[k] for k in QUERY_KEYS} != {k: query[k] for k in QUERY_KEYS}:
                raise ValueError("Revealed panel differs from the committed original query")
            if set(core["observations"]) != {"reference", *catalog}:
                raise ValueError("Full panel requires explicit measured/missing receipt for each action")
            for result in probe_results:
                if result["group"] != query["group"]:
                    continue
                for action, observed in result["receipts"].items():
                    if observed != core["observations"][action]:
                        raise ValueError("Panel observation differs from first immutable probe receipt")
            events.append("source_panel_revealed", round_id, input_id=identity, group=query["group"],
                          panel_sha256=digest(raw), evidence_ids=sorted(o["evidence_id"] for o in core["observations"].values()))
            raw_sources.append(copy.deepcopy(raw))
            seen_groups.add(query["group"])
            seen_contexts.add(query["context_id"])

        prepared, bundle, _ = build(raw_sources, [], round_id)
        source_by_group = {p["group"]: p for p in raw_sources}
        def rebuild(training, excluded):
            raw_training = [source_by_group[p["group"]] for p in training]
            _, rebuilt, retrieve = build(raw_training, excluded, round_id)
            return rebuilt, lambda q: retrieve(q, mode="exploit")
        replay = skills.crossvalidate(prepared, catalog, rebuild)
        p_gate = skills.practice_gate(replay)
        dreams = skills.dream_candidates(bundle, prepared, catalog, replay=replay, limit=candidate_limit)
        for method in dreams["candidates"]:
            if method["id"] in methods:
                raise ValueError("New-round discovery identity collides with frozen ancestry")
            methods[method["id"]] = copy.deepcopy(method)
            histories[method["id"]] = []
        snapshot = dict(schema="protein-memory-learning-snapshot-v2", status="frozen", lineage_id=lineage_id,
                        round_id=round_id, training_count=len(raw_sources), training_groups=sorted(source_by_group),
                        scope=SCOPE, protocol=PROTOCOL, catalog_sha256=digest(catalog), p_bundle=bundle,
                        crossvalidation=replay, p_gate=p_gate, new_dreams=dreams, d_methods=sorted(methods.values(), key=lambda m: m["id"]),
                        method_statuses={key: history[-1]["status"] if history else "candidate" for key, history in histories.items()},
                        lifecycle_histories=copy.deepcopy(histories), probe_plans=probe_plans, probe_results=probe_results,
                        source_panel_hashes={p["group"]: digest(p) for p in raw_sources},
                        evaluation_feedback_used=False, confirmation_claim=False)
        snapshot["snapshot_sha256"] = digest(snapshot)
        events.append("round_snapshot_frozen", round_id, snapshot=snapshot)
        snapshots.append(copy.deepcopy(snapshot))
    complete = dict(schema="protein-memory-lineage-learning-v2", status="learning_complete", lineage_id=lineage_id,
                    snapshots=snapshots, training_groups=sorted(p["group"] for p in raw_sources),
                    training_context_ids=sorted(p["context_id"] for p in raw_sources),
                    source_count=len(raw_sources), rounds_completed=len(snapshots), evaluation_feedback_used=False)
    events.append("lineage_complete", ROUNDS, source_count=len(raw_sources),
                  training_context_ids=complete["training_context_ids"],
                  final_snapshot_sha256=snapshots[-1]["snapshot_sha256"])
    complete["last_event_id"] = events.previous
    return complete


def learn_study(plans, catalog, **callbacks):
    if not isinstance(plans, dict) or len(plans) != 2:
        raise ValueError("H34 requires two independently accumulated lineages")
    identities = [identity for plan in plans.values() for identity in _plan(plan, catalog)]
    if len(set(identities)) != len(identities):
        raise ValueError("Input identities cross memory lineages")
    results, used, used_contexts = {}, set(), set()
    for name in sorted(plans):
        result = learn_lineage(name, plans[name], catalog, forbidden_groups=used,
                               forbidden_contexts=used_contexts, **callbacks)
        used.update(result["training_groups"])
        used_contexts.update(result["training_context_ids"])
        results[name] = result
    contexts = [context for result in results.values() for context in result["training_context_ids"]]
    if len(contexts) != len(identities) or len(set(contexts)) != len(contexts):
        raise ValueError("Completed input contexts cross memory lineages or are missing")
    return dict(schema="protein-memory-two-lineage-learning-v2", lineages=results, evaluation_ready=True,
                rounds=ROUNDS, evaluation_feedback_used=False,
                snapshots_sha256={key: [s["snapshot_sha256"] for s in value["snapshots"]] for key, value in results.items()})


def snapshot_advice(snapshot, query, retrieval, *, discovery_retrieval=None,
                    available_actions=None, include_candidates=False):
    """Return programmatic priors; caller owns the common feedback policy.

    Primary D includes only probe-supported/confirmed methods. Candidate-only
    advice requires the explicit secondary include_candidates switch.
    """
    _snapshot(snapshot)
    query = _query(query)
    allowed_groups = set(snapshot["training_groups"])
    if set(skills._retrieval(retrieval)) - allowed_groups:
        raise ValueError("Retrieval contains outcomes from outside this round snapshot")
    if discovery_retrieval is None:
        discovery_retrieval = retrieval
    if set(skills._retrieval(discovery_retrieval)) - allowed_groups:
        raise ValueError("Discovery retrieval contains a later or foreign learning source")
    catalog = snapshot["p_bundle"]["catalog"]
    p = skills.predict_practice(snapshot["p_bundle"], query, retrieval, development=True,
                                available_actions=available_actions)
    p["development_gate"] = copy.deepcopy(snapshot["p_gate"])
    p["candidate_secondary"] = include_candidates and not snapshot["p_gate"]["admitted"]
    if not snapshot["p_gate"]["admitted"] and not include_candidates:
        p.update(decision="abstain", predictions={}, uncertainty={}, ranked_actions=[], evidence_ids=[],
                 counterexample_ids=[], reasons=["procedural_replay_gate_not_passed", *snapshot["p_gate"]["reasons"]])
    eligible_status = {"probe_supported", "confirmed"} | ({"candidate"} if include_candidates else set())
    methods = [m for m in snapshot["d_methods"] if snapshot["method_statuses"][m["id"]] in eligible_status]
    methods.sort(key=lambda m: (-m["round_id"], m["id"]))
    predictions = []
    for method in methods[:2]:
        value = skills.predict_discovery(method, query, catalog, discovery_retrieval,
                                          development=True, available_actions=available_actions)
        value.update(method_id=method["id"], source_round=method["round_id"],
                     lifecycle_status=snapshot["method_statuses"][method["id"]])
        predictions.append(value)
    usable = [p for p in predictions if p["decision"] == "use"]
    actions = sorted(set.intersection(*(set(p["predictions"]) for p in usable))) if usable else []
    means = {a: sum(p["predictions"][a] for p in usable) / len(usable) for a in actions}
    d = dict(decision="use" if means else "abstain", predictions=means,
             competing_predictions={a: sum(p['competing_predictions'][a] for p in usable)/len(usable) for a in actions},
             uncertainty={a: dict(hypothesis_disagreement=sum(p['uncertainty'][a]['hypothesis_disagreement']
                                 for p in usable)/len(usable), calibrated_interval=None) for a in actions},
             ranked_actions=sorted(means, key=lambda a: (-means[a], a)),
             reasons=[] if means else ["no_eligible_supported_discovery_advice"],
             method_ids=[p["method_id"] for p in usable], combination="equal mean of at most two frozen method predictions",
             status="exploratory_probe_support", candidate_secondary=include_candidates,
             evidence_ids=sorted({e for p in usable for e in p["evidence_ids"]}),
             query_sha256=digest(query), snapshot_sha256=snapshot["snapshot_sha256"])
    return dict(p=p, d=d, d_methods=predictions)
