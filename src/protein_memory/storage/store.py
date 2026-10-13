"""Public EverOS-backed API; utilities retained for dataset compatibility."""

from .everos import EverOSMemory as MemoryStore
from .evidence import canonical, timestamp

__all__ = ["MemoryStore", "canonical", "timestamp"]
