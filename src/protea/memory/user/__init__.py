"""User-side memory extractors — 4 Extractors + EpisodeReflector + EpisodeSummarizer + boundary re-exports.

:class:`BoundaryDetector` and :class:`DetectionResult` are ``everalgo.boundary``'s own, re-exported unchanged;
``everalgo.agent_memory`` re-exports the same class.
"""

import logging

from protea.memory.boundary import DetectionResult
from protea.memory.user._language import OutputLanguage
from protea.memory.user.atomic_fact import AtomicFactExtractor
from protea.memory.user.boundary import BoundaryDetector
from protea.memory.user.episode import EpisodeExtractor, EpisodeSummarizer
from protea.memory.user.foresight import ForesightExtractor
from protea.memory.user.profile import ProfileExtractor
from protea.memory.user.reflect import EpisodeReflector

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
