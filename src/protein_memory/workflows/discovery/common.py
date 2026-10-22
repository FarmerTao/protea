"""Small append-only H34 persistence helpers; no scientific defaults or calls."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.discovery"


import hashlib
import json
import os
from pathlib import Path
from datetime import datetime, timezone


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def exclusive(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as stream:
        stream.write(encoded(value) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def status(path, value):
    """Only transient controller status uses replacement; evidence never does."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("." + path.name + "." + str(os.getpid()))
    with temp.open("w") as stream:
        stream.write(encoded(value) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def append(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        stream.write(encoded(value) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def verify_sources(rows):
    for row in rows:
        if sha(row["path"]) != row["sha256"]:
            raise ValueError("Registered source changed: " + row["path"])


class Journal:
    """Single episode owner; each persisted event links the previous event."""
    def __init__(self, path):
        self.path = Path(path)
        if self.path.exists():
            raise FileExistsError("A replay journal cannot be restarted")
        self.previous = None
        self.count = 0

    def __call__(self, event):
        if {"ordinal", "previous_event_id", "event_id"} & set(event):
            raise ValueError("Journal accepts unhashed events; persist prehashed learning events separately")
        row = dict(event, ordinal=self.count + 1, previous_event_id=self.previous)
        row["event_id"] = digest(row)
        append(self.path, row)
        self.previous = row["event_id"]
        self.count += 1
        return row["event_id"]


def audit_journal(path):
    previous = None
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    for number, row in enumerate(rows, 1):
        if row["ordinal"] != number or row["previous_event_id"] != previous:
            raise ValueError("Journal order changed")
        if row["event_id"] != digest({k: v for k, v in row.items() if k != "event_id"}):
            raise ValueError("Journal event changed")
        previous = row["event_id"]
    return rows
