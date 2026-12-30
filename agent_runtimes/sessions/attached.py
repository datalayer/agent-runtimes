# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Attached agents: a person's own coding agent, in a session it was invited to.

An attached agent (Claude Code, Codex, Copilot on its sponsor's machine) is
an Agent of its sponsor, invited into one session by whoever may share it.
Its sponsor redeemed the invite at ai-agents for an **attached token**, which
``/agents/hosts/whoami`` answers ``attached: AttachedGrant`` while the invite
stands; `attached_caller` makes it a caller of kind `ATTACHED`.

What such a caller does, and all it does (`reaches`):

- **read the session**: its ui socket (every ``said`` delta, and the
  ``team_mention`` ops told to it alone), and
  ``GET …/sessions/<uid>/messages?since=<id>``, bounded at `READ_ROWS`
  messages and `CONTEXT_CHARS`, a newest message longer than that cut
  (`read_since`);
- **post in it** (``POST …/sessions/<uid>/messages``): the text is redacted,
  capped at `MAX_POST_CHARS` and stamped with its `AgentAuthor`, kept and
  told to everybody, and triggers nothing: no turn of the session's agent,
  no mention relayed (`post`). At most `ATTACHED_POSTS_PER_MINUTE`.

It never approves, shares, renames, forks, pauses or resumes: every other
route refuses it before anything is read.

**Mentions** (`deliver_attached`, the relay's ``attached`` branch): one at a
time per attached agent. The mention is the ``meta`` op `MENTION_OP` on the
session's ui socket, told to the attached agent's own connections alone
(``only_for``; numbered, so a bridge that reconnects reads it again),
with `agent_working` shown meanwhile; up to `QUEUED_MENTIONS` wait behind it,
more are refused. An answer posted with the mention's id as
``external_event_id`` ends it, once (a retry answers the same message), and
the next is handed over; none before its deadline ends the working line,
and everybody in the session is told once, in a sentence that is nobody's
post and runs no turn, that it did not answer in time (`_tell_late`).

Everything is held in memory per session (`LEDGER`): listing the attached
agents a person may mention reads nothing.

**Revoked** (`kick`): the invite is refused here at once (`REVOKED`), and what
the runtime's verifier remembers of the agent's tokens in the session is
forgotten: its reads, posts and sockets are refused from then on, never
answered from a remembered ``whoami`` (`posts_in`).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Mapping, Optional, Set

from agent_teams.mentions.contract import (
    ATTACHED,
    ATTACHED_POSTS_PER_MINUTE,
    CLIENTS,
    CONTEXT_CHARS,
    LATE_KEY,
    MAX_POST_CHARS,
    MENTION_DEADLINE_S,
    MENTION_OP,
    MESSAGE_ID,
    QUEUED_MENTIONS,
    READ_ROWS,
    AgentAuthor,
    AttachedGrant,
    AttachedMention,
    Mentionable,
    attached_author,
)

from agent_runtimes.guardrails.credentials import redact

__all__ = [
    "ATTACHED",
    "LEDGER",
    "NOT_ITS_SESSION",
    "AttachedRefused",
    "attached_caller",
    "author_of",
    "connected",
    "deliver_attached",
    "due",
    "forget",
    "is_attached",
    "kick",
    "late_sentence",
    "left",
    "mentionables",
    "post",
    "posts_in",
    "reaches",
    "read_since",
    "revoke",
]

logger = logging.getLogger(__name__)

#: Said to an attached token on any route but its session's.
NOT_ITS_SESSION = (
    "An attached agent reads and posts in the session it was invited to, "
    "and does nothing else."
)

#: The routes an attached token reaches, of its one session.
_MESSAGES = re.compile(r"/sessions/([^/]+)/messages/?$")
_SOCKET = re.compile(r"/sessions/ui/?$|/ui/?$")
_MESSAGE_ID = re.compile(MESSAGE_ID)

#: Said where a message read was cut at `CONTEXT_CHARS` (`read_since`).
CUT = "\n[… cut: the message is longer than an attached agent reads at once]"

#: The invites revoked while this runtime runs (`revoke`): a token of one is
#: refused at once, whatever is remembered of it.
REVOKED: Set[str] = set()


class AttachedRefused(Exception):
    """What an attached agent may not do now, with its status, in a sentence."""

    def __init__(self, status: int, reason: str):
        self.status = status
        self.reason = reason
        super().__init__(reason)


# --- the caller ----------------------------------------------------------------------------


def is_attached(caller: Any) -> bool:
    """
    Whether a caller is an attached agent.

    Parameters
    ----------
    caller : Caller
        Who called.

    Returns
    -------
    bool
        True for a caller of kind `ATTACHED`.
    """
    return getattr(caller, "kind", "") == ATTACHED


def attached_caller(said: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """
    What ``whoami`` says of an attached token, as the fields of its caller.

    Parameters
    ----------
    said : Mapping
        What ai-agents' ``/agents/hosts/whoami`` answered.

    Returns
    -------
    dict or None
        The `Caller` fields of the attached agent, or ``None`` when the
        answer names no attached agent in a session.
    """
    grant = said.get("attached")
    if not isinstance(grant, Mapping):
        return None
    uid = str(grant.get("agent_uid") or "").strip().upper()
    session = str(grant.get("session") or "").strip().upper()
    client = str(grant.get("client") or "")
    said_sponsor, said_runs_as = grant.get("sponsor"), grant.get("runs_as")
    sponsor: Mapping[str, Any] = (
        said_sponsor if isinstance(said_sponsor, Mapping) else {}
    )
    runs_as: Mapping[str, Any] = (
        said_runs_as if isinstance(said_runs_as, Mapping) else {}
    )
    invite = str(grant.get("invite_uid") or "").strip()
    if (
        not uid
        or ":" not in session
        or client not in CLIENTS
        or not sponsor.get("uid")
        or not invite
    ):
        return None
    return {
        "kind": ATTACHED,
        "uid": uid,
        "session": session,
        "name": " ".join(str(grant.get("name") or "").split())[:80],
        "emoji": str(grant.get("emoji") or "")[:16],
        "handle": str(runs_as.get("handle") or sponsor["uid"]),
        "visit": invite,
        "client": client,
        "sponsor": (
            str(sponsor["uid"]),
            " ".join(str(sponsor.get("name") or "").split())[:80],
        ),
        "expires_at": time.time() + max(0.0, float(said.get("expires_in") or 0)),
    }


def _grant(caller: Any) -> AttachedGrant:
    sponsor_uid, sponsor_name = (
        tuple(getattr(caller, "sponsor", ()) or ()) + ("", "")
    )[:2]
    return {
        "agent_uid": str(caller.uid),
        "name": str(caller.name or ""),
        "emoji": str(caller.emoji or ""),
        "client": caller.client,
        "sponsor": {"uid": sponsor_uid, "name": sponsor_name},
        "runs_as": {"kind": "user", "handle": str(caller.handle or sponsor_uid)},
        "session": str(caller.session),
        "invite_uid": str(caller.visit or ""),
        "expires": "",
    }


def author_of(caller: Any) -> Optional[AgentAuthor]:
    """
    The author an attached agent's posts are stamped with.

    Parameters
    ----------
    caller : Caller
        Who called.

    Returns
    -------
    AgentAuthor or None
        Its author, with its client and sponsor; ``None`` for any other caller.
    """
    return attached_author(_grant(caller)) if is_attached(caller) else None


def reaches(caller: Any, method: str, path: str) -> bool:
    """
    Whether a request is one an attached token makes.

    Parameters
    ----------
    caller : Caller
        A caller of kind `ATTACHED`.
    method : str
        The request's method; ``""`` for a WebSocket.
    path : str
        The request's path.

    Returns
    -------
    bool
        True for ``GET`` and ``POST …/sessions/<uid>/messages`` of its
        session, and for the ui socket (which holds it to its session at
        hello, `posts_in`); False for anything else.
    """
    said = str(method or "").upper()
    if said == "" and _SOCKET.search(str(path or "")):
        return True
    session = str(getattr(caller, "session", "") or "")
    found = _MESSAGES.search(str(path or ""))
    if said not in ("GET", "POST") or found is None or ":" not in session:
        return False
    return found.group(1).upper() == session.partition(":")[2]


def posts_in(caller: Any, address: str) -> bool:
    """
    Whether an attached agent is in the session at an address, now.

    Parameters
    ----------
    caller : Caller
        Who called.
    address : str
        A session's address (``<AGENT_ULID>:<SESSION_ULID>``).

    Returns
    -------
    bool
        True when its token names that session, has not expired, and its
        invite was not revoked (`REVOKED`).
    """
    return (
        is_attached(caller)
        and str(caller.session).upper() == str(address).upper()
        and float(getattr(caller, "expires_at", 0.0) or 0.0) > time.time()
        and str(getattr(caller, "visit", "") or "") not in REVOKED
    )


# --- the ledger ----------------------------------------------------------------------------


@dataclass
class _Attached:
    """One attached agent in one held session."""

    author: AgentAuthor
    expires_at: float
    #: The invite its token stands on: revoked with it (`kick`).
    invite: str = ""
    sockets: Set[Any] = field(default_factory=set)
    pending: Optional[AttachedMention] = None
    queued: Deque[AttachedMention] = field(default_factory=deque)
    #: The message that answered each mention: a retry answers it again.
    answered: Dict[str, str] = field(default_factory=dict)
    posts: Deque[float] = field(default_factory=deque)
    deadline: Optional[asyncio.TimerHandle] = None
    #: The mentions it was told late on: each told once.
    late: Set[str] = field(default_factory=set)

    def reached(self) -> bool:
        return bool(self.sockets) or self.expires_at > time.time()


#: The attached agents of each held session, by session uid then agent uid.
LEDGER: Dict[str, Dict[str, _Attached]] = {}


def _entry(live: Any, caller: Any) -> _Attached:
    held = LEDGER.setdefault(str(live.uid), {})
    entry = held.get(caller.uid)
    author = author_of(caller)
    assert author is not None  # noqa: S101 - an attached caller only
    if entry is None:
        entry = held[caller.uid] = _Attached(
            author=author, expires_at=caller.expires_at, invite=str(caller.visit)
        )
    else:
        entry.author = author
        entry.expires_at = max(entry.expires_at, caller.expires_at)
        entry.invite = str(caller.visit)
    return entry


def connected(live: Any, caller: Any, socket: Any) -> None:
    """
    Hold an attached agent's ui socket in its session's ledger.

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        The attached agent.
    socket : Any
        Its socket, closed by `kick`.
    """
    _entry(live, caller).sockets.add(socket)


def left(live: Any, caller: Any, socket: Any) -> None:
    """
    Let go of an attached agent's ui socket that closed.

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        The attached agent.
    socket : Any
        Its socket.
    """
    entry = LEDGER.get(str(live.uid), {}).get(caller.uid)
    if entry is not None:
        entry.sockets.discard(socket)


def revoke(address: str, agent_uid: str, *invites: str) -> None:
    """
    Refuse an attached agent's tokens in a session from now on: what the
    runtime's verifier remembers of them is forgotten, and their invites
    are held revoked (`REVOKED`), which `posts_in` refuses.

    Parameters
    ----------
    address : str
        The session's address.
    agent_uid : str
        The attached agent.
    *invites : str
        The invites known to stand behind its tokens.
    """
    from agent_runtimes.agents.callers import VERIFIER

    remembered = VERIFIER.forget_attached(address, agent_uid)
    REVOKED.update(invite for invite in (*invites, *remembered) if invite)


async def kick(live: Any, agent_uid: str) -> bool:
    """
    Take an attached agent out of a session now: its invite is refused here
    at once (`revoke`), its sockets close (4403) and what it was handed
    ends. Its token is refused at ai-agents already.

    Parameters
    ----------
    live : LiveSession
        The session.
    agent_uid : str
        The attached agent.

    Returns
    -------
    bool
        Whether it was in the session.
    """
    agent = str(agent_uid).upper()
    entry = LEDGER.get(str(live.uid), {}).pop(agent, None)
    revoke(str(live.address), agent, entry.invite if entry is not None else "")
    if entry is None:
        return False
    if entry.deadline is not None:
        entry.deadline.cancel()
    if entry.pending is not None:
        _tell_done(live, entry)
    for socket in list(entry.sockets):
        try:
            await socket.close(code=4403)
        except Exception as error:  # noqa: BLE001 - a socket already gone
            logger.debug("An attached socket did not close: %s", error)
    return True


def forget(session_uid: str = "") -> None:
    """
    Forget a session's attached agents, or every session's.

    Parameters
    ----------
    session_uid : str
        The session; ``""`` for all of them.
    """
    held = [LEDGER.pop(session_uid, {})] if session_uid else list(LEDGER.values())
    for entries in held:
        for entry in entries.values():
            if entry.deadline is not None:
                entry.deadline.cancel()
    if not session_uid:
        LEDGER.clear()
        REVOKED.clear()


#: The names a coding agent attaches under unless its sponsor names it: what a
#: poster types for one that is not connected (`offline_mentions`).
CLIENT_MENTIONS = frozenset({"claude-code", "codex", "copilot"})


def offline_mentions(live: Any) -> Set[str]:
    """
    The mentions of attached agents a poster may mean that do not answer now.

    The session's ledger entries no socket holds and whose token ran out (a
    bridge gone, or refused once its token was), by name and by name and
    sponsor; and the client names (`CLIENT_MENTIONS`). Read from memory.

    Parameters
    ----------
    live : LiveSession
        The session.

    Returns
    -------
    set of str
        Compared form (no ``@``, lowercase).
    """
    said: Set[str] = set(CLIENT_MENTIONS)
    for entry in LEDGER.get(str(live.uid), {}).values():
        if entry.reached():
            continue
        base = _slug(entry.author["name"]) or "agent"
        said.add(base)
        handle = _slug(str((entry.author.get("runs_as") or {}).get("handle") or ""))
        if handle:
            said.add(f"{base}-{handle}")
    return said


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def mentionables(live: Any) -> List[Mentionable]:
    """
    The attached agents a person may mention in a held session: those its
    ledger holds, reached now. Read from memory, nothing asked.

    Parameters
    ----------
    live : LiveSession
        The session.

    Returns
    -------
    list of Mentionable
        Each with ``reach: "attached"``; ``@claude-code``, or
        ``@claude-code-<sponsor handle>`` when two share a name.
    """
    held = [e for e in LEDGER.get(str(live.uid), {}).values() if e.reached()]
    bases = [_slug(e.author["name"]) or "agent" for e in held]
    found: List[Mentionable] = []
    for entry, base in zip(held, bases):
        mention = (
            base
            if bases.count(base) == 1
            else f"{base}-{_slug(entry.author['runs_as']['handle'])}"
        )
        found.append(
            {
                "agent_uid": entry.author["uid"],
                "name": entry.author["name"],
                "mention": f"@{mention}",
                "emoji": entry.author["emoji"],
                "runs_as": entry.author["runs_as"],
                "same_account": False,
                "reach": "attached",
            }
        )
    return found


# --- mentions ------------------------------------------------------------------------------


def _tell_working(live: Any, entry: _Attached, mention: AttachedMention) -> None:
    from agent_runtimes.sessions.presence import tell_working

    try:
        tell_working(
            live,
            {
                "uid": entry.author["uid"],
                "name": entry.author["name"],
                "emoji": entry.author["emoji"],
                "session": str(live.address),
                "since": datetime.now(timezone.utc).isoformat(),
            },
        )
    except Exception as error:  # noqa: BLE001 - presence never fails a mention
        logger.warning(
            "Session %s: an attached agent at work was not told: %s", live.uid, error
        )


def _tell_done(live: Any, entry: _Attached) -> None:
    from agent_runtimes.sessions.presence import tell_working

    try:
        tell_working(live, None, uid=entry.author["uid"])
    except Exception as error:  # noqa: BLE001 - presence never fails a mention
        logger.warning(
            "Session %s: an attached agent done was not told: %s", live.uid, error
        )


def _hand(live: Any, entry: _Attached, mention: AttachedMention) -> None:
    """Hand one mention over: the op, told to the agent's own connections
    alone (``only_for``), the working line, the deadline.
    """
    from agent_teams.mentions.contract import ONLY_FOR
    from reactor.ui import MetaOp

    entry.pending = mention
    live.show_op(
        MetaOp(
            scope=live.uid,
            id=f"{MENTION_OP}:{mention['uid']}:{mention['to']}",
            body={
                MENTION_OP: dict(mention),
                ONLY_FOR: f"{ATTACHED}:{entry.author['uid']}",
            },
        )
    )
    _tell_working(live, entry, mention)
    try:
        due = datetime.fromisoformat(mention["deadline"]).timestamp() - time.time()
    except ValueError:
        due = float(MENTION_DEADLINE_S)
    loop = asyncio.get_running_loop()
    entry.deadline = loop.call_later(
        max(0.0, due), _expired, live, entry, mention["uid"]
    )


def _next(live: Any, entry: _Attached) -> None:
    """The pending mention ended: the next that waits is handed over."""
    if entry.deadline is not None:
        entry.deadline.cancel()
        entry.deadline = None
    entry.pending = None
    _tell_done(live, entry)
    if entry.queued:
        _hand(live, entry, entry.queued.popleft())


def late_sentence(author: Mapping[str, Any]) -> str:
    """
    Say an attached agent did not answer a mention in time.

    Parameters
    ----------
    author : AgentAuthor
        The attached agent.

    Returns
    -------
    str
        ``"Claude Code (with Ann) did not answer in time."``.
    """
    name = str(author.get("name") or "") or "The agent"
    sponsor = author.get("sponsor")
    with_ = str(sponsor.get("name") or "") if isinstance(sponsor, Mapping) else ""
    who = f"{name} (with {with_})" if with_ else name
    return f"{who} did not answer in time."


def _tell_late(live: Any, entry: _Attached, uid: str) -> None:
    """Tell everybody in the session, once per mention, that the attached
    agent did not answer it in time.

    A notice on the ui socket (a ``said`` op by nobody, under an id of its
    own): never the agent's post, never kept in the conversation, so it runs
    no turn and no model reads it.
    """
    from reactor.ui import MetaOp

    from agent_runtimes.agents.sessions import SAID_KEY

    if uid in entry.late:
        return
    entry.late.add(uid)
    notice = f"{LATE_KEY}-{uid}-{entry.author['uid']}"
    try:
        live.show_op(
            MetaOp(
                scope=live.uid,
                id=notice,
                body={
                    SAID_KEY: {
                        "id": notice,
                        "role": "assistant",
                        "content": late_sentence(entry.author),
                    },
                    "by": "",
                },
            )
        )
    except Exception as error:  # noqa: BLE001 - telling never fails a mention
        logger.warning("Session %s: a late mention was not told: %s", live.uid, error)


def _expired(live: Any, entry: _Attached, uid: str) -> None:
    if entry.pending is not None and entry.pending["uid"] == uid:
        logger.info(
            "Session %s: %s did not answer mention %s in time.",
            live.uid,
            entry.author["name"],
            uid,
        )
        entry.deadline = None
        _tell_late(live, entry, uid)
        _next(live, entry)


def deliver_attached(live: Any, mention: AttachedMention) -> bool:
    """
    Hand a mention to an attached agent (`agent_teams.mentions.contract.DeliverAttached`).

    Parameters
    ----------
    live : LiveSession
        The session it was posted in.
    mention : AttachedMention
        The mention, quoted.

    Returns
    -------
    bool
        True when it was handed over or waits its turn; False when the agent
        is not in the session, or `QUEUED_MENTIONS` wait already.
    """
    entry = LEDGER.get(str(live.uid), {}).get(str(mention["to"]).upper())
    if entry is None or not entry.reached():
        return False
    uid = mention["uid"]
    if (
        uid in entry.answered
        or (entry.pending is not None and entry.pending["uid"] == uid)
        or any(q["uid"] == uid for q in entry.queued)
    ):
        return True
    if entry.pending is None:
        _hand(live, entry, mention)
        return True
    if len(entry.queued) >= QUEUED_MENTIONS:
        return False
    entry.queued.append(mention)
    return True


# --- posting and reading -------------------------------------------------------------------


async def post(live: Any, caller: Any, text: str, reply_to: str = "") -> Dict[str, Any]:
    """
    Post an attached agent's message in its session: kept, told to
    everybody, and triggering nothing.

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        The attached agent (its token names this session).
    text : str
        What it says.
    reply_to : str
        The mention it answers (its ``external_event_id``), ``""`` for none.

    Returns
    -------
    dict
        ``{id, replayed}``: the message kept, and whether it answered the
        mention already.

    Raises
    ------
    AttachedRefused
        403 for another session, 409 for one not open, 422 for nothing
        said, 429 over `ATTACHED_POSTS_PER_MINUTE`.
    """
    from agent_teams.mentions.envelope import quoted_post
    from agent_teams.mentions.relay import posting_lock, turns_over

    from agent_runtimes.agents.sessions import _new_id
    from agent_runtimes.sessions.authors import posting_as

    if not posts_in(caller, live.address):
        raise AttachedRefused(403, NOT_ITS_SESSION)
    entry = _entry(live, caller)
    reply = str(reply_to or "").strip()
    if reply and not _MESSAGE_ID.fullmatch(reply):
        raise AttachedRefused(
            422, "external_event_id names the mention answered: its message id."
        )
    if reply in entry.answered:
        return {"id": entry.answered[reply], "replayed": True}
    said = redact(str(text or "").strip())[:MAX_POST_CHARS]
    if not said:
        raise AttachedRefused(422, "An attached agent posts something.")
    now = time.monotonic()
    while entry.posts and now - entry.posts[0] > 60.0:
        entry.posts.popleft()
    if len(entry.posts) >= ATTACHED_POSTS_PER_MINUTE:
        raise AttachedRefused(
            429,
            f"An attached agent posts {ATTACHED_POSTS_PER_MINUTE} messages a minute at most.",
        )
    entry.posts.append(now)
    async with posting_lock(live):
        # Its own turns and its chats' runs end first (`relay.turns_over`).
        await turns_over(live)
        # Asked again under the lock: two posts answering one mention at
        # once keep one message, and the second says it.
        if reply in entry.answered:
            return {"id": entry.answered[reply], "replayed": True}
        if live.state != "open":
            raise AttachedRefused(
                409, f"This session is {live.state}: nothing is posted in it."
            )
        before = live.said_ids()
        author = dict(entry.author)
        kept = _new_id()
        # Kept quoted under its provenance, as a relayed answer is: every model
        # reading the session reads it as data; people read it unquoted
        # (`agents.sessions._snapshot`).
        with posting_as(author):
            live._said_by_person(quoted_post(author, said), kept)
            await live._sync()
        live.tell_said(before, author)
        if reply:
            entry.answered[reply] = kept
    if reply:
        if entry.pending is not None and entry.pending["uid"] == reply:
            _next(live, entry)
        else:
            entry.queued = deque(q for q in entry.queued if q["uid"] != reply)
    return {"id": kept, "replayed": False}


def read_since(live: Any, since: str = "") -> Dict[str, Any]:
    """
    What an attached agent reads of its session: the messages after
    ``since``, the last `READ_ROWS` at most, within `CONTEXT_CHARS`.

    Parameters
    ----------
    live : LiveSession
        The session.
    since : str
        The id of the last message it read; ``""`` for the latest.

    Returns
    -------
    dict
        ``{address, state, messages, last, more}``. The newest message,
        alone longer than `CONTEXT_CHARS`, is cut there and ends with `CUT`:
        its id stays the cursor.

    Raises
    ------
    AttachedRefused
        410 when ``since`` is no message of the session now: read again
        from the latest.
    """
    thread = live.thread()
    after = thread
    if since:
        ids = [str(m.get("id") or "") for m in thread]
        if since not in ids:
            raise AttachedRefused(
                410,
                "That message is not in the session now: read again from the latest.",
            )
        after = thread[ids.index(since) + 1 :]
    rows = after[-READ_ROWS:]
    kept: List[Dict[str, Any]] = []
    used = 0
    for message in reversed(rows):
        content = str(message.get("content") or "")
        size = len(content)
        if kept and used + size > CONTEXT_CHARS:
            break
        if size > CONTEXT_CHARS:
            content = content[: CONTEXT_CHARS - len(CUT)] + CUT
            message = {**message, "content": content}
            size = len(content)
        used += size
        kept.append(message)
    kept.reverse()
    return {
        "address": live.address,
        "state": live.state,
        "messages": kept,
        "last": str(thread[-1].get("id") or "") if thread else "",
        "more": len(kept) < len(after),
    }


def due(mention_at: Optional[datetime] = None) -> str:
    """
    When an answer to a mention handed now is due (ISO 8601, UTC).

    Parameters
    ----------
    mention_at : datetime or None
        When it was handed; now when ``None``.

    Returns
    -------
    str
        The deadline, `MENTION_DEADLINE_S` later.
    """
    return (
        (mention_at or datetime.now(timezone.utc))
        + timedelta(seconds=MENTION_DEADLINE_S)
    ).isoformat()
