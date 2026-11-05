"""Public Python entry points for local, evidence-linked agent memory."""

from .client import ProteaClient
from .protein_memory import ProteinMemory

__version__ = "0.5.0"
__all__ = ["ProteaClient", "ProteinMemory"]
