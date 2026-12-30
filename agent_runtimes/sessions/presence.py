# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who is in a session now, and from where: its presence.

Sharing says who *may* read or write in a session (`/collaborators`); its
presence says who *is* there, each person once, with their role and the
channels they are connected from:

- **a live connection** — the session's ui socket (``/api/v1/agents/ui``),
  which the web page and the ``agent`` prompt both hold while a session is on
  screen. It is present from its hello to its close, and refreshed by every
  frame heard on it (the socket's ping and pong every 20 s): a socket nothing
  is heard on for `CONNECTED_SECONDS` is gone, whatever its TCP says (a
  laptop closed).
- **a turn posted** with no live connection — over HTTP (the messages route,
  AG-UI, a Vercel AI chat, A2A) or from a place the session declared (a
  Slack channel, a Discord channel, a WhatsApp chat). That person is present
  for `POSTED_SECONDS` after their last turn. A person already connected
  over a socket is only refreshed: their API post is no channel of its own.

**Identity comes from the token, never from the client.** Who a connection
is, is the author its authorized caller is stamped with
(`sessions.authors.author_of`): uid, name, handle, emoji; for a channel, the
name the host says and the place. The client says one thing alone, its
channel (`channel_asked`), and only among `CLIENT_CHANNELS`: a person on a
web page cannot say they are in Slack. A host's channel (``slack``,
``discord``, ``whatsapp``…) is said by its channel token alone.

Presence says identity, role and channel: never an address, a user agent nor
a token. It is read by whoever reads the session (``GET …/sessions/{uid}/
presence``) and told on the session's ui socket as it changes: a ``meta`` op
of id `PRESENCE_KEY`, its body ``{presence: [<person>, …]}``, the whole list
each time (the last one told is the truth; one replayed is harmless).

**Agents at work.** An agent named in a session is present while it
works on the mention, in the same list as the people: ``kind: "agent"``, the
channel `AGENT_CHANNEL`, its own session in ``session``. `tell_working` says
it on the session's ui socket twice: the ``meta`` op of key
``agent_working`` as it starts (``{agent_working: AgentWorking}``), and
``{agent_working: null, uid}`` as it ends, while presence is told again each
time. An agent whose end is never told leaves after `WORKING_SECONDS`, and
its ``{agent_working: null, uid}`` is told then (`working_ended`).

**Attached agents.** A person's own agent attached to a session
(`sessions.attached`) is listed from the moment the runtime knows it until
it is taken out or the session ends, under one value: whether it is present
(`agent_teams.mentions.safeguards.Safeguard.present`: it holds a wait, or
held one a minute ago at most). Present, it is in the list with the people,
``kind: "agent"`` with its client and sponsor; else it is in `away`, the
second list the presence route answers and the op carries
(``{presence: […], away: […]}``), each row with ``away: true``. No timer
runs per agent: a reader compares one time with the clock, and the sweep
that already runs tells a change nobody read.

A runtime holds an agent's sessions in one process (one pod per agent, one
event loop): the registry is that process's, in memory, and is lost with it
— as its sockets are.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

__all__ = [
    "AGENT_CHANNEL",
    "ATTACHED_CHANNEL",
    "AWAY_KEY",
    "CHANNEL_HEADER",
    "CHANNEL_PARAM",
    "CLIENT_CHANNELS",
    "COLLABORATOR",
    "CONNECTED_SECONDS",
    "OWNER",
    "POSTED_SECONDS",
    "PRESENCE_KEY",
    "ROLES",
    "DEFAULT_EMOJI",
    "ROLE_WORDS",
    "SessionPresence",
    "WORKING_SECONDS",
    "channel_asked",
    "channel_of_author",
    "connected_line",
    "emoji_of",
    "principal_kind",
    "presence_changes",
    "since_said",
    "tell_working",
    "who_of",
    "working_ended",
]

#: The key of a ``meta`` op's body that carries a session's presence, and the op's id.
PRESENCE_KEY = "presence"

#: The key of the same op's body that carries the session's attached agents that are away.
AWAY_KEY = "away"

#: The agent's owner (or the machine itself, a local runtime's person).
OWNER = "owner"

#: Anybody else in the session: who it is shared with, a person who opened
#: their own session of another account's agent, a channel's writer.
COLLABORATOR = "collaborator"

#: The roles, the owner first.
ROLES = (OWNER, COLLABORATOR)

#: The channels a client says it is (``?channel=`` on the socket, the
#: `CHANNEL_HEADER` on a post); anything else is ``api``.
CLIENT_CHANNELS = ("web", "cli", "vscode", "desktop", "mobile", "api")

#: Where a client says its channel on a socket.
CHANNEL_PARAM = "channel"

#: Where a client says its channel on a request that posts a turn.
CHANNEL_HEADER = "X-Datalayer-Channel"

#: How long a live connection nothing is heard on stays present (the ui
#: socket pings every 20 s and closes after 60 s of silence: this is the backstop).
CONNECTED_SECONDS = 90.0

#: How long a person who posted a turn, with no live connection, stays present.
POSTED_SECONDS = 300.0

#: How often expired presence is swept while anybody is present.
SWEEP_SECONDS = 30.0

#: The channel an agent at work on a mention is present from.
AGENT_CHANNEL = "agent"

#: How long an agent at work stays present when its end is never told.
WORKING_SECONDS = 900.0

#: A connection's kind: a socket held open, a turn posted, an agent at work,
#: an attached agent (present or away, as its `present` says).
_SOCKET, _POST, _WORKING, _ATTACHED = "socket", "post", "working", "attached"

#: The channel an attached agent is present from: its bridge says none.
ATTACHED_CHANNEL = "api"

#: The fields of an author a presence says.
_IDENTITY = ("uid", "name", "handle", "emoji")

#: What a presence says more of an attached agent: that it is one, its client and its sponsor.
_ATTACHED_IDENTITY = ("kind", "client", "sponsor")


def _identity_of(author: Mapping[str, Any]) -> Dict[str, Any]:
    """Who a connection is, as a presence says it: an attached agent (an
    agent author with its client) with its kind, client and sponsor too.
    """
    identity = {key: author.get(key) for key in _IDENTITY}
    if author.get("kind") == "agent" and author.get("client"):
        identity.update({key: author.get(key) for key in _ATTACHED_IDENTITY})
    return identity


def channel_asked(said: Optional[str]) -> str:
    """The channel a client says it is, among `CLIENT_CHANNELS`; ``api`` otherwise.

    Parameters
    ----------
    said : str or None
        What the client said (``?channel=``, `CHANNEL_HEADER`).

    Returns
    -------
    str
        One of `CLIENT_CHANNELS`.
    """
    channel = str(said or "").strip().lower()
    return channel if channel in CLIENT_CHANNELS else "api"


def channel_of_author(author: Mapping[str, Any], asked: str = "") -> str:
    """The channel a turn came from: a place's kind for a channel's author
    (said by its token), else what the client said (`channel_asked`).

    Parameters
    ----------
    author : Mapping
        The turn's author (`sessions.authors.author_of`).
    asked : str
        What the request said of its channel.

    Returns
    -------
    str
        ``slack``, ``discord``, ``whatsapp``… or one of `CLIENT_CHANNELS`.
    """
    channel = author.get("channel")
    if author.get("kind") == "channel" and isinstance(channel, Mapping):
        kind = "".join(
            c
            for c in str(channel.get("kind") or "").lower()
            if c.isalnum() or c in "-_"
        )
        return kind[:32] or "api"
    return channel_asked(asked)


def _place_of(author: Mapping[str, Any]) -> str:
    """Where a channel's writer is (``Slack channel #general``); ``""`` for a person."""
    channel = author.get("channel")
    if author.get("kind") != "channel" or not isinstance(channel, Mapping):
        return ""
    place = f"{channel.get('sigil') or ''}{channel.get('name') or ''}"
    return " ".join(
        part
        for part in (
            str(channel.get("label") or ""),
            str(channel.get("place") or "channel"),
            place,
        )
        if part
    )


def _iso(at: float) -> str:
    """A wall-clock time as ISO 8601, in UTC."""
    return datetime.fromtimestamp(at, tz=timezone.utc).isoformat()


@dataclass
class _Connection:
    """One way a person is in a session."""

    kind: str
    identity: Dict[str, Any]
    role: str
    channel: str
    place: str
    connected_at: float
    last_seen: float
    #: For an attached agent: whether it is present now (its safeguard's
    #: one value); ``None`` for anybody else.
    present: Optional[Callable[[], bool]] = None

    def expired(self, now: float) -> bool:
        if self.kind == _ATTACHED:
            # Listed until it is taken out or its session ends (`attached_gone`).
            return False
        lasts = {_SOCKET: CONNECTED_SECONDS, _WORKING: WORKING_SECONDS}.get(
            self.kind, POSTED_SECONDS
        )
        return now - self.last_seen > lasts


#: What is told of a session's presence when it changes: its uid and its people.
Tell = Callable[[str, List[Dict[str, Any]]], None]

#: Told ``(session_uid, agent_uid)`` when an agent at work leaves unannounced.
Ended = Callable[[str, str], None]


def working_ended(session_uid: str, agent_uid: str) -> None:
    """An agent at work left at `WORKING_SECONDS`, its end never told: its
    ``agent_working: null`` op is told on the session's ui socket, so that no
    reader keeps it working.

    Parameters
    ----------
    session_uid : str
        The session.
    agent_uid : str
        The agent.
    """
    from agent_runtimes.agents import sessions as held

    live = held.session_of(session_uid)
    if live is None:
        return
    try:
        tell_working(live, None, uid=agent_uid)
    except Exception as error:  # noqa: BLE001 - telling never fails a sweep
        logger.warning(
            "Session %s: an agent's end at work was not told: %s", session_uid, error
        )


class SessionPresence:
    """Who is in each session of this runtime now (see the module).

    Parameters
    ----------
    tell : callable, optional
        Told ``(session_uid, people)`` each time a session's presence
        changes: who, their role, their channels (never a mere refresh).
    clock : callable, optional
        The wall clock, in seconds (a test's own).
    ended : callable, optional
        Told ``(session_uid, agent_uid)`` when an agent at work leaves at
        `WORKING_SECONDS`; `working_ended` by default.
    """

    def __init__(
        self,
        tell: Optional[Tell] = None,
        clock: Callable[[], float] = time.time,
        ended: Optional[Ended] = None,
    ) -> None:
        self._tell = tell
        self._clock = clock
        self._ended: Ended = ended or working_ended
        self._sessions: Dict[str, Dict[str, _Connection]] = {}
        self._told: Dict[str, Tuple[Any, ...]] = {}
        self._ids = itertools.count(1)
        self._sweeper: Optional["asyncio.Task[None]"] = None

    # --- connections -------------------------------------------------------

    def connect(
        self, session_uid: str, author: Mapping[str, Any], role: str, channel: str
    ) -> str:
        """A live connection to a session opened: present until `disconnect`
        (or `CONNECTED_SECONDS` with nothing `heard`).

        Parameters
        ----------
        session_uid : str
            The session.
        author : Mapping
            Who it is, as their token says (`sessions.authors.author_of`).
        role : str
            `OWNER` or `COLLABORATOR`.
        channel : str
            Where from (`channel_of_author`).

        Returns
        -------
        str
            The connection's id, for `heard` and `disconnect`.
        """
        connection = f"c{next(self._ids)}"
        now = self._clock()
        self._sessions.setdefault(session_uid, {})[connection] = _Connection(
            kind=_SOCKET,
            identity=_identity_of(author),
            role=role if role in ROLES else COLLABORATOR,
            channel=channel,
            place=_place_of(author),
            connected_at=now,
            last_seen=now,
        )
        self._changed(session_uid)
        self._sweep_soon()
        return connection

    def heard(self, session_uid: str, connection: str) -> None:
        """Something was heard on a live connection: it is still there."""
        known = self._sessions.get(session_uid, {}).get(connection)
        if known is not None:
            known.last_seen = self._clock()

    def disconnect(self, session_uid: str, connection: str) -> None:
        """A live connection closed."""
        held = self._sessions.get(session_uid)
        if held is None or held.pop(connection, None) is None:
            return
        if not held:
            self._sessions.pop(session_uid, None)
        self._changed(session_uid)

    def posted(
        self, session_uid: str, author: Mapping[str, Any], role: str, channel: str
    ) -> None:
        """A person posted a turn: refreshed where they are connected live,
        else present from ``channel`` for `POSTED_SECONDS`.

        Parameters
        ----------
        session_uid : str
            The session.
        author : Mapping
            Who posted, as their token says.
        role : str
            `OWNER` or `COLLABORATOR`, unless a live connection said it already.
        channel : str
            Where from (`channel_of_author`).
        """
        uid = str(author.get("uid") or "")
        if not uid:
            return
        now = self._clock()
        held = self._sessions.setdefault(session_uid, {})
        live = [
            one
            for one in held.values()
            if one.kind == _SOCKET and one.identity.get("uid") == uid
        ]
        if live and channel in CLIENT_CHANNELS:
            for one in live:
                one.last_seen = now
            return
        key = f"post:{uid}:{channel}"
        known = held.get(key)
        if known is not None:
            known.last_seen = now
            return
        held[key] = _Connection(
            kind=_POST,
            identity=_identity_of(author),
            role=live[0].role if live else (role if role in ROLES else COLLABORATOR),
            channel=channel,
            place=_place_of(author),
            connected_at=now,
            last_seen=now,
        )
        self._changed(session_uid)
        self._sweep_soon()

    def agent_working(self, session_uid: str, working: Mapping[str, Any]) -> None:
        """An agent named in a session works on the mention: present, as an
        agent, until `agent_done` (or `WORKING_SECONDS`).

        Parameters
        ----------
        session_uid : str
            The session it was named in.
        working : Mapping
            The agent at work (`agent_teams.mentions.contract.AgentWorking`).
        """
        uid = str(working.get("uid") or "")
        if not uid:
            raise ValueError("An agent at work is named by its uid.")
        now = self._clock()
        self._sessions.setdefault(session_uid, {})[f"agent:{uid}"] = _Connection(
            kind=_WORKING,
            identity={
                "uid": uid,
                "name": str(working.get("name") or ""),
                "handle": None,
                "emoji": str(working.get("emoji") or ""),
                "kind": "agent",
                "session": str(working.get("session") or ""),
            },
            role=COLLABORATOR,
            channel=AGENT_CHANNEL,
            place="",
            connected_at=now,
            last_seen=now,
        )
        self._changed(session_uid)
        self._sweep_soon()

    def agent_done(self, session_uid: str, uid: str) -> None:
        """An agent named in a session is done with the mention: it leaves."""
        self.disconnect(session_uid, f"agent:{uid}")

    # --- attached agents ---------------------------------------------------

    def attached(
        self, session_uid: str, author: Mapping[str, Any], present: Callable[[], bool]
    ) -> None:
        """An attached agent is known to a session: listed from now on,
        present or away as ``present`` says each time it is read.

        Parameters
        ----------
        session_uid : str
            The session.
        author : Mapping
            Who it is (`sessions.attached.author_of`).
        present : callable
            Whether it is present now: its safeguard's one value.
        """
        uid = str(author.get("uid") or "")
        if not uid:
            raise ValueError("An attached agent is named by its uid.")
        now = self._clock()
        self._sessions.setdefault(session_uid, {})[f"{_ATTACHED}:{uid}"] = _Connection(
            kind=_ATTACHED,
            identity=_identity_of(author),
            role=COLLABORATOR,
            channel=ATTACHED_CHANNEL,
            place="",
            connected_at=now,
            last_seen=now,
            present=present,
        )
        self._changed(session_uid)
        self._sweep_soon()

    def attached_changed(
        self, session_uid: str, uid: str, *, back: bool = False
    ) -> None:
        """A wait of an attached agent opened or closed: heard now, and told
        when who is present changed.

        Parameters
        ----------
        session_uid : str
            The session.
        uid : str
            The attached agent.
        back : bool
            Whether it was away until this wait: it is present since now.
        """
        known = self._sessions.get(session_uid, {}).get(f"{_ATTACHED}:{uid}")
        if known is None:
            return
        known.last_seen = self._clock()
        if back:
            known.connected_at = known.last_seen
        self._changed(session_uid)
        self._sweep_soon()

    def attached_gone(self, session_uid: str, uid: str) -> None:
        """An attached agent was taken out, or its session ended: listed no more."""
        self.disconnect(session_uid, f"{_ATTACHED}:{uid}")

    def away(self, session_uid: str) -> List[Dict[str, Any]]:
        """The attached agents of a session that are away, by when they were
        last heard.

        Returns
        -------
        list of dict
            ``{uid, name, handle, emoji, kind, client, sponsor, role,
            last_seen, away: True}``.
        """
        held = self._sessions.get(session_uid, {})
        gone = [
            one
            for one in held.values()
            if one.present is not None and not one.present()
        ]
        gone.sort(key=lambda one: one.last_seen)
        return [
            {
                **one.identity,
                "role": one.role,
                "last_seen": _iso(one.last_seen),
                "away": True,
            }
            for one in gone
        ]

    def role_of(self, session_uid: str, uid: str) -> str:
        """The role a person is present with in a session, ``""`` when absent."""
        for one in self._sessions.get(session_uid, {}).values():
            if one.identity.get("uid") == uid:
                return one.role
        return ""

    # --- reading ----------------------------------------------------------------

    def people(self, session_uid: str) -> List[Dict[str, Any]]:
        """Who is in a session now, each person once: the owner first, then
        by when they came.

        Returns
        -------
        list of dict
            ``{uid, name, handle, emoji, role, channels, places, since,
            last_seen, connections}``: ``channels`` sorted, ``places`` the
            channels' places (``Slack channel #general``), ``since`` and
            ``last_seen`` ISO 8601 in UTC.
        """
        self._expire(session_uid)
        return self._people_now(session_uid)

    def count(self, session_uid: str) -> int:
        """How many people are in a session now."""
        return len(self.people(session_uid))

    def sessions(self) -> List[str]:
        """The sessions anybody is in now."""
        for uid in list(self._sessions):
            self._expire(uid)
        return list(self._sessions)

    def sweep(self) -> None:
        """Let go of every connection nothing was heard on in time, and tell;
        an attached agent found away since the last sweep is told too.
        """
        for uid in list(self._sessions):
            self._expire(uid)
            if any(
                one.present is not None for one in self._sessions.get(uid, {}).values()
            ):
                self._changed(uid)

    # --- inside ----------------------------------------------------------------

    def _people_now(self, session_uid: str) -> List[Dict[str, Any]]:
        by_person: Dict[str, Dict[str, Any]] = {}
        held = self._sessions.get(session_uid, {})
        # An attached agent that is away is away on every connection of its
        # uid (its working line too): in `away`, never with who is here.
        # Its predicate is asked once.
        away = {
            str(one.identity.get("uid") or "")
            for one in held.values()
            if one.present is not None and not one.present()
        }
        for one in held.values():
            uid = str(one.identity.get("uid") or "")
            if uid in away:
                continue
            person = by_person.get(uid)
            if person is None:
                person = by_person[uid] = {
                    **one.identity,
                    "role": one.role,
                    "channels": set(),
                    "places": set(),
                    "since": one.connected_at,
                    "last_seen": one.last_seen,
                    "connections": 0,
                }
            if one.role == OWNER:
                person["role"] = OWNER
            person["channels"].add(one.channel)
            if one.place:
                person["places"].add(one.place)
            person["since"] = min(person["since"], one.connected_at)
            person["last_seen"] = max(person["last_seen"], one.last_seen)
            person["connections"] += 1
        ordered = sorted(
            by_person.values(),
            key=lambda person: (ROLES.index(person["role"]), person["since"]),
        )
        return [
            {
                **person,
                "channels": sorted(person["channels"]),
                "places": sorted(person["places"]),
                "since": _iso(person["since"]),
                "last_seen": _iso(person["last_seen"]),
            }
            for person in ordered
        ]

    def _expire(self, session_uid: str) -> None:
        held = self._sessions.get(session_uid)
        if held is None:
            return
        now = self._clock()
        gone = [key for key, one in held.items() if one.expired(now)]
        ended = [
            str(held[key].identity.get("uid") or "")
            for key in gone
            if held[key].kind == _WORKING
        ]
        for key in gone:
            held.pop(key, None)
        if not held:
            self._sessions.pop(session_uid, None)
        if gone:
            self._changed(session_uid)
        for agent in ended:
            self._ended(session_uid, agent)

    def _changed(self, session_uid: str) -> None:
        """Tell a session's presence when who is there, as what or from where,
        or which attached agent is away, changed.
        """
        people = self._people_now(session_uid)
        said = tuple(
            (
                person["uid"],
                person["role"],
                tuple(person["channels"]),
                tuple(person["places"]),
            )
            for person in people
        ) + tuple(
            ("away", str(one.identity.get("uid") or ""))
            for one in self._sessions.get(session_uid, {}).values()
            if one.present is not None and not one.present()
        )
        if self._told.get(session_uid, ()) == said:
            return
        if said:
            self._told[session_uid] = said
        else:
            self._told.pop(session_uid, None)
        if self._tell is None:
            return
        try:
            self._tell(session_uid, people)
        except Exception as error:  # noqa: BLE001 - telling never fails a connection
            logger.warning(
                "Session %s: its presence was not told: %s", session_uid, error
            )

    def _sweep_soon(self) -> None:
        """Sweep while anybody is present: expired presence is told without a reader asking."""
        if self._sweeper is not None and not self._sweeper.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._sweeper = loop.create_task(self._sweeping())

    async def _sweeping(self) -> None:
        while self._sessions:
            await asyncio.sleep(SWEEP_SECONDS)
            self.sweep()


# --- an agent at work in a session ----------------------------------------------


def tell_working(
    live: Any, working: Optional[Mapping[str, Any]], *, uid: str = ""
) -> None:
    """Tell a session an agent named in it is at work on the mention, or done
    (`agent_teams.mentions.contract.TellWorking`): present or gone from the runtime's
    presence (told as it changes), and the ``meta`` op ``agent_working`` on
    the session's ui socket, its id ``agent_working:<agent uid>``.

    Parameters
    ----------
    live : LiveSession
        The session the agent was named in.
    working : AgentWorking or None
        The agent at work; ``None`` when it is done.
    uid : str
        The agent's uid, said when ``working`` is ``None``.

    Raises
    ------
    ValueError
        When the agent is not named.
    """
    from agent_teams.mentions.contract import WORKING_OP
    from reactor.ui import MetaOp

    from agent_runtimes.agents import sessions as held

    agent = str((working or {}).get("uid") or uid or "")
    if not agent:
        raise ValueError("Which agent is at work, or done, is not said.")
    if working is not None:
        held.PRESENCE.agent_working(live.uid, working)
        body: Dict[str, Any] = {WORKING_OP: dict(working)}
    else:
        held.PRESENCE.agent_done(live.uid, agent)
        body = {WORKING_OP: None, "uid": agent}
    live.show_op(MetaOp(scope=live.uid, id=f"{WORKING_OP}:{agent}", body=body))


# --- as a terminal says it -------------------------------------------------------

#: A role, as it is said.
ROLE_WORDS = {OWNER: "Owner", COLLABORATOR: "Collaborator"}

#: What leads somebody who chose no emoji for their profile, by the kind of
#: principal they are: a person, a team, an organization. The web's
#: presence strip says the same (`portable/sessionPresence.DEFAULT_EMOJI`).
DEFAULT_EMOJI = {"user": "👤", "team": "👥", "organization": "🏢"}


def principal_kind(kind: str) -> str:
    """A principal's kind, as `DEFAULT_EMOJI` names it: ``user``, ``team`` or
    ``organization`` (``teamUids``, ``organizationUids`` and the like said so).
    """
    said = str(kind or "").lower()
    if said.startswith("team"):
        return "team"
    if said.startswith("org"):
        return "organization"
    return "user"


def emoji_of(kind: str, chosen: Any = "") -> str:
    """What leads a principal: the emoji they chose for their profile, else
    their kind's own (`DEFAULT_EMOJI`).

    Parameters
    ----------
    kind : str
        ``user`` (a person, a channel's writer), ``team`` or ``organization``.
    chosen : str
        The emoji of their profile; ``""`` for none.

    Returns
    -------
    str
        The emoji.
    """
    said = str(chosen or "").strip()
    return said or DEFAULT_EMOJI[principal_kind(kind)]


def who_of(person: Mapping[str, Any]) -> str:
    """Who a present person is, in a word: their profile's emoji (else a
    person's own, `DEFAULT_EMOJI`) and ``@handle``, else their name, else
    their uid; a channel's writer with their place
    (``👤 Ann (Slack channel #general)``).

    Parameters
    ----------
    person : Mapping
        One of `SessionPresence.people`.

    Returns
    -------
    str
        How they are named.
    """
    handle = str(person.get("handle") or "").strip()
    name = str(person.get("name") or "").strip()
    named = f"@{handle}" if handle else (name or str(person.get("uid") or "someone"))
    places = [str(place) for place in person.get("places") or [] if place]
    # Their profile's emoji, else a person's own.
    said = f"{emoji_of('user', person.get('emoji'))} {named}"
    return f"{said} ({', '.join(places)})" if places else said


def since_said(iso: str, now: Optional[float] = None) -> str:
    """How long ago an ISO 8601 time was, in one short word: ``now``,
    ``12m``, ``3h``, ``2d``.

    Parameters
    ----------
    iso : str
        The time (`SessionPresence.people`'s ``since``).
    now : float, optional
        The wall clock, in seconds.

    Returns
    -------
    str
        The age; ``""`` for a time that is none.
    """
    try:
        then = datetime.fromisoformat(str(iso)).timestamp()
    except ValueError:
        return ""
    seconds = max(0.0, (time.time() if now is None else now) - then)
    if seconds < 60:
        return "now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86400)}d"


def connected_line(person: Mapping[str, Any], now: Optional[float] = None) -> str:
    """A present person in a line: ``@eric · Owner · cli, web · 12m``.

    Parameters
    ----------
    person : Mapping
        One of `SessionPresence.people`.
    now : float, optional
        The wall clock, in seconds.

    Returns
    -------
    str
        Who, their role, their channels and since when.
    """
    role = ROLE_WORDS.get(str(person.get("role") or ""), "Collaborator")
    channels = ", ".join(str(one) for one in person.get("channels") or []) or "api"
    since = since_said(str(person.get("since") or ""), now)
    return " · ".join(part for part in (who_of(person), role, channels, since) if part)


def presence_changes(
    before: Sequence[Mapping[str, Any]],
    after: Sequence[Mapping[str, Any]],
    me: str = "",
) -> List[str]:
    """What changed between two presences of a session, a quiet line each:
    ``● @alice joined from web``, ``● @alice left``. The reader's own
    comings and goings (``me``) are not said.

    Parameters
    ----------
    before, after : list of Mapping
        Two `SessionPresence.people`, in that order.
    me : str
        The reader's uid.

    Returns
    -------
    list of str
        One line per person who came, left, or came or left from a channel.
    """
    was = {str(one.get("uid") or ""): one for one in before}
    now = {str(one.get("uid") or ""): one for one in after}
    lines = []
    for uid, person in now.items():
        if not uid or uid == me:
            continue
        channels = set(person.get("channels") or [])
        known = was.get(uid)
        came = sorted(channels - set(known.get("channels") or [] if known else []))
        if came:
            lines.append(f"● {who_of(person)} joined from {', '.join(came)}")
        gone = sorted(set(known.get("channels") or []) - channels) if known else []
        if gone:
            lines.append(f"● {who_of(person)} left {', '.join(gone)}")
    for uid, person in was.items():
        if uid and uid != me and uid not in now:
            lines.append(f"● {who_of(person)} left")
    return lines
