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
"""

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
    STATES,
    TITLE_LIMIT,
    SessionInfo,
    SessionsCapability,
    SessionsRefused,
    saving_elsewhere,
    turns_of,
)
from agent_runtimes.sessions.chats import NoChatId, session_uid_of_chat
from agent_runtimes.sessions.stores import (
    DEFAULT_SESSIONS_PATH,
    SESSIONS_PATH_VARIABLE,
    FileConversationStore,
    MemoryConversationStore,
    sessions_root,
)

__all__ = [
    "CLOUD",
    "DEFAULT_SESSIONS_PATH",
    "LOCAL",
    "LOCALITIES",
    "SESSIONS_PATH_VARIABLE",
    "STATES",
    "TITLE_LIMIT",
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
