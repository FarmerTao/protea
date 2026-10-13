"""Render completed, run-local sequence edges as optional evidence, never actions."""

import json
import math
from pathlib import Path

START = "=== LONG-TERM DESIGN MEMORY ==="
END = "=== CURRENT REFLECTION ==="


def render(history, parent_id, cycle, budget=4000):
    by = {x["candidate_id"]: x for x in history}
    if len(by) != len(history) or parent_id not in by:
        raise ValueError("Invalid history or parent")
    if any(x["cycle"] >= cycle for x in history):
        raise ValueError("Future or unfinished decision evidence")
    rows = []
    for x in history:
        if x["parent_id"] is None:
            continue
        p = by[x["parent_id"]]
        if p["cycle"] >= x["cycle"] or not all(math.isfinite(z["objective"]) for z in (p, x)):
            raise ValueError("Invalid completed edge")
        changes = [(i + 1, a, b) for i, (a, b) in enumerate(zip(p["sequence"], x["sequence"])) if a != b]
        if len(p["sequence"]) != len(x["sequence"]) or len(changes) != 1:
            raise ValueError("Expected one actual sequence edit")
        pos, old, new = changes[0]
        delta = x["objective"] - p["objective"]
        gate = x.get("metadata", {}).get("gate_passed", x.get("gate_passed"))
        gate = "pass" if gate is True else "fail" if gate is False else "unknown"
        duplicate = any(y["cycle"] < x["cycle"] and y["sequence"] == x["sequence"] for y in history)
        same = x["parent_id"] == parent_id
        line = (
            f"r{x['cycle'] + 1} parent=r{p['cycle'] + 1} same_parent={int(same)} "
            f"edit={old}{pos}{new} type={old}>{new} parent_loss={p['objective']:.6f} child_loss={x['objective']:.6f} "
            f"delta={delta:+.6f} gate={gate} admission={x.get('population_action', 'unknown')} repeat={int(duplicate)}"
        )
        rows.append((not (same and (delta >= 0 or duplicate)), -x["cycle"], line))
    if not rows:
        return None  # No evidence: preserve the original prompt byte for byte.
    text = (
        "THIS task; r0=initial, 1-based edits. Negative delta improves loss only. "
        "Gate and admission differ: quality_rejected is not usable success. "
        "Other-parent/position effects do not transfer automatically. same_parent=current parent. "
        "Optional observations; Agent chooses.\n"
    )
    # Exact full-sequence comparison, including reversions to another ancestor.
    # Warn before the decision; do not forbid repeats or replace Agent output.
    current = by[parent_id]["sequence"]
    repeats = []
    for item in history:
        old = item["sequence"]
        edits = [(i + 1, a, b) for i, (a, b) in enumerate(zip(current, old)) if a != b]
        if len(old) == len(current) and len(edits) == 1:
            pos, a, b = edits[0]
            repeats.append(f"{a}{pos}{b}->r{item['cycle'] + 1}")
    omitted_repeats = 0
    for repeat in repeats:
        line = "Full-sequence repeat if " + repeat + "; optional warning.\n"
        if len(text) + len(line) + 85 <= budget:
            text += line
        else:
            omitted_repeats += 1
    text += f"Repeat warnings omitted: {omitted_repeats}.\n"
    omitted = 0
    for _, _, line in sorted(rows):
        if len(text) + len(line) + 45 <= budget:
            text += line + "\n"
        else:
            omitted += 1
    text += f"Other edges omitted: {omitted}."
    if len(text) > budget:
        raise ValueError("Evidence budget too small")
    return text


class EvidenceSession:
    def __init__(self, original, *, task, directory):
        self.original, self.task, self.directory = original, Path(task), Path(directory)

    async def run(self, profile, prompt, **kwargs):
        if str(profile.role) != "design":
            return await self.original.run(profile, prompt, **kwargs)
        meta = kwargs["tool_context"].metadata
        if meta["task_id"] != self.task.name:
            raise ValueError("Wrong task")
        if prompt.count(START) != 1 or prompt.count(END) != 1:
            raise ValueError("Unexpected prompt boundary")
        before, rest = prompt.split(START)
        _, after = rest.split(END)
        history = json.loads((self.task / "search_history.json").read_text())
        evidence = render(history, meta["parent"]["candidate_id"], meta["cycle"])
        actual = prompt if evidence is None else before + START + "\n" + evidence + "\n\n" + END + after
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / "exact-evidence.jsonl").open("a") as f:
            f.write(
                json.dumps(
                    {
                        "cycle": meta["cycle"],
                        "task_id": meta["task_id"],
                        "parent_id": meta["parent"]["candidate_id"],
                        "text": evidence,
                        "characters": len(evidence or ""),
                        "replaced": evidence is not None,
                        "input_sha256": __import__("hashlib").sha256(prompt.encode()).hexdigest(),
                        "output_sha256": __import__("hashlib").sha256(actual.encode()).hexdigest(),
                    }
                )
                + "\n"
            )
        return await self.original.run(profile, actual, **kwargs)
