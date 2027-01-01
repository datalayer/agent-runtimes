# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What the sessions of this runtime did: the one registry every decision of a session reads.

What is kept of a session, for how long, and how it goes with it when it is
paused is the Shield's (:mod:`agent_shield.guardrails.session_use`). A
session is this runtime's, by agent: an agent made again while a session
runs, or a native agent's session opened again, goes on from what was done.

A run outside a session has nothing to tell its end: an agent counts the
latest used of those alone (:data:`OUTSIDE_HELD`).
"""

from __future__ import annotations

from agent_shield.guardrails.session_use import SessionUses

__all__ = ["OUTSIDE_HELD", "session_uses"]

#: How many runs outside a session an agent counts: nothing says when one ends.
OUTSIDE_HELD = 4096

_USES = SessionUses()


def session_uses() -> SessionUses:
    """What the sessions of this runtime did."""
    return _USES
