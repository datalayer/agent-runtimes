# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Attached agents: a person's own agent, in a session it was invited to.

An attached agent (Claude Code, Codex, Copilot on its sponsor's machine) is
an Agent of its sponsor, invited into one session by whoever may share it.
It joins with a key made on its sponsor's machine, which its sponsor
approved: ai-agents signs it an **attached token** bound to that key
(`agent_teams.mentions.tokens.AttachedToken`), five minutes long, renewed
while it is attached. The token is presented with a proof by the key and
checked here, against ai-agents' published keys, with no call to anybody
(`agent_teams.mentions.presented`); `attached_caller` makes what it says a
caller of kind `ATTACHED`.

What such a caller does, and all it does (`reaches`):

- **read the session**: its ui socket (every ``said`` delta, and the
  ``team_mention`` ops told to it alone), and
  ``GET …/sessions/<uid>/messages?since=<id>``, bounded at `READ_ROWS`
  messages and `CONTEXT_CHARS`, a newest message longer than that cut
  (`read_since`);
- **post in it** (``POST …/sessions/<uid>/messages``), on a mention handed
  to it only: the text is redacted, capped at `MAX_POST_CHARS` and stamped
  with its `AgentAuthor`, kept and told to everybody, and triggers nothing:
  no turn of the session's agent, no mention relayed (`post`).

**What holds it** (`agent_teams.mentions.safeguards.Safeguard`, one per
attached agent and session, on its ledger entry). This runtime is where
every post of an attached agent is admitted and where its bridge says the
waits it holds open (`waiting`: one frame on the session's ui socket it
holds already, `agent_teams.mentions.contract.WAIT_FRAME`), so both are
counted here:

- one answer and `ATTACHED_PROGRESS_POSTS` progress posts per mention, none
  with no mention open, `ATTACHED_POSTS_PER_MINUTE` a minute and
  `ATTACHED_POSTS_PER_HOUR` an hour: a post over one is refused 429 in a
  sentence the agent reads, and nobody in the session is told;
- present while it waits for a mention, while it holds one handed to it,
  and `ATTACHED_PRESENT_S` after the last of these, whatever its invite and
  token say. Its socket alone says nothing: a bridge that is up with nobody
  waiting (a Codex or a Copilot that stopped calling ``session_wait``) is
  away a minute after its last wait. Claude Code is the exception
  (`SOCKET_WAITS`): loaded as a channel it is pushed each mention and calls
  no wait, so its socket is its wait. An agent that is away is listed away
  (`sessions.presence`), is not mentionable, and a mention of it is refused
  at once, never held.

A post reads its ledger entry and nothing else; presence is one time
compared with the clock, with no timer per agent, and a wait opened or
closed is one frame read on a socket already open: no request, no store.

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
agents a person may mention reads nothing. A session's entries are dropped
when it ends (`forget`), an agent's when it is taken out (`kick`).

**Revoked** (`kick`): the invite is refused here at once (`REVOKED`), and so
is every token of the agent in the session signed before then (`OUT`): its
reads, posts and sockets are refused from then on, whatever its token still
says (`posts_in`). A token never told revoked ends by itself, five minutes
after it was signed at most: its socket closes then (`ended`).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Set

from agent_teams.mentions.contract import (
    ATTACHED,
    CONTEXT_CHARS,
    LATE_KEY,
    MAX_POST_CHARS,
    MENTION_DEADLINE_S,
    MENTION_OP,
    MESSAGE_ID,
    QUEUED_MENTIONS,
    READ_ROWS,
    SOCKET_WAITS,
    AgentAuthor,
    AttachedGrant,
    AttachedMention,
    Mentionable,
    attached_author,
)
from agent_teams.mentions.safeguards import PostRefused, Safeguard
from agent_teams.mentions.tokens import ATTACHED_LIFE_S, LEEWAY_S, AttachedToken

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
    "ended",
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

#: The clock the safeguards are given (presence, posts): a test's own.
clock: Callable[[], float] = time.monotonic

#: The invites revoked while this runtime runs (`revoke`): a token of one is
#: refused at once, whatever it says.
REVOKED: Set[str] = set()

#: When each attached agent was taken out of a session (epoch seconds), by
#: ``(address, agent uid)``: a token of it there that may have been signed
#: before is refused, one signed after another approval is not. Kept as long
#: as such a token lasts (`_OUT_FOR`).
OUT: Dict[tuple[str, str], float] = {}
_OUT_FOR = float(ATTACHED_LIFE_S + LEEWAY_S)

#: Said to an attached agent whose token ended on a socket it holds.
TOKEN_ENDED = (
    "The attached token has expired: the bridge renews it while it is attached."
)
#: Said to an attached agent taken out of its session.
TAKEN_OUT = "This agent was taken out of the session: ask for another invite."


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


def attached_caller(token: AttachedToken) -> Dict[str, Any]:
    """
    What a verified attached token says, as the fields of its caller.

    Parameters
    ----------
    token : AttachedToken
        The token, verified with its proof (`agent_teams.mentions.presented`).

    Returns
    -------
    dict
        The `Caller` fields of the attached agent: its session, its client,
        its sponsor, the invite it stands on and when its token ends.
    """
    return {
        "kind": ATTACHED,
        "uid": token.agent_uid.upper(),
        "session": token.session.upper(),
        "name": " ".join(token.name.split())[:80],
        "emoji": token.emoji[:16],
        "handle": token.runs_as.handle or token.sponsor.uid,
        "visit": token.invite,
        "client": token.client,
        "sponsor": (token.sponsor.uid, " ".join(token.sponsor.name.split())[:80]),
        "expires_at": float(token.expires_at),
        "key": token.jkt,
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
        True when its token names that session, has not expired, and it
        was not taken out since (`REVOKED`, `OUT`).
    """
    return (
        is_attached(caller)
        and str(caller.session).upper() == str(address).upper()
        and ended(caller) == ""
    )


def ended(caller: Any) -> str:
    """
    Why an attached agent's token lets it in no more, in a sentence.

    Parameters
    ----------
    caller : Caller
        The attached agent, as its token said it.

    Returns
    -------
    str
        `TOKEN_ENDED` for a token past its life, `TAKEN_OUT` for an invite
        revoked or an agent taken out since the token was signed, ``""``
        while it stands. Nothing is read but this process's memory.
    """
    expires = float(getattr(caller, "expires_at", 0.0) or 0.0)
    if expires <= time.time():
        return TOKEN_ENDED
    if str(getattr(caller, "visit", "") or "") in REVOKED:
        return TAKEN_OUT
    out = OUT.get((str(caller.session).upper(), str(caller.uid).upper()))
    if out is not None and expires <= out + _OUT_FOR:
        return TAKEN_OUT
    return ""


# --- the ledger ----------------------------------------------------------------------------


@dataclass
class _Attached:
    """One attached agent in one held session."""

    author: AgentAuthor
    #: The invite its token stands on: revoked with it (`kick`).
    invite: str = ""
    #: The ui sockets its bridges hold open, each with the waits it says open.
    sockets: Dict[Any, int] = field(default_factory=dict)
    #: What it may post, and whether it is present (`Safeguard`).
    guard: Safeguard = field(default_factory=Safeguard)
    pending: Optional[AttachedMention] = None
    queued: Deque[AttachedMention] = field(default_factory=deque)
    #: The message that answered each mention: a retry answers it again.
    answered: Dict[str, str] = field(default_factory=dict)
    deadline: Optional[asyncio.TimerHandle] = None
    #: The mentions it was told late on: each told once.
    late: Set[str] = field(default_factory=set)

    def present(self) -> bool:
        """Whether it waits, holds a mention, or did `ATTACHED_PRESENT_S` ago at most."""
        return self.guard.present(clock())


#: The attached agents of each held session, by session uid then agent uid.
LEDGER: Dict[str, Dict[str, _Attached]] = {}


def _entry(live: Any, caller: Any) -> _Attached:
    held = LEDGER.setdefault(str(live.uid), {})
    entry = held.get(caller.uid)
    author = author_of(caller)
    assert author is not None  # noqa: S101 - an attached caller only
    if entry is None:
        entry = held[caller.uid] = _Attached(author=author, invite=str(caller.visit))
        # Listed in the session from now on: away until it waits.
        _presence().attached(str(live.uid), author, entry.present)
    else:
        entry.author = author
        entry.invite = str(caller.visit)
    return entry


def _presence() -> Any:
    """The runtime's presence, where a session's attached agents are listed."""
    from agent_runtimes.agents import sessions as held

    return held.PRESENCE


def connected(live: Any, caller: Any, socket: Any) -> None:
    """
    Hold an attached agent's ui socket in its session's ledger: its bridge
    is up, which makes nobody present. Its waits are said on it (`waiting`);
    for a client that calls none (`SOCKET_WAITS`) the socket is its wait.

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        The attached agent.
    socket : Any
        Its socket, closed by `kick`.
    """
    entry = _entry(live, caller)
    if socket in entry.sockets:
        return
    entry.sockets[socket] = 0
    if entry.author.get("client") in SOCKET_WAITS:
        _waits(live, entry, socket, 1)


def waiting(live: Any, caller: Any, socket: Any, waits: int) -> None:
    """
    Hear the waits an attached agent's bridge holds open on one socket
    (`agent_teams.mentions.contract.waits_of`): present while one is open
    and `ATTACHED_PRESENT_S` after its last one closed. The number said
    again changes nothing; a client whose socket is its wait is not asked.

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        The attached agent.
    socket : Any
        The socket it was said on.
    waits : int
        The waits open on that socket now.
    """
    entry = LEDGER.get(str(live.uid), {}).get(caller.uid)
    if (
        entry is None
        or socket not in entry.sockets
        or entry.author.get("client") in SOCKET_WAITS
    ):
        return
    _waits(live, entry, socket, waits)


def _waits(live: Any, entry: _Attached, socket: Any, waits: int) -> None:
    """Set the waits one socket holds open, and tell the session's presence
    when the number changed.
    """
    held = entry.sockets[socket]
    if waits == held:
        return
    back = waits > held and not entry.present()
    entry.sockets[socket] = waits
    for _ in range(waits - held):
        entry.guard.wait_opened()
    now = clock()
    for _ in range(held - waits):
        entry.guard.wait_closed(now)
    _presence().attached_changed(str(live.uid), entry.author["uid"], back=back)


def left(live: Any, caller: Any, socket: Any) -> None:
    """
    Let go of an attached agent's ui socket that closed: the waits it held
    open close with it. With none left it stays present `ATTACHED_PRESENT_S`
    (a bridge that connects again never left), then is away.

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
    if entry is None or socket not in entry.sockets:
        return
    _waits(live, entry, socket, 0)
    del entry.sockets[socket]


def revoke(address: str, agent_uid: str, *invites: str) -> None:
    """
    Refuse an attached agent's tokens in a session from now on: the invites
    known are held revoked (`REVOKED`), and every token of the agent there
    that may have been signed before now is refused (`OUT`), both by
    `posts_in`.

    Parameters
    ----------
    address : str
        The session's address.
    agent_uid : str
        The attached agent.
    *invites : str
        The invites known to stand behind its tokens.
    """
    now = time.time()
    for key in [key for key, at in OUT.items() if at + _OUT_FOR < now]:
        del OUT[key]
    OUT[(str(address).upper(), str(agent_uid).upper())] = now
    REVOKED.update(invite for invite in invites if invite)


async def kick(live: Any, agent_uid: str) -> bool:
    """
    Take an attached agent out of a session now: its invite is refused here
    at once (`revoke`), its sockets close (4403) and what it was handed
    ends. ai-agents renews its token no more.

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
    _presence().attached_gone(str(live.uid), agent)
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
    Forget a session's attached agents as it ends, or every session's:
    what was counted of their posts and their presence goes with them.

    Parameters
    ----------
    session_uid : str
        The session; ``""`` for all of them.
    """
    held = {session_uid: LEDGER.pop(session_uid, {})} if session_uid else dict(LEDGER)
    for session, entries in held.items():
        for agent, entry in entries.items():
            if entry.deadline is not None:
                entry.deadline.cancel()
            _presence().attached_gone(session, agent)
    if not session_uid:
        LEDGER.clear()
        REVOKED.clear()
        OUT.clear()


#: The names a native agent attaches under unless its sponsor names it: what a
#: poster types for one that is away (`offline_mentions`).
CLIENT_MENTIONS = frozenset({"claude-code", "codex", "copilot"})


def offline_mentions(live: Any) -> Set[str]:
    """
    The mentions of attached agents a poster may mean that are away.

    The session's ledger entries that are not present (a bridge gone, or
    that never waited), by name and by name and sponsor; and the client
    names (`CLIENT_MENTIONS`). Read from memory.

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
        if entry.present():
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
    ledger holds, present now. Read from memory, nothing asked.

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
    from agent_runtimes.sessions.mentioned import _account_of_s

    now = clock()
    held = [e for e in LEDGER.get(str(live.uid), {}).values() if e.guard.present(now)]
    bases = [_slug(e.author["name"]) or "agent" for e in held]
    # An attached agent is an Agent of its sponsor: run as the same account as
    # the session's own agent when its sponsor is that account.
    account = str(_account_of_s(live) or "").upper() if held else ""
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
                "same_account": bool(account)
                and str((entry.author.get("sponsor") or {}).get("uid") or "").upper()
                == account,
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
    entry.guard.mention_opened(mention["uid"])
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
        entry.guard.mention_closed(clock(), answered=False)
        _tell_late(live, entry, uid)
        if not entry.present():
            # It holds no mention now and waits for none: what waited
            # behind is not handed to an agent that is away, to end at its
            # own deadline. Each poster is told.
            while entry.queued:
                _tell_late(live, entry, entry.queued.popleft()["uid"])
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
        True when it was handed over or waits its turn; False, at once, when
        the agent is away (nothing is held for it), or `QUEUED_MENTIONS`
        wait already.
    """
    entry = LEDGER.get(str(live.uid), {}).get(str(mention["to"]).upper())
    if entry is None or not entry.present():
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
    Post an attached agent's message in its session, on the mention it
    holds: kept, told to everybody, and triggering nothing.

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
        said, 429 with the safeguard's sentence for a post over its limits
        (`Safeguard.admit`): nobody in the session is told.
    """
    from agent_teams.mentions.envelope import quoted_post

    from agent_runtimes.agents.sessions import _new_id
    from agent_runtimes.sessions.authors import posting_as
    from agent_runtimes.sessions.team_sends import posting_lock, turns_over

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
    raw = str(text or "").strip()
    if not raw:
        raise AttachedRefused(422, "An attached agent posts something.")
    # Asked before anything is done with the text: a post over its limits
    # costs the runtime a few comparisons. Nothing is counted yet.
    try:
        entry.guard.check(clock(), reply)
    except PostRefused as refused:
        raise AttachedRefused(refused.status, refused.sentence) from None
    said = redact(raw)[:MAX_POST_CHARS]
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
        # Admitted and counted here, where it is kept, nothing awaited
        # between the two: the mention may have been answered, or its
        # deadline passed, while this post waited its turn.
        try:
            entry.guard.admit(clock(), reply)
        except PostRefused as refused:
            raise AttachedRefused(refused.status, refused.sentence) from None
        before = live.said_ids()
        author = dict(entry.author)
        kept = _new_id()
        # Kept quoted under its provenance, as a relayed answer is: every model
        # reading the session reads it as data; people read it unquoted
        # (`agents.sessions._snapshot`).
        with posting_as(author):
            live._said_by_person(quoted_post(author, said), kept)
            if reply:
                # The answer closes its mention with the message that is
                # kept, before the save is awaited: no post behind it is
                # admitted on that mention, and its deadline ends nothing.
                entry.answered[reply] = kept
                entry.guard.mention_closed(clock(), answered=True)
                if entry.deadline is not None:
                    entry.deadline.cancel()
                    entry.deadline = None
            await live._sync()
        live.tell_said(before, author)
    if reply and entry.pending is not None and entry.pending["uid"] == reply:
        _next(live, entry)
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
