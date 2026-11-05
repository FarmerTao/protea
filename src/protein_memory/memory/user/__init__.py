"""User-side memory extractors — 4 Extractors + EpisodeReflector + EpisodeSummarizer + boundary re-exports.

:class:`BoundaryDetector` and :class:`DetectionResult` are ``everalgo.boundary``'s own, re-exported unchanged;
``everalgo.agent_memory`` re-exports the same class.
"""

import logging

from protein_memory.memory.boundary import DetectionResult
from protein_memory.memory.user._language import OutputLanguage
from protein_memory.memory.user.atomic_fact import AtomicFactExtractor
from protein_memory.memory.user.boundary import BoundaryDetector
from protein_memory.memory.user.episode import EpisodeExtractor, EpisodeSummarizer
from protein_memory.memory.user.foresight import ForesightExtractor
from protein_memory.memory.user.profile import ProfileExtractor
from protein_memory.memory.user.reflect import EpisodeReflector

__all__ = [
    "AtomicFactExtractor",
    "BoundaryDetector",
    "DetectionResult",
    "EpisodeExtractor",
    "EpisodeReflector",
    "EpisodeSummarizer",
    "ForesightExtractor",
    "OutputLanguage",
    "ProfileExtractor",
]

# Library logging setup (ADR-013): NullHandler on each subpackage logger.
logging.getLogger(__name__).addHandler(logging.NullHandler())
