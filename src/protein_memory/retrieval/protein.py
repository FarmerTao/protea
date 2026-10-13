"""Optional, lazy protein search. Nothing here is needed for text memory."""

from __future__ import annotations

import hashlib
import math
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from protein_memory.storage.evidence import sequence_text


class ESMEmbedder:
    """Local Hugging Face ESM checkpoint; final-layer residue mean, no silent truncation."""

    def __init__(self, model_path: str, *, model_id: str, device: str = "cpu"):
        if not model_id.strip():
            raise ValueError("Use an immutable checkpoint revision as model_id")
        self.model_path = str(Path(model_path).expanduser().resolve(strict=True))
        self.model_id = f"esm:{model_id}:last-layer:residue-mean:v1"
        self.device = device
        self._model = None
        self._lock = threading.Lock()

    def encode(self, sequence: str) -> list[float]:
        sequence = sequence_text(sequence)
        if len(sequence) > 1022:
            raise ValueError("ESM adapter accepts at most 1022 residues; split domains explicitly")
        with self._lock:
            try:
                import torch
                from transformers import AutoModel, AutoTokenizer
            except ImportError as exc:
                raise RuntimeError("ESM requires the optional torch and transformers dependencies") from exc
            if self._model is None:
                self._tokenizer = AutoTokenizer.from_pretrained(self.model_path, local_files_only=True)
                model = AutoModel.from_pretrained(self.model_path, local_files_only=True, add_pooling_layer=False)
                if model.config.model_type != "esm":
                    raise ValueError("Expected an ESM checkpoint")
                self._model = model.to(self.device).eval()
            batch = self._tokenizer(sequence, return_tensors="pt", return_special_tokens_mask=True)
            residue_mask = batch.pop("special_tokens_mask").eq(0) & batch["attention_mask"].bool()
            if int(residue_mask.sum()) != len(sequence):
                raise ValueError("Tokenizer did not produce exactly one token per residue")
            batch = {k: v.to(self.device) for k, v in batch.items()}
            with torch.inference_mode():
                hidden = self._model(**batch).last_hidden_state
                pooled = hidden[0, residue_mask[0].to(self.device)].mean(dim=0)
            return pooled.float().cpu().tolist()


class FoldseekSearch:
    """Interface-only search. Never fall back to single-chain alignment.

    The score is interface lDDT, not binding affinity. All interface assignments and
    chain mappings are retained so the caller can check biological chain roles.
    """

    def __init__(self, executable: str = "foldseek", *, timeout: int = 120, threads: int = 2):
        self.executable = executable
        self.timeout = timeout
        self.threads = threads
        self._checked_executable = None

    def search(self, query: str, structures: dict[str, dict]) -> list[tuple[str, float]]:
        return [(hit["id"], hit["score"]) for hit in self.search_details(query, structures)]

    def search_details(self, query: str, structures: dict[str, dict]) -> list[dict]:
        executable = shutil.which(self.executable)
        if executable is None:
            raise RuntimeError("Foldseek executable not found; install it or configure PROTEIN_MEMORY_FOLDSEEK")
        query_path = Path(query).expanduser().resolve(strict=True)
        if not query_path.is_file() or query_path.suffix.lower() not in {".pdb", ".cif", ".mmcif"}:
            raise ValueError("Query must be a PDB/mmCIF file")
        if not structures:
            return []
        if self._checked_executable != executable:
            try:
                probe = subprocess.run(
                    [executable, "easy-interfacesearch", "-h"], capture_output=True, text=True, timeout=15, check=False
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("Foldseek interface capability check timed out") from exc
            if probe.returncode or "easy-interfacesearch" not in (probe.stdout + probe.stderr):
                raise RuntimeError("Foldseek easy-interfacesearch is required; no single-chain fallback")
            self._checked_executable = executable
        with tempfile.TemporaryDirectory(prefix="protein-memory-foldseek-") as tmp:
            root = Path(tmp)
            targets = root / "targets"
            targets.mkdir()
            for memory_id, ref in structures.items():
                source = Path(ref["path"])
                if not source.is_file():
                    raise ValueError(f"Structure missing for memory {memory_id}; restore the referenced artifact")
                data = source.read_bytes()
                if hashlib.sha256(data).hexdigest() != ref["sha256"]:
                    raise ValueError(f"Structure changed for memory {memory_id}; record a new observation")
                (targets / f"{memory_id}{source.suffix}").write_bytes(data)
            output = root / "hits.tsv"
            try:
                result = subprocess.run(
                    [
                        executable,
                        "easy-interfacesearch",
                        str(query_path),
                        str(targets),
                        str(output),
                        str(root / "tmp"),
                        "--format-output",
                        "query,target,interfacelddt,qchains,tchains,complexassignid,complexqtmscore,complexttmscore,qcomplexcoverage,tcomplexcoverage",
                        "--threads",
                        str(self.threads),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f"Foldseek exceeded {self.timeout} seconds") from exc
            if result.returncode:
                raise RuntimeError(f"Foldseek failed: {(result.stderr or result.stdout)[-2000:]}")
            # Some releases leave qchains/tchains empty in convertalis output.
            # The companion complex report retains the complete assignment.
            chain_reports = []
            report = Path(str(output) + "_report")
            if report.exists():
                for line in report.read_text().splitlines():
                    if not line.strip():
                        continue
                    columns = line.split("\t")
                    if len(columns) not in {9, 14}:
                        raise ValueError("Unsupported Foldseek complex report format")
                    chain_reports.append((columns[0], columns[1], columns[2], columns[3], columns[-1]))
            matches = {}
            for line in output.read_text().splitlines():
                if not line.strip():
                    continue
                fields = line.split("\t")
                if len(fields) != 10:
                    raise ValueError("Expected 10 Foldseek interface output columns")
                query_label, label, raw, qchains, tchains, assignment, qtm, ttm, qcov, tcov = fields
                if not qchains or not tchains:
                    candidates = [
                        row
                        for row in chain_reports
                        if row[4] == assignment
                        and query_label in {row[0] + "_" + c for c in row[2].split(",")}
                        and label in {row[1] + "_" + c for c in row[3].split(",")}
                    ]
                    if len(candidates) != 1:
                        raise ValueError("Missing or ambiguous Foldseek complex chain mapping")
                    query_label, label, qchains, tchains, assignment = candidates[0]
                # Interface extraction appends chain/dimer suffixes to the staged hash name.
                memory_id = label[:64]
                suffix = label[64:]
                if memory_id not in structures or (suffix and suffix[0] not in "._"):
                    raise ValueError(f"Unmapped Foldseek interface target: {label}")
                values = [float(x) for x in (raw, qtm, ttm, qcov, tcov)]
                if any(not math.isfinite(v) or not 0 <= v <= 1 for v in values):
                    raise ValueError("Invalid Foldseek interface score or coverage")
                if not qchains or not tchains or not assignment:
                    raise ValueError("Foldseek interface result lacks chain mapping/assignment")
                detail = dict(
                    query=query_label,
                    target=label,
                    query_chains=qchains,
                    target_chains=tchains,
                    assignment_id=assignment,
                    interfacelddt=values[0],
                    query_tm=values[1],
                    target_tm=values[2],
                    query_coverage=values[3],
                    target_coverage=values[4],
                )
                key = (query_label, label, qchains, tchains, assignment)
                matches.setdefault(memory_id, {})[key] = detail
            hits = []
            for memory_id, assignments in matches.items():
                rows = sorted(
                    assignments.values(),
                    key=lambda r: (-r["interfacelddt"], r["query"], r["target"], r["assignment_id"]),
                )
                hits.append(
                    dict(
                        id=memory_id,
                        score=rows[0]["interfacelddt"],
                        metric="interfacelddt",
                        method="foldseek:easy-interfacesearch",
                        matches=rows,
                        aggregation="best_interface_assignment",
                        chain_roles_verified=False,
                    )
                )
            return sorted(hits, key=lambda h: (-h["score"], h["id"]))
