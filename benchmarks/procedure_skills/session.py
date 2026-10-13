"""Frozen historical facts, alternative summaries, no action override."""

import hashlib
import json
from pathlib import Path


class FrozenProcedureSession:
    def __init__(self, original, *, task, directory, card, workflow):
        self.original, self.task, self.directory = original, Path(task), Path(directory)
        self.card, self.workflow = card, workflow
        assert hashlib.sha256(card["content"].encode()).hexdigest() == card["content_sha256"]
        assert card["target"] == workflow.target
        assert card["objective"] == "loss" and workflow.minimize and workflow.objective_key == "loss"
        assert len(card["content"].encode()) <= 24000

    async def run(self, profile, prompt, **kwargs):
        if str(profile.role) != "design":
            return await self.original.run(profile, prompt, **kwargs)
        ctx = kwargs["tool_context"].metadata
        if ctx["task_id"] != self.task.name:
            raise ValueError("Wrong task identity")
        evaluation = json.loads((self.task / "protea-evaluation.json").read_text())
        # Actual scoring binding is checked after initial evidence is registered.
        reference = json.loads(json.dumps(self.card["evaluation"]))
        actual_hash = evaluation["settings"].pop("workflow_sha256")
        if actual_hash != hashlib.sha256((self.task / "workflow.json").read_bytes()).hexdigest():
            raise ValueError("Current workflow binding mismatch")
        reference["settings"].pop("workflow_sha256")
        if evaluation != reference:
            raise ValueError("Frozen history and current scoring protocol differ")
        added = "\n\nFrozen historical memory (unvalidated; you may reject every suggestion):\n" + self.card["content"]
        actual = prompt + added
        event = dict(
            cycle=ctx["cycle"],
            arm=self.card["arm"],
            fact_sha256=self.card["fact_sha256"],
            card_sha256=self.card["content_sha256"],
            extra_bytes=len(added.encode()),
            parent=ctx["parent"]["candidate_id"],
            prompt_sha256=hashlib.sha256(actual.encode()).hexdigest(),
        )
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / "frozen-memory-offers.jsonl").open("a") as f:
            f.write(json.dumps(event) + "\n")
        result = await self.original.run(profile, actual, **kwargs)
        body = result.model_dump(mode="json") if hasattr(result, "model_dump") else result
        encoded = json.dumps(body, default=str)
        with (self.directory / "frozen-memory-decisions.jsonl").open("a") as f:
            f.write(
                json.dumps(
                    dict(
                        cycle=ctx["cycle"],
                        mentioned_ids=[i for i in self.card["skill_ids"] if i in encoded],
                        output_unmodified=True,
                    )
                )
                + "\n"
            )
        return result
