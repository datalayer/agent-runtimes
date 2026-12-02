# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session uid as AgentCore's ``runtimeSessionId``, and back.

AgentCore Runtime takes a ``runtimeSessionId`` of 33 to 256 characters; a
session uid is a ULID of 26. One fixed rule, always reversible: the uid
behind the 25 characters of `PADDING`, 51 characters in all.
"""

from __future__ import annotations

from agent_runtimes.utils.ulid import is_ulid

#: What every session uid is given in front of it to be an AgentCore session id.
PADDING = "datalayer-session-padded-"

#: The shortest ``runtimeSessionId`` AgentCore takes.
AGENTCORE_MIN = 33

#: The longest ``runtimeSessionId`` AgentCore takes.
AGENTCORE_MAX = 256


def session_uid_to_agentcore(uid: str) -> str:
    """The AgentCore ``runtimeSessionId`` of a session uid.

    Raises
    ------
    ValueError
        When ``uid`` is not a session uid (a ULID), in a sentence.
    """
    uid = str(uid or "").upper()
    if not is_ulid(uid):
        raise ValueError(f"{uid!r} is not a session uid: a ULID of 26 characters.")
    return PADDING + uid


def agentcore_to_session_uid(sid: str) -> str:
    """The session uid of an AgentCore ``runtimeSessionId`` made by `session_uid_to_agentcore`.

    Raises
    ------
    ValueError
        When ``sid`` is not a session uid behind `PADDING`, in a sentence.
    """
    sid = sid or ""
    uid = sid[len(PADDING) :].upper() if sid.startswith(PADDING) else ""
    if not uid or not is_ulid(uid):
        raise ValueError(
            f"The AgentCore session id {sid!r} is not a Datalayer session: "
            f"it is a session uid (a ULID) behind {PADDING!r}."
        )
    return uid


__all__ = [
    "AGENTCORE_MAX",
    "AGENTCORE_MIN",
    "PADDING",
    "agentcore_to_session_uid",
    "session_uid_to_agentcore",
]
