"""Evidence-grounded explanation inputs and bounded readable observations."""

from copy import deepcopy


def capture_candidate_evidence(raw):
    """Preserve reported evidence before Harness search normalization drops metadata."""
    cand = raw.get("candidate") if isinstance(raw.get("candidate"), dict) else raw
    meta = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else cand.get("metadata") or {}
    evaluation = raw.get("evaluation") if isinstance(raw.get("evaluation"), dict) else cand
    fields = (
        "hypothesis",
        "strategy",
        "analysis",
        "reasoning_summary",
        "structure_analysis",
        "sequence_analysis",
        "gate_evidence",
        "loss",
        "quality_check",
        "developability_evidence",
    )
    return deepcopy(
        dict(
            source="candidate_record",
            metrics=evaluation.get("metrics") or {},
            **{k: meta[k] for k in fields if k in meta},
        )
    )


def explanation_lines(record, data, *, comparable):
    from .evidence_cards import brief, number, obj

    evidence = obj(record.get("biological_evidence"))
    metrics = obj(evidence.get("metrics"))
    parent_metrics = obj(obj(record.get("parent_biological_evidence")).get("metrics"))
    lines = []
    hypothesis = evidence.get("hypothesis") or evidence.get("strategy")
    if hypothesis:
        lines.append("Design intent (agent hypothesis, unverified): " + brief(hypothesis, 190))
    # Generic coding/tool agents can supply this in result; no transcript extraction.
    result = obj(data.get("result"))
    analysis = (
        data.get("analysis") or result.get("analysis") or evidence.get("analysis") or evidence.get("reasoning_summary")
    )
    if analysis:
        claim = obj(analysis)
        summary = claim.get("summary") if claim else analysis
        source = brief(claim.get("source"), 50) or "agent"
        lines.append(f"Recorded interpretation ({source}; not independently verified): " + brief(summary, 190))
    for key in ("structure_analysis", "sequence_analysis"):
        if evidence.get(key):
            lines.append(f"Recorded {key} (unverified): " + brief(evidence[key], 150))
    gate = obj(evidence.get("gate_evidence"))
    contacts = []
    fraction = metrics.get("cdr_contact_fraction", gate.get("cdr_contact_fraction"))
    if number(fraction) and 0 <= fraction <= 1:
        contacts.append(f"{fraction:.1%} of binder interface residues lie in CDRs")
    for key, label in [
        ("contacted_hotspots", "contacted target hotspots"),
        ("missed_hotspots", "missed target hotspots"),
    ]:
        if isinstance(gate.get(key), list):
            contacts.append(f"{len(gate[key])} {label}")
    if contacts:
        lines.append(
            "Structure [metrics/gate_evidence]: "
            + "; ".join(contacts)
            + "; predicted contact geometry, not binding proof."
        )
    definitions = [
        ("iptm", "interface confidence"),
        ("ipsae", "aligned-error interface score"),
        ("binder_rmsd", "pose deviation in angstroms"),
        ("loglikelihood", "sequence-model compatibility"),
    ]
    descriptions = []
    for key, meaning in definitions:
        after, before = metrics.get(key), parent_metrics.get(key)
        if not number(after):
            continue
        value = f"{after:.3g}"
        if comparable and number(before):
            value = f"{before:.3g}->{after:.3g} ({'increased' if after > before else 'decreased' if after < before else 'unchanged'})"
        descriptions.append(f"{meaning} ({key}) {value}")
    if descriptions:
        lines.append("Measured proxies [metrics]: " + "; ".join(descriptions[:3]) + "; these do not measure affinity.")
    parent, child = record.get("parent_sequence"), record.get("child_sequence")
    if isinstance(parent, str) and isinstance(child, str) and len(parent) == len(child):
        # Discrete sequence chemistry; do not infer structural consequences or solubility.
        changes = [(i, a, b) for i, (a, b) in enumerate(zip(parent, child), 1) if a != b]
        polar, nonpolar = set("STNQ"), set("AVILMFWPG")
        shifts = [f"{a}{i}{b}" for i, a, b in changes if a in polar and b in nonpolar]
        if shifts:
            lines.append(
                "Sequence [parent/child]: "
                + ", ".join(shifts[:4])
                + " changes uncharged polar to nonpolar residues; packing/contact effects remain untested."
            )
    loss = obj(evidence.get("loss"))
    components = obj(loss.get("components"))
    contributions = [(k, obj(v).get("contribution")) for k, v in components.items()]
    contributions = [(k, v) for k, v in contributions if number(v)]
    if contributions and number(loss.get("loss")):
        top = sorted(contributions, key=lambda x: (-abs(x[1]), x[0]))[:2]
        lines.append(
            "Score accounting [loss.components]: largest recorded structural contributions: "
            + ", ".join(f"{brief(k, 30)}={v:.3g}" for k, v in top)
            + "; arithmetic terms, not causal mechanisms."
        )
    elif evidence or not lines:
        lines.append(
            "Score explanation: no complete weighted decomposition supplied; total score alone cannot establish a biological mechanism."
        )
    return lines
