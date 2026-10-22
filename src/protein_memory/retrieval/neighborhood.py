"""Outcome-blind protein memory evidence neighborhoods with explicit abstention.

``retrieve_neighbors`` is pure. Interface/sequence scores must come from trusted
tool receipts; neither a language model's confidence nor a supplied role-verification
boolean is accepted. ``collect_channel_hits`` connects the optional existing local
Foldseek/ESM providers without using one modality to prefilter another.

Records require evidence_id, available_at (timezone-aware ISO), group_id,
homology_group, context_id and pre-action condition. Missing action_support means
background-only. Action support is a trusted upstream receipt binding with
``observed: True`` and ``receipt_sha256``; this module does not authenticate its
issuer or infer action evidence from a structure. A role_manifest binds current
structure_sha256 and annotation_sha256, declares auth_asym_id or label_asym_id,
and maps each chain to role, entity_id and both chain namespaces.

Condition scaling is frozen explicitly from training IDs. RRF orders candidates;
only raw score gates and independent support determine use/abstention. Exploration
can retrieve evidence for offline discovery, but never exposes actor advice.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path


SCHEMA = "protein-memory-neighborhood-v2"
# Backward compatibility: accept old schema when reading
LEGACY_SCHEMAS = ["h34-neighborhood-v1"]
CHANNELS = ("interface", "sequence", "condition")
NAMESPACES = {"auth_asym_id", "label_asym_id"}


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def _digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _time(value):
    _text(value, "timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Invalid timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Timestamp must include timezone")
    return parsed.astimezone(timezone.utc)


def _condition(value):
    if not isinstance(value, dict):
        raise ValueError("condition must be a pre-action feature dictionary")
    if any(not isinstance(k, str) or (v is not None and not _number(v)) for k, v in value.items()):
        raise ValueError("condition features must be finite numbers or null")
    return copy.deepcopy(value)


def _hierarchy(value):
    if not isinstance(value, dict):
        raise ValueError("Evidence hierarchy must be explicit")
    result = {k: _text(value.get(k), k) for k in
              ("parent_id", "antigen_family", "context_cluster_id", "support_scope")}
    if result["support_scope"] not in {"within_parent", "strict_family"}:
        raise ValueError("Unknown hierarchy support scope")
    return result


def _record(row):
    result = {k: _text(row.get(k), k) for k in
              ("evidence_id", "available_at", "group_id", "homology_group", "context_id")}
    _time(result["available_at"])
    if row.get("condition_stage", "pre_action") != "pre_action":
        raise ValueError("Post-action conditions cannot assign a neighborhood")
    result["condition"] = _condition(row.get("condition"))
    if "hierarchy" in row:
        result["hierarchy"] = _hierarchy(row["hierarchy"])
    for key in ("role_manifest", "embedding", "embedding_model", "sequence"):
        if key in row:
            result[key] = copy.deepcopy(row[key])
    if isinstance(row.get("action_support"), dict):
        result["action_support"] = {k: copy.deepcopy(row["action_support"][k])
                                    for k in ("observed", "receipt_sha256", "observation_id") if k in row["action_support"]}
    if row.get("structure"):
        # Locators do not alter a scientific retrieval identity.
        result["structure"] = {"sha256": row["structure"].get("sha256")}
    return result


def _query(query):
    result = {"query_id": _text(query.get("query_id"), "query_id"),
              "kind": query.get("kind"), "mode": query.get("mode"),
              "as_of": query.get("as_of"), "condition": _condition(query.get("condition"))}
    _time(result["as_of"])
    if result["kind"] not in {"complex", "epitope_patch", "sequence_motif"}:
        raise ValueError("Unknown query kind")
    if result["mode"] not in {"exploit", "explore"}:
        raise ValueError("Unknown retrieval mode")
    if query.get("condition_stage", "pre_action") != "pre_action":
        raise ValueError("Post-action query conditions are forbidden")
    if "hierarchy" in query:
        result["hierarchy"] = _hierarchy(query["hierarchy"])
    if "required_parent_id" in query:
        result["required_parent_id"] = _text(query["required_parent_id"], "required_parent_id")
    for key in ("group_id", "homology_group", "context_id", "role_manifest", "embedding",
                "embedding_model", "sequence"):
        if key in query:
            result[key] = copy.deepcopy(query[key])
    for key in ("excluded_groups", "excluded_homology_groups", "excluded_evidence_ids"):
        items = query.get(key, [])
        if not isinstance(items, (list, tuple)) or any(not isinstance(x, str) for x in items):
            raise ValueError(f"Invalid {key}")
        result[key] = sorted(set(items))
    if query.get("structure"):
        result["structure"] = {"sha256": query["structure"].get("sha256")}
    return result


def _exclusion(query, row):
    reasons = []
    if _time(row["available_at"]) > _time(query["as_of"]):
        reasons.append("future_record")
    for key in ("group_id", "homology_group", "context_id"):
        if query.get(key) and query[key] == row[key]:
            reasons.append("same_" + key)
    hierarchy = row.get("hierarchy", {})
    if query.get("required_parent_id"):
        if hierarchy.get("parent_id") != query["required_parent_id"]:
            reasons.append("different_parent")
        elif hierarchy.get("context_cluster_id") == query.get("hierarchy", {}).get("context_cluster_id"):
            reasons.append("same_context_cluster")
    for query_key, row_key in (("excluded_groups", "group_id"),
                               ("excluded_homology_groups", "homology_group"),
                               ("excluded_evidence_ids", "evidence_id")):
        if row[row_key] in query.get(query_key, []):
            reasons.append(query_key)
    return reasons


def _eligible(query, records):
    eligible, excluded, projected = {}, [], []
    seen = set()
    for row in records:
        item = _record(row)
        key = item["evidence_id"]
        if key in seen:
            raise ValueError("Duplicate evidence_id; append observations under new IDs")
        seen.add(key)
        projected.append(item)
        reasons = _exclusion(query, item)
        if reasons:
            excluded.append({"evidence_id": key, "reasons": reasons})
        else:
            eligible[key] = item
    return eligible, sorted(excluded, key=lambda x: x["evidence_id"]), sorted(projected, key=lambda x: x["evidence_id"])


def fit_condition_scaler(records, feature_names, *, training_ids, as_of):
    """Freeze population standard deviations from explicitly identified training contexts.

    No absent value is imputed. Identical contexts count once; a constant feature
    has scale zero and can only match that same value at retrieval time.
    """
    cutoff = _time(as_of)
    if not feature_names or len(set(feature_names)) != len(feature_names):
        raise ValueError("Provide distinct numeric feature names")
    for name in feature_names:
        _text(name, "feature")
    if not isinstance(training_ids, (list, tuple)) or len(set(training_ids)) != len(training_ids):
        raise ValueError("Provide distinct explicit training IDs")
    by_id = {}
    for row in records:
        key = row.get("evidence_id")
        if key in by_id:
            raise ValueError("Duplicate evidence_id")
        by_id[key] = row
    if not set(training_ids) <= set(by_id):
        raise ValueError("Missing training record")
    selected = [_record(by_id[key]) for key in sorted(training_ids)]
    contexts = {}
    for row in selected:
        if _time(row["available_at"]) > cutoff:
            raise ValueError("Cannot fit scaler on future training data")
        if by_id[row["evidence_id"]].get("split", "train") not in {"train", "training", "development"}:
            raise ValueError("Scaler source is not training data")
        values = {name: row["condition"].get(name) for name in feature_names}
        previous = contexts.setdefault(row["context_id"], values)
        if previous != values:
            raise ValueError("Conflicting pre-action conditions within a context")
    features = {}
    for name in sorted(feature_names):
        values = [row[name] for row in contexts.values() if row[name] is not None]
        mean = math.fsum(values) / len(values) if values else None
        scale = math.sqrt(math.fsum((v - mean) ** 2 for v in values) / len(values)) if values else None
        features[name] = {"mean": mean, "scale": scale, "observed_count": len(values),
                          "missing_count": len(contexts) - len(values)}
    provenance = [{k: row[k] for k in ("evidence_id", "available_at", "group_id", "homology_group", "context_id")}
                  for row in selected]
    for source, row in zip(provenance, selected):
        if "hierarchy" in row:
            source["hierarchy"] = copy.deepcopy(row["hierarchy"])
    scaler = {"schema": "protein-memory-condition-scaler-v2", "as_of": as_of,
              "training_ids": sorted(training_ids), "training_provenance": provenance,
              "training_conditions_hash": _hash([(r["evidence_id"], r["condition"]) for r in selected]),
              "context_count": len(contexts), "features": features}
    scaler["scaler_hash"] = _hash(scaler)
    return scaler


def _config(config, query):
    result = copy.deepcopy(config)
    scope = result.get("support_scope", "strict_family")
    if scope not in {"within_parent", "strict_family"}:
        raise ValueError("Unknown support scope")
    if scope == "within_parent" and (not query.get("required_parent_id") or
            query.get("hierarchy", {}).get("support_scope") != scope):
        raise ValueError("Within-parent support needs explicit query hierarchy and parent filter")
    scaler = result.get("scaler", {})
    if scaler.get("scaler_hash") != _hash({k: v for k, v in scaler.items() if k != "scaler_hash"}):
        raise ValueError("Frozen scaler hash mismatch")
    if _time(scaler["as_of"]) > _time(query["as_of"]):
        raise ValueError("Scaler fitted after query cutoff")
    for source in scaler["training_provenance"]:
        if _exclusion(query, source):
            raise ValueError("Scaler training overlaps query exclusion groups")
    for name in ("k", "top_k", "rrf_k", "min_condition_features"):
        if type(result.get(name)) is not int or result[name] < 1:
            raise ValueError(f"Invalid {name}")
    if result["top_k"] < result["k"]:
        raise ValueError("top_k must allow k independent neighbors")
    for name, maximum in (("min_interface", 1), ("min_interface_coverage", 1),
                          ("max_embedding_distance", 2), ("explore_min_embedding_distance", 2),
                          ("max_condition_distance", None)):
        value = result.get(name)
        if not _number(value) or value < 0 or (maximum is not None and value > maximum):
            raise ValueError(f"Invalid {name}")
    return result


def _condition_hit(query, row, scaler):
    squared, used, missing, constants = [], [], [], []
    for name, stats in scaler["features"].items():
        first, second = query["condition"].get(name), row["condition"].get(name)
        scale = stats["scale"]
        if first is None or second is None or scale is None:
            missing.append(name)
            continue
        if scale == 0:
            if first != second:
                constants.append(name)
                continue
            squared.append(0.0)
        else:
            squared.append(((first - second) / scale) ** 2)
        used.append(name)
    distance = math.sqrt(math.fsum(squared) / len(squared)) if squared and not constants else None
    if distance is not None and not math.isfinite(distance):
        raise ValueError("Nonfinite standardized distance")
    return {"score": None if distance is None else 1 / (1 + distance), "distance": distance,
            "metric": "training_standardized_rms_distance", "used_features": used,
            "missing_features": missing, "constant_mismatches": constants}


def _manifest_roles(item, namespace):
    manifest = item.get("role_manifest")
    if not isinstance(manifest, dict) or namespace not in NAMESPACES or manifest.get("namespace") not in NAMESPACES:
        return None, "role_namespace_mismatch"
    if not _digest(manifest.get("annotation_sha256")):
        return None, "missing_role_annotation_source"
    digest = item.get("structure", {}).get("sha256")
    if not _digest(digest) or manifest.get("structure_sha256") != digest:
        return None, "role_structure_binding_mismatch"
    if manifest.get("sequence_binding_verified") is False or (
        manifest.get("derived_structure") is True and manifest.get("sequence_binding_verified") is not True
    ):
        return None, "sequence_binding_unverified"
    chains = manifest.get("chains")
    if not isinstance(chains, dict) or not chains:
        return None, "missing_chain_roles"
    sequence_chain = manifest.get("sequence_chain")
    if sequence_chain is not None and (sequence_chain not in chains or chains[sequence_chain].get("role") != "binder"):
        return None, "invalid_sequence_chain_binding"
    names = {name: set() for name in NAMESPACES}
    roles = {}
    for key, chain in chains.items():
        if not isinstance(chain, dict) or chain.get("role") not in {"antigen", "binder"} or not chain.get("entity_id"):
            return None, "invalid_chain_role"
        if key != chain.get(manifest["namespace"]):
            return None, "role_namespace_mismatch"
        for name in NAMESPACES:
            value = chain.get(name)
            if not isinstance(value, str) or not value or value in names[name]:
                return None, "ambiguous_chain_namespace"
            names[name].add(value)
        if chain["role"] != "binder" or sequence_chain is None or sequence_chain == key:
            roles[chain[namespace]] = chain["role"]
    return roles, None


def _chains(value):
    if isinstance(value, str):
        return value.split(",")
    return value if isinstance(value, list) else []


def _interface_hit(query, row, assignments):
    valid, rejected, seen = [], [], set()
    for assignment in assignments:
        identity = _hash(assignment)
        if identity in seen:
            continue
        seen.add(identity)
        reason = None
        namespace = assignment.get("chain_namespace")
        qr, qerror = _manifest_roles(query, namespace)
        tr, terror = _manifest_roles(row, namespace)
        qc, tc = _chains(assignment.get("query_chains")), _chains(assignment.get("target_chains"))
        if qerror or terror:
            reason = qerror or terror
        elif len(qc) != 2 or len(tc) != 2 or len(set(qc)) != 2 or len(set(tc)) != 2:
            reason = "interface_requires_two_distinct_chains"
        elif any(chain not in qr for chain in qc) or any(chain not in tr for chain in tc):
            reason = "unknown_chain"
        elif {qr[c] for c in qc} != {"antigen", "binder"} or {tr[c] for c in tc} != {"antigen", "binder"}:
            reason = "not_antigen_binder_interface"
        elif any(qr[first] != tr[second] for first, second in zip(qc, tc)):
            reason = "role_mismatch"
        elif not isinstance(assignment.get("assignment_id"), str) or not assignment["assignment_id"]:
            reason = "missing_assignment_id"
        for field in ("interfacelddt", "query_coverage", "target_coverage"):
            if not _number(assignment.get(field)) or not 0 <= assignment[field] <= 1:
                reason = reason or "invalid_interface_score_or_coverage"
        if reason:
            rejected.append({"assignment_id": assignment.get("assignment_id"), "reason": reason})
        else:
            valid.append(copy.deepcopy(assignment))
    if not valid:
        return None, rejected
    valid.sort(key=lambda x: (-x["interfacelddt"], _hash(x)))
    best = valid[0]
    return {"score": best["interfacelddt"], "metric": "interfacelddt", "assignment": best,
            "role_verified": True, "valid_assignment_count": len(valid), "rejected_assignments": rejected}, rejected


def _action_support(row):
    support = row.get("action_support")
    return isinstance(support, dict) and support.get("observed") is True and _digest(support.get("receipt_sha256"))


def _sequence_binding(item, model, sequence_hash):
    if item.get("embedding_model") is not None:
        return item["embedding_model"] == model
    sequence = item.get("sequence")
    return isinstance(sequence, str) and bool(sequence) and hashlib.sha256(sequence.encode()).hexdigest() == sequence_hash


def _components(rows, support_scope="strict_family"):
    """Connected components prevent transitive group/homology/context double-counting."""
    parent = {r["evidence_id"]: r["evidence_id"] for r in rows}

    def root(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    seen = {}
    for row in rows:
        key = row["evidence_id"]
        tokens = [(field, row[field]) for field in ("group_id", "context_id", "support_evidence_binding")]
        if support_scope == "within_parent":
            hierarchy = _hierarchy(row.get("hierarchy"))
            tokens.append(("parent_context_cluster", (hierarchy["parent_id"], hierarchy["context_cluster_id"])))
        else:
            tokens.append(("antigen_family", row.get("hierarchy", {}).get("antigen_family", row["homology_group"])))
        for token in tokens:
            if token in seen:
                a, b = sorted((root(key), root(seen[token])))
                parent[b] = a
            else:
                seen[token] = key
    groups = {}
    for key in parent:
        groups.setdefault(root(key), []).append(key)
    return {key: _hash(sorted(members)) for members in groups.values() for key in members}


def retrieve_neighbors(query, records, channel_hits, config):
    """Return deterministic ranked evidence, raw gates, independent support and reasons.

    channel_hits has independent interface/sequence channel receipts. Each has a
    status (ok/missing/failed) and hits. Interface hits contain evidence_id and
    matches with explicit chain_namespace. Sequence hits contain evidence_id,
    score (cosine), metric='cosine'; the channel names its embedding_model.
    All candidate assignments and ranking use pre-action evidence only.
    """
    q = _query(query)
    cfg = _config(config, q)
    eligible, excluded, projected = _eligible(q, records)
    statuses, per_channel, rejected = {}, {name: {} for name in CHANNELS}, []
    for name in ("interface", "sequence"):
        channel = channel_hits.get(name, {"status": "missing", "hits": []})
        status = channel.get("status")
        if status not in {"ok", "missing", "failed"}:
            raise ValueError("Invalid channel status")
        if status != "ok" and channel.get("hits"):
            raise ValueError("Failed/missing channel cannot contain hits")
        statuses[name] = {key: copy.deepcopy(channel[key]) for key in
                          ("status", "reason", "producer_version", "embedding_model") if key in channel}
        if status != "ok":
            continue
        if not channel.get("producer_version"):
            raise ValueError("Scored channel requires producer_version")
        if name == "interface":
            grouped = {}
            for hit in channel.get("hits", []):
                key = hit.get("evidence_id")
                if key in eligible:
                    grouped.setdefault(key, []).extend(hit.get("matches", []))
            for key, assignments in grouped.items():
                hit, failures = _interface_hit(q, eligible[key], assignments)
                if hit is not None and q["kind"] == "complex":
                    per_channel[name][key] = hit
                rejected.extend({"evidence_id": key, "channel": name, **failure} for failure in failures)
        else:
            model = channel.get("embedding_model")
            for hit in channel.get("hits", []):
                key = hit.get("evidence_id")
                if key not in eligible:
                    continue
                if not model or not _sequence_binding(q, model, channel.get("query_sequence_sha256")) or not _sequence_binding(
                    eligible[key], model, hit.get("target_sequence_sha256")
                ):
                    rejected.append({"evidence_id": key, "channel": name, "reason": "embedding_model_mismatch"})
                    continue
                score = hit.get("score")
                if hit.get("metric") != "cosine" or not _number(score) or not -1 <= score <= 1:
                    raise ValueError("Invalid sequence cosine score")
                if key in per_channel[name] and score != per_channel[name][key]["score"]:
                    raise ValueError("Conflicting duplicate sequence scores")
                per_channel[name][key] = {"score": score, "distance": 1 - score, "metric": "cosine",
                                          "embedding_model": model}
    statuses["condition"] = {"status": "ok", "producer_version": "training_standardized_rms:v1",
                             "scaler_hash": cfg["scaler"]["scaler_hash"]}
    condition_details = {}
    for key, row in eligible.items():
        hit = _condition_hit(q, row, cfg["scaler"])
        condition_details[key] = hit
        if hit["score"] is not None:
            per_channel["condition"][key] = hit
    for name in CHANNELS:
        for rank, key in enumerate(sorted(per_channel[name], key=lambda k: (-per_channel[name][k]["score"], k)), 1):
            per_channel[name][key]["rank"] = rank
    neighbor_ids = set().union(*(set(hits) for hits in per_channel.values()))
    neighbors = []
    for key in sorted(neighbor_ids):
        row = eligible[key]
        ch = {name: per_channel[name].get(key) for name in CHANNELS}
        reasons = []
        if ch["interface"] is None:
            reasons.append("missing_role_verified_interface")
        else:
            if ch["interface"]["score"] < cfg["min_interface"]:
                reasons.append("interface_below_threshold")
            assignment = ch["interface"]["assignment"]
            if min(assignment["query_coverage"], assignment["target_coverage"]) < cfg["min_interface_coverage"]:
                reasons.append("interface_coverage_below_threshold")
        if ch["sequence"] is None:
            reasons.append("missing_comparable_sequence")
        elif q["mode"] == "exploit" and ch["sequence"]["distance"] > cfg["max_embedding_distance"]:
            reasons.append("sequence_too_distant")
        elif q["mode"] == "explore" and ch["sequence"]["distance"] < cfg["explore_min_embedding_distance"]:
            reasons.append("sequence_not_distant_for_exploration")
        condition = condition_details[key]
        if condition["distance"] is None or len(condition["used_features"]) < cfg["min_condition_features"]:
            reasons.append("insufficient_condition_features")
        elif condition["distance"] > cfg["max_condition_distance"]:
            reasons.append("condition_too_distant")
        neighbors.append({"evidence_id": key, "group_id": row["group_id"], "context_id": row["context_id"],
                          "homology_group": row["homology_group"], "channels": ch,
                          "condition_details": condition, "role_verified": ch["interface"] is not None,
                          "rrf_score": math.fsum(1 / (cfg["rrf_k"] + hit["rank"]) for hit in ch.values() if hit),
                          "raw_gate_pass": not reasons, "reasons": reasons,
                          "action_support_eligible": _action_support(row), "support_component_id": None,
                          "support_evidence_binding": _hash(row["action_support"]) if _action_support(row) else None})
        if "hierarchy" in row:
            neighbors[-1]["hierarchy"] = copy.deepcopy(row["hierarchy"])
    neighbors.sort(key=lambda x: (-x["rrf_score"], x["evidence_id"]))
    # Bound the usable neighborhood after raw gates; high-ranked invalid matches do
    # not crowd out valid evidence. Keep rejected candidates in the audit receipt.
    selected = [row for row in neighbors if row["raw_gate_pass"]][:cfg["top_k"]]
    support = [row for row in selected if row["action_support_eligible"]]
    components = _components(support, cfg.get("support_scope", "strict_family"))
    for row in neighbors:
        row["support_component_id"] = components.get(row["evidence_id"])
    count = len(set(components.values()))
    reasons = []
    if q["kind"] != "complex":
        reasons.append("complex_interface_required")
    if not selected:
        reasons.append("no_raw_gate_neighbors")
    if count < cfg["k"]:
        reasons.append("insufficient_independent_action_support")
    decision = "abstain" if reasons else "use"
    interfaces = [r["channels"]["interface"]["score"] for r in selected]
    distances = [r["channels"]["sequence"]["distance"] for r in selected]
    selected_ids = [r["evidence_id"] for r in selected]
    return {"schema": SCHEMA, "query_id": q["query_id"], "query_hash": _hash(q),
            "support_scope": cfg.get("support_scope", "strict_family"),
            "corpus_hash": _hash(projected), "config_hash": _hash(cfg),
            "scaler_hash": cfg["scaler"]["scaler_hash"], "channel_status": statuses,
            "neighbors": neighbors, "excluded_records": excluded, "rejected_hits": rejected,
            "decision": decision, "reasons": reasons, "independent_support_count": count,
            "support_group_ids": sorted({r["group_id"] for r in support}),
            "selected_ids": selected_ids, "exposed_ids": selected_ids if decision == "use" and q["mode"] == "exploit" else [],
            "use_for": "offline_exploration" if q["mode"] == "explore" else "actor_advice",
            "features": {"retrieval_interface_similarity": max(interfaces) if interfaces else None,
                         "retrieval_embedding_distance": min(distances) if distances else None,
                         "retrieval_effective_support": count}}


def _cosine(first, second):
    if not isinstance(first, list) or not isinstance(second, list) or not first or len(first) != len(second):
        raise ValueError("Embedding dimensions differ or embedding is empty")
    if any(not _number(x) for x in first + second):
        raise ValueError("Embedding values must be finite")
    first_norm, second_norm = math.hypot(*first), math.hypot(*second)
    if not first_norm or not second_norm:
        raise ValueError("Zero embedding cannot have cosine similarity")
    return max(-1.0, min(1.0, math.fsum((a / first_norm) * (b / second_norm) for a, b in zip(first, second))))


def collect_channel_hits(query, records, config, *, foldseek=None, embedder=None,
                         foldseek_version=None, chain_namespace=None):
    """Run independent providers once on the common filtered corpus, without retries.

    Existing FoldseekSearch requires 64-hex staged target names. We bind a separate
    staging hash to each record and map results explicitly, preserving shared files.
    The caller supplies verified binary version and emitted chain namespace; no
    namespace or role is inferred from a high similarity score. Existing ESM models
    encode one explicitly supplied sequence per record (no chain concatenation).
    """
    q = _query(query)
    _config(config, q)
    eligible, _, _ = _eligible(q, records)
    original = {r["evidence_id"]: r for r in records}
    result = {}
    if foldseek is None or not query.get("structure") or q["kind"] != "complex":
        result["interface"] = {"status": "missing", "reason": "interface_provider_or_complex_unavailable", "hits": []}
    else:
        if not foldseek_version or chain_namespace not in NAMESPACES:
            raise ValueError("Foldseek version and emitted chain namespace must be explicit")
        staging = {_hash({"evidence_id": key}): key for key in eligible if original[key].get("structure")}
        structures = {token: original[key]["structure"] for token, key in staging.items()}
        try:
            query_bytes = Path(query["structure"]["path"]).read_bytes()
            if hashlib.sha256(query_bytes).hexdigest() != query["structure"].get("sha256"):
                raise ValueError("Query structure hash mismatch")
            raw = foldseek.search_details(query["structure"]["path"], structures)
            hits = []
            for hit in raw:
                if hit["id"] not in staging:
                    raise ValueError("Unmapped staged Foldseek result")
                matches = [{**copy.deepcopy(row), "chain_namespace": chain_namespace} for row in hit["matches"]]
                hits.append({"evidence_id": staging[hit["id"]], "matches": matches})
            result["interface"] = {"status": "ok", "producer_version": foldseek_version, "hits": hits}
        except (RuntimeError, ValueError, OSError) as exc:
            result["interface"] = {"status": "failed", "producer_version": foldseek_version,
                                   "reason": type(exc).__name__ + ": " + str(exc), "hits": []}
    model = query.get("embedding_model")
    vector = query.get("embedding")
    try:
        if vector is None and embedder is not None and query.get("sequence"):
            vector, model = embedder.encode(query["sequence"]), embedder.model_id
        if vector is None or not model:
            result["sequence"] = {"status": "missing", "reason": "query_embedding_unavailable", "hits": []}
        else:
            hits, omitted = [], []
            for key in sorted(eligible):
                row = original[key]
                other, other_model = row.get("embedding"), row.get("embedding_model")
                if other is None and embedder is not None and row.get("sequence"):
                    other, other_model = embedder.encode(row["sequence"]), embedder.model_id
                if other is None or other_model != model:
                    omitted.append({"evidence_id": key, "reason": "missing_or_incompatible_embedding"})
                    continue
                hits.append({"evidence_id": key, "score": _cosine(vector, other), "metric": "cosine",
                             "target_sequence_sha256": hashlib.sha256(row["sequence"].encode()).hexdigest() if row.get("sequence") else None})
            result["sequence"] = {"status": "ok", "producer_version": model, "embedding_model": model,
                                  "query_sequence_sha256": hashlib.sha256(query["sequence"].encode()).hexdigest() if query.get("sequence") else None,
                                  "hits": hits, "omitted": omitted}
    except (RuntimeError, ValueError, OSError) as exc:
        result["sequence"] = {"status": "failed", "producer_version": model,
                              "reason": type(exc).__name__ + ": " + str(exc), "hits": []}
    return result
