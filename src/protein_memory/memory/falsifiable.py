"""Receipt-bound procedural skills and executable exploratory hypotheses.

No tool, model, network or evaluator is launched here. Orchestration owns the
trusted measurement callbacks and durable append; this module derives facts.
Predictions are gains against the measured reference, never affinity claims.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from collections import defaultdict

from . import discovery

QUERY_FIELDS = {"id", "group", "context_id", "scope", "protocol", "condition"}
TIERS = {"predicted", "scored", "assayed"}
RETRIEVAL_FEATURES = discovery.RETRIEVAL_FEATURES
HIERARCHY_FIELDS = {"parent_id", "antigen_family", "context_cluster_id", "support_scope"}


class ProbeContextOverlap(ValueError):
    """Expected probe abstention: its context is connected to training evidence."""


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False,
                                    separators=(",", ":")).encode()).hexdigest()


def _digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _verify_bundle(bundle):
    if bundle.get("snapshot_sha256") != _hash({k: v for k, v in bundle.items() if k != "snapshot_sha256"}):
        raise ValueError("Procedural snapshot changed after freeze")


def _mean(values):
    return sum(values) / len(values) if values else None


def _hierarchy(value):
    if (not isinstance(value, dict) or set(value) != HIERARCHY_FIELDS
            or any(not isinstance(value[k], str) or not value[k] for k in HIERARCHY_FIELDS)
            or value["support_scope"] not in {"within_parent", "strict_family"}):
        raise ValueError("Complete explicit evidence hierarchy required")
    return copy.deepcopy(value)


def _context_partition(receipt):
    """Return one receipt's dependence labels; labels have only local meaning."""
    hierarchy = _hierarchy(receipt.get("query_hierarchy"))
    clusters = receipt.get("context_clusters")
    if (not isinstance(clusters, dict) or clusters.get("schema") not in ("protein-memory-context-clusters-v2", "h34-context-clusters-v1")
            or clusters.get("parent_id") != hierarchy["parent_id"]
            or clusters.get("cluster_receipt_sha256") != _hash(
                {k: v for k, v in clusters.items() if k != "cluster_receipt_sha256"})):
        raise ValueError("Within-parent dependence receipt missing or changed")
    labels, groups = clusters.get("cluster_by_evidence"), clusters.get("group_by_evidence")
    if (not isinstance(labels, dict) or not isinstance(groups, dict) or set(labels) != set(groups)
            or any(not isinstance(x, str) or not x for x in [*labels, *labels.values(), *groups.values()])):
        raise ValueError("Context-cluster acquisition mapping is incomplete")
    anchor = "query:" + receipt["query_id"]
    if labels.get(anchor) != hierarchy["context_cluster_id"] or groups.get(anchor) != receipt["query_id"]:
        raise ValueError("Context-cluster receipt does not bind the query anchor")
    return labels, groups


def _dependence_record(query, retrieval):
    value = dict(group=query["group"], context_id=query["context_id"])
    if "query_hierarchy" in retrieval:
        value["query_hierarchy"] = _hierarchy(retrieval["query_hierarchy"])
        if value["query_hierarchy"]["support_scope"] == "within_parent":
            _context_partition(retrieval)
            value["context_clusters"] = copy.deepcopy(retrieval["context_clusters"])
    return value


def _probe_components(method, probes):
    """Compose receipt-local edges, including unprobed intermediate groups."""
    training = method.get("training_dependence")
    if training is not None and (not isinstance(training, list)
            or len(training) != len(method.get("training_groups", []))
            or {r.get("group") for r in training} != set(method.get("training_groups", []))):
        raise ValueError("Frozen D training dependence differs from training groups")
    entries = copy.deepcopy(training or [])
    legacy_probes = []
    for probe in probes:
        entry = probe.get("probe_dependence")
        if entry is None:
            if training is not None:
                raise ValueError("D probe lacks its retained context dependence")
            legacy_probes.append(probe["group"])
            continue
        if entry.get("group") != probe["group"]:
            raise ValueError("Probe dependence belongs to another acquisition")
        if any(r.get("group") != entry["group"] or r.get("context_id") != entry.get("context_id")
               for r in probe.get("receipts", {}).values()):
            raise ValueError("Probe dependence differs from observed receipt context")
        entries.append(entry)
    parent = {g: g for g in [*method.get("training_groups", []), *legacy_probes]}
    contexts, families, scopes = {}, {}, {"legacy"} if legacy_probes else set()

    def root(group):
        parent.setdefault(group, group)
        while parent[group] != group:
            parent[group] = parent[parent[group]]
            group = parent[group]
        return group

    def join(first, second):
        left, right = sorted((root(first), root(second)))
        parent[right] = left

    for entry in entries:
        if (not isinstance(entry, dict) or set(entry) - {"group", "context_id", "query_hierarchy", "context_clusters"}
                or any(not isinstance(entry.get(k), str) or not entry[k] for k in ("group", "context_id"))):
            raise ValueError("Complete D context dependence required")
        group = entry["group"]
        root(group)
        if entry["context_id"] in contexts:
            join(group, contexts[entry["context_id"]])
        contexts[entry["context_id"]] = group
        hierarchy = _hierarchy(entry["query_hierarchy"]) if "query_hierarchy" in entry else None
        scope = hierarchy["support_scope"] if hierarchy else "legacy"
        scopes.add(scope)
        if scope == "within_parent":
            labels, groups = _context_partition(dict(entry, query_id=group))
            local = {}
            for evidence, label in labels.items():
                member = groups[evidence]
                root(member)
                if label in local:
                    join(member, local[label])
                local[label] = member
        elif "context_clusters" in entry:
            raise ValueError("Context partition outside within-parent D scope")
        elif scope == "strict_family":
            family = hierarchy["antigen_family"]
            if family in families:
                join(group, families[family])
            families[family] = group
    if len(scopes) > 1:
        raise ValueError("Mixed D dependence scopes")
    return {group: root(group) for group in parent}


def _fresh_probe_context(method, group, components):
    if components[group] in {components[g] for g in method.get("training_groups", [])}:
        raise ProbeContextOverlap("Probe context is connected to method training evidence")


def _lifecycle_history(method, history, counterexample_threshold=None):
    previous, status, probes = None, "candidate", []
    threshold = counterexample_threshold
    for event in history:
        payload = {k: v for k, v in event.items() if k != "event_id"}
        if event.get("event_id") != _hash(payload) or event.get("previous_event_id") != previous:
            raise ValueError("Lifecycle chain changed")
        if (event["method_id"], event["method_version"]) != (method["id"], method["version"]):
            raise ValueError("Mixed method lifecycle")
        if threshold is None:
            threshold = event["counterexample_threshold"]
        if event["counterexample_threshold"] != threshold:
            raise ValueError("Downgrade threshold changed after evidence")
        previous, status = event["event_id"], event["status"]
        if event.get("probe"):
            probes.append(event["probe"])
    return previous, status, probes


def validate_query(value):
    if not isinstance(value, dict) or set(value) != QUERY_FIELDS:
        raise ValueError("Expected the exact outcome-free query contract")
    if any(not isinstance(value[k], str) or not value[k] for k in QUERY_FIELDS - {"condition"}):
        raise ValueError("Query identities must be nonempty strings")
    condition = value["condition"]
    allowed = {*discovery.OBSERVATION_FEATURES, "epitope", "contact_positions"}
    if not isinstance(condition, dict) or set(condition) - allowed:
        raise ValueError("Unknown or post-action condition field")
    for key, item in condition.items():
        if key in {"epitope", "contact_positions"}:
            if not isinstance(item, list) or any(not isinstance(p, (list, tuple)) or len(p) != 2
                                                or not isinstance(p[0], str) or type(p[1]) is not int
                                                or p[1] < 0 for p in item):
                raise ValueError("Invalid indexed pre-action contact set")
        elif item is not None and (not discovery.finite(item) or not 0 <= item <= 1):
            raise ValueError("Invalid normalized pre-action feature")
    return copy.deepcopy(value)


def _catalog(catalog):
    if not isinstance(catalog, dict) or not catalog or "reference" in catalog:
        raise ValueError("Nonempty changed-action catalog required")
    for name, action in catalog.items():
        if not isinstance(name, str) or not name or set(action) != set(discovery.ACTION_FEATURES[:2]) | {"site_scope", "mode"}:
            raise ValueError("Invalid catalog action")
        if (not discovery.finite(action["temperature"]) or not discovery.finite(action["strength"])
                or action["site_scope"] not in {"all_cdr", "contact_cdr", "noncontact_cdr"}
                or action["mode"] not in {"none", "plausible_alternative"}):
            raise ValueError("Invalid catalog configuration")
    return copy.deepcopy(catalog)


def _observation(value, *, group=None, action=None, context=None):
    required = {"evidence_id", "origin", "text_kind", "tier", "status", "utility", "receipt_sha256"}
    if not isinstance(value, dict) or not required <= set(value):
        raise ValueError("Measurement receipt fields missing")
    if (value["origin"] != "evaluator" or value["text_kind"] != "observed"
            or value["tier"] not in TIERS or not _digest(value["receipt_sha256"])
            or not isinstance(value["evidence_id"], str) or not value["evidence_id"]):
        raise ValueError("Only observed evaluator receipts support a skill")
    measured = value["status"] == "measured"
    if value["status"] not in {"measured", "missing"}:
        raise ValueError("Unknown measurement status")
    if measured and (not discovery.finite(value["utility"]) or not 0 <= value["utility"] <= 1):
        raise ValueError("Measured utility outside [0,1]")
    if not measured and value["utility"] is not None:
        raise ValueError("Missing outcomes cannot be imputed")
    for key, expected in (("group", group), ("action_id", action), ("context_id", context)):
        if expected is not None and key in value and value[key] != expected:
            raise ValueError("Measurement belongs to another input or action")
    return copy.deepcopy(value)


def _retrieval(receipt):
    if not isinstance(receipt, dict) or receipt.get("decision") not in {"use", "abstain"}:
        raise ValueError("Explicit retrieval decision required")
    for name in ("query_hash", "corpus_hash", "config_hash", "scaler_hash"):
        if not _digest(receipt.get(name)):
            raise ValueError("Source-bound retrieval identity required: " + name)
    if not isinstance(receipt.get("neighbors"), list) or not isinstance(receipt.get("features"), dict):
        raise ValueError("Retrieval neighbors/features required")
    if set(receipt["features"]) != set(RETRIEVAL_FEATURES):
        raise ValueError("Unknown retrieval program variable")
    for name, value in receipt["features"].items():
        if value is not None and (not discovery.finite(value) or value < 0):
            raise ValueError("Invalid retrieval feature")
        if name == "retrieval_interface_similarity" and value is not None and value > 1:
            raise ValueError("Invalid interface similarity")
    groups, dependence = {}, {}
    hierarchy = _hierarchy(receipt["query_hierarchy"]) if "query_hierarchy" in receipt else None
    partition = _context_partition(receipt) if hierarchy and hierarchy["support_scope"] == "within_parent" else None
    selected = set(receipt["selected_ids"]) if "selected_ids" in receipt else None
    for neighbor in receipt["neighbors"]:
        if selected is not None and neighbor.get("evidence_id") not in selected:
            continue
        if not all(neighbor.get(k) is True for k in ("role_verified", "raw_gate_pass", "action_support_eligible")):
            continue
        group, component = neighbor.get("group_id"), neighbor.get("support_component_id")
        if not isinstance(group, str) or not group or not isinstance(component, str) or not component:
            raise ValueError("Independent action-support identity missing")
        if group in groups and groups[group] != component:
            raise ValueError("Conflicting support components")
        if hierarchy:
            source = _hierarchy(neighbor.get("hierarchy"))
            if source["support_scope"] != hierarchy["support_scope"]:
                raise ValueError("Mixed hierarchy support scopes")
            if source["support_scope"] == "within_parent":
                labels, acquisitions = partition
                evidence_id = neighbor.get("evidence_id")
                if (source["parent_id"] != hierarchy["parent_id"]
                        or source["context_cluster_id"] == hierarchy["context_cluster_id"]
                        or labels.get(evidence_id) != source["context_cluster_id"]
                        or acquisitions.get(evidence_id) != group):
                    raise ValueError("Within-parent support lacks a distinct bound context")
                key = ("context_cluster", source["parent_id"], source["context_cluster_id"])
            else:
                if source["antigen_family"] == hierarchy["antigen_family"]:
                    raise ValueError("Strict-family support contains the query family")
                key = ("antigen_family", source["antigen_family"])
            if key in dependence and dependence[key] != component:
                raise ValueError("Dependent source groups count as independent support")
            dependence[key] = component
        elif "hierarchy" in neighbor:
            raise ValueError("Neighbor hierarchy lacks the query hierarchy")
        groups[group] = component
    if receipt.get("independent_support_count") != len(set(groups.values())):
        raise ValueError("Retrieval support does not match independent components")
    if receipt["features"]["retrieval_effective_support"] != len(set(groups.values())):
        raise ValueError("Program support feature differs from receipt support")
    return groups


def _panels(panels, catalog):
    result, ids, groups = [], set(), set()
    for raw in panels:
        required = {"group", "context_id", "scope", "protocol", "condition", "retrieval", "observations"}
        if not isinstance(raw, dict) or not required <= set(raw) or set(raw) - required - {"homology_group", "hierarchy"}:
            raise ValueError("Unexpected training panel fields")
        q = validate_query(dict(id=raw["group"], **{k: raw[k] for k in QUERY_FIELDS - {"id"}}))
        if q["group"] in groups:
            raise ValueError("One immutable action panel per acquisition group required")
        groups.add(q["group"])
        _retrieval(raw["retrieval"])
        if "hierarchy" in raw:
            hierarchy = _hierarchy(raw["hierarchy"])
            if hierarchy != _hierarchy(raw["retrieval"].get("query_hierarchy")):
                raise ValueError("Panel hierarchy differs from its retrieval receipt")
        elif "query_hierarchy" in raw["retrieval"]:
            raise ValueError("Revised retrieval requires explicit panel hierarchy")
        if set(raw["observations"]) != {"reference", *catalog}:
            raise ValueError("Explicit observation or missing receipt required for every action")
        row = copy.deepcopy(raw)
        for a, obs in row["observations"].items():
            _observation(obs, group=q["group"], action=a, context=q["context_id"])
            if obs["evidence_id"] in ids:
                raise ValueError("Duplicate observation evidence ID")
            ids.add(obs["evidence_id"])
        if row["observations"]["reference"]["utility"] != q["condition"].get("reference_utility"):
            raise ValueError("Pre-action reference differs from observed reference")
        result.append(row)
    if len({(r["scope"], r["protocol"]) for r in result}) > 1:
        raise ValueError("Mixed scope or protocol")
    if len({r.get("hierarchy", {}).get("support_scope", "legacy") for r in result}) > 1:
        raise ValueError("Mixed hierarchy support scopes")
    if len({o["tier"] for r in result for o in r["observations"].values() if o["status"] == "measured"}) > 1:
        raise ValueError("Different evidence tiers require separate skill strata")
    return sorted(result, key=lambda p: p["group"])


def _components(panels):
    """Count connected acquisition/context units within the declared scope."""
    parent = {p["group"]: p["group"] for p in panels}
    def find(g):
        while parent[g] != g:
            g = parent[g]
        return g
    def join(first, second):
        left, right = find(first), find(second)
        parent[max(left, right)] = min(left, right)
    seen = {}
    for p in panels:
        keys = [("context", p["context_id"])]
        hierarchy = _hierarchy(p["hierarchy"]) if "hierarchy" in p else None
        if hierarchy and hierarchy["support_scope"] == "strict_family":
            keys.append(("antigen_family", hierarchy["antigen_family"]))
        elif not hierarchy and p.get("homology_group"):
            keys.append(("homology", p["homology_group"]))
        for key in keys:
            if key in seen:
                join(p["group"], seen[key])
            seen[key] = p["group"]
        if hierarchy and hierarchy["support_scope"] == "within_parent":
            labels, groups = _context_partition(p["retrieval"])
            # A label can change after a timestamp cutoff or CV refit. Join
            # group identities within this receipt, then compose those edges.
            local = {}
            for evidence, label in labels.items():
                group = groups[evidence]
                if group not in parent:
                    continue
                if label in local:
                    join(group, local[label])
                local[label] = group
    return {g: find(g) for g in parent}


def _statistics(records, components):
    deltas, support, counter, missing, refs = defaultdict(list), [], [], [], []
    measured = 0
    for record in records:
        refs.extend(record["evidence_ids"])
        value = record["delta"]
        if value is None:
            missing.append(record["group"])
            continue
        measured += 1
        deltas[components[record["group"]]].append(value)
        (support if value > 0 else counter).append(record["action_evidence_id"])
    independent = [_mean(values) for _, values in sorted(deltas.items())]
    mean = _mean(independent)
    return dict(mean_delta=mean, measured=measured, missing=len(missing),
                independent_support=len(independent), support_ids=sorted(support),
                counterexample_ids=sorted(counter), missing_groups=sorted(missing),
                evidence_ids=sorted(set(refs)), standard_error=(math.sqrt(sum((x - mean) ** 2 for x in independent)
                    / (len(independent) - 1) / len(independent)) if len(independent) > 1 else None),
                records=copy.deepcopy(records))


def consolidate(panels, catalog, *, min_support=2, cluster_similarity=.5,
                lineage_id="default", version=1, round_id=None):
    """Cluster pre-action neighbor sets; derive action summaries afterwards."""
    catalog = _catalog(catalog)
    panels = _panels(panels, catalog)
    if type(min_support) is not int or min_support < 1 or not 0 <= cluster_similarity <= 1:
        raise ValueError("Invalid frozen consolidation settings")
    if type(version) is not int or version < 1:
        raise ValueError("Positive immutable skill version required")
    components, clusters = _components(panels), []
    known = {p["group"] for p in panels}
    for p in panels:
        neighborhood = (set(_retrieval(p["retrieval"])) & known) | {p["group"]}
        for c in clusters:
            if len(neighborhood & c["anchor"]) / len(neighborhood | c["anchor"]) >= cluster_similarity:
                c["panels"].append(p)
                break
        else:
            clusters.append(dict(anchor=neighborhood, panels=[p]))
    skills = []
    for cluster in clusters:
        action_evidence = {}
        for action in catalog:
            records = []
            for p in cluster["panels"]:
                ref, obs = p["observations"]["reference"], p["observations"][action]
                delta = None if ref["utility"] is None or obs["utility"] is None else obs["utility"] - ref["utility"]
                records.append(dict(group=p["group"], delta=delta, action_evidence_id=obs["evidence_id"],
                                    evidence_ids=[ref["evidence_id"], obs["evidence_id"]],
                                    tiers=[ref["tier"], obs["tier"]]))
            action_evidence[action] = _statistics(records, components)
        ids = sorted(p["group"] for p in cluster["panels"])
        skills.append(dict(id="p-" + _hash([lineage_id, version, ids])[:16], origin="consolidation",
                           status="candidate", version=version, evidence_groups=ids,
                           neighborhood_groups=sorted(cluster["anchor"]), action_evidence=action_evidence))
    bundle = dict(schema="protein-memory-procedural-skills-v2", status="candidate", lineage_id=lineage_id,
                  version=version, round_id=round_id, scope=panels[0]["scope"] if panels else None,
                  protocol=panels[0]["protocol"] if panels else None, catalog=catalog, skills=skills,
                  min_support=min_support, cluster_similarity=cluster_similarity,
                  training_groups=sorted(known), training_sha256=_hash(panels),
                  independent_components=components)
    bundle["snapshot_sha256"] = _hash(bundle)
    return bundle


def predict_practice(bundle, query, retrieval, *, development=False, available_actions=None, limit=None):
    _verify_bundle(bundle)
    q = validate_query(query)
    neighbors = _retrieval(retrieval)
    if retrieval.get("query_id") != q["id"]:
        raise ValueError("Retrieval belongs to another query")
    if bundle["training_groups"] and (q["scope"], q["protocol"]) != (bundle["scope"], bundle["protocol"]):
        raise ValueError("Outside frozen skill scope/protocol")
    allowed = list(bundle["catalog"]) if available_actions is None else list(available_actions)
    if len(set(allowed)) != len(allowed) or not set(allowed) <= set(bundle["catalog"]):
        raise ValueError("Unknown or duplicate available action")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("Positive ranking limit required")
    result = dict(schema="protein-memory-skill-prediction-v2", decision="abstain", status=bundle["status"],
                  reasons=[], predictions={}, uncertainty={}, ranked_actions=[], evidence_ids=[],
                  independent_support=0, counterexample_ids=[], lineage_id=bundle["lineage_id"],
                  version=bundle["version"], round_id=bundle["round_id"], query_sha256=_hash(q),
                  retrieval_sha256=_hash(retrieval), snapshot_sha256=bundle["snapshot_sha256"])
    if not development and bundle["status"] != "confirmed":
        result["reasons"].append("candidate_advice_requires_explicit_development_mode")
    if retrieval["decision"] != "use":
        result["reasons"].append("retrieval_abstained")
    if retrieval.get("use_for") == "offline_exploration":
        result["reasons"].append("exploration_neighborhood_cannot_supply_procedural_advice")
    eligible = []
    for skill in bundle["skills"]:
        groups = set(skill["evidence_groups"]) & set(neighbors)
        n = len({neighbors[g] for g in groups})
        if n >= bundle["min_support"]:
            eligible.append((n, skill["id"], skill, groups))
    if not eligible:
        result["reasons"].append("insufficient_independent_action_support")
    if result["reasons"]:
        return result
    _, _, skill, groups = min(eligible, key=lambda x: (-x[0], x[1]))
    evidence, counters = set(), set()
    for action in allowed:
        stats = _statistics([r for r in skill["action_evidence"][action]["records"] if r["group"] in groups], neighbors)
        # A measured neighbor count alone cannot license an unmeasured action.
        if stats["independent_support"] < bundle["min_support"]:
            continue
        result["predictions"][action] = stats["mean_delta"]
        result["uncertainty"][action] = {k: stats[k] for k in ("standard_error", "measured", "missing", "independent_support")}
        evidence.update(stats["evidence_ids"])
        counters.update(stats["counterexample_ids"])
    if not result["predictions"]:
        result["reasons"].append("no_action_has_enough_paired_measurements")
        return result
    ranked = sorted(result["predictions"], key=lambda a: (-result["predictions"][a], a))
    result.update(decision="use", ranked_actions=ranked[:limit], skill_id=skill["id"],
                  independent_support=len({neighbors[g] for g in groups}), evidence_ids=sorted(evidence),
                  counterexample_ids=sorted(counters), support_groups=sorted(groups))
    return result


def crossvalidate(panels, catalog, rebuild):
    """rebuild(training_panels, excluded_groups) -> (bundle, retrieve(query)).

    The callback must refit every learned transform and index. Entire connected
    acquisition/context components in the declared hierarchy scope are excluded
    before it is invoked; legacy panels retain homology-component exclusion.
    """
    panels = _panels(panels, _catalog(catalog))
    components = _components(panels)
    folds, errors, gains, component_errors, exposed = [], [], [], [], 0
    for component in sorted(set(components.values())):
        excluded = sorted(g for g, c in components.items() if c == component)
        training = [p for p in panels if p["group"] not in excluded]
        bundle, retrieve = rebuild(copy.deepcopy(training), excluded)
        if set(bundle["training_groups"]) != {p["group"] for p in training}:
            raise ValueError("Crossvalidation builder retained excluded or unknown groups")
        fold = dict(excluded_groups=excluded, training_groups=bundle["training_groups"], predictions=[])
        for p in panels:
            if p["group"] not in excluded:
                continue
            q = {k: p[k] for k in QUERY_FIELDS - {"id"}}
            q["id"] = p["group"]
            retrieval = retrieve(copy.deepcopy(q))
            if set(_retrieval(retrieval)) & set(excluded):
                raise ValueError("Excluded group leaked into retrieval neighborhood")
            prediction = predict_practice(bundle, q, retrieval, development=True)
            row = dict(group=p["group"], prediction=prediction, errors={}, zero_gain_errors={}, first_action_gain=None)
            if prediction["decision"] == "use":
                exposed += 1
                ref = p["observations"]["reference"]["utility"]
                for action, predicted in prediction["predictions"].items():
                    value = p["observations"][action]["utility"]
                    error = None if value is None or ref is None else (value - ref - predicted) ** 2
                    row["errors"][action] = error
                    row["zero_gain_errors"][action] = None if value is None or ref is None else (value - ref) ** 2
                    if error is not None:
                        errors.append(error)
                action = prediction["ranked_actions"][0]
                value = p["observations"][action]["utility"]
                row["first_action_gain"] = None if value is None or ref is None else value - ref
                if row["first_action_gain"] is not None:
                    gains.append(row["first_action_gain"])
            fold["predictions"].append(row)
        paired = [(error, row["zero_gain_errors"][a]) for row in fold["predictions"]
                  for a, error in row["errors"].items() if error is not None]
        if paired:
            component_errors.append(dict(excluded_groups=excluded, measured_action_predictions=len(paired),
                prediction_mse=_mean([p[0] for p in paired]), zero_gain_mse=_mean([p[1] for p in paired]),
                error_advantage=_mean([p[1] - p[0] for p in paired])))
        folds.append(fold)
    return dict(schema="protein-memory-group-replay-v2", status="development_replay" if exposed else "inconclusive",
                folds=folds, exposed=exposed, inputs=len(panels), abstained=len(panels) - exposed,
                prediction_mse=_mean(errors), first_action_mean_gain=_mean(gains), confirmed=False,
                independent_exposed_components=len(component_errors), component_errors=component_errors,
                component_mean_error_advantage=_mean([r["error_advantage"] for r in component_errors]))


def practice_gate(replay, *, minimum_components=2):
    """Development admission after whole-group replay; never confirmation."""
    if type(minimum_components) is not int or minimum_components < 2:
        raise ValueError("At least two independent replay components required")
    expected = []
    for fold in replay["folds"]:
        if set(fold["training_groups"]) & set(fold["excluded_groups"]):
            raise ValueError("Procedural gate contains in-sample validation")
        paired = [(error, row["zero_gain_errors"][a]) for row in fold["predictions"]
                  for a, error in row["errors"].items() if error is not None]
        if paired:
            expected.append(_mean([baseline - error for error, baseline in paired]))
    n, advantage = len(expected), _mean(expected)
    admitted = n >= minimum_components and advantage is not None and advantage > 0
    reasons = []
    if n < minimum_components:
        reasons.append("insufficient_independent_replay_components")
    if advantage is not None and advantage <= 0:
        reasons.append("no_positive_out_of_group_error_advantage")
    return dict(status="development_supported" if admitted else "not_supported" if n else "inconclusive",
                admitted=admitted, independent_components=n, error_advantage=advantage,
                minimum_components=minimum_components, comparator="zero_gain_prediction",
                strict_positive_advantage=True, reasons=reasons, replay_sha256=_hash(replay), confirmed=False)


def mine_surprises(replay, *, limit=4):
    ranked = []
    for fold in replay["folds"]:
        if set(fold["training_groups"]) & set(fold["excluded_groups"]):
            raise ValueError("Surprise requires out-of-group predictions")
        for row in fold["predictions"]:
            if row["group"] not in fold["excluded_groups"]:
                raise ValueError("Unbound surprise row")
            errors = [v for v in row["errors"].values() if v is not None]
            if errors:
                ranked.append(dict(group=row["group"], prediction_mse=_mean(errors),
                                   training_groups=fold["training_groups"]))
    return sorted(ranked, key=lambda r: (-r["prediction_mse"], r["group"]))[:limit]


def _enrich(query, retrieval):
    q = validate_query(query)
    _retrieval(retrieval)
    if retrieval.get("query_id") != q["id"]:
        raise ValueError("Retrieval belongs to another query")
    q["condition"].update(copy.deepcopy(retrieval["features"]))
    return q


def _fit_program(panels, catalog):
    bases = [*discovery.ACTION_FEATURES,
             ["mul", "strength", "contact_scope"], ["mul", "strength", "noncontact_scope"]]
    points = []
    for p in panels:
        ref = p["observations"]["reference"]["utility"]
        for a in catalog:
            value = p["observations"][a]["utility"]
            if ref is not None and value is not None:
                points.append((catalog[a], value - ref))
    if not points:
        return 0.
    candidates = [0., _mean([y for _, y in points])]
    for basis in bases:
        xs = [discovery.predict(basis, {}, action) for action, _ in points]
        ys = [y for _, y in points]
        mx, my = _mean(xs), _mean(ys)
        denom = sum((x - mx) ** 2 for x in xs)
        slope = max(-16., min(16., sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom)) if denom else 0.
        intercept = max(-16., min(16., my - slope * mx))
        candidates.append(["add", intercept, ["mul", slope, basis]])
    return min(candidates, key=lambda tree: (sum((discovery.predict(tree, {}, a) - y) ** 2 for a, y in points), _hash(tree)))


def dream_candidates(bundle, panels, catalog, *, replay=None, limit=4):
    """Deterministic donor/recipient rule recombination; all outputs unconfirmed."""
    _verify_bundle(bundle)
    panels = _panels(panels, _catalog(catalog))
    if set(bundle["training_groups"]) != {p["group"] for p in panels}:
        raise ValueError("Dream corpus differs from procedural snapshot")
    groups = {p["group"]: p for p in panels}
    surprise = mine_surprises(replay, limit=len(panels)) if replay is not None else []
    order = {r["group"]: i for i, r in enumerate(surprise)}
    clusters = sorted(bundle["skills"], key=lambda c: (min((order.get(g, len(order)) for g in c["evidence_groups"]), default=0), c["id"]))
    conditions = [_enrich(dict(id=p["group"], **{k: p[k] for k in QUERY_FIELDS - {"id"}}), p["retrieval"])["condition"] for p in panels]
    known = {o["evidence_id"] for p in panels for o in p["observations"].values() if o["status"] == "measured"}
    global_program = _fit_program(panels, catalog)
    programs = {c["id"]: _fit_program([groups[g] for g in c["evidence_groups"]], catalog) for c in clusters}
    candidates, rejected = [], []
    for recipient in clusters:
        for donor in clusters:
            if donor["id"] == recipient["id"]:
                continue
            refs = sorted({o["evidence_id"] for g in donor["evidence_groups"] + recipient["evidence_groups"]
                           for o in groups[g]["observations"].values() if o["status"] == "measured"})
            for feature in RETRIEVAL_FEATURES:
                values = [q[feature] for q in conditions if q.get(feature) is not None]
                if not values or max(values) == min(values):
                    continue
                variable = ["log1p_abs", feature] if feature == "retrieval_effective_support" else feature
                transformed = [math.log1p(x) for x in values] if isinstance(variable, list) else values
                threshold = (min(transformed) + max(transformed)) / 2
                conditional = ["if_lt", variable, threshold, programs[recipient["id"]], programs[donor["id"]]]
                program = ["if_lt", "missing:" + feature, .5, conditional, global_program]
                proposal = dict(id="d-" + _hash([bundle["snapshot_sha256"], donor["id"], recipient["id"], feature])[:16],
                                phenomenon="Cross-neighborhood action-gain prediction", scope=bundle["scope"],
                                new_relative_to="Frozen fitted action predictors in this snapshot",
                                competing_explanation="The pooled action predictor transfers without neighborhood conditioning",
                                falsification="Fresh paired action contrasts have no lower squared prediction error than the competitor",
                                program=program, competitor=global_program, evidence_ids=refs)
                try:
                    h = discovery.candidate(proposal, known_evidence=known, conditions=conditions, catalog=catalog,
                                            existing=[c["program"] for c in candidates])
                except ValueError as exc:
                    rejected.append(dict(id=proposal["id"], reason=str(exc)))
                    continue
                h.update(training_groups=bundle["training_groups"], protocol=bundle["protocol"],
                         lineage_id=bundle["lineage_id"], round_id=bundle["round_id"], version=bundle["version"],
                         source_snapshot_sha256=bundle["snapshot_sha256"], donor_skill=donor["id"], recipient_skill=recipient["id"],
                         training_dependence=[_dependence_record(p, p["retrieval"]) for p in panels])
                candidates.append(h)
                if len(candidates) >= limit:
                    return dict(candidates=candidates, rejected=rejected, surprises=surprise)
    return dict(candidates=candidates, rejected=rejected, surprises=surprise)


def predict_discovery(method, query, catalog, retrieval, *, development=False,
                      available_actions=None, limit=None, confirmation=None):
    """Rank still-available actions; candidate use is explicit offline exploration."""
    q = _enrich(query, retrieval)
    catalog = _catalog(catalog)
    if (q["scope"], q["protocol"]) != (method["scope"], method["protocol"]):
        raise ValueError("Outside discovery scope/protocol")
    discovery.validate_program(method["program"])
    discovery.validate_program(method["competitor"])
    allowed = list(catalog) if available_actions is None else list(available_actions)
    if len(set(allowed)) != len(allowed) or not set(allowed) <= set(catalog):
        raise ValueError("Unknown or duplicate available action")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("Positive ranking limit required")
    confirmed = (isinstance(confirmation, dict) and confirmation.get("status") == "validated"
                 and confirmation.get("skill", {}).get("method") == method)
    result = dict(schema="protein-memory-discovery-prediction-v2", decision="abstain", status="confirmed" if confirmed else "candidate",
                  reasons=[], predictions={}, competing_predictions={}, uncertainty={}, ranked_actions=[],
                  evidence_ids=copy.deepcopy(method["evidence_ids"]), counterexample_ids=[],
                  independent_support=len(set(_retrieval(retrieval).values())),
                  lineage_id=method.get("lineage_id"), version=method["version"], round_id=method.get("round_id"),
                  query_sha256=_hash(query), retrieval_sha256=_hash(retrieval), method_sha256=_hash(method))
    if not development and not confirmed:
        result["reasons"].append("candidate_discovery_requires_explicit_offline_development")
    if retrieval["decision"] != "use":
        result["reasons"].append("retrieval_abstained")
    if method.get("status") == "downgraded":
        result["reasons"].append("method_downgraded")
    if result["reasons"]:
        return result
    for action in allowed:
        value = discovery.predict(method["program"], q["condition"], catalog[action])
        alternative = discovery.predict(method["competitor"], q["condition"], catalog[action])
        result["predictions"][action] = value
        result["competing_predictions"][action] = alternative
        result["uncertainty"][action] = dict(hypothesis_disagreement=abs(value - alternative),
                                             calibrated_interval=None)
    if allowed:
        result.update(decision="use", ranked_actions=sorted(allowed, key=lambda a: (-result["predictions"][a], a))[:limit])
    else:
        result["reasons"].append("no_remaining_actions")
    return result


def plan_probe(method, query, catalog, retrieval, *, history=()):
    q = _enrich(query, retrieval)
    if retrieval["decision"] != "use":
        raise ValueError("Probe requires a supported retrieval neighborhood")
    if q["group"] in set(method.get("training_groups", [])):
        raise ValueError("Probe requires a fresh input group")
    if q["protocol"] != method.get("protocol"):
        raise ValueError("Probe protocol differs from frozen method")
    _, _, previous_probes = _lifecycle_history(method, history)
    dependence = _dependence_record(q, retrieval)
    components = _probe_components(method, [*previous_probes, dict(group=q["group"], probe_dependence=dependence)])
    _fresh_probe_context(method, q["group"], components)
    plan = discovery.plan_probe(method, q, _catalog(catalog))
    plan.update(query_sha256=_hash(query), retrieval_sha256=_hash(retrieval), origin="preaction_planner",
                probe_dependence=dependence)
    plan["plan_sha256"] = _hash(plan)
    return plan


def evaluate_probe(plan, measure):
    """measure(action) returns its original trusted observed receipt, once."""
    if plan.get("plan_sha256") != _hash({k: v for k, v in plan.items() if k != "plan_sha256"}):
        raise ValueError("Probe plan changed after registration")
    receipts = {}
    def measured(action):
        value = measure(action)
        q = plan["query"]
        if any(value.get(k) != expected for k, expected in (("group", q["group"]), ("context_id", q["context_id"]), ("action_id", action))):
            raise ValueError("Probe receipt identity mismatch")
        receipts[action] = _observation(value, group=q["group"], action=action, context=q["context_id"])
        return receipts[action]["utility"]
    # Validate all receipts before invoking the legacy arithmetic; it intentionally
    # treats callback exceptions as missing, whereas contract defects here are fatal.
    for action in plan["actions"]:
        measured(action)
    result = discovery.evaluate_probe(plan, lambda a: receipts[a]["utility"])
    result.update(evidence_ids=[receipts[a]["evidence_id"] for a in plan["actions"]],
                  evidence_tiers={a: receipts[a]["tier"] for a in plan["actions"]},
                  plan_sha256=plan["plan_sha256"], receipts_sha256=_hash(receipts), receipts=receipts,
                  probe_dependence=copy.deepcopy(plan["probe_dependence"]))
    return result


def lifecycle_event(method, history, *, probe=None, registration=None, confirmation_rows=None,
                    counterexample_threshold=3):
    """Return one append-only event. A caller persists it before exposing it."""
    if type(counterexample_threshold) is not int or counterexample_threshold < 1:
        raise ValueError("Positive preregistered downgrade threshold required")
    previous, status, probes = _lifecycle_history(method, history, counterexample_threshold)
    groups = {p["group"] for p in probes}
    if (probe is None) == (registration is None):
        raise ValueError("Exactly one probe or independent confirmation event required")
    event = dict(schema="protein-memory-skill-lifecycle-v2", method_id=method["id"], method_version=method["version"],
                 origin=method["origin"], previous_event_id=previous, counterexample_threshold=counterexample_threshold)
    if probe is not None:
        if (probe.get("origin"), probe.get("candidate_id"), probe.get("version")) != ("evaluator", method["id"], method["version"]):
            raise ValueError("Probe belongs to another method")
        if not _digest(probe.get("plan_sha256")) or not _digest(probe.get("receipts_sha256")):
            raise ValueError("Unbound probe evidence")
        if probe["group"] in groups or probe["group"] in set(method.get("training_groups", [])):
            raise ValueError("Probe group reused")
        probes = [*probes, probe]
        components = _probe_components(method, probes)
        _fresh_probe_context(method, probe["group"], components)
        event["probe"] = copy.deepcopy(probe)
    else:
        components = _probe_components(method, probes)
        excluded = set(registration["excluded_groups"])
        if not set(method.get("training_groups", [])) | groups <= excluded:
            raise ValueError("Confirmation must exclude all development and probe inputs")
        confirmed = discovery.confirmation_receipt(method, registration, confirmation_rows)
        event["confirmation"] = confirmed
        if confirmed["status"] == "validated":
            status = "confirmed"
    training_components = {components[g] for g in method.get("training_groups", [])}
    eligible = [p for p in probes if components[p["group"]] not in training_components]
    counters = {p["group"] for p in probes if p["status"] == "supports_alternative"}
    counter_components = {components[p["group"]] for p in eligible if p["status"] == "supports_alternative"}
    if status in {"candidate", "probe_supported"}:
        status = "probe_supported" if any(p["status"] == "supports_hypothesis" for p in eligible) else "candidate"
    if len(counter_components) >= counterexample_threshold:
        status = "downgraded"
    event.update(status=status, counterexample_groups=sorted(counters),
                 independent_counterexample_components=len(counter_components),
                 probe_component_by_group={p["group"]: components[p["group"]] for p in probes},
                 training_connected_probe_groups=sorted(p["group"] for p in probes if p not in eligible),
                 verified_origin_unchanged=True)
    event["event_id"] = _hash(event)
    return event


def render_card(prediction):
    """Readable view of authoritative computed fields; no authored factual prose."""
    fields = {k: prediction[k] for k in ("status", "decision", "ranked_actions", "predictions", "competing_predictions", "uncertainty",
              "independent_support", "evidence_ids", "counterexample_ids", "reasons") if k in prediction}
    return "# Executable memory card\n\n" + json.dumps(fields, indent=2, sort_keys=True, allow_nan=False)
