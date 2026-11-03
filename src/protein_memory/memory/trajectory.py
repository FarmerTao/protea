"""Tool-boundary trajectory recording for any agent that calls protein design tools.

A coding agent does not hand us a lineage. The recorder derives it from what the tools
actually consumed and produced: an attempt's parent is the earlier attempt (or the
session root) whose output sequence / structure hash appears among its inputs. Nothing
the agent says about itself is evidence. Sessions with any unresolved or merged lineage
are never turned into a replayable tree.

Records are immutable MV2 frames (one per attempt), so a session can be rebuilt after a
restart. Trees use the existing Dream format, so replay, the verifier and DreamStore
are shared with the OpenDDE harness path.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
import uuid

from protein_memory.storage.mv2 import digest, safe_id

OBJECTIVE_FIELDS = {"metric", "direction", "evaluator", "evaluator_version", "cost_unit"}
MAX_SMALL_BYTES = 8000  # params / observation / per-input payloads stay small; files go by hash


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def small(value, name):
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)
    if len(raw.encode()) > MAX_SMALL_BYTES:
        raise ValueError(f"{name} exceeds {MAX_SMALL_BYTES} bytes; store files by hash")
    return json.loads(raw)


def molecule(value, name):
    """A sequence and/or structure reference. Structure content is referenced by sha256."""
    if not isinstance(value, dict) or not set(value) <= {"sequence", "structure_sha256"}:
        raise ValueError(f"{name} must be {{sequence?, structure_sha256?}}")
    out = {}
    if value.get("sequence") is not None:
        if not isinstance(value["sequence"], str) or not value["sequence"].strip():
            raise ValueError(f"{name}.sequence must be a non-empty string")
        out["sequence"] = value["sequence"].strip().upper()
    if value.get("structure_sha256") is not None:
        h = value["structure_sha256"]
        if not isinstance(h, str) or len(h) != 64 or any(c not in "0123456789abcdef" for c in h):
            raise ValueError(f"{name}.structure_sha256 must be lowercase hex sha256")
        out["structure_sha256"] = h
    return out


def identity_keys(value):
    keys = set()
    if value.get("sequence"):
        keys.add("seq:" + hashlib.sha256(value["sequence"].encode()).hexdigest())
    if value.get("structure_sha256"):
        keys.add("struct:" + value["structure_sha256"])
    return keys


def protocol_id(objective):
    """Attempts are comparable only under one metric, direction, evaluator and cost unit."""
    if not isinstance(objective, dict) or set(objective) != OBJECTIVE_FIELDS:
        raise ValueError("objective needs exactly: " + ", ".join(sorted(OBJECTIVE_FIELDS)))
    if objective["direction"] not in ("higher", "lower"):
        raise ValueError("objective.direction must be higher or lower")
    for name in OBJECTIVE_FIELDS - {"direction"}:
        if not isinstance(objective[name], str) or not objective[name].strip():
            raise ValueError(f"objective.{name} must be a non-empty string")
    return "trajectory-v1:" + digest(objective)[:24]


class TrajectoryStore:
    """Called under LocalService.lock, like DreamStore."""

    def __init__(self, archive, project, owner, dream):
        self.archive, self.project, self.owner, self.dream = archive, project, owner, dream

    def _put(self, kind, ident, value, text):
        return self.archive.put("agent", self.owner, kind, ident, value, text=text)

    def _get(self, kind, ident):
        row = self.archive.get("agent", self.owner, kind, ident)
        if row is None:
            legacy = {"trajectory_session": "attempt_session", "trajectory_close": "attempt_close"}.get(kind)
            if legacy:
                row = self.archive.get("agent", self.owner, legacy, ident)
                if row and "attempts" in row:
                    row = dict(row, steps=row["attempts"])
        return row

    def open(self, target, objective, root, root_utility, *, root_observation=None, session_id=None, protocol=None):
        if not isinstance(target, str) or not target.strip():
            raise ValueError("target required")
        derived_protocol = protocol_id(objective)
        protocol = protocol or derived_protocol
        if not isinstance(protocol, str) or not protocol.strip():
            raise ValueError("protocol must be non-empty")
        root = molecule(root, "root")
        if not root:
            raise ValueError("root needs a sequence or structure_sha256")
        if not finite(root_utility):
            raise ValueError("root_utility must be a finite number measured by the evaluator")
        ident = safe_id(session_id or "s-" + uuid.uuid4().hex[:20])
        record = dict(
            id=ident,
            target=target,
            objective=dict(objective),
            protocol=protocol,
            root=root,
            root_utility=root_utility,
            root_observation=small(root_observation or {}, "root_observation"),
        )
        old = self._get("trajectory_session", ident)
        if old is not None:
            if {k: v for k, v in old.items() if k != "created"} != record:
                raise ValueError("Session ID reused for a different root or objective")
            return dict(session_id=ident, protocol=protocol, status="exists")
        self._put(
            "trajectory_session", ident, dict(record, created=time.time()), "Trajectory session " + ident + " " + target
        )
        return dict(session_id=ident, protocol=protocol, status="opened")

    def _session(self, session_id):
        session = self._get("trajectory_session", safe_id(session_id))
        if session is None:
            raise ValueError("Unknown attempt session")
        return session

    def steps(self, session_id):
        rows = self.archive.records(
            "agent", self.owner, "trajectory_step", session_id=session_id
        )
        legacy = self.archive.records("agent", self.owner, "attempt", session_id=session_id)
        for row in legacy:
            row["step_key"] = row.pop("attempt_key", None)
        return sorted([*legacy, *rows], key=lambda r: r["index"])

    def record(
        self,
        session_id,
        tool,
        output,
        *,
        status="completed",
        utility=None,
        cost=0.0,
        params=None,
        inputs=None,
        parent_id=None,
        applied_skills=None,
        observation=None,
        step_key=None,
    ):
        """One real tool attempt. ``inputs`` are the molecules the tool actually consumed."""
        session = self._session(session_id)
        if self._get("trajectory_close", session["id"]) is not None:
            raise ValueError("Session is closed")
        if not isinstance(tool, str) or not tool.strip():
            raise ValueError("tool name required")
        if status not in ("completed", "failed"):
            raise ValueError("status must be completed or failed")
        if status == "completed" and not finite(utility):
            raise ValueError("Completed attempt needs the evaluator's finite utility")
        if status == "failed" and utility is not None:
            raise ValueError("A failed attempt cannot carry a utility")
        if not finite(cost) or cost < 0:
            raise ValueError("cost must be a non-negative number in the session cost_unit")
        output = molecule(output or {}, "output")
        if status == "completed" and not output:
            raise ValueError("Completed attempt must identify its output sequence or structure")
        inputs = [molecule(x, f"inputs[{i}]") for i, x in enumerate(inputs or [])]
        skills = []
        for s in applied_skills or []:
            if not isinstance(s, dict) or set(s) != {"skill_id", "skill_sha256"}:
                raise ValueError("applied_skills entries need exactly skill_id and skill_sha256")
            skills.append(dict(s))
        payload = dict(
            session_id=session["id"],
            tool=tool.strip(),
            params=small(params or {}, "params"),
            inputs=inputs,
            output=output,
            status=status,
            utility=utility,
            cost=cost,
            applied_skills=skills,
            observation=small(observation or {}, "observation"),
            declared_parent=parent_id,
        )
        previous = self.steps(session["id"])
        if step_key is not None:
            safe_id(step_key)
            for row in previous:
                if row.get("step_key") == step_key:
                    if {k: row[k] for k in payload} != payload:
                        raise ValueError("step_key reused for a different attempt")
                    return self._receipt(row)
        payload["step_key"] = step_key
        payload.update(self._lineage(session, previous, inputs, parent_id))
        index = len(previous) + 1
        payload.update(index=index, node_id="a%d" % index, created=time.time())
        self._put(
            "trajectory_step",
            "%s.%06d" % (session["id"], index),
            payload,
            "Trajectory step %s %s %s" % (session["id"], tool, status),
        )
        return self._receipt(payload)

    @staticmethod
    def _receipt(row):
        return dict(
            node_id=row["node_id"], parent_id=row["parent_id"], lineage=row["lineage"], lineage_note=row["lineage_note"]
        )

    @staticmethod
    def _lineage(session, previous, inputs, declared):
        known = {"root"} | {r["node_id"] for r in previous}
        if declared is not None and declared not in known:
            raise ValueError("parent_id is not a recorded node of this session")
        if declared is not None and not inputs:
            return dict(parent_id=declared, lineage="declared", lineage_note=None)
        if not inputs:
            return dict(parent_id=None, lineage="unresolved", lineage_note="No inputs and no parent_id; origin unknown")
        producers = {}  # identity key -> earliest node that produced it
        for key in identity_keys(session["root"]):
            producers.setdefault(key, "root")
        for row in previous:
            if row["status"] == "completed":
                for key in identity_keys(row["output"]):
                    producers.setdefault(key, row["node_id"])
        parents = set()
        for item in inputs:
            hits = {producers[k] for k in identity_keys(item) if k in producers}
            if not hits:
                return dict(
                    parent_id=None, lineage="unresolved", lineage_note="An input was not produced by this session"
                )
            parents |= hits
        if len(parents) > 1:
            return dict(
                parent_id=None,
                lineage="merge",
                lineage_note="Inputs come from several nodes; a tree cannot represent merges",
            )
        parent = parents.pop()
        if declared is not None and declared != parent:
            # The tools' own inputs win; a contradicting self-report makes lineage unusable.
            return dict(
                parent_id=None,
                lineage="conflict",
                lineage_note="parent_id %s contradicts inputs (produced by %s)" % (declared, parent),
            )
        return dict(parent_id=parent, lineage="derived", lineage_note=None)

    def close(self, session_id, reason="agent_finished"):
        session = self._session(session_id)
        old = self._get("trajectory_close", session["id"])
        if old is not None:
            return dict(session_id=session["id"], status="already_closed", steps=old["steps"])
        count = len(self.steps(session["id"]))
        self._put(
            "trajectory_close",
            session["id"],
            dict(session_id=session["id"], steps=count, reason=str(reason)[:200], closed=time.time()),
            "Trajectory session closed " + session["id"],
        )
        return dict(session_id=session["id"], status="closed", steps=count)

    def tree(self, session_id, *, at=None):
        """Dream tree for the session (or its first ``at`` attempts); never a partial guess."""
        session = self._session(session_id)
        closed = self._get("trajectory_close", session["id"])
        rows = self.steps(session["id"])
        if closed is not None:
            rows = rows[: closed["steps"]]
        if at is not None:
            if type(at) is not int or not 1 <= at <= len(rows):
                raise ValueError("at must be 1..recorded attempts")
            rows = rows[:at]
        if not rows:
            return dict(status="unavailable", reason="No attempts recorded")
        broken = [
            dict(node_id=r["node_id"], lineage=r["lineage"], note=r["lineage_note"])
            for r in rows
            if r["parent_id"] is None
        ]
        if broken:
            return dict(status="unavailable", reason="Unresolved lineage", steps=broken)
        final = closed is not None and len(rows) == closed["steps"]
        nodes = []
        for r in rows:
            # Local artifact locators stay in the MV2 record, not repeated in model prompts.
            observation = {k: v for k, v in r["observation"].items() if k not in {"structure_path", "candidate_id"}}
            observation["tool"] = r["tool"]
            observation.update(r["output"])
            nodes.append(
                dict(
                    id=r["node_id"],
                    parent_id=r["parent_id"],
                    status=r["status"],
                    utility=r["utility"],
                    cost=r["cost"],
                    observation=observation,
                    action=dict(
                        tool=r["tool"],
                        params=r["params"],
                        applied_skills=r["applied_skills"],
                        skill_feedback=r["params"].get("skill_feedback", []),
                    ),
                )
            )
        tree = dict(
            id=session["id"] + ("@final" if final else "@c%d" % len(rows)),
            scope=self.project,
            protocol=session["protocol"],
            target=session["target"],
            run_id=session["id"],
            source="trajectory_recorder",
            objective=session["objective"],
            direction=session["objective"]["direction"],
            window=dict(phase="final" if final else "in_progress", steps=len(rows)),
            complete=True,  # every node is a recorded outcome; window.phase says if the run ended
            initial_utility=session["root_utility"],
            initial_observation=dict(session["root_observation"], **session["root"]),
            nodes=nodes,
        )
        return dict(status="ready", tree=tree)

    def schedule(
        self,
        session_id,
        *,
        min_new_steps=40,
        interval_seconds=1800,
        budget=4,
        candidates=1,
        max_calls=60,
        expected_steps=None,
    ):
        """Register a durable policy and evaluate it; no model participates."""
        self._session(session_id)
        for value in (min_new_steps, interval_seconds):
            if type(value) is not int or value < 1:
                raise ValueError("Scheduling thresholds must be positive integers")
        for value, high in ((budget, 100), (candidates, 4), (max_calls, 2000)):
            if type(value) is not int or not 1 <= value <= high:
                raise ValueError("Invalid Dream budget")
        if expected_steps is not None and len(self.steps(session_id)) != expected_steps:
            raise ValueError("Trajectory checkpoint record count mismatch")
        policy = dict(
            session_id=session_id,
            min_new_steps=min_new_steps,
            interval_seconds=interval_seconds,
            budget=budget,
            candidates=candidates,
            max_calls=max_calls,
        )
        old = self._get("trajectory_schedule", session_id)
        if old is not None and old != policy:
            raise ValueError("Session scheduling policy is immutable; use a new session")
        if old is None:
            self._put("trajectory_schedule", session_id, policy, "Dream scheduling " + session_id)
        return self._schedule_one(policy)

    def tick(self):
        """Worker polls this even when no new tools run; persisted policies survive restart."""
        policies = self.archive.records("agent", self.owner, "trajectory_schedule")
        return [dict(session_id=p["session_id"], **self._schedule_one(p)) for p in policies]

    def _schedule_one(self, policy):
        sid = policy["session_id"]
        session = self._session(sid)
        steps = len(self.steps(sid))
        key = self.dream.key(session["protocol"], session["target"])
        jobs = self.dream.rows("job", where=lambda j: j["key"] == key)
        watermark, last_time = 0, session["created"]
        final_submitted = False
        for job in jobs:
            outcome = self.dream.get("result", job["id"])
            if outcome is None:
                return dict(status="deferred", reason="scope_job_in_flight", job_id=job["id"])
            if outcome["status"] in {"failed", "interrupted"} and not self.dream.get("abandon", job["id"]):
                return dict(status="blocked", reason="failed_job_requires_diagnosis", job_id=job["id"])
            for ident in job["tree_ids"]:
                row = self.dream.get("tree", ident)
                if row and row["run_id"] == sid:
                    final_submitted |= row["tree"].get("window", {}).get("phase") == "final"
                    count = len(row["tree"]["nodes"])
                    if count >= watermark:
                        watermark, last_time = count, max(last_time, job["created"])
        new_steps = steps - watermark
        final = self._get("trajectory_close", sid) is not None
        if new_steps <= 0 and (not final or final_submitted or steps == 0):
            return dict(status="unchanged", reason="no_new_evidence", new_steps=0)
        elapsed = max(0, time.time() - last_time)
        reason = (
            "task_end"
            if final
            else "new_evidence"
            if new_steps >= policy["min_new_steps"]
            else "interval"
            if elapsed >= policy["interval_seconds"]
            else None
        )
        if reason is None:
            return dict(status="waiting", reason="below_threshold", new_steps=new_steps)
        result = self.submit(
            sid, budget=policy["budget"], candidates=policy["candidates"], max_calls=policy["max_calls"]
        )
        if result.get("job_id") and self._get("trajectory_admission", result["job_id"]) is None:
            self._put(
                "trajectory_admission",
                result["job_id"],
                dict(
                    session_id=sid,
                    job_id=result["job_id"],
                    trigger_reason=reason,
                    new_steps=new_steps,
                    steps=steps,
                    admitted_at=time.time(),
                    policy=policy,
                ),
                "Deterministic Dream admission " + reason,
            )
        return dict(result, trigger_reason=reason, new_steps=new_steps)

    def submit(self, session_id, *, at=None, budget=4, candidates=1, max_calls=60, expected_steps=None):
        if expected_steps is not None and len(self.steps(session_id)) != expected_steps:
            raise ValueError("Trajectory checkpoint record count mismatch")
        built = self.tree(session_id, at=at)
        if built["status"] != "ready":
            return built
        result = self.dream.submit([built["tree"]], budget=budget, candidates=candidates, max_calls=max_calls)
        return dict(result, tree_id=built["tree"]["id"])
