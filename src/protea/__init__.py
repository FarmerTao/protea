"""Public Python entry points for local, evidence-linked agent memory."""

from .client import ProteaClient
from .core import ProteaMemory

__version__ = "0.5.0"
__all__ = ["ProteaClient", "ProteaMemory"]
