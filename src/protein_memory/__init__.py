"""EverOS-based protein memory with lossless evidence and optional protein indexes."""

from .agent_tools import AgentTools
from .everos import EverOSError, EverOSMemory
from .evidence import EvidenceStore
from .remote import RemoteMemoryStore

MemoryStore = EverOSMemory

__all__ = ["EverOSMemory", "EverOSError", "EvidenceStore", "MemoryStore", "RemoteMemoryStore", "AgentTools"]

_LEGACY_MODULES = {'evidence': 'storage.evidence', 'everos': 'storage.everos', 'store': 'storage.store', 'governance': 'memory.governance', 'evolution': 'memory.evolution', 'protein': 'retrieval.protein', 'native_index': 'retrieval.native_index', 'judgment': 'judging.judgment', 'laya_server': 'judging.laya_server', 'agent_tools': 'adapters.agent_tools', 'remote': 'adapters.remote', 'design_bridge': 'adapters.design_bridge', 'everos_extension': 'adapters.everos_extension', 'harness': 'adapters.harness', 'design_telemetry': 'diagnostics.design_telemetry', 'experiment_manifest': 'diagnostics.experiment_manifest', 'dream': 'memory.dream', 'loss_trials': 'memory.loss_trials', 'procedural': 'memory.procedural'}
