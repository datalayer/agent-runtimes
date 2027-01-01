# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who said each of a person's messages in a session: its author.

A session is its creator's, and the agent's owner joins it and posts in it
too (`routes.agentspecs._may_drive`): each of the person's messages says who
posted it, as ``metadata["author"]`` on the `ModelRequest` that carries it::

    {"kind": "person" | "local", "uid": str, "name": str, "handle": str | null,
     "emoji": str}

``emoji`` is the one the person chose for their profile (IAM's ``emoji``,
as their token says it), ``""`` when they chose none: the chat and the CLI
lead each of their messages with it. ``through`` is the client a question of
theirs came through (`sessions.asked`), absent for a message of their own.

An agent that answers a mention in another agent's session is an author
too, of kind ``agent`` (`agent_teams.mentions.contract.AgentAuthor`): the relay posts its
answer inside `posting_as` with it (`agent_teams.mentions.relay`). Only a person's message
runs a mentioned agent (`runs_mentions`): an agent's never does.

It is stamped here, on the server, from the authorized caller of the
request that posted the turn — never from what a client sent: a client's
``author`` is written over. An assistant's message carries none: the agent
is the agent. A message kept before authors were stamped has none, and is
shown with none.

A turn runs inside `posting_as`, which names its author; the runtime's
stores stamp the person's messages of each save made inside it
(`stamp_asked`), and so does the usage capability on the run's own messages
before the agent's context snapshot is taken from them.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Iterator, Optional, Sequence

from pydantic_ai.messages import ModelRequest, UserPromptPart

#: The key of a message's metadata that names its author.
AUTHOR_KEY = "author"


def author_of(caller: Any) -> Optional[Dict[str, Any]]:
    """The author a caller's messages are stamped with.

    Parameters
    ----------
    caller : Caller
        The authorized caller of the request that posted the turn.

    Returns
    -------
    dict or None
        ``{kind, uid, name, handle, emoji}`` for a person signed in, or the machine
        itself (``local``); the same with ``channel`` for a place the session
        declared (`sessions.channels.channel_author`); ``None`` for anybody
        else (a visitor, an embed's visitor, a host, a principal): their
        messages carry no author.
    """
    kind = str(getattr(caller, "kind", "") or "")
    if kind == "channel":
        # Who wrote in a place the session declared, and where.
        from agent_runtimes.sessions.channels import channel_author

        return channel_author(caller)
    if kind not in ("person", "local"):
        return None
    through = str(getattr(caller, "through", "") or "")
    return {
        "kind": kind,
        "uid": str(getattr(caller, "uid", "") or ""),
        "name": str(getattr(caller, "name", "") or ""),
        "handle": str(getattr(caller, "handle", "") or "") or None,
        "emoji": str(getattr(caller, "emoji", "") or ""),
        # The client their question came through (`sessions.asked`), when one did.
        **({"through": through} if through else {}),
    }


#: The kinds of author whose messages run the agents they mention.
MENTIONING_KINDS = frozenset({"person", "local"})


def runs_mentions(author: Optional[Dict[str, Any]]) -> bool:
    """Whether a message by ``author`` runs the agents it mentions.

    Parameters
    ----------
    author : dict or None
        The message's author (`author_of`, `author_said`).

    Returns
    -------
    bool
        True for a person signed in or the machine itself; never for an
        agent (kind ``agent``), a channel's writer, a question that came
        through a client, which may have written it (``through``), or a
        message with no author.
    """
    return (
        isinstance(author, dict)
        and author.get("kind") in MENTIONING_KINDS
        and not author.get("through")
    )


@dataclass(frozen=True)
class Posting:
    """The turn under way's author: ``None`` for a caller who is stamped none."""

    author: Optional[Dict[str, Any]]


_POSTING: contextvars.ContextVar[Optional[Posting]] = contextvars.ContextVar(
    "session_posting", default=None
)


@contextmanager
def posting_as(author: Optional[Dict[str, Any]]) -> Iterator[None]:
    """Stamp the person's messages saved inside this block with ``author``.

    Parameters
    ----------
    author : dict or None
        What `author_of` said of the turn's poster; ``None`` takes away any
        author a client said.

    Yields
    ------
    None
        Inside the block, `stamp_asked` stamps with ``author``.
    """
    token = _POSTING.set(Posting(author))
    try:
        yield
    finally:
        _POSTING.reset(token)


def enter_posting(author: Optional[Dict[str, Any]]) -> None:
    """`posting_as` for the rest of the current task: a turn's own task enters it once.

    Parameters
    ----------
    author : dict or None
        What `author_of` said of the turn's poster.
    """
    _POSTING.set(Posting(author))


def posting() -> Optional[Posting]:
    """The turn under way's author, or ``None`` outside a turn.

    Returns
    -------
    Posting or None
        What `posting_as` said; ``None`` where nothing posts (an import, a
        fork, a read).
    """
    return _POSTING.get()


def asks(message: Any) -> bool:
    """Whether a message is one of the person's: a request with a user prompt.

    Parameters
    ----------
    message : ModelMessage
        A message of a conversation.

    Returns
    -------
    bool
        True for a `ModelRequest` carrying a `UserPromptPart`.
    """
    return isinstance(message, ModelRequest) and any(
        isinstance(part, UserPromptPart) for part in message.parts
    )


def stamp_asked(messages: Sequence[Any]) -> None:
    """Stamp, in place, the person's messages among ``messages`` with the
    author of the turn under way (`posting_as`); nothing outside a turn.

    Whatever author a message said is written over: a client's is never
    taken.

    Parameters
    ----------
    messages : sequence of ModelMessage
        The messages a turn adds: what a save stores new, what a run said.
    """
    current = _POSTING.get()
    if current is None:
        return
    for message in messages:
        if not asks(message):
            continue
        metadata = {
            key: value
            for key, value in dict(message.metadata or {}).items()
            if key != AUTHOR_KEY
        }
        if current.author is not None:
            metadata[AUTHOR_KEY] = dict(current.author)
        message.metadata = metadata


def author_said(message: Any) -> Optional[Dict[str, Any]]:
    """The author a person's message was stamped with, or ``None``.

    Parameters
    ----------
    message : ModelMessage
        A message of a conversation.

    Returns
    -------
    dict or None
        ``metadata["author"]``; ``None`` for a message kept before authors
        were stamped, or posted by a caller stamped none.
    """
    said = (getattr(message, "metadata", None) or {}).get(AUTHOR_KEY)
    return dict(said) if isinstance(said, dict) else None


def authors_imported(messages: Sequence[Any], caller: Any) -> list[Any]:
    """The messages of an export, each author kept only where the importer may
    vouch for it.

    The platform (a ``local`` caller: the Operator resuming a session, the
    machine itself) keeps every author the export says. Anyone else keeps
    only the authors naming them: an export is a file, and a file edited by
    hand must never show a message as another person's.

    Parameters
    ----------
    messages : sequence of dict
        The export's messages, as JSON (``ModelMessagesTypeAdapter``).
    caller : Caller
        Who imports it.

    Returns
    -------
    list of dict
        The messages, any author the caller cannot vouch for removed.
    """
    if getattr(caller, "kind", "") == "local":
        return list(messages)
    own = getattr(caller, "uid", "") if getattr(caller, "kind", "") == "person" else ""
    kept: list[Any] = []
    for message in messages:
        metadata = message.get("metadata") if isinstance(message, dict) else None
        said = metadata.get(AUTHOR_KEY) if isinstance(metadata, dict) else None
        if (
            not isinstance(metadata, dict)
            or said is None
            or (own and isinstance(said, dict) and said.get("uid") == own)
        ):
            kept.append(message)
            continue
        kept.append(
            {
                **message,
                "metadata": {k: v for k, v in metadata.items() if k != AUTHOR_KEY},
            }
        )
    return kept


__all__ = [
    "AUTHOR_KEY",
    "MENTIONING_KINDS",
    "Posting",
    "asks",
    "author_of",
    "author_said",
    "authors_imported",
    "enter_posting",
    "posting",
    "posting_as",
    "runs_mentions",
    "stamp_asked",
]
