"""Content-addressed, byte-identical structure queries for a restricted server.

The caller supplies a registered server-readable directory. No root expansion,
text fallback, coordinate rewrite, or mutation of the source artifact is allowed.
"""

import hashlib
import json
import os
import tempfile
from pathlib import Path


class StagedStructureStore:
    def __init__(self, store, allowed_directory, receipt_path):
        self.store = store
        self.directory = Path(allowed_directory).resolve()
        self.receipt_path = Path(receipt_path)

    def recall(self, *args, **kwargs):
        if kwargs.get("mode") != "structure":
            return self.store.recall(*args, **kwargs)
        source = Path(kwargs["structure_path"]).resolve(strict=True)
        data = source.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if source.suffix.lower() not in (".cif", ".pdb", ".mmcif"):
            raise ValueError("Unsupported structure query format")
        self.directory.mkdir(parents=True, exist_ok=True)
        dest = self.directory / (digest + source.suffix.lower())
        if not dest.exists():
            fd, name = tempfile.mkstemp(prefix=".query-", dir=self.directory)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                try:
                    os.link(name, dest)
                except FileExistsError:
                    pass
            finally:
                Path(name).unlink(missing_ok=True)
        if dest.is_symlink() or hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
            raise ValueError("Staged structure digest mismatch")
        receipt = {"source_path": str(source), "staged_path": str(dest), "sha256": digest, "bytes": len(data)}
        self.receipt_path.parent.mkdir(parents=True, exist_ok=True)
        with self.receipt_path.open("a") as f:
            f.write(json.dumps(receipt) + "\n")
        return self.store.recall(*args, **{**kwargs, "structure_path": str(dest)})
