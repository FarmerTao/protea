"""MV2-backed Dream queue and RPC worker; no second archive writer or SQL store."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

from protea.client import RetryPolicy
from protea.memory.watchdog import StallWatchdog
from protea.storage.mv2 import digest, safe_id
from protea.storage.serialization import write_json
from protea.utils.constants import (
    DREAM_CORPUS_MAX_BYTES,
    DREAM_DEFAULT_BUDGET,
    DREAM_DEFAULT_CANDIDATES,
    DREAM_DEFAULT_MAX_CALLS,
    DREAM_MAX_BUDGET,
    DREAM_MAX_CALLS,
    DREAM_MAX_CANDIDATES,
)

from .replay_verifier import verify_report
from .trajectory_dream import (
    NativeAgent,
    checkpoint,
    improve,
    validate_skills,
    validate_tree,
)

# Job state projection (inlined from job_state.py)
JOB_SUCCESS = frozenset({"completed", "skipped", "no_skill", "wait"})
JOB_FAILED = frozenset({"failed", "interrupted"})


def _job_state(*, result=None, claimed=False, interrupted=False, abandoned=False):
    """Shared state projection for learning receipts; storage records remain evidence."""
    if result is not None and result not in JOB_SUCCESS | JOB_FAILED | {"running", "progress", "claimed"}:
        raise ValueError(f"Unknown learning result state: {result}")
    if result in JOB_SUCCESS:
        return result
    if abandoned:
        return "abandoned"
    if result in JOB_FAILED:
        return result
    if interrupted:
        return "interrupted"
    return "running_or_interrupted" if claimed else "queued"


def _boot_id():
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return None


def _pid_alive(pid):
    if type(pid) is not int:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# Corpus admission gate; complete formatted requests are checked by model_io.MAX_REQUEST_BYTES.


class DreamStore:
    """Called under LocalService.lock. Each state transition is one immutable frame."""

    def __init__(self, archive, project, owner):
        self.archive, self.project, self.owner = archive, project, owner

    def rows(self, kind, *, where=None):
        rows = self.archive.records("agent", self.owner, "dream_" + kind, where=where)
        return [self._result_view(row) for row in rows] if kind == "result" else rows

    def get(self, kind, ident):
        row = self.archive.get("agent", self.owner, "dream_" + kind, ident)
        return self._result_view(row) if kind == "result" and row is not None else row

    @staticmethod
    def _result_view(row):
        if row["status"] == "completed":
            return dict(row, skills=row["outcome"]["report"]["selected"]["skills"])
        return row

    def put(self, kind, ident, value):
        return self.archive.put(
            "agent",
            self.owner,
            "dream_" + kind,
            ident,
            value,
            text="Dream " + kind + " " + ident,
        )

    def key(self, protocol, target):
        if not isinstance(protocol, str) or not protocol or not isinstance(target, str) or not target:
            raise ValueError("Explicit protocol and target required")
        return digest([self.project, protocol, target])

    def current(self, protocol, target):
        key = self.key(protocol, target)
        rows = self.rows("result", where=lambda r: r["key"] == key and r["status"] == "completed")
        return max(rows, key=lambda r: r["revision"]) if rows else dict(revision=0, skills=[], key=key)

    def submit(
        self,
        development,
        *,
        validation=None,
        budget=DREAM_DEFAULT_BUDGET,
        candidates=DREAM_DEFAULT_CANDIDATES,
        max_calls=DREAM_DEFAULT_MAX_CALLS,
    ):
        validation = validation or []
        for value, high in [
            (budget, DREAM_MAX_BUDGET),
            (candidates, DREAM_MAX_CANDIDATES),
            (max_calls, DREAM_MAX_CALLS),
        ]:
            if type(value) is not int or not 1 <= value <= high:
                raise ValueError("Invalid Dream budget")
        if not development:
            raise ValueError("Development history required")
        protocol, target = development[0]["protocol"], development[0]["target"]
        key = self.key(protocol, target)
        old = {r["id"]: r for r in self.rows("tree", where=lambda r: r["key"] == key)}
        staged, ids, run_splits = [], set(), {}
        for r in old.values():
            run_splits[r["run_id"]] = r["split"]
        for split, trees in [("development", development), ("validation", validation)]:
            for tree in trees:
                validate_tree(tree, self.project, protocol)
                if tree.get("target") != target:
                    raise ValueError("Cross-target Dream input")
                if tree.get("truncation"):
                    raise ValueError("Replay requires an untruncated recorded tree")
                run = tree.get("run_id") or tree["id"].split("@")[0]
                if run in run_splits and run_splits[run] != split:
                    raise ValueError("Checkpoints from one run cannot cross development/validation splits")
                run_splits[run] = split
                ident = digest([key, tree["id"]])
                if ident in ids:
                    raise ValueError("Duplicate trajectory")
                ids.add(ident)
                row = dict(id=ident, key=key, split=split, run_id=run, tree=tree)
                if ident in old and old[ident] != row:
                    raise ValueError("Immutable trajectory changed")
                for previous in [*old.values(), *staged]:
                    if previous["key"] == key and previous["run_id"] == run:
                        prior = previous["tree"]
                        if (
                            prior["initial_observation"] != tree["initial_observation"]
                            or prior["initial_utility"] != tree["initial_utility"]
                        ):
                            raise ValueError("Recorded root changed between checkpoints")
                        prior_marker, marker = checkpoint(prior), checkpoint(tree)
                        if prior_marker is None or marker is None:
                            # Without a checkpoint boundary, only identical evidence is safe.
                            if prior["nodes"] != tree["nodes"]:
                                raise ValueError("Unversioned trajectory changed within a run")
                        else:
                            earlier, later = (prior, tree) if prior_marker[1] <= marker[1] else (tree, prior)
                            if later["nodes"][: len(earlier["nodes"])] != earlier["nodes"]:
                                raise ValueError("Checkpoint must preserve the full recorded prefix and node order")
                            if prior_marker[1] == marker[1] and prior["nodes"] != tree["nodes"]:
                                raise ValueError("Same checkpoint boundary has different evidence")
                staged.append(row)
        # Retain all evidence but select only the latest checkpoint of each run.
        merged = {**old, **{r["id"]: r for r in staged}}
        selected = {}
        for r in merged.values():
            if r["key"] != key:
                continue
            marker = checkpoint(r["tree"])
            rank = marker[1] if marker else -1
            prev = selected.get(r["run_id"])
            if prev is None or rank > prev[0]:
                selected[r["run_id"]] = (rank, r)
        active = sorted([r for _, r in selected.values()], key=lambda r: r["id"])
        if len({r["tree"]["direction"] for r in active}) != 1:
            raise ValueError("Mixed objective directions")
        if len(json.dumps(active, ensure_ascii=False).encode()) > DREAM_CORPUS_MAX_BYTES:
            raise ValueError("Dream corpus exceeds byte budget; explicit cohort selection required")
        job = dict(
            key=key,
            protocol=protocol,
            target=target,
            tree_ids=[r["id"] for r in active],
            budget=budget,
            candidates=candidates,
            max_calls=max_calls,
        )
        ident = digest(job)
        if self.get("job", ident):
            return dict(status="unchanged", job_id=ident)
        for r in staged:
            self.put("tree", r["id"], r)
        job.update(id=ident, created=time.time())
        self.put("job", ident, job)
        return dict(status="queued", job_id=ident)

    def policy_index(self):
        """One read of the Dream queue, reusable across every scheduling policy.

        The scheduler used to fetch each job, result, interruption and tree again for
        every session; this returns the same data in maps keyed by lookup field.
        """
        jobs = {}
        for job in self.rows("job"):
            jobs.setdefault(job["key"], []).append(job)
        for entries in jobs.values():
            entries.sort(key=lambda j: j["created"])
        return dict(
            jobs=jobs,
            results={r["id"]: r for r in self.rows("result")},
            interruptions={r["id"]: r for r in self.rows("interruption")},
            abandons={r["id"]: r for r in self.rows("abandon")},
            trees={r["id"]: r for r in self.rows("tree")},
        )

    def status(self):
        return [
            dict(
                id=j["id"],
                protocol=j["protocol"],
                target=j["target"],
                created=j["created"],
                acknowledgement=self.get("abandon", j["id"]),
                status=_job_state(
                    result=(self.get("result", j["id"]) or {}).get("status"),
                    claimed=bool(self.get("claim", j["id"])),
                    interrupted=bool(self.get("interruption", j["id"])),
                    abandoned=bool(self.get("abandon", j["id"])),
                ),
            )
            for j in self.rows("job")
        ]

    def abandon(self, job_id, *, reason):
        """Acknowledge a diagnosed terminal failure; preserve evidence, never retry it."""
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Diagnosis reason required")
        job = self.get("job", job_id)
        outcome = self.get("result", job_id) or self.get("interruption", job_id)
        if not job or not outcome or outcome["status"] not in {"failed", "interrupted"}:
            raise ValueError("Only failed/interrupted jobs can be abandoned")
        old = self.get("abandon", job_id)
        if old:
            if old["reason"] != reason:
                raise ValueError("Abandon acknowledgement is immutable")
            return old
        row = dict(
            id=job_id,
            key=job["key"],
            reason=reason,
            acknowledged_at=time.time(),
            action="abandon_without_retry",
            original_status=outcome["status"],
        )
        self.put("abandon", job_id, row)
        return row

    def recover(self):
        """Mark only claims whose worker process is gone; a live worker keeps its paid job."""
        for job in self.rows("job"):
            claim = self.get("claim", job["id"])
            if not claim or self.get("result", job["id"]) or self.get("interruption", job["id"]):
                continue
            if claim.get("boot_id") == _boot_id() and _pid_alive(claim.get("pid")):
                continue
            self.put(
                "interruption",
                job["id"],
                dict(
                    id=job["id"],
                    key=job["key"],
                    status="interrupted",
                    reason="Previous worker exited; paid calls are not automatically retried",
                ),
            )

    def claim(self, request_id=None, *, worker_pid=None, worker_boot_id=None):
        if worker_pid is not None or worker_boot_id is not None:
            if (
                type(worker_pid) is not int
                or worker_pid <= 0
                or not isinstance(worker_boot_id, str)
                or not worker_boot_id
            ):
                raise ValueError("Worker PID and boot identity must be provided together")
        if request_id is not None:
            safe_id(request_id)
            for recorded in self.rows("claim"):
                if recorded.get("request_id") == request_id:
                    if self.get("result", recorded["id"]) or self.get("interruption", recorded["id"]):
                        return None
                    return recorded["response"]
        # One unfinished claim per protocol/target: two jobs on the same key at the same
        # base revision would duplicate paid replay and make one result stale.
        busy = {
            c["key"]
            for c in self.rows("claim")
            if not self.get("result", c["id"]) and not self.get("interruption", c["id"])
        }
        for j in sorted(self.rows("job"), key=lambda j: j["created"]):
            if self.get("claim", j["id"]) or self.get("result", j["id"]) or j["key"] in busy:
                continue
            current = self.current(j["protocol"], j["target"])
            claim = dict(
                id=j["id"],
                key=j["key"],
                base_revision=current["revision"],
                created=time.time(),
                pid=worker_pid if worker_pid is not None else os.getpid(),
                boot_id=worker_boot_id if worker_boot_id is not None else _boot_id(),
            )
            rows = [self.get("tree", i) for i in j["tree_ids"]]
            previous = [
                r["tree"]
                for r in self.rows("tree")
                if r["key"] == j["key"]
                and any(
                    r["id"] in result.get("tree_ids", [])
                    for result in self.rows("result")
                    if result["key"] == j["key"] and result["status"] == "completed"
                )
            ]
            response = dict(
                job=j,
                current=current,
                previous=previous,
                development=[r["tree"] for r in rows if r["split"] == "development"],
                validation=[r["tree"] for r in rows if r["split"] == "validation"],
            )
            from .protein_case import dream_bindings

            products = getattr(self, "case_products", None)
            response["protein_bindings"] = dream_bindings(
                response["development"], products.records() if products else []
            )
            # One atomic frame binds the request ID and the exact replay input.
            # A lost HTTP response can safely be retrieved without claiming another job.
            claim.update(request_id=request_id, response=response)
            self.put("claim", j["id"], claim)
            return response
        return None

    def delivery_status(self, job_id):
        """Read-only delivery receipt for the current worker protocol."""
        safe_id(job_id)
        result = self.get("result", job_id)
        if not result:
            return dict(job_id=job_id, committed=False)
        return dict(
            job_id=job_id,
            committed=True,
            status=result["status"],
            outcome_sha256=digest(result["outcome"]) if "outcome" in result else None,
        )

    def finish(self, job_id, outcome, *, recovery_claim_digest=None):
        job, claim = self.get("job", job_id), self.get("claim", job_id)
        if not job or not claim:
            raise ValueError("Unclaimed Dream job")
        old = self.get("result", job_id)
        if old:
            if old.get("outcome") == outcome:
                if old["status"] == "completed":
                    self._project_skills(old)
                return dict(status=old["status"], job_id=job_id, revision=old.get("revision"))
            raise ValueError("Dream result already committed with a different outcome")
        if self.get("abandon", job_id):
            raise ValueError("Abandoned Dream job cannot be delivered")
        if self.get("interruption", job_id) or recovery_claim_digest is not None:
            if recovery_claim_digest != digest(claim["response"]):
                raise ValueError("Interrupted Dream job requires the saved claim-bound outcome")
        status = outcome.get("status")
        if status not in {"completed", "wait", "failed"}:
            raise ValueError("Invalid Dream result")
        result = dict(
            id=job_id,
            key=job["key"],
            status=status,
            outcome=outcome,
            tree_ids=job["tree_ids"],
            online_benefit_established=False,
        )
        if status == "completed":
            report = outcome.get("report")
            if (
                not isinstance(report, dict)
                or not isinstance(report.get("selected"), dict)
                or not isinstance(report["selected"].get("skills"), list)
            ):
                result.update(status="failed", error="Malformed Dream report")
                self.put("result", job_id, result)
                return dict(status="failed", job_id=job_id, revision=None)
            current = self.current(job["protocol"], job["target"])
            if current["revision"] != claim["base_revision"]:
                raise ValueError("Stale Dream result")
            trees = [self.get("tree", i)["tree"] for i in job["tree_ids"]]
            refs = {t["id"] + ":" + n["id"] for t in trees for n in t["nodes"]}
            refs.update(t["id"] + ":root" for t in trees)
            refs.update(ref for s in current["skills"] for ref in s["evidence_ids"])
            skills = report["selected"]["skills"]
            validate_skills(skills, refs)
            if not skills and current["skills"]:
                # An empty selection is "no change", never a silent wipe of published skills.
                result.update(status="failed", error="Completed Dream result cannot clear published skills")
                self.put("result", job_id, result)
                return dict(status="failed", job_id=job_id, revision=None)
            if skills and skills != current["skills"]:
                from .evidence_audit import verify_audit

                try:
                    from .structured_skills import verify_rendered

                    verify_rendered(skills, claim["response"]["development"])
                    verify_audit(
                        report.get("evidence_audit"),
                        skills,
                        report["selection"]["reason"],
                        claim["response"]["development"],
                    )
                except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
                    result.update(status="failed", error="Skill evidence audit failed: " + str(exc))
                    self.put("result", job_id, result)
                    return dict(status="failed", job_id=job_id, revision=None)
            # The report comes from an RPC worker; re-check it against the stored trees.
            verification = self._verify(job, report, current["skills"], skills)
            if not verification["ok"]:
                result.update(
                    status="failed",
                    error="Replay verification failed",
                    verification=verification,
                )
                self.put("result", job_id, result)
                return dict(status="failed", job_id=job_id, revision=None)
            from .protein_case import protein_scope

            bindings = claim["response"].get("protein_bindings", {})
            scope_by_skill = {}
            for skill in skills:
                refs = skill["evidence_ids"]
                if skill in current["skills"] and not all(ref in bindings for ref in refs):
                    scope_by_skill[skill["id"]] = current["skill_applicability"][skill["id"]]
                else:
                    scope_by_skill[skill["id"]] = protein_scope([bindings[ref] for ref in refs if ref in bindings])
            result.update(
                skill_applicability=scope_by_skill,
                revision=current["revision"] + 1,
                skills=skills,
                protocol=job["protocol"],
                target=job["target"],
                verification=verification,
            )
        # Result + selected Skill set become visible together in one MV2 commit.
        if status == "completed":
            result["product_ids"] = self.products.stage_dream(result)
            del result["skills"]
        self.put("result", job_id, result)
        if status == "completed":
            self.products.activate_dream(result["key"], result["product_ids"])
            self._project_skills(result)
        return dict(status=status, job_id=job_id, revision=result.get("revision"))

    def _project_skills(self, result):
        for ident in result["product_ids"]:
            row = self.archive.get("agent", self.owner, "memory", ident)
            self.archive.project_markdown("agent", self.owner, "skill", ident, row["data"]["content"])

    def _verify(self, job, report, incumbent, published=None):
        rows = [self.get("tree", i) for i in job["tree_ids"]]
        return verify_report(
            report,
            development=[r["tree"] for r in rows if r["split"] == "development"],
            validation=[r["tree"] for r in rows if r["split"] == "validation"],
            incumbent=incumbent,
            budget=job["budget"],
            published_skills=published,
        )

    def verify(self, job_id, *, _seen=None):
        """Re-check a committed result against stored trees, its base revision and its audit."""
        seen = set() if _seen is None else set(_seen)
        if job_id in seen:
            raise ValueError("Cyclic Dream evidence provenance")
        seen.add(job_id)
        job, claim, result = (self.get(k, job_id) for k in ("job", "claim", "result"))
        if not job or not claim or not result:
            raise ValueError("No Dream job/claim/result")
        if result.get("status") != "completed":
            raise ValueError("Dream result is " + str(result.get("status")))
        report = (result.get("outcome") or {}).get("report")
        if not isinstance(report, dict):
            raise ValueError("No replay report for this Dream job")
        base = claim["base_revision"]
        older = [
            r
            for r in self.rows("result")
            if r["key"] == job["key"] and r["status"] == "completed" and r.get("revision") == base
        ]
        incumbent = older[0]["skills"] if older else []
        verification = self._verify(job, report, incumbent, result.get("skills"))
        if result.get("skills"):
            from .evidence_audit import verify_audit
            from .structured_skills import verify_rendered

            development = (claim.get("response") or {}).get("development") or [
                r["tree"] for r in (self.get("tree", i) for i in job["tree_ids"]) if r["split"] == "development"
            ]
            try:
                if result["skills"] == incumbent:
                    # Unchanged text retains its original evidence/audit binding.
                    # Verify the exact base revision, including its replay and audit,
                    # rather than rebinding old observations to a newer checkpoint.
                    if len(older) != 1 or not 0 < base < result["revision"]:
                        raise ValueError("Invalid incumbent evidence provenance")
                    inherited = self.verify(older[0]["id"], _seen=seen)
                    if not inherited["ok"]:
                        raise ValueError("Incumbent evidence verification failed: " + repr(inherited["violations"]))
                else:
                    verify_rendered(result["skills"], development)
                    verify_audit(
                        report.get("evidence_audit"), result["skills"], report["selection"]["reason"], development
                    )
            except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
                verification = dict(
                    verification,
                    ok=False,
                    violations=list(verification.get("violations", []))
                    + [dict(check="evidence_audit", expected=True, actual=str(exc))],
                )
        verification["violation_count"] = len(verification.get("violations", []))
        return verification


def execute(claim, agent):
    """Original propose/replay/select algorithm after deterministic queue admission."""
    job = claim["job"]
    development = claim["development"]
    validation = claim["validation"]
    gate = dict(decision="dream", reason="Deterministic queue admission; no model timing judge")
    rejected_reports = []
    feedback = None
    for revision_attempt in range(2):
        report = improve(
            development,
            validation,
            claim["current"]["skills"],
            agent,
            budget=job["budget"],
            candidates=job["candidates"],
            replay_enabled=True,
            audit_feedback=feedback,
            protein_bindings=claim.get("protein_bindings", {}),
        )
        if not report["selected"]["skills"] or report["selected"]["skills"] == claim["current"]["skills"]:
            break
        from .evidence_audit import audit

        review = audit(report["selected"]["skills"], report["selection"]["reason"], development, agent)
        report["evidence_audit"] = review
        if review["passed"]:
            break
        if revision_attempt == 0:
            # One explicit evidence-correction attempt, never a retry of an ambiguous
            # provider failure. Its new text must undergo fresh replay and audit.
            rejected_reports.append(report)
            feedback = dict(
                rejected_skills=report["selected"]["skills"],
                deterministic_issues=review["deterministic_issues"],
                rejected_statements=[r for r in review["reviews"] if r["verdict"] == "reject"],
            )
            continue
        report["rejected_candidate"] = dict(selected=report["selected"], selection=report["selection"])
        report["selected"] = dict(id="incumbent", skills=claim["current"]["skills"])
        report["selection"] = dict(
            candidate_id="incumbent",
            reason="Candidate rejected by evidence audit; retain incumbent without claiming a replay win.",
        )
    report["audit_revision_history"] = rejected_reports
    return dict(
        status="completed",
        trigger=gate,
        report=report,
        new_fold_calls=0,
        new_mpnn_calls=0,
    )


# Bound consecutive failures, including alternating transport and service errors.
MAX_REJECTED_RESPONSES = 10


def retry_rpc(backend, operation, arguments=None, *, sleep=time.sleep):
    """Retry only idempotent queue operations; never repeat agent/model execution.

    Consecutive transport and service failures share one retry bound. Permanent errors
    still fail immediately; successful operations return without further retries.
    """
    policy, blocked, attempt = RetryPolicy(attempts=None), 0, 0
    while True:
        attempt += 1
        try:
            return backend._rpc(operation, arguments)
        except Exception as error:
            blocked += 1
            delay = policy.delay(error, attempt)
            if delay is None or blocked >= MAX_REJECTED_RESPONSES:
                raise
            print(
                json.dumps(
                    dict(
                        status="retrying_rpc", operation=operation, error_type=type(error).__name__, retry_seconds=delay
                    )
                ),
                flush=True,
            )
            sleep(delay)


def deliver_saved(backend, root):
    """Deliver known completed work before recovery; never execute a model here."""
    for path in sorted(Path(root).glob("*/outcome.json")):
        job_id = path.parent.name
        if (path.parent / "outcome-abandoned.json").exists():
            continue  # diagnosed by an operator; original bytes are kept for evidence
        try:
            saved = json.loads(path.read_text())
        except json.JSONDecodeError:
            # Pre-durable workers could leave a torn file; never guess what it held.
            raise ValueError(
                f"Corrupt saved Dream outcome: {path}; diagnose, then run --abandon-outcome {job_id} --reason ..."
            ) from None
        ack_path = path.parent / "delivered.json"
        if ack_path.exists():
            ack = json.loads(ack_path.read_text())
            if ack.get("saved_sha256") != digest(saved):
                raise ValueError("Saved Dream delivery acknowledgement mismatch")
            continue
        if not isinstance(saved, dict) or saved.get("schema") != "dream-outcome-v1":
            raise ValueError(
                f"Unsupported/corrupt saved Dream outcome: {path}; diagnose, then run "
                f"--abandon-outcome {job_id} --reason ..."
            )
        if saved.get("job_id") != job_id or saved.get("outcome_sha256") != digest(saved.get("outcome")):
            raise ValueError(f"Unverified/corrupt saved outcome: {path}; explicit diagnosis required")
        receipt = retry_rpc(
            backend,
            "dream_finish",
            dict(job_id=job_id, outcome=saved["outcome"], recovery_claim_digest=saved["claim_sha256"]),
        )
        write_json(ack_path, dict(saved_sha256=digest(saved), receipt=receipt))


def abandon_outcome(root, job_id, *, reason):
    """Acknowledge an undeliverable saved outcome without delivering or deleting it."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("Diagnosis reason required")
    folder = Path(root) / safe_id(job_id)
    with (Path(root) / "worker.lock").open("a") as lock:
        # A live worker may be delivering this outcome; refuse rather than race it.
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raw = (folder / "outcome.json").read_bytes()
        if (folder / "delivered.json").exists():
            raise ValueError("Outcome was already delivered; nothing to abandon")
        path = folder / "outcome-abandoned.json"
        row = dict(
            job_id=job_id,
            reason=reason,
            outcome_sha256=hashlib.sha256(raw).hexdigest(),
            acknowledged_at=time.time(),
            action="abandon_without_delivery",
        )
        if path.exists():
            old = json.loads(path.read_text())
            if (old["reason"], old["outcome_sha256"]) != (reason, row["outcome_sha256"]):
                raise ValueError("Abandon acknowledgement is immutable")
            return old
        write_json(path, row)
        return row


def save_outcome(folder, claim, outcome):
    saved = dict(
        schema="dream-outcome-v1",
        job_id=claim["job"]["id"],
        claim_sha256=digest(claim),
        outcome=outcome,
        outcome_sha256=digest(outcome),
    )
    path = folder / "outcome.json"
    if path.exists() and json.loads(path.read_text()) != saved:
        raise ValueError("Saved Dream outcome is immutable")
    write_json(path, saved)
    return saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    parser.add_argument("--state", required=True)
    parser.add_argument("--llm-config", help="Independent Dream LLM JSON; defaults to PROTEA_DREAM_LLM_CONFIG")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--abandon-outcome", metavar="JOB_ID")
    parser.add_argument("--reason")
    args = parser.parse_args()
    if args.abandon_outcome:
        print(json.dumps(abandon_outcome(args.state, args.abandon_outcome, reason=args.reason)))
        return
    if not args.config:
        parser.error("--config is required for worker execution")
    from opendde_harness.config.loader import set_config_path
    from opendde_harness.config.opendde_harness import load_opendde_harness_config

    from protea.integrations.harness import HarnessBackend

    set_config_path(Path(args.config))
    cfg = load_opendde_harness_config()
    backend = HarnessBackend(
        SimpleNamespace(
            config=cfg.plugins.config["protea"],
            services=SimpleNamespace(user_id=cfg.memory.user_id, agent_id=cfg.memory.agent_id),
        )
    )
    root = Path(args.state)
    root.mkdir(parents=True, exist_ok=True)
    # Validate independent model settings before claiming any paid work.
    probe = NativeAgent(root / "preflight.jsonl", llm_config=args.llm_config)
    try:
        probe.client = probe._make_client()
    finally:
        probe.close()
    with (root / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deliver_saved(backend, root)
        retry_rpc(backend, "dream_recover")
        while True:
            retry_rpc(backend, "trajectory_tick")
            owner = dict(worker_pid=os.getpid(), worker_boot_id=_boot_id())
            if owner["worker_boot_id"] is None:
                owner = {}  # Non-Linux deployments retain the conservative process lease.
            claim = retry_rpc(backend, "dream_claim", dict(request_id=uuid.uuid4().hex, **owner))
            if claim:
                job = claim["job"]
                folder = root / job["id"]
                folder.mkdir(exist_ok=True)
                agent = NativeAgent(
                    folder / "provider.jsonl",
                    llm_config=args.llm_config,
                    max_calls=job["max_calls"],
                    max_tokens=int(cfg.plugins.config["protea"].get("dream_max_tokens", 4000)),
                )
                # A stalled provider or queue call used to hang the worker with only a
                # request receipt on disk; capture stacks before the process gives up.
                try:
                    try:
                        with StallWatchdog(
                            folder,
                            stage="dream_execute",
                            timeout=float(os.getenv("PROTEA_DREAM_STALL_TIMEOUT", "1800")),
                            flight_info=dict(job_id=job["id"], protocol=job.get("protocol")),
                        ):
                            outcome = execute(claim, agent)
                    except Exception as exc:
                        outcome = dict(status="failed", error_type=type(exc).__name__, error=str(exc))
                    # Persist before closing the agent: cleanup failure must not lose paid results.
                    saved = save_outcome(folder, claim, outcome)
                finally:
                    try:
                        agent.close()
                    except Exception as exc:
                        write_json(folder / "cleanup-error.json", dict(error_type=type(exc).__name__, error=str(exc)))
                receipt = retry_rpc(backend, "dream_finish", dict(job_id=job["id"], outcome=outcome))
                write_json(folder / "delivered.json", dict(saved_sha256=digest(saved), receipt=receipt))
                print(json.dumps(receipt), flush=True)
            if args.once:
                break
            time.sleep(3)


if __name__ == "__main__":
    main()
