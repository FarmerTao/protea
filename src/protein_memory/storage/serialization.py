"""Strict serialization shared by MV2 records and biological adapters."""

import json
import re
from datetime import datetime, timezone


def timestamp(value=None):
    dt = datetime.now(timezone.utc) if value is None else datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timestamps must include a timezone")
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    )


def sequence_text(value):
    if not isinstance(value, str):
        raise ValueError("sequence must be a string")
    value = "".join(value.split()).upper()
    if not value or not re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWYBXZJUO]+", value):
        raise ValueError("Expected an amino-acid sequence without gaps or stop symbols")
    return value
