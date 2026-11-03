"""MV2-backed Dream queue and RPC worker; no second archive writer or SQL store."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import time
import uuid
from http.client import HTTPException
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

from protein_memory.storage.mv2 import digest, safe_id

from .replay_verifier import verify_report
from .trajectory_dream import (
    NativeAgent,
    checkpoint,
    improve,
    validate_skills,
    validate_tree,
)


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


class DreamStore:
    """Called under LocalService.lock. Each state transition is one immutable frame."""

    def __init__(self, archive, project, owner):
        self.archive, self.project, self.owner = archive, project, owner

    def rows(self, kind, *, where=None):
        return self.archive.records("agent", self.owner, "dream_" + kind, where=where)

    def get(self, kind, ident):
        return self.archive.get("agent", self.owner, "dream_" + kind, ident)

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

    def submit(self, development, *, validation=None, budget=4, candidates=1, max_calls=60):
        validation = validation or []
        for value, high in [(budget, 100), (candidates, 4), (max_calls, 2000)]:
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
        if len(json.dumps(active, ensure_ascii=False).encode()) > 180000:
            raise ValueError("Dream corpus exceeds model budget; explicit cohort selection required")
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

    def status(self):
        return [
            dict(
                id=j["id"],
                protocol=j["protocol"],
                target=j["target"],
                created=j["created"],
                acknowledgement=self.get("abandon", j["id"]),
                status=(self.get("result", j["id"]) or {}).get("status")
                or ("running_or_interrupted" if self.get("claim", j["id"]) else "queued"),
            )
            for j in self.rows("job")
        ]

    def abandon(self, job_id, *, reason):
        """Acknowledge a diagnosed terminal failure; preserve evidence, never retry it."""
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Diagnosis reason required")
        job = self.get("job", job_id)
        outcome = self.get("result", job_id)
        if not job or not outcome or outcome["status"] not in {"failed", "interrupted"}:
            raise ValueError("Only failed/interrupted jobs can be abandoned")
        old = self.get("abandon", job_id)
        if old:
            if old["reason"] != reason:
                raise ValueError("Abandon acknowledgement is immutable")
            return old
        row = dict(id=job_id, key=job["key"], reason=reason, acknowledged_at=time.time(),
                   action="abandon_without_retry", original_status=outcome["status"])
        self.put("abandon", job_id, row)
        return row

    def recover(self):
        """Mark only claims whose worker process is gone; a live worker keeps its paid job."""
        for job in self.rows("job"):
            claim = self.get("claim", job["id"])
            if not claim or self.get("result", job["id"]):
                continue
            if claim.get("boot_id") == _boot_id() and _pid_alive(claim.get("pid")):
                continue
            self.put(
                "result",
                job["id"],
                dict(
                    id=job["id"],
                    key=job["key"],
                    status="interrupted",
                    reason="Previous worker exited; paid calls are not automatically retried",
                ),
            )

    def claim(self, request_id=None):
        if request_id is not None:
            safe_id(request_id)
            for recorded in self.rows("claim"):
                if recorded.get("request_id") == request_id:
                    if self.get("result", recorded["id"]):
                        return None
                    return recorded["response"]
        # One unfinished claim per protocol/target: two jobs on the same key at the same
        # base revision would duplicate paid replay and make one result stale.
        busy = {c["key"] for c in self.rows("claim") if not self.get("result", c["id"])}
        for j in sorted(self.rows("job"), key=lambda j: j["created"]):
            if self.get("claim", j["id"]) or self.get("result", j["id"]) or j["key"] in busy:
                continue
            current = self.current(j["protocol"], j["target"])
            claim = dict(
                id=j["id"],
                key=j["key"],
                base_revision=current["revision"],
                created=time.time(),
                pid=os.getpid(),
                boot_id=_boot_id(),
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
            # One atomic frame binds the request ID and the exact replay input.
            # A lost HTTP response can safely be retrieved without claiming another job.
            claim.update(request_id=request_id, response=response)
            self.put("claim", j["id"], claim)
            return response
        return None

    def finish(self, job_id, outcome):
        job, claim = self.get("job", job_id), self.get("claim", job_id)
        if not job or not claim:
            raise ValueError("Unclaimed Dream job")
        old = self.get("result", job_id)
        if old:
            if old.get("outcome") == outcome:
                return dict(status=old["status"], job_id=job_id, revision=old.get("revision"))
            raise ValueError("Dream result already committed with a different outcome")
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
            result.update(
                revision=current["revision"] + 1,
                skills=skills,
                protocol=job["protocol"],
                target=job["target"],
                verification=verification,
            )
        # Result + selected Skill set become visible together in one MV2 commit.
        self.put("result", job_id, result)
        return dict(status=status, job_id=job_id, revision=result.get("revision"))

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

    def skills(self, protocol, target=None, limit=4):
        keys = {
            (j["protocol"], j["target"])
            for j in self.rows("job")
            if j["protocol"] == protocol and (target is None or j["target"] == target)
        }
        result = []
        for p, t in sorted(keys):
            state = self.current(p, t)
            for skill in state["skills"]:
                result.append(
                    dict(
                        skill,
                        protocol=p,
                        target=t,
                        status="advisory",
                        source="dream",
                        revision=state["revision"],
                        source_case_ids=skill["evidence_ids"],
                        online_benefit_established=False,
                        # Echo this back in trajectory_record(applied_skills=...) for version-bound feedback.
                        skill_sha256=digest(skill),
                    )
                )
        for skill in result:
            skill["lane"] = "dream"
            skill["evidence_type"] = "conditional_recorded_tree_replay"
            ident = "dream-" + digest([skill["protocol"], skill["target"], skill["revision"], skill["id"]])[:32]
            markdown = (
                "# "
                + skill["title"]
                + "\n\nAdvisory; prospective benefit unvalidated.\n\n"
                + skill["when_to_use"]
                + "\n\n"
                + "\n".join("- " + step for step in skill["steps"])
                + "\n\nEvidence: "
                + ", ".join(skill["evidence_ids"])
                + "\n\nLimitations: "
                + skill["limitations"]
                + "\n"
            )
            self.archive.project_markdown("agent", self.owner, "skill", ident, markdown)
        return result[:limit]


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


def retry_rpc(backend, operation, arguments=None, *, sleep=time.sleep):
    """Retry only idempotent queue operations; never repeat agent/model execution."""
    delay = 1
    while True:
        try:
            return backend._rpc(operation, arguments)
        except HTTPError as exc:
            if exc.code < 500:
                raise
            error = type(exc).__name__
        except (OSError, URLError, HTTPException) as exc:
            error = type(exc).__name__
        print(
            json.dumps(dict(status="retrying_rpc", operation=operation, error_type=error, retry_seconds=delay)),
            flush=True,
        )
        sleep(delay)
        delay = min(delay * 2, 30)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    from opendde_harness.config.loader import load_config, set_config_path

    from protein_memory.integrations.harness import HarnessBackend

    set_config_path(Path(args.config))
    cfg = load_config()
    backend = HarnessBackend(
        SimpleNamespace(
            config=cfg.plugins.config["protea"],
            services=SimpleNamespace(user_id=cfg.memory.user_id, agent_id=cfg.memory.agent_id),
        )
    )
    root = Path(args.state)
    root.mkdir(parents=True, exist_ok=True)
    with (root / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        retry_rpc(backend, "dream_recover")
        while True:
            retry_rpc(backend, "trajectory_tick")
            claim = retry_rpc(backend, "dream_claim", {"request_id": uuid.uuid4().hex})
            if claim:
                job = claim["job"]
                folder = root / job["id"]
                folder.mkdir(exist_ok=True)
                agent = NativeAgent(folder / "provider.jsonl", max_calls=job["max_calls"])
                agent.runtime_config = args.config
                try:
                    outcome = execute(claim, agent)
                except Exception as exc:
                    outcome = dict(status="failed", error_type=type(exc).__name__, error=str(exc))
                finally:
                    agent.loop.close()
                # Persist the outcome before delivery. Retries reuse it; paid work runs once.
                (folder / "outcome.json").write_text(json.dumps(outcome))
                receipt = retry_rpc(backend, "dream_finish", dict(job_id=job["id"], outcome=outcome))
                print(json.dumps(receipt), flush=True)
            if args.once:
                break
            time.sleep(3)


if __name__ == "__main__":
    main()
