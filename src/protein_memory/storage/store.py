"""Public EverOS-backed API; utilities retained for dataset compatibility."""

from protein_memory.storage.everos import EverOSMemory as MemoryStore
from protein_memory.storage.evidence import canonical, timestamp

__all__ = ["MemoryStore", "canonical", "timestamp"]
