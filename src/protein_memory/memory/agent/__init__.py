"""Agent-side memory extractors — 3 Extractors + the re-exported ``everalgo.boundary.BoundaryDetector``."""

import logging

from protein_memory.memory.agent.boundary import BoundaryDetector
from protein_memory.memory.agent.case import AgentCaseExtractor
from protein_memory.memory.agent.gate import (
    AgentCaseGate,
    CaseGateConfig,
    CaseGateDecision,
    CaseGateQuestion,
    CaseJudge,
    should_extract_skill,
)
from protein_memory.memory.agent.profile import AgentProfileExtractor
from protein_memory.memory.agent.reasons import (
    CaseExtractionResult,
    CaseSkipReason,
    OpOutcome,
    SkillExtractionResult,
    SkillSkipReason,
)
from protein_memory.memory.agent.skill import AgentSkillExtractor

__all__ = [
    "AgentCaseExtractor",
    "AgentCaseGate",
    "AgentProfileExtractor",
    "AgentSkillExtractor",
    "BoundaryDetector",
    "CaseExtractionResult",
    "CaseGateConfig",
    "CaseGateDecision",
    "CaseGateQuestion",
    "CaseJudge",
    "CaseSkipReason",
    "OpOutcome",
    "SkillExtractionResult",
    "SkillSkipReason",
    "should_extract_skill",
]

# Library logging setup (ADR-013): NullHandler on each subpackage logger.
logging.getLogger(__name__).addHandler(logging.NullHandler())
