"""Protein sequence search through a pinned MMseqs2 binary."""

from __future__ import annotations

import fcntl
import hashlib
import json
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from protein_memory.storage.serialization import sequence_text


def _which(executable: str) -> str | None:
    from protein_memory.retrieval import protein

    return protein.shutil.which(executable)


def _run(args, **kwargs):
    from protein_memory.retrieval import protein

    return protein.subprocess.run(args, **kwargs)


class MMseqsSearch:
    """Protein sequence search through a pinned MMseqs2 binary.

    The score is an alignment score in bits, not binding affinity or confidence.
    There is no k-mer/vector fallback: if the binary is missing the caller gets an
    explicit error instead of a silently different retrieval method.
    """

    FIELDS = ("target", "fident", "qcov", "tcov", "alnlen", "evalue", "bits")

    def __init__(
        self,
        executable: str = "mmseqs",
        *,
        timeout: int = 120,
        threads: int = 2,
        sensitivity: float = 7.5,
        index_dir: Path | None = None,
    ):
        self.executable = executable
        self.timeout = timeout
        self.threads = threads
        self.sensitivity = sensitivity
        self.index_dir = Path(index_dir) if index_dir else None
        self._checked_executable = None

    def version(self) -> str:
        executable = _which(self.executable)
        if executable is None:
            raise RuntimeError("MMseqs2 executable not found; install it or configure PROTEIN_MEMORY_MMSEQS")
        probe = _run(
            [executable, "version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        text = (probe.stdout + probe.stderr).strip()
        if probe.returncode or not text:
            raise RuntimeError("MMseqs2 version probe failed")
        return text

    def search(self, query_sequence: str, sequences: dict[str, str]) -> list[tuple[str, float]]:
        return [(hit["id"], hit["score"]) for hit in self.search_details(query_sequence, sequences)]

    def search_details(
        self,
        query_sequence: str,
        sequences: dict[str, str],
        *,
        index_dir: Path | None = None,
    ) -> list[dict]:
        if not sequences:
            return []
        executable = _which(self.executable)
        if executable is None:
            raise RuntimeError("MMseqs2 executable not found; install it or configure PROTEIN_MEMORY_MMSEQS")
        query_sequence = sequence_text(query_sequence)
        normalized = {}
        for key, value in sequences.items():
            if not isinstance(key, str) or not key:
                raise ValueError("Sequence target ids must be non-empty strings")
            normalized[key] = sequence_text(value)
        sequences = normalized
        if self._checked_executable != executable:
            try:
                probe = _run(
                    [executable, "version"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("MMseqs2 version probe timed out") from exc
            if probe.returncode or not (probe.stdout + probe.stderr).strip():
                raise RuntimeError("MMseqs2 version probe failed")
            self._checked_executable = executable
        with (
            tempfile.TemporaryDirectory(prefix="protein-memory-mmseqs-") as tmp,
            self._targets(sequences, executable, index_dir) as targets,
        ):
            root = Path(tmp)
            query = root / "query.fasta"
            output = root / "hits.tsv"
            query.write_text(">query\n" + query_sequence + "\n")
            try:
                result = _run(
                    [
                        executable,
                        "easy-search",
                        str(query),
                        str(targets),
                        str(output),
                        str(root / "tmp"),
                        "--format-output",
                        ",".join(self.FIELDS),
                        "-s",
                        str(self.sensitivity),
                        "--threads",
                        str(self.threads),
                        "-v",
                        "1",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("MMseqs2 easy-search timed out") from exc
            if result.returncode or not output.is_file():
                raise RuntimeError(f"MMseqs2 easy-search failed with exit {result.returncode}")
            hits = []
            for line in output.read_text().splitlines():
                if not line.strip():
                    continue
                parts = line.split("\t")
                if len(parts) != len(self.FIELDS):
                    raise RuntimeError("MMseqs2 returned an unexpected column count")
                target, fident, qcov, tcov, alnlen, evalue, bits = parts
                if target not in sequences:
                    # Never surface a hit the caller did not supply as a candidate.
                    continue
                hits.append(
                    {
                        "id": target,
                        "score": float(bits),
                        "metric": "sequence_bits",
                        "fident": float(fident),
                        "qcov": float(qcov),
                        "tcov": float(tcov),
                        "alnlen": int(alnlen),
                        "evalue": float(evalue),
                        "bits": float(bits),
                    }
                )
            hits.sort(key=lambda hit: (-hit["score"], -hit["fident"], hit["id"]))
            return hits

    @contextmanager
    def _targets(self, sequences: dict[str, str], executable: str, index_dir: Path | None = None):
        index_dir = Path(index_dir) if index_dir is not None else self.index_dir
        fasta = "".join(">" + key + "\n" + sequences[key] + "\n" for key in sorted(sequences))
        if index_dir is None:
            with tempfile.TemporaryDirectory(prefix="protein-memory-mmseqs-targets-") as tmp:
                targets = Path(tmp) / "targets.fasta"
                targets.write_text(fasta)
                yield targets
            return
        index_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (index_dir / ".index.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            signature = {
                "schema": 1,
                "executable": executable,
                "fasta_sha256": hashlib.sha256(fasta.encode()).hexdigest(),
            }
            current = index_dir / "current"
            valid = False
            try:
                manifest = json.loads((current / "manifest.json").read_text())
                valid = (
                    manifest["signature"] == signature
                    and bool(manifest["files"])
                    and all(
                        (current / name).is_file()
                        and hashlib.sha256((current / name).read_bytes()).hexdigest() == digest
                        for name, digest in manifest["files"].items()
                    )
                )
            except (OSError, ValueError, KeyError):
                pass
            if not valid:
                with tempfile.TemporaryDirectory(prefix=".build-", dir=index_dir) as tmp:
                    build = Path(tmp)
                    src_fasta = build / "targets.fasta"
                    src_fasta.write_text(fasta)
                    result = _run(
                        [executable, "createdb", str(src_fasta), str(build / "targets_db"), "-v", "1"],
                        capture_output=True,
                        text=True,
                        timeout=self.timeout,
                        check=False,
                    )
                    if result.returncode:
                        raise RuntimeError(f"MMseqs2 createdb failed with exit {result.returncode}")
                    src_fasta.unlink()
                    files = {
                        f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                        for f in build.glob("targets_db*")
                        if f.is_file()
                    }
                    if "targets_db.dbtype" not in files or "targets_db.index" not in files:
                        raise RuntimeError("MMseqs2 createdb returned incomplete database")
                    (build / "manifest.json").write_text(
                        json.dumps({"signature": signature, "files": files}, sort_keys=True)
                    )
                    shutil.rmtree(current, ignore_errors=True)
                    build.rename(current)
            yield current / "targets_db"
