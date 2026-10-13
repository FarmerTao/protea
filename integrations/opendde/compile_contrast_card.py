"""Compile a caller-selected, reviewed contrast case into an unpublished card.

No retrieval, model judgment, folding, or memory publication occurs here.
The expected packet digest must come from the preceding evidence review.
"""

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

AMINO_ACIDS = re.compile(r"[ACDEFGHIKLMNPQRSTVWY]+")
IDENTIFIER = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def edits(before, after):
    if not isinstance(before, str) or not isinstance(after, str):
        raise ValueError("Sequences must be strings")
    if not AMINO_ACIDS.fullmatch(before) or not AMINO_ACIDS.fullmatch(after) or len(before) != len(after):
        raise ValueError("Expected equal-length amino-acid sequences")
    return [{"position_1based": i + 1, "from": a, "to": b} for i, (a, b) in enumerate(zip(before, after)) if a != b]


def pair_delta(parent, child):
    if child["parent_id"] != parent["candidate_id"] or parent["cycle"] >= child["cycle"]:
        raise ValueError("Broken parent relation or chronology")
    values = [parent["objective"], child["objective"]]
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in values):
        raise ValueError("Losses must be finite numbers")
    return values[1] - values[0]


def render(packet, target):
    if not IDENTIFIER.fullmatch(target) or packet["target"] != target or not IDENTIFIER.fullmatch(packet["id"]):
        raise ValueError("Explicit target or evidence identifier mismatch")
    if packet["evidence_kind"] != "real_executed_computational_fold_loss_not_wet_lab":
        raise ValueError("Expected reviewed computational-loss evidence")
    records = packet["records"]
    dp, dc, rp, rc = [records[k] for k in ("donor_parent", "donor_child", "recipient_parent", "recipient_child")]
    change = edits(dp["sequence"], dc["sequence"])
    if len(change) != 1 or edits(rp["sequence"], rc["sequence"]) != change or packet["edit"] != change:
        raise ValueError("Expected the same single substitution in both observations")
    background = edits(dp["sequence"], rp["sequence"])
    if not background or background != packet["parent_background_difference"]:
        raise ValueError("Parent background difference is absent or inconsistent")
    positive, negative = pair_delta(dp, dc), pair_delta(rp, rc)
    if not positive < 0 < negative:
        raise ValueError("This contrast template requires opposite observed loss signs")
    for key, actual in (("donor_delta", positive), ("recipient_delta", negative)):
        claimed = packet[key]
        if (
            type(claimed) not in (int, float)
            or not math.isfinite(claimed)
            or not math.isclose(claimed, actual, rel_tol=0, abs_tol=1e-12)
        ):
            raise ValueError("Declared loss difference disagrees with records")
    proof = packet["execution_audit"]
    if not all(proof.get(k) is True for k in ("exact_execution", "source_precedes_action", "source_improved")):
        raise ValueError("Execution proof is incomplete")
    mutation = change[0]
    action = proof["action"]
    if (
        proof["candidate_id"] != rc["candidate_id"]
        or action["source_parent_id"] != dp["candidate_id"]
        or action["source_child_id"] != dc["candidate_id"]
        or action["parent_id"] != rp["candidate_id"]
        or action["sequence"] != rc["sequence"]
        or action["edit"] != [mutation["position_1based"] - 1, mutation["from"], mutation["to"]]
        or dc["cycle"] >= rc["cycle"]
    ):
        raise ValueError("Execution proof disagrees with recorded action")
    label = f"{mutation['from']}{mutation['position_1based']}{mutation['to']}"
    if len(background) == 1:
        difference = background[0]
        donor = f"{difference['from']}{difference['position_1based']}"
        recipient = f"{difference['to']}{difference['position_1based']}"
        caveat = f"the residue-{difference['position_1based']} difference alone is not evidence of causality."
    else:
        donor = sha(dp["sequence"].encode())[:12]
        recipient = sha(rp["sequence"].encode())[:12]
        caveat = f"the {len(background)} parent differences are not evidence of causality."
    content = (
        f"{target} / {packet['id']}: {label} reduced predicted loss on the {donor} donor parent "
        f"but increased it on the {recipient} recipient. Consider {label} as a trial edit when legal, "
        "preserving both measured outcomes and the exact parent identity. "
        f"Benefit on the current parent is unvalidated; {caveat}"
    )
    if len(content.split()) > 80 or len(content.encode()) > 2000:
        raise ValueError("Card exceeds the declared presentation budget")
    return {
        "id": f"compiled-{packet['id']}-contrast",
        "target": target,
        "status": "unpublished_candidate",
        "content": content,
        "content_sha256": sha(content.encode()),
        "evidence_ref": packet["id"],
        "word_count": len(content.split()),
        "parent_differences": background,
        "loss_differences": [positive, negative],
        "observations": [
            {
                "parent_sequence_sha256": sha(parent["sequence"].encode()),
                "child_sequence_sha256": sha(child["sequence"].encode()),
                "parent_id": parent["candidate_id"],
                "child_id": child["candidate_id"],
                "edit": mutation,
                "parent_loss": parent["objective"],
                "child_loss": child["objective"],
                "loss_delta": delta,
            }
            for parent, child, delta in ((dp, dc, positive), (rp, rc, negative))
        ],
        "selection_method": "caller-selected reviewed case; deterministic rendering, no new Laya judgment",
        "production_publication": False,
        "no_effectiveness_claim": True,
    }


def context_for_parent(card, *, target, parent_sequence):
    """Return an exact-sequence historical fact for a judge; never enforce an action.

    Sequence equality is not evidence of equal evaluation protocols. This helper
    does not publish, veto, transfer an edit, or infer an outcome on a new parent.
    """
    if target != card.get("target"):
        raise ValueError("Target mismatch")
    if not isinstance(parent_sequence, str) or not AMINO_ACIDS.fullmatch(parent_sequence):
        raise ValueError("Expected an amino-acid parent sequence")
    parent_sha = sha(parent_sequence.encode())
    matches = [row for row in card.get("observations", []) if row["parent_sequence_sha256"] == parent_sha]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("Expected one observation for the exact parent")
    observation = matches[0]
    mutation = observation["edit"]
    label = f"{mutation['from']}{mutation['position_1based']}{mutation['to']}"
    content = (
        f"{target} / {card['evidence_ref']}: This exact parent sequence was previously evaluated. "
        f"{label} changed predicted loss by {observation['loss_delta']:+.9f} "
        f"({observation['parent_loss']:.9f} to {observation['child_loss']:.9f}; lower is better). "
        "Opposite-sign evidence concerns a different parent. Evaluation protocol equivalence is unverified; "
        "this historical observation does not guarantee a future result."
    )
    return {
        "target": target,
        "evidence_ref": card["evidence_ref"],
        "match": "exact_parent_sequence",
        "observation": dict(observation),
        "content": content,
        "evaluation_protocol_verified": False,
        "production_publication": False,
    }


def compile_card(packet_path, *, expected_sha256, source_root, target):
    raw = packet_path.read_bytes()
    if sha(raw) != expected_sha256:
        raise ValueError("Packet changed after review")
    packet = json.loads(raw)
    root = source_root.resolve()
    if not packet.get("sources"):
        raise ValueError("Missing source provenance")
    for name, expected in packet["sources"].items():
        if Path(name).is_absolute():
            raise ValueError("Source paths must be relative to the evidence root")
        path = (root / name).resolve()
        path.relative_to(root)  # Reject parent traversal and escaping symlinks.
        if sha(path.read_bytes()) != expected:
            raise ValueError("Source file changed after review")
    return {**render(packet, target), "evidence_sha256": expected_sha256, "sources": packet["sources"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    card = compile_card(
        args.packet, expected_sha256=args.expected_sha256, source_root=args.source_root, target=args.target
    )
    with args.out.open("x") as stream:
        stream.write(json.dumps(card, indent=2) + "\n")
    print(json.dumps({"content_sha256": card["content_sha256"], "words": card["word_count"], "published": False}))
