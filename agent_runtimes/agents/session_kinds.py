# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Whether a session is an agent's or a runtime-agent's, said by the agent uid
its record names.

A module of its own, importing nothing: the session commands of the CLI
(`agent sessions …`) ask it on every call, and `agents.record` (which holds
the recorder, so pydantic_ai and the MCP client: over a second to import)
says the same names from here.
"""

from __future__ import annotations

from typing import Any

__all__ = ["RUNTIME_AGENT_PREFIX", "agentspec_uid_of_runtime_agent", "session_kind"]

#: What the record names as the agent of a session of an agent made in the
#: runtime's process (``/api/v1/runtime-agents``) without an agent spec saved
#: in the space — before its catalogue agentspec's id. Its sessions are
#: told from an agent's by this.
RUNTIME_AGENT_PREFIX = "agent:"


def agentspec_uid_of_runtime_agent(agent_spec: str) -> str:
    """The agent uid the sessions of an agent made in the runtime are recorded under."""
    return f"{RUNTIME_AGENT_PREFIX}{agent_spec}"


def session_kind(agentspec_uid: Any) -> str:
    """Whether a session is an ``agent``'s or a ``runtime-agent``'s: said by
    the agent uid its record names.
    """
    return (
        "runtime-agent"
        if str(agentspec_uid or "").startswith(RUNTIME_AGENT_PREFIX)
        else "agent"
    )
