"""Local Laya structured judgments (Jev-compatible protocol). Decisions are advisory, never evidence."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from protein_memory.storage.evidence import canonical

VOCABULARY = (
    "add_disulfide",
    "change_hotspot",
    "swap_scaffold",
    "adjust_loop",
    "tune_mpnn_temp",
    "truncate_tail",
    "rigidify_hinge",
    "change_length",
    "resample",
    "other",
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LayaJudgment:
    """One local transport for normalization, sufficiency, consultation and governance."""

    def __init__(self, *, base_url=None, api_key=None, model=None, timeout=None, transport=None):
        self.base_url = (base_url if base_url is not None else os.getenv(
            "PROTEIN_MEMORY_LAYA_URL", "http://127.0.0.1:8092"
        )).rstrip("/")
        if self.base_url:
            parsed = urlsplit(self.base_url)
            try:
                local = parsed.hostname == "localhost" or ipaddress.ip_address(parsed.hostname).is_loopback
            except ValueError:
                local = False
            if (not local or parsed.scheme not in {"http", "https"} or parsed.path
                    or parsed.query or parsed.fragment or parsed.username or parsed.password):
                raise ValueError("Laya URL must be a loopback origin, e.g. http://127.0.0.1:8092")
        self.api_key = api_key if api_key is not None else os.getenv("LAYA_API_KEY", "")
        self.model = model or os.getenv("PROTEIN_MEMORY_LAYA_MODEL", "multilingual")
        if self.model not in {"auto", "english", "multilingual", "typed-decisions"}:
            raise ValueError("Unknown Laya checkpoint selector")
        self.timeout = float(timeout if timeout is not None else os.getenv("PROTEIN_MEMORY_LAYA_TIMEOUT", "10"))
        if not 0 < self.timeout <= 120:
            raise ValueError("Laya timeout must be in (0,120]")
        self.transport = transport
        # Never route evidence through a machine-wide HTTP proxy or a redirect.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    @property
    def identity(self):
        return ["laya-v1", "injected-transport" if self.transport else self.base_url,
                self.model, bool(self.base_url or self.transport)]

    def _request(self, payload):
        if self.transport:
            return self.transport(payload)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        req = urllib.request.Request(
            self.base_url + "/v1/systemone", data=canonical(payload).encode(), headers=headers,
        )
        with self._opener.open(req, timeout=self.timeout) as response:
            raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise ValueError("Laya response too large")
            return json.loads(raw)

    def judge(self, point, state, questions):
        started = time.monotonic()
        result = {
            "point": point,
            "provider": "rules",
            "model": self.model,
            "state_sha256": hashlib.sha256(canonical(state).encode()).hexdigest(),
            "answers": {},
        }
        try:
            if len(canonical(state).encode()) > 24000 or len(questions) > 20:
                raise ValueError("Judgment budget exceeded")
            if not self.base_url and not self.transport:
                result["fallback"] = "not_configured"
                return result
            raw = self._request({"model": self.model, "state": state, "questions": questions})
            if len(canonical(raw).encode()) > 1_000_000:
                raise ValueError("Laya response budget exceeded")
            if not isinstance(raw, dict):
                raise ValueError("Invalid response object")
            if not isinstance(raw.get("model", self.model), str):
                raise ValueError("Invalid model identity")
            if raw.get("context_complete") is False:
                raise ValueError("Incomplete Laya context")
            answers = raw["answers"]
            if not isinstance(answers, dict):
                raise ValueError("Invalid answers object")
            for key, spec in questions.items():
                answer = answers[key]
                if not isinstance(answer, dict):
                    raise ValueError("Invalid answer object")
                kind = spec["type"]
                if answer["type"] != kind:
                    raise ValueError("Answer type mismatch")
                fields = ["noul"] if kind == "noul" else ["confidence", "score"] if kind == "score" else ["confidence"]
                for field in fields:
                    value = answer[field]
                    upper = len(spec["criteria"]) - 1 if field == "score" else 1
                    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= upper:
                        raise ValueError("Invalid probability or score")
                if kind == "choice" and answer["choice"] not in spec["criteria"]:
                    raise ValueError("Unknown choice")
            result.update(
                provider="laya", model=raw.get("model", self.model), answers=answers,
                usage=raw.get("usage", {}), routing=raw.get("routing", {}),
                context_complete=raw.get("context_complete"), context_max_len=raw.get("context_max_len"),
                status="completed"
            )
        except urllib.error.HTTPError as exc:
            result["fallback"] = "HTTPError"
            result["http_status"] = exc.code
            result["status"] = "judgment_error"
            # Store only a bounded error classification, never a server echo of evidence.
            try:
                detail = exc.read(4096).decode("utf-8", errors="replace")
            except OSError:
                detail = ""
            result["error_code"] = (
                "context_budget_exceeded" if "context budget exceeded" in detail.lower() else "http_error"
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            result["fallback"] = type(exc).__name__
            result["status"] = "judgment_error"
        finally:
            result["seconds"] = time.monotonic() - started
        return result


# Import compatibility only: this alias also calls local Laya, never the cloud API.
JevJudgment = LayaJudgment
