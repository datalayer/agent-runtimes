# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A chat over a protocol route is a session: which one.

A protocol that carries a conversation names it — the Vercel AI chat id (the
request's top-level ``id``), the AG-UI thread id (``threadId``). On a runtime
that conversation **is** one session of the agent it talks to, opened by its
first message and continued by the next: the session is the unit, a chat a
view of it.

The session's uid is told from the chat's id alone (`session_uid_of_chat`),
with nothing stored:

- an id that is a ULID **is** the session's uid (uppercased). The chats of
  agent-runtimes — the React chat, the CLI's AG-UI client — name their
  threads with ULIDs (`generateSessionUid`, `new_ulid`), so the address
  ``<AGENT_ULID>:<chat id>`` is the session's, known to the client before
  its first message;
- any other id (another client's ``useChat`` id, a UUID) names the ULID
  derived from the agent's ULID and that id: the first 128 bits of
  ``SHA-256("<AGENT_ULID>:<chat id>")``, written in Crockford's base32. The
  same chat of the same agent is the same session on every request and on
  every pod (a resumed runtime keeps its agents' ULIDs); the same id sent to
  another agent is another session. Such a uid sorts by its hash, not by
  when it was minted: nothing reads a session's age from its uid.

A chat with no id names no conversation, and none is made up for it.
"""

from __future__ import annotations

import hashlib

from agent_runtimes.sessions.addresses import ulid_of
from agent_runtimes.utils.ulid import is_ulid

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class NoChatId(ValueError):
    """A chat that names no conversation, said in a sentence."""


def session_uid_of_chat(agent_uid: str, chat_id: str) -> str:
    """The uid of the session a chat of an agent is: the chat's id when it
    is a ULID, else the ULID derived from the agent's and that id.

    Raises
    ------
    NoChatId
        When the chat names no conversation.
    NotAnAddress
        When ``agent_uid`` is not a ULID.
    """
    agent = ulid_of(agent_uid, "An agent's uid")
    said = str(chat_id or "").strip()
    if not said:
        raise NoChatId(
            "The chat names no conversation: send its id (the Vercel AI chat id, "
            "the AG-UI thread id), which is its session."
        )
    if is_ulid(said.upper()):
        return said.upper()
    digest = hashlib.sha256(f"{agent}:{said}".encode("utf-8")).digest()
    value = int.from_bytes(digest[:16], "big")
    return "".join(_CROCKFORD[(value >> shift) & 31] for shift in range(125, -1, -5))


__all__ = ["NoChatId", "session_uid_of_chat"]
