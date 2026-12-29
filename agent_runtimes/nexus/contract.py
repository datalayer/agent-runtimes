# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What the NEXUS streams say to each other: kinds, limits, shapes, signatures.

An agent takes part in another agent's session as an author of kind `AGENT`:
a person's message naming ``@researcher`` runs a turn of that agent in a
session of its own, opened for the poster, and its answer is posted back into
the session it was named in, stamped with an `AgentAuthor`. Everybody in
the session reads it on the ui socket as any message (the ``meta`` op
``{said, by}``), and sees the agent at work meanwhile (``{agent_working}``).

This module holds no logic beyond pure builders: every part of the feature
imports it, and it changes only as a whole.

- the kinds and the extension's URI (`AGENT`, `EXTENSION_URI`);
- the limits (`MAX_MENTIONS`, `MAX_HOPS`, `MAX_POST_CHARS`,
  `CONTEXT_MESSAGES`, `CONTEXT_CHARS`, `MENTIONABLE_ROWS`);
- the shapes (`RunsAs`, `AgentAuthor`, `Mentionable`, `AgentPost`,
  `AgentWorking`);
- the builders (`agent_author`, `agent_said_by`);
- the signatures one part provides another (`MentionableFor`,
  `RelayMentions`, `TellWorking`);
- the route (`MENTIONABLE_PATH`) and the ui socket's op (`WORKING_OP`).
"""

from __future__ import annotations

from typing import (
    Any,
    Awaitable,
    List,
    Literal,
    Mapping,
    Optional,
    Protocol,
    TypedDict,
)

from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = [
    "AGENT",
    "CONTEXT_CHARS",
    "CONTEXT_MESSAGES",
    "EXTENSION_URI",
    "MAX_HOPS",
    "MAX_MENTIONS",
    "MAX_POST_CHARS",
    "MENTIONABLE_PATH",
    "MENTIONABLE_ROWS",
    "WORKING_OP",
    "AgentAuthor",
    "AgentPost",
    "AgentWorking",
    "Mentionable",
    "MentionableFor",
    "RelayMentions",
    "RunsAs",
    "TellWorking",
    "agent_author",
    "agent_said_by",
]

#: The kind of an author, and of a caller, that is an agent in another's session.
AGENT = "agent"

#: The A2A extension an agent speaks to post into a session of another runtime.
EXTENSION_URI = "https://datalayer.ai/extensions/nexus/v1"

#: The agents one message names at most; more are not run.
MAX_MENTIONS = 3
#: Only a person's mention runs an agent: an agent's answer names nobody it runs.
MAX_HOPS = 0
#: The longest text an agent posts, or is sent, in one message.
MAX_POST_CHARS = 8000
#: The messages of the session sent with a mention to an agent that runs as
#: the same account; an agent of another account gets the mention's text only.
CONTEXT_MESSAGES = 10
#: The longest context sent with a mention, all messages together.
CONTEXT_CHARS = 16000
#: The agents the mentionable route answers at most.
MENTIONABLE_ROWS = 50

#: The route of the agents a poster may mention in a session, under the API prefix.
MENTIONABLE_PATH = "/agents/{agent_uid}/sessions/{session_uid}/mentionable"
#: The key of the ui socket's ``meta`` op telling an agent at work in a session.
WORKING_OP = "agent_working"

_ULID_CHARS = 26


class RunsAs(TypedDict):
    """The account an agent runs as: its policy and its bill."""

    kind: Literal["user", "team", "organization"]
    handle: str


class AgentAuthor(TypedDict):
    """An agent as the author of a message, stamped as ``metadata["author"]``."""

    kind: Literal["agent"]
    uid: str
    name: str
    handle: None
    emoji: str
    session: str
    runs_as: RunsAs


class Mentionable(TypedDict):
    """An agent a poster may mention in a session."""

    agent_uid: str
    name: str
    mention: str
    emoji: str
    runs_as: RunsAs
    same_account: bool


class AgentWorking(TypedDict):
    """An agent at work on a mention in a session, since when."""

    uid: str
    name: str
    emoji: str
    session: str
    since: str


class AgentPost(BaseModel):
    """
    One mention, as it is relayed to the agent it names.

    Attributes
    ----------
    uid : str
        The ULID of the message that named the agent.
    from_address : str
        The session it was named in, ``<AGENT_ULID>:<SESSION_ULID>``.
    to_agent_uid : str
        The ULID of the agent named.
    text : str
        What the message said, at most `MAX_POST_CHARS`.
    refs : list of str
        The uids of the items it points at (documents, notebooks, …).
    hop : int
        How many mentions led here, at most `MAX_HOPS`.
    space_uid : str or None
        The Space the session is shared with, when it is.
    """

    model_config = ConfigDict(frozen=True)

    uid: str
    from_address: str
    to_agent_uid: str
    text: str = Field(max_length=MAX_POST_CHARS)
    refs: List[str] = Field(default_factory=list, max_length=20)
    hop: int = Field(default=0, ge=0, le=MAX_HOPS)
    space_uid: Optional[str] = None

    @field_validator("uid", "to_agent_uid")
    @classmethod
    def _ulid(cls, value: str) -> str:
        """Hold a ULID, uppercased."""
        value = value.strip().upper()
        if len(value) != _ULID_CHARS:
            raise ValueError(f"{value!r} is no ULID.")
        return value

    @field_validator("from_address")
    @classmethod
    def _address(cls, value: str) -> str:
        """Hold a session's address, uppercased."""
        value = value.strip().upper()
        agent, _, session = value.partition(":")
        if len(agent) != _ULID_CHARS or len(session) != _ULID_CHARS:
            raise ValueError(f"{value!r} is no session address.")
        return value


def agent_author(
    agent_uid: str, name: str, emoji: str, session: str, runs_as: RunsAs
) -> AgentAuthor:
    """
    Build the author an agent's message is stamped with.

    Parameters
    ----------
    agent_uid : str
        The agent's ULID.
    name : str
        The agent's name, as people know it.
    emoji : str
        The agent's emoji, ``""`` for none.
    session : str
        The agent's own session the answer came from.
    runs_as : RunsAs
        The account the agent runs as.

    Returns
    -------
    AgentAuthor
        The author, its name and emoji trimmed.
    """
    return {
        "kind": "agent",
        "uid": agent_uid.strip().upper(),
        "name": " ".join(name.split())[:80] or agent_uid,
        "handle": None,
        "emoji": emoji.strip(),
        "session": session.strip().upper(),
        "runs_as": runs_as,
    }


def agent_said_by(author: Any) -> str:
    """
    Say how an agent's message is known: ``"Researcher (agent)"``.

    Parameters
    ----------
    author : Any
        A message's author.

    Returns
    -------
    str
        The words, ``""`` for an author that is no agent.
    """
    if not isinstance(author, Mapping) or author.get("kind") != AGENT:
        return ""
    return f"{author.get('name') or author.get('uid') or 'An agent'} (agent)"


class MentionableFor(Protocol):
    """The agents a caller may mention in a held session (stream 2)."""

    def __call__(self, live: Any, caller: Any) -> Awaitable[List[Mentionable]]:
        """Answer them, at most `MENTIONABLE_ROWS`, in one bounded read."""
        ...


class RelayMentions(Protocol):
    """Relay the mentions of a person's message (stream 1); never blocks."""

    def __call__(self, live: Any, text: str, caller: Any, message_uid: str) -> None:
        """Schedule each mention's turn, and return at once."""
        ...


class TellWorking(Protocol):
    """Tell the session an agent is at work on a mention, or done (stream 2)."""

    def __call__(
        self, live: Any, working: Optional[AgentWorking], *, uid: str = ""
    ) -> None:
        """Send the ``agent_working`` op; ``None`` with the agent's ``uid`` ends it."""
        ...
