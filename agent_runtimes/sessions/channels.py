# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session's channels: who posts in a session from a place elsewhere.

A session declares a place of a host — a channel of a Slack workspace its
agent's owner installed the agent in — and that place is then part of it
(the platform keeps which, ai-agents' ``services.session_channels``; never
the runtime). What is posted there reaches the session with a **channel
token**: a host token that names no person and no link, only the place, the
one session that declared it and who wrote there, as the host says their
name. ai-agents' ``/agents/hosts/whoami`` answers it ``channel: {...}``
while the place is still declared, and `channel_caller` makes it a caller
of kind `CHANNEL`.

What such a caller does, and all it does:

- **post a message in the session its token names** — `reaches` holds it to
  the one route (``POST …/sessions/<uid>/messages``) of that one session:
  every other route of the runtime refuses it before anything is read;
- as **somebody the session is shared with to write**, never more: only
  while the session is open (it resumes nothing), answering only what a turn
  of its own asks, with nothing of the opener's memory read or written
  (`agents.sessions.LiveSession.joined_by`, shared);
- in the name of the deployment's principal, inside the rules of the
  account the agent runs for: where the message was written changes none.

Each message it posts says who wrote it and where, as ``metadata["author"]``
(`channel_author`)::

    {"kind": "channel", "uid": "channel:<hash>", "name": "Ann", "handle": null,
     "emoji": "", "channel": {"kind": "slack", "label": "Slack",
     "place": "channel", "name": "general", "sigil": "#"}}

shown as *Ann in Slack channel #general* (`said_by`).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Mapping, Optional

__all__ = [
    "CHANNEL",
    "NOT_ITS_SESSION",
    "channel_author",
    "channel_caller",
    "is_channel",
    "posts_in",
    "reaches",
    "said_by",
]

#: The kind of a caller that posts from a place a session declared.
CHANNEL = "channel"

#: Said to a channel token on any route but the messages of its session.
NOT_ITS_SESSION = (
    "A channel posts messages in the session that declared it, and does nothing else."
)

#: The one route a channel token reaches: the messages of one session.
_MESSAGES = re.compile(r"/sessions/([^/]+)/messages/?$")


def is_channel(caller: Any) -> bool:
    """
    Whether a caller posts from a place a session declared.

    Parameters
    ----------
    caller : Caller
        Who called.

    Returns
    -------
    bool
        True for a caller of kind `CHANNEL`.
    """
    return getattr(caller, "kind", "") == CHANNEL


def channel_caller(said: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """
    What ``whoami`` says of a channel token, as the fields of its caller.

    Parameters
    ----------
    said : Mapping
        What ai-agents' ``/agents/hosts/whoami`` answered.

    Returns
    -------
    dict or None
        ``{kind, name, session, channel}`` for a channel token — the
        writer's name, the address of the one session it posts in, and the
        place as ``(kind, label, place, name, sigil)`` — or ``None`` for a
        host token of any other sort. A channel that names no session is
        ``None`` too: it then reaches nothing.
    """
    channel = said.get("channel")
    if not isinstance(channel, Mapping):
        return None
    session = str(channel.get("session") or "").strip().upper()
    kind = str(channel.get("kind") or "").strip()
    if not session or not kind:
        return None
    return {
        "kind": CHANNEL,
        "name": " ".join(str(channel.get("author") or "").split())[:80],
        "session": session,
        "channel": (
            kind,
            str(channel.get("label") or kind.title()),
            str(channel.get("place") or "channel"),
            str(channel.get("name") or channel.get("id") or ""),
            str(channel.get("sigil") or ""),
        ),
    }


def reaches(caller: Any, method: str, path: str) -> bool:
    """
    Whether a request is the one a channel token makes.

    Parameters
    ----------
    caller : Caller
        A caller of kind `CHANNEL`.
    method : str
        The request's method; ``""`` for a WebSocket.
    path : str
        The request's path.

    Returns
    -------
    bool
        True for ``POST …/sessions/<uid>/messages`` of the session its
        token names, and for nothing else.
    """
    session = str(getattr(caller, "session", "") or "")
    found = _MESSAGES.search(str(path or ""))
    if str(method or "").upper() != "POST" or found is None or ":" not in session:
        return False
    return found.group(1).upper() == session.partition(":")[2].upper()


def posts_in(caller: Any, address: str) -> bool:
    """
    Whether a channel's caller posts in the session at an address.

    Parameters
    ----------
    caller : Caller
        Who called.
    address : str
        A session's address (``<AGENT_ULID>:<SESSION_ULID>``).

    Returns
    -------
    bool
        True when the caller is a channel's and its token names that session.
    """
    session = str(getattr(caller, "session", "") or "")
    return (
        is_channel(caller) and bool(session) and session.upper() == str(address).upper()
    )


def said_by(author: Any) -> str:
    """
    How a message from a channel is known.

    Parameters
    ----------
    author : dict or None
        The message's author (`channel_author`).

    Returns
    -------
    str
        ``<name> in Slack channel #<place>``; ``""`` for an author that is
        not a channel's.
    """
    if not isinstance(author, Mapping) or author.get("kind") != CHANNEL:
        return ""
    channel = author.get("channel")
    if not isinstance(channel, Mapping):
        return ""
    who = str(author.get("name") or "").strip() or "Somebody"
    place = f"{channel.get('sigil') or ''}{channel.get('name') or ''}"
    return f"{who} in {channel.get('label') or ''} {channel.get('place') or 'channel'} {place}".strip()


def channel_author(caller: Any) -> Optional[Dict[str, Any]]:
    """
    The author a channel's messages are stamped with.

    Parameters
    ----------
    caller : Caller
        The authorized caller of the request that posted the turn.

    Returns
    -------
    dict or None
        ``{kind, uid, name, handle, emoji, channel}`` for a channel's
        caller; ``None`` for anybody else.
    """
    if not is_channel(caller):
        return None
    kind, label, place, name, sigil = (
        tuple(getattr(caller, "channel", ()) or ()) + ("",) * 5
    )[:5]
    return {
        "kind": CHANNEL,
        "uid": str(getattr(caller, "uid", "") or ""),
        "name": str(getattr(caller, "name", "") or ""),
        "handle": None,
        "emoji": "",
        "channel": {
            "kind": kind,
            "label": label,
            "place": place,
            "name": name,
            "sigil": sigil,
        },
    }


#: Why a call was not made, as its decision says it: its turn came from a channel.
FROM_A_CHANNEL = "from_a_channel"


def channel_refusal(tool: str, behaviour: str) -> str:
    """
    Why a channel's turn may not make a call, or ``""`` when it may.

    Whoever writes from a channel is no person signed in to Datalayer:
    nobody there can be asked. A call its rules do without asking is made;
    one that waits for a person's approval is not, and nobody is asked.

    Parameters
    ----------
    tool : str
        The tool the call names.
    behaviour : str
        What the rules decided for it (`agent_runtimes.agents.rules`).

    Returns
    -------
    str
        The sentence said in place of the call's result; ``""`` for a turn
        that is no channel's, and for a call that waits for nobody.
    """
    from agent_runtimes.agents.rules import ASK_FIRST
    from agent_runtimes.sessions.authors import posting

    said = posting()
    author = said.author if said is not None else None
    if not isinstance(author, Mapping) or author.get("kind") != CHANNEL:
        return ""
    if behaviour != ASK_FIRST:
        return ""
    channel = author.get("channel")
    where = (
        f"a {channel.get('label') or ''} {channel.get('place') or 'channel'}".replace(
            "  ", " "
        )
        if isinstance(channel, Mapping)
        else "a channel"
    )
    return (
        f"From {where} nobody is asked: `{tool}` waits for a person's approval, "
        "so it did nothing. The session's person or the agent's owner asks for it in Datalayer."
    )
