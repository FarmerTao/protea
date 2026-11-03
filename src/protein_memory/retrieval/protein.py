"""Public protein retrieval facade re-exporting sequence, structure and chain-role modules."""

from __future__ import annotations

import shutil
import subprocess

from protein_memory.retrieval.chain_roles import (
    NAMESPACES,
    extract_chain_roles,
    verify_interface_assignments,
)
from protein_memory.retrieval.foldseek import FoldseekSearch
from protein_memory.retrieval.mmseqs import MMseqsSearch

__all__ = [
    "MMseqsSearch",
    "FoldseekSearch",
    "NAMESPACES",
    "extract_chain_roles",
    "verify_interface_assignments",
    "shutil",
    "subprocess",
]
