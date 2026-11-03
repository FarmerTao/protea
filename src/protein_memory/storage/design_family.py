"""Evidence-backed cases for explicitly defined families of protein designs.

Membership is supplied, never inferred from score or a persuasive model summary.
Geometry is recomputed from archived structures; missing observations stay missing.
"""

import math
from collections import Counter
from statistics import median

from ..retrieval.interactions import _load_residues, extract_interface_interactions
from .mv2 import digest
from .serialization import canonical


def structure_refs(record):
    refs = list(record.get("artifact_refs", []))
    if record.get("structure_path"):
        refs.insert(0, dict(kind="structure", locator=record["structure_path"], chain_roles=record.get("chain_roles")))
    seen = set()
    for ref in refs:
        source = ref.get("locator") or ref.get("path")
        if ref.get("kind") == "structure" and source and source not in seen:
            seen.add(source)
            yield dict(ref, locator=source)


def distribution(values):
    values = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)]
    return dict(n=len(values), min=min(values), median=median(values), max=max(values)) if values else dict(n=0)


def _summarize_family(memory, member_ids, *, title, definition, cluster_proof, residue_mapping_confirmed=False):
    if not isinstance(member_ids, list) or not member_ids or any(not isinstance(i, str) for i in member_ids):
        raise ValueError("Explicit nonempty member_ids required")
    if len(member_ids) != len(set(member_ids)):
        raise ValueError("Duplicate members would bias evidence counts")
    if not isinstance(title, str) or not title.strip() or not isinstance(definition, str) or not definition.strip():
        raise ValueError("Explicit family title and membership definition required")
    if type(residue_mapping_confirmed) is not bool:
        raise ValueError("residue_mapping_confirmed must be boolean")
    rows = [memory.get_case(i) for i in member_ids]
    if any(r is None for r in rows):
        raise ValueError("Unknown member in this owner namespace")
    if any(r.get("case_kind") != "protein_design" for r in rows):
        raise ValueError("Members must be original protein_design observations, not families or transcripts")
    scopes = {(r.get("target"), r.get("protocol")) for r in rows}
    if len(scopes) != 1 or not all(next(iter(scopes))):
        raise ValueError("Family members require one explicit target and evaluation protocol")
    target, protocol = next(iter(scopes))
    if len({canonical(r.get("conditions", {})) for r in rows}) != 1:
        raise ValueError("Family members require matching explicit design conditions")
    members, structures, assets, refs, sequences = [], {}, {}, {}, []
    for row in sorted(rows, key=lambda r: r["id"]):
        ev = row.get("biological_evidence") or {}
        outcome = row.get("outcome") or {}
        parent, child = row.get("parent_sequence"), row.get("child_sequence") or row.get("sequence")
        if child:
            sequences.append(dict(member_id=row["id"], sequence=child))
        edits = (
            [f"{a}{i}{b}" for i, (a, b) in enumerate(zip(parent, child), 1) if a != b]
            if parent and child and len(parent) == len(child)
            else None
        )
        item = dict(
            case_id=row["id"],
            source_record_sha256=digest(row),
            candidate_id=row.get("candidate_id"),
            outcome=outcome,
            edits_1based=edits,
            design_hypothesis=ev.get("hypothesis"),
            parent_candidate_id=row.get("parent_candidate_id"),
            lineage_status=row.get("lineage_status"),
            edit_comparison="actual_sequence_diff" if edits is not None else "unavailable",
            action_name=(row.get("action") or {}).get("name"),
            recorded_metrics=ev.get("metrics", {}),
            recorded_gate=ev.get("gate_evidence", {}),
            structure_keys=[],
        )
        for ref in structure_refs(row):
            source = ref["locator"]
            # Resolution verifies content hashes and never reads arbitrary live paths.
            asset = row.get("_artifacts", {}).get(source)
            if not asset:
                raise ValueError("Member structure lacks archived evidence")
            roles = ref.get("chain_roles") or row.get("chain_roles") or {}
            key = digest(dict(sha256=asset["sha256"], chain_roles=roles))
            item["structure_keys"].append(key)
            if key not in structures:
                path = memory._materialize(row, source)
                profile = dict(sha256=asset["sha256"], chain_roles=roles, member_ids=[], status="unavailable")
                try:
                    geometry = extract_interface_interactions(
                        path,
                        binder_chains=[k for k, v in roles.items() if v == "binder"],
                        target_chains=[k for k, v in roles.items() if v in {"antigen", "target"}],
                    )
                    signature = sorted(
                        (v["chain"], v["seqid"], v["icode"], v["resname"])
                        for v in _load_residues(path)
                        if roles.get(v["chain"]) in {"antigen", "target"}
                    )
                    profile.update(status="measured", geometry=geometry, target_residue_signature=digest(signature))
                except (ValueError, OSError) as exc:
                    profile["reason"] = str(exc)
                structures[key] = profile
            structures[key]["member_ids"].append(row["id"])
            # Stable aliases avoid collisions when different source records reused a path.
            alias = "family-asset:" + key
            assets[alias] = asset
            refs[alias] = dict(kind="structure", locator=alias, role="family_member_complex", chain_roles=roles)
        item["structure_status"] = "referenced" if item["structure_keys"] else "missing"
        members.append(item)
    measured = {k: v for k, v in structures.items() if v["status"] == "measured"}
    geometry_ranges = {
        name: distribution([v["geometry"]["counts"].get(name) for v in measured.values()])
        for name in sorted({name for v in measured.values() for name in v["geometry"]["counts"]})
    }
    geometry_ranges["binder_interface_residues"] = distribution(
        [len(v["geometry"]["contact_binder_residues"]) for v in measured.values()]
    )
    geometry_ranges["target_interface_residues"] = distribution(
        [len(v["geometry"]["contact_target_residues"]) for v in measured.values()]
    )
    occupancy = []
    if residue_mapping_confirmed and measured:
        if len({v["target_residue_signature"] for v in measured.values()}) != 1:
            raise ValueError(
                "Target sequence/chain/residue numbering differs; supply an alignment before residue comparison"
            )
        counts = Counter(x for v in measured.values() for x in set(v["geometry"]["contact_target_residues"]))
        occupancy = [
            dict(residue=x, structures=n, denominator=len(measured))
            for x, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
    metric_names = sorted({k for m in members for k in m["recorded_metrics"]})
    gate_groups = {
        label: [m["case_id"] for m in members if m["outcome"].get("gate_passed") is value]
        for label, value in [("passed", True), ("failed", False), ("unknown", None)]
    }
    counterexamples = [m["case_id"] for m in members if m["outcome"].get("gate_passed") is False]
    analysis = dict(
        method="design-family-geometry-v1",
        member_count=len(members),
        unique_structures=len(structures),
        analyzed_unique_structures=len(measured),
        missing_structure_members=[m["case_id"] for m in members if not m["structure_keys"]],
        geometry_ranges=geometry_ranges,
        recorded_metric_ranges={k: distribution([m["recorded_metrics"].get(k) for m in members]) for k in metric_names},
        gate_groups=gate_groups,
        counterexample_member_ids=counterexamples,
        target_contact_occupancy=occupancy,
        residue_mapping_confirmed=residue_mapping_confirmed,
        comparison_status="explicit_shared_residue_mapping"
        if residue_mapping_confirmed
        else "residue_comparison_withheld_no_mapping",
        structures=structures,
        limitations=[
            "Selected family, not a population estimate or a learned causal rule.",
            "Unique structure hashes and chain roles define the geometry denominator; duplicated members do not add structural support.",
            "Static distance heuristics identify proximity candidates, not confirmed hydrogen bonds, salt bridges or affinity.",
            "No superposition, CDR conformation RMSD, buried surface area, solvent or dynamics analysis performed.",
            "Recorded gate and confidence metrics are retained separately from recomputed geometry.",
        ],
    )
    record = dict(
        case_kind="protein_design_family",
        schema="protein_design_family_v1",
        title=title,
        description=definition,
        target=target,
        protocol=protocol,
        namespace=memory.namespace,
        membership=dict(
            definition=definition,
            selection="foldseek_native_interface_cluster",
            source_case_ids=sorted(member_ids),
            cluster_proof=cluster_proof,
        ),
        members=members,
        sequences=sequences,
        artifact_refs=list(refs.values()),
        _artifacts=assets,
        structure_analysis=analysis,
    )
    record["id"] = "interface-case-" + digest(record)[:24]
    return record


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _value(value):
    return f"{value:.4f}" if _number(value) else "unavailable"


def _delta(member):
    outcome = member.get("outcome", {})
    child, parent = outcome.get("objective"), outcome.get("parent_objective")
    return child - parent if _number(child) and _number(parent) else None


def _short(value, limit):
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def family_card(record):
    """Self-contained action/outcome evidence; no follow-up lookup is needed."""
    if record.get("membership", {}).get("cluster_proof", {}).get("method") != "foldseek-easy-interfacecluster-v1":
        return f"Unqualified historical design cohort {record['id']}: no native interface cluster proof; not a valid interface case."
    a = record["structure_analysis"]
    members = sorted(record.get("members", []), key=lambda m: m["case_id"])
    scopes = {
        (m.get("outcome", {}).get("objective_key", "objective"), m.get("outcome", {}).get("direction")) for m in members
    }
    key, direction = next(iter(scopes)) if len(scopes) == 1 else ("mixed", "unknown")
    comparable = direction in {"lower", "higher"} and len(scopes) == 1
    sign = 1 if direction == "lower" else -1
    scored = [m for m in members if _number(m.get("outcome", {}).get("objective"))]
    paired = [m for m in members if _delta(m) is not None] if comparable else []
    improved = [m for m in paired if sign * _delta(m) < 0]
    worsened = [m for m in paired if sign * _delta(m) > 0]
    gates = a["gate_groups"]
    lines = [
        f"Interface case {record['id']} (native Foldseek interface cluster)",
        f"Scope: {_short(record['target'], 60)}; {_short(record['protocol'], 80)}; {key}, {direction} is better.",
        f"Evidence: {a['member_count']} members; {a['unique_structures']} unique structures. "
        f"Gate {len(gates['passed'])} pass/{len(gates['failed'])} fail/{len(gates['unknown'])} unknown.",
    ]
    if comparable and scored:
        values = [m["outcome"]["objective"] for m in scored]
        lines.append(
            f"All scored members ({len(values)}): {key} min/median/max="
            f"{min(values):.4f}/{median(values):.4f}/{max(values):.4f}. "
            f"Paired: {len(improved)} improved/{len(worsened)} worsened/"
            f"{len(paired) - len(improved) - len(worsened)} tied; {len(members) - len(paired)} unpaired."
        )
    else:
        lines.append("Comparable family score summary unavailable; member results below keep their own scope.")
    selected = []

    def add(member):
        if member is not None and member not in selected:
            selected.append(member)

    eligible = [m for m in scored if m["outcome"].get("gate_passed") is True]
    if comparable and eligible:
        add(min(eligible, key=lambda m: (sign * m["outcome"]["objective"], m["case_id"])))
    # Preserve both gate failures and worsening outcomes rather than only successes.
    failures = [m for m in members if m.get("outcome", {}).get("gate_passed") is False]
    if failures:
        add(failures[0])
    if worsened:
        add(max(worsened, key=lambda m: (sign * _delta(m), m["case_id"])))
    for member in members:
        if len(selected) >= 3:
            break
        add(member)
    lines.append(
        f"Representative actions/results: {len(selected)}/{len(members)} members shown "
        "(best gate-pass, gate-fail, worst paired change, then stable IDs); remaining members are in aggregates only."
    )
    for m in selected:
        o = m.get("outcome", {})
        edits = m.get("edits_1based")
        action = (
            ("root/no parent" if m.get("lineage_status") == "root" else "sequence diff unavailable")
            if edits is None
            else ",".join(edits) or "no sequence change"
        )
        gate = {True: "pass", False: "fail"}.get(o.get("gate_passed"), "unknown")
        lines.append(
            f"- {_short(m.get('candidate_id') or m['case_id'], 48)} "
            f"from {_short(m.get('parent_candidate_id') or 'unavailable', 48)}: "
            f"edits={_short(action, 80)}; "
            f"{o.get('objective_key', 'objective')} {_value(o.get('parent_objective'))}"
            f"->{_value(o.get('objective'))}, delta={_value(_delta(m))}; "
            f"gate={gate} ({_short(o.get('gate_reason') or 'reason unavailable', 42)})."
        )
    d = a.get("geometry_ranges", {}).get("binder_interface_residues", {})
    if d.get("n"):
        lines.append(f"Measured binder interface residues: {d['min']}..{d['max']} across {d['n']} unique structures.")
    lines.append(
        "Edits use 1-based candidate-sequence positions. Delta=child-parent. "
        "Different parents are not controlled comparisons; joint edits do not isolate site effects. "
        "Same interface class does not imply equal contacts or benefit; predicted outcomes, not binding validation."
    )
    # Keep the entire decision evidence. The caller enforces its total prompt budget;
    # never slice off a failed representative or the limitations to fit a card.
    return "\n".join(lines)


def _proof(receipt, group):
    return {
        **{
            key: receipt[key]
            for key in ("method", "foldseek_version", "binary_sha256", "parameters", "cluster_tsv_sha256")
        },
        **group,
        "source_record_hashes": {i: receipt["source_record_hashes"][i] for i in group["case_ids"]},
        "membership_semantics": "native representative-based set-cover; not an all-pairs similarity guarantee",
    }


def build_family(memory, member_ids, *, title, definition, residue_mapping_confirmed=False, interface_min=0.5):
    """The old manual entry point now requires native clustering to accept one case."""
    from ..retrieval.interface_clustering import cluster_records

    receipt = cluster_records(memory, member_ids, interface_min=interface_min)
    if receipt["excluded"] or len(receipt["groups"]) != 1 or set(receipt["groups"][0]["case_ids"]) != set(member_ids):
        raise ValueError(
            "Requested members are not one native interface cluster; use cluster_design_cases to create separate cases"
        )
    return _summarize_family(
        memory,
        member_ids,
        title=title,
        definition=definition,
        cluster_proof=_proof(receipt, receipt["groups"][0]),
        residue_mapping_confirmed=residue_mapping_confirmed,
    )


def build_cluster_cases(memory, member_ids, *, title, definition, residue_mapping_confirmed=False, interface_min=0.5):
    from ..retrieval.interface_clustering import cluster_records

    receipt = cluster_records(memory, member_ids, interface_min=interface_min)
    cases = []
    for group in receipt["groups"]:
        cases.append(
            _summarize_family(
                memory,
                group["case_ids"],
                title=title,
                definition=definition,
                cluster_proof=_proof(receipt, group),
                residue_mapping_confirmed=residue_mapping_confirmed,
            )
        )
    excluded = receipt["excluded"]
    included = sorted({i for group in receipt["groups"] for i in group["case_ids"]})
    return dict(
        cases=cases,
        clustering=receipt,
        excluded=excluded,
        requested_member_count=len(member_ids),
        included_member_count=len(included),
        excluded_member_count=len(excluded),
        coverage_status="partial" if excluded else "complete",
    )
