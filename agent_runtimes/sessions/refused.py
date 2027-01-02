# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Why a session operation did not happen: `SessionsRefused`.

A module that imports nothing: the places a session is acted on
(`agent_runtimes.sessions.places`) say their refusals with it without
loading the capability (`agent_runtimes.sessions.capability`, which says the
name again) and Pydantic AI with it.
"""

from __future__ import annotations

__all__ = ["REFUSED", "SessionsRefused"]

#: How a turn ended on something a person, a rule, or nobody answering in time
#: refused is said: the ``code`` of its ``RUN_ERROR``, and its status.
REFUSED = "refused"


class SessionsRefused(Exception):
    """Why a session operation did not happen, in a sentence, with the HTTP status to say it with."""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason
