"""The two stable memory identities. agent_id alone selects storage and rules.

Hosts (opendde, codex, claude-code) are recorded as ``source`` and never partition
memory. Changing agent_id is the only way to change the case/skill policy.
"""

from __future__ import annotations

APP_ID = "protea"
DEFAULT = "default"  # how to execute tasks reliably: tools, environment, recovery
PROTEIN_DESIGN = "protein-design"  # what works for which target/protocol, with evidence
AGENTS = (DEFAULT, PROTEIN_DESIGN)


def check(agent_id, app_id=APP_ID):
    """Validate the identity pair; returns agent_id."""
    if app_id != APP_ID:
        # "protein-design" used to be an app_id; it is now an agent_id.
        raise ValueError(f"app_id must be {APP_ID!r}; protein-design is an agent_id")
    if agent_id not in AGENTS:
        raise ValueError(f"agent_id must be one of {AGENTS}; host identity belongs in source")
    return agent_id