# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Sessions: a Pydantic AI capability on one agent, each session a
`Conversation` in a `ConversationStore`, addressed ``<AGENT_ULID>:<SESSION_ULID>``.

- :mod:`agent_runtimes.sessions.addresses` — the address, the localities.
- :mod:`agent_runtimes.sessions.stores` — `FileConversationStore` (local) and
  `MemoryConversationStore` (cloud).
- :mod:`agent_runtimes.sessions.capability` — `SessionsCapability`.
- :mod:`agent_runtimes.sessions.agents` — the agents' ULIDs and the
  capability of each agent a runtime holds.
- :mod:`agent_runtimes.sessions.chats` — the session a chat over a protocol
  route (Vercel AI, AG-UI) is, from the chat's id.
- :mod:`agent_runtimes.sessions.roots` and :mod:`agent_runtimes.sessions.refused`
  — the sessions folder and `SessionsRefused`, in modules that load nothing
  of Pydantic AI.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from agent_runtimes.sessions.addresses import (
        CLOUD,
        LOCAL,
        LOCALITIES,
        Address,
        NotAnAddress,
        address_of,
        is_address,
        new_session_uid,
        parse_address,
        ulid_of,
    )
    from agent_runtimes.sessions.agents import (
        agent_id_of,
        agent_uid_of,
        forget_sessions,
        keep_sessions,
        kept_agent_uid,
        local_store,
        new_sessions,
        runtime_locality,
        sessions_of,
    )
    from agent_runtimes.sessions.capability import (
        NAME_LIMIT,
        STATES,
        SessionInfo,
        SessionsCapability,
        saving_elsewhere,
        turns_of,
    )
    from agent_runtimes.sessions.chats import NoChatId, session_uid_of_chat
    from agent_runtimes.sessions.refused import SessionsRefused
    from agent_runtimes.sessions.roots import (
        DEFAULT_SESSIONS_PATH,
        SESSIONS_PATH_VARIABLE,
        sessions_root,
    )
    from agent_runtimes.sessions.stores import (
        FileConversationStore,
        MemoryConversationStore,
    )

#: Where each name of this package lives. A name is imported when it is
#: first asked for (`__getattr__`), not with the package: the capability and
#: the stores load Pydantic AI (about half a second), which a command that
#: only parses an address (`agent sessions …` before its first request)
#: does without.
_WHERE = {
    "address_of": "agent_runtimes.sessions.addresses",
    "agent_id_of": "agent_runtimes.sessions.agents",
    "agent_uid_of": "agent_runtimes.sessions.agents",
    "forget_sessions": "agent_runtimes.sessions.agents",
    "is_address": "agent_runtimes.sessions.addresses",
    "keep_sessions": "agent_runtimes.sessions.agents",
    "kept_agent_uid": "agent_runtimes.sessions.agents",
    "local_store": "agent_runtimes.sessions.agents",
    "new_session_uid": "agent_runtimes.sessions.addresses",
    "new_sessions": "agent_runtimes.sessions.agents",
    "parse_address": "agent_runtimes.sessions.addresses",
    "runtime_locality": "agent_runtimes.sessions.agents",
    "saving_elsewhere": "agent_runtimes.sessions.capability",
    "session_uid_of_chat": "agent_runtimes.sessions.chats",
    "sessions_of": "agent_runtimes.sessions.agents",
    "sessions_root": "agent_runtimes.sessions.roots",
    "turns_of": "agent_runtimes.sessions.capability",
    "ulid_of": "agent_runtimes.sessions.addresses",
    "Address": "agent_runtimes.sessions.addresses",
    "CLOUD": "agent_runtimes.sessions.addresses",
    "DEFAULT_SESSIONS_PATH": "agent_runtimes.sessions.roots",
    "FileConversationStore": "agent_runtimes.sessions.stores",
    "LOCAL": "agent_runtimes.sessions.addresses",
    "LOCALITIES": "agent_runtimes.sessions.addresses",
    "MemoryConversationStore": "agent_runtimes.sessions.stores",
    "NAME_LIMIT": "agent_runtimes.sessions.capability",
    "NoChatId": "agent_runtimes.sessions.chats",
    "NotAnAddress": "agent_runtimes.sessions.addresses",
    "SESSIONS_PATH_VARIABLE": "agent_runtimes.sessions.roots",
    "STATES": "agent_runtimes.sessions.capability",
    "SessionInfo": "agent_runtimes.sessions.capability",
    "SessionsCapability": "agent_runtimes.sessions.capability",
    "SessionsRefused": "agent_runtimes.sessions.refused",
}


def __getattr__(name: str) -> Any:
    """Import the module that holds ``name`` and say the name, once."""
    where = _WHERE.get(name)
    if where is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(where), name)
    globals()[name] = value
    return value


__all__ = [
    "CLOUD",
    "DEFAULT_SESSIONS_PATH",
    "LOCAL",
    "LOCALITIES",
    "NAME_LIMIT",
    "SESSIONS_PATH_VARIABLE",
    "STATES",
    "Address",
    "FileConversationStore",
    "MemoryConversationStore",
    "NoChatId",
    "NotAnAddress",
    "SessionInfo",
    "SessionsCapability",
    "SessionsRefused",
    "address_of",
    "agent_id_of",
    "agent_uid_of",
    "forget_sessions",
    "is_address",
    "keep_sessions",
    "kept_agent_uid",
    "local_store",
    "new_session_uid",
    "new_sessions",
    "parse_address",
    "runtime_locality",
    "saving_elsewhere",
    "session_uid_of_chat",
    "sessions_of",
    "sessions_root",
    "turns_of",
    "ulid_of",
]
