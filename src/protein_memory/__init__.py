"""Protein memory public API and compatibility aliases for pre-0.4 imports."""
import sys
from importlib import import_module

from .adapters.agent_tools import AgentTools
from .adapters.remote import RemoteMemoryStore
from .storage.everos import EverOSError, EverOSMemory
from .storage.evidence import EvidenceStore

MemoryStore = EverOSMemory
__all__ = ["EverOSMemory", "EverOSError", "EvidenceStore", "MemoryStore", "RemoteMemoryStore", "AgentTools"]

# Aliases reference the same module object, including for legacy monkeypatches.
# New implementation code imports canonical subpackages, never these aliases.

_LEGACY_MODULES = {'evidence': 'storage.evidence', 'everos': 'storage.everos', 'store': 'storage.store', 'governance': 'memory.governance', 'evolution': 'memory.evolution', 'protein': 'retrieval.protein', 'native_index': 'retrieval.native_index', 'judgment': 'judging.judgment', 'agent_tools': 'adapters.agent_tools', 'remote': 'adapters.remote', 'design_bridge': 'adapters.design_bridge', 'everos_extension': 'adapters.everos_extension', 'harness': 'adapters.harness', 'design_telemetry': 'diagnostics.design_telemetry', 'experiment_manifest': 'diagnostics.experiment_manifest'}
for _old, _new in _LEGACY_MODULES.items():
    _module = import_module(f"{__name__}.{_new}")
    sys.modules[f"{__name__}.{_old}"] = _module
    globals()[_old] = _module
