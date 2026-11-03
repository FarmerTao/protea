"""
Protein Memory: Lightweight protein design memory system.

Integrates:
- Memvid for text/vector search
- MMseqs2 for sequence search
- Foldseek for structure search
- Chain-of-Evidence for validation
"""

from .protein_memory import ProteinMemory

__version__ = "0.3.0"
__all__ = ["ProteinMemory"]
