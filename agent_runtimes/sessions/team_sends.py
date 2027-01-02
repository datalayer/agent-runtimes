# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A person's message that names agents, told through the team tools.

A person writes ``@researcher …`` in a session S this runtime holds. The
agents the message names answer it; S's own agent answers a message that
names nobody, or that names it, alone or with others. Who is in the team,
and the message itself, go through the team tools of the Datalayer MCP
server, called as the person who wrote the message, with the sign-in their
request carried:

- ``team_members`` says who may be named (`members_of`): the ``@`` menu
  (`mentionable`, the route ``…/sessions/{session}/mentionable``) and who a
  message is for (`addressed`) read the same answer, remembered
  `MEMBERS_SECONDS` per person and session and forgotten at once when the
  team says its members changed (`forget_members`, told by
  `sessions.team_events`);
- ``team_ask`` sends the message to one member named and follows it to its
  answer, as a task (`send`): the answer is posted in S under the member's
  stamped author, kept quoted as every model is to read it, and told to
  everybody connected; a refusal is the server's own sentence, told to the
  poster alone.

**What it costs.** One MCP session per person, opened by their first call
and kept (`PersonTeam`): the handshake once. A text that names nobody, or
S's own agent by its id or name, asks nothing. Any other reads the members
once (one ``tools/call``, none while remembered), then one ``tools/call``
per member named, side by side, and one ``subscriptions/listen`` for the
task each became: the answer is told on that stream, nothing is polled, and
no other request is made per message. A session unused for `IDLE_SECONDS`
is closed; the next message opens another.

**What a page is told.** While a member works, the ``agent_working`` op
(`sessions.presence.tell_working`); each change of the task its message
became, the ``mcp_task`` op (`mcp.displays.task_told`) with the member it
was sent to (``to``) and, while its turn waits for somebody, who
(``waits_for``); its answer, a message said (``said``) under its author.

Only a person's message sends (`sessions.authors.runs_mentions`), and never
in a session a team's turn runs in: an agent's answer runs no agent, and an
agent asks another by calling ``team_ask`` itself, within the bounds of its
chain.

@module agent_runtimes.sessions.team_sends
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import AbstractAsyncContextManager
from contextvars import ContextVar
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    NamedTuple,
    Optional,
    Set,
    Tuple,
    cast,
)

from agent_teams.mentions.contract import (
    MAX_MENTIONS,
    MAX_POST_CHARS,
    ONLY_FOR,
    RELAYED,
    TEAM_ASK,
    TEAM_MEMBERS,
    Mentionable,
    agent_author,
    reader_key,
)
from agent_teams.mentions.names import mention_key, named_in

from agent_runtimes.guardrails.credentials import cut
from agent_runtimes.mcp.team_client import TeamRefusal, TeamUnreachable

from .said import NOT_YET

__all__ = [
    "Addressed",
    "IDLE_SECONDS",
    "MEMBERS_SECONDS",
    "OWN_AGENT",
    "PersonTeam",
    "TeamNotRead",
    "addressed",
    "close",
    "forget",
    "forget_members",
    "mentionable",
    "members_of",
    "own_names",
    "posting_lock",
    "send",
    "tell_refused",
    "turns_over",
    "use",
]

logger = logging.getLogger(__name__)

#: How long the members of a session are remembered for a person, in seconds.
MEMBERS_SECONDS = 30.0
#: How long a person's MCP session is kept with no call on it, in seconds.
IDLE_SECONDS = 300.0
#: How many people's MCP sessions are held; the one unused longest goes first.
PEOPLE_HELD = 200
#: The longest the answers wait for the turn their message was part of, in seconds.
_TURN_WAIT_S = 600.0
#: The id of the toolset the team tools are told of a page as.
TEAMS_SERVER = "datalayer-teams"

#: The server's word for a session its team tools do not know.
NO_SESSION = "no_session"
#: The attribute of a held session holding what its own agent is typed as.
_OWN = "_team_own_names"
#: The attribute of a held session holding its posting lock.
_POSTING = "_team_posting"

#: What a call tells of the task it became, in the task that makes the call.
_TOLD: ContextVar[Optional[Callable[[Any], None]]] = ContextVar(
    "agent_runtimes_team_send_told", default=None
)

#: What stands in for the team tools (a test): ``members`` and ``ask``.
_HOOKS: Dict[str, Any] = {}
#: The people's MCP sessions held, by person.
_PEOPLE: Dict[str, "PersonTeam"] = {}
#: The members remembered: ``(person, address) -> (when, members)``.
_MEMBERS: Dict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]] = {}
#: The sends under way: held so none is collected before it ends.
_TASKS: Set["asyncio.Task[Any]"] = set()


class TeamNotRead(Exception):
    """
    The members of a session were not read: the status to answer, and why.

    Parameters
    ----------
    status : int
        The HTTP status a route answers.
    reason : str
        Why, in one sentence.
    why : str
        The server's word for its refusal (``no_session``), when it said one.
    """

    def __init__(self, status: int, reason: str, why: str = "") -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason
        self.why = why


class Addressed(NamedTuple):
    """Who a person's message is for in S, and what was read to say so."""

    #: Whether it names other agents alone: S's own agent is then not run.
    #: True too when the members were not read (``failed``): nobody is run.
    elsewhere: bool
    #: The members of S, when they were read; ``None`` when they were not.
    members: Optional[List[Dict[str, Any]]] = None
    #: Why the members were not read, when the read failed.
    failed: Optional[BaseException] = None
    #: What S's own agent is typed as; empty in a session nobody was named in.
    own: Tuple[str, ...] = ()


#: A message S's own agent answers, nothing read.
OWN_AGENT = Addressed(False)


def use(**hooks: Any) -> None:
    """
    Say what stands in for the team tools (a test).

    Parameters
    ----------
    **hooks : Any
        ``members`` (``async (live, caller) -> list of member rows``) and
        ``ask`` (``async (live, caller, member, text, told) -> dict``, what
        ``team_ask`` answers; raises `TeamRefusal`); ``None`` takes one back.
    """
    for name, hook in hooks.items():
        if name not in ("members", "ask"):
            raise TypeError(f"The team tools have no {name!r}.")
        if hook is None:
            _HOOKS.pop(name, None)
        else:
            _HOOKS[name] = hook


def forget() -> None:
    """Forget the stand-ins and what is remembered (a test)."""
    _HOOKS.clear()
    _MEMBERS.clear()


def _host() -> Any:
    from .team_host import host  # noqa: PLC0415

    return host()


# --- one MCP session per person ---------------------------------------------------------


class _Bearer:
    """What signs a person's requests: their latest token, read at each one."""

    def __init__(self, token: str) -> None:
        self.token = token

    def async_auth_flow(self, request: Any) -> Any:
        async def flow() -> Any:
            request.headers["Authorization"] = f"Bearer {self.token}"
            yield request

        return flow()


def _opened(tasks: Any, auth: Any) -> AbstractAsyncContextManager[Any]:
    """One MCP session to the team tools of the Datalayer MCP server, as a person."""
    from mcp.client import Client  # noqa: PLC0415

    from agent_runtimes.mcp.datalayer_gateway import gateway_url  # noqa: PLC0415
    from agent_runtimes.mcp.hosted_client import _signing  # noqa: PLC0415

    return Client(
        f"{gateway_url()}?only=teams",
        extensions=[tasks],
        auth=_signing(auth),
        cache=None,
        # The answer is read as the server wrote it, whatever schema it declares.
        validate_tool_results=False,
    )


class PersonTeam:
    """
    One MCP session to the team tools as one person, opened by its first call and kept.

    Parameters
    ----------
    token : str
        The person's token; `signed` says a newer one.
    opening : Callable
        What opens the MCP client that declares the tasks extension given,
        signed by the auth given (a test's stand-in); the Datalayer MCP
        server by default.
    """

    def __init__(
        self,
        token: str,
        *,
        opening: Optional[
            Callable[[Any, Any], AbstractAsyncContextManager[Any]]
        ] = None,
    ) -> None:
        self._auth = _Bearer(token)
        self._opening = opening or _opened
        self._client: Any = None
        self._holder: Optional["asyncio.Task[None]"] = None
        self._closing: Optional[asyncio.Event] = None
        self._lock: Optional[asyncio.Lock] = None
        self._under_way = 0
        #: When it was last called (monotonic seconds).
        self.used = time.monotonic()
        #: How many MCP sessions were opened, and how many calls were sent.
        self.opened = 0
        self.calls = 0

    def signed(self, token: str) -> None:
        """Sign the next requests with the person's latest token."""
        self._auth.token = token

    @property
    def idle(self) -> bool:
        """Whether no call is under way on it."""
        return self._under_way == 0

    def _tasks(self) -> Any:
        from agent_runtimes.mcp.tasks import TasksClient  # noqa: PLC0415

        def on_status(handle: Any) -> None:
            told = _TOLD.get()
            if told is not None:
                told(handle)

        return TasksClient(on_status=on_status)

    async def _held(self) -> Any:
        """Answer the MCP session held, opened first when there is none."""
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if self._client is not None and self._holder and not self._holder.done():
                return self._client
            await self._dropped()
            ready: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
            closing = asyncio.Event()

            async def hold() -> None:
                # Entered and left by this one task: its scopes are a task's own.
                try:
                    async with self._opening(self._tasks(), self._auth) as client:
                        if not ready.done():
                            ready.set_result(client)
                        await closing.wait()
                except BaseException as error:  # noqa: BLE001 - said to whoever waits
                    if not ready.done():
                        ready.set_exception(
                            error
                            if isinstance(error, Exception)
                            else TeamUnreachable("The MCP session was cancelled.")
                        )
                    elif not isinstance(error, asyncio.CancelledError):
                        logger.info("A person's MCP session ended: %s", error)

            self._holder = asyncio.get_running_loop().create_task(hold())
            self._closing = closing
            try:
                self._client = await ready
            except Exception as error:
                await self._dropped()
                raise TeamUnreachable(
                    f"The MCP server's team tools were not reached: {_short(error)}"
                ) from None
            self.opened += 1
            return self._client

    async def _dropped(self) -> None:
        """Let go of the MCP session held, if any."""
        holder, closing = self._holder, self._closing
        self._client = self._holder = self._closing = None
        if closing is not None:
            closing.set()
        if holder is not None:
            try:
                await asyncio.wait_for(holder, 5)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                holder.cancel()

    async def _gone(self, client: Any) -> None:
        """Let go of the MCP session a call failed on, unless another was opened since."""
        async with self._lock:  # type: ignore[union-attr]
            if self._client is client:
                await self._dropped()

    async def call(
        self,
        tool: str,
        arguments: Mapping[str, Any],
        *,
        told: Optional[Callable[[Any], None]] = None,
    ) -> Dict[str, Any]:
        """
        Call one team tool on the session held: one request, sent once.

        Parameters
        ----------
        tool : str
            The tool's name.
        arguments : Mapping
            Its arguments.
        told : Callable, optional
            Told each change of the task the call became (its handle).

        Returns
        -------
        dict
            What the tool answered.

        Raises
        ------
        TeamRefusal
            When the server refused, in its sentence: a tool's error, or an
            error it answered the request with (a scope it asks for, say).
            The MCP session is kept.
        TeamUnreachable
            When the server was not reached, did not answer in time, or
            closed the session: the session is dropped.
        """
        from mcp.shared.exceptions import (  # noqa: PLC0415
            ConnectionClosedError,
            MCPError,
            RequestTimeoutError,
            SessionNotFoundError,
        )

        from agent_runtimes.mcp.tasks import (  # noqa: PLC0415
            TaskCancelled,
            TaskFailed,
            TaskHeld,
            TaskTimeout,
        )

        self._under_way += 1
        self.used = time.monotonic()
        token = _TOLD.set(told)
        try:
            client = await self._held()
            self.calls += 1
            try:
                result = await client.call_tool(tool, dict(arguments))
            except TaskFailed as failed:
                raise TeamRefusal(tool, str(failed)) from None
            except TaskHeld as held:
                raise TeamRefusal(tool, str(held), "waiting_for_approval") from None
            except TaskCancelled:
                raise TeamRefusal(tool, "The message was cancelled.") from None
            except TaskTimeout as late:
                raise TeamUnreachable(str(late)) from None
            except asyncio.CancelledError:
                raise
            except (
                RequestTimeoutError,
                ConnectionClosedError,
                SessionNotFoundError,
            ) as error:
                await self._gone(client)
                raise TeamUnreachable(
                    f"The MCP server did not answer {tool}: {_short(error)}"
                ) from None
            except MCPError as refused:
                # An error the server answered: its sentence, on a session
                # that still stands.
                raise TeamRefusal(
                    tool, cut(str(refused), 300) or "The MCP server refused the call."
                ) from None
            except Exception as error:  # noqa: BLE001 - the session is gone
                await self._gone(client)
                raise TeamUnreachable(
                    f"The MCP server did not answer {tool}: {_short(error)}"
                ) from None
            answered = _answer_of(result)
            if getattr(result, "is_error", False):
                raise TeamRefusal(
                    tool,
                    str(answered.get("sentence") or _text_of(result) or "refused"),
                    str(answered.get("refused") or ""),
                )
            return answered
        finally:
            _TOLD.reset(token)
            self._under_way -= 1
            self.used = time.monotonic()

    async def close(self) -> None:
        """Close the MCP session held; the next call opens another."""
        if self._lock is None:
            return
        async with self._lock:
            await self._dropped()


def _short(error: BaseException) -> str:
    return cut(str(error) or type(error).__name__, 200)


def _text_of(result: Any) -> str:
    return "".join(
        str(getattr(part, "text", "") or "") for part in result.content or []
    )


def _answer_of(result: Any) -> Dict[str, Any]:
    """What a tool answered, as data: its structured content, else its text read as JSON."""
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return dict(structured)
    try:
        read = json.loads(_text_of(result))
    except ValueError:
        return {}
    return dict(read) if isinstance(read, dict) else {}


def _person_of(caller: Any) -> str:
    return str(getattr(caller, "uid", "") or "")


def _team_of(caller: Any) -> PersonTeam:
    """The MCP session of the person who posts, signed with their request's token."""
    token = _host().bearer_of(caller)
    person = _person_of(caller)
    if not token or not person:
        raise TeamNotRead(401, "Sign in to Datalayer to name the agents of a session.")
    held = _PEOPLE.get(person)
    if held is None:
        _let_go_of_the_idle()
        held = _PEOPLE[person] = PersonTeam(token)
    else:
        held.signed(token)
    return held


def _let_go_of_the_idle() -> None:
    """Close the sessions unused for `IDLE_SECONDS`, and the oldest past `PEOPLE_HELD`."""
    now = time.monotonic()
    idle = sorted(
        ((team.used, person) for person, team in _PEOPLE.items() if team.idle),
    )
    over = len(_PEOPLE) + 1 - PEOPLE_HELD
    for at, (used, person) in enumerate(idle):
        if now - used < IDLE_SECONDS and at >= over:
            continue
        gone = _PEOPLE.pop(person)
        _spawn(gone.close())


def _spawn(work: Any) -> "asyncio.Task[Any]":
    task: "asyncio.Task[Any]" = asyncio.get_running_loop().create_task(work)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return task


async def close() -> None:
    """Close every MCP session held (the runtime stops, a test ends)."""
    held = list(_PEOPLE.values())
    _PEOPLE.clear()
    _MEMBERS.clear()
    for team in held:
        await team.close()


# --- who is in the team -----------------------------------------------------------------


def forget_members(address: str = "") -> None:
    """
    Forget the members remembered of a session: the next read asks again.

    Parameters
    ----------
    address : str
        The session's address; every session when empty.
    """
    wanted = address.strip().upper()
    for key in [key for key in _MEMBERS if not wanted or key[1] == wanted]:
        _MEMBERS.pop(key, None)


async def members_of(live: Any, caller: Any) -> List[Dict[str, Any]]:
    """
    Say the members of a session, as ``team_members`` answers them to its poster.

    One ``tools/call`` on the person's MCP session; none while the answer is
    remembered (`MEMBERS_SECONDS`).

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        Who asks: the person whose sign-in the request carried.

    Returns
    -------
    list of dict
        The members (``agent_uid``, ``name``, ``mention``, ``reach``,
        ``present``, ``status``, ``may_message``, ``session``, ``client``,
        ``run_as``, ``emoji``, ``same_account``).

    Raises
    ------
    TeamNotRead
        With no sign-in, when the server refused, was not reached, or
        answered a member with no ``emoji`` or ``same_account``.
    """
    hook = _HOOKS.get("members")
    if hook is not None:
        return _whole([dict(member) for member in await hook(live, caller)])
    address = str(live.address).upper()
    key = (_person_of(caller), address)
    held = _MEMBERS.get(key)
    if held is not None and time.monotonic() - held[0] < MEMBERS_SECONDS:
        return held[1]
    team = _team_of(caller)
    try:
        answered = await team.call(TEAM_MEMBERS, {"session": address})
    except TeamRefusal as refused:
        raise TeamNotRead(403, refused.sentence, refused.why) from None
    except TeamUnreachable as away:
        raise TeamNotRead(503, str(away)) from None
    members = [
        dict(member)
        for member in answered.get("members") or []
        if isinstance(member, Mapping)
    ]
    _whole(members)
    _MEMBERS[key] = (time.monotonic(), members)
    while len(_MEMBERS) > 4 * PEOPLE_HELD:
        _MEMBERS.pop(next(iter(_MEMBERS)))
    return members


def _whole(members: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The members, each saying what ``team_members`` says since agent-teams 1.1.24."""
    for member in members:
        if not isinstance(member.get("emoji"), str) or not isinstance(
            member.get("same_account"), bool
        ):
            raise TeamNotRead(
                502,
                "The Datalayer MCP server answered a member with no emoji or "
                "same_account: it needs agent-teams 1.1.24 or later.",
            )
    return members


def _is_own(live: Any, member: Mapping[str, Any]) -> bool:
    return (
        str(member.get("agent_uid") or "").upper() == str(live.agent_uid or "").upper()
    )


def _row(member: Mapping[str, Any]) -> Mentionable:
    """A member, as the ``@`` menu and a terminal read an agent that may be named."""
    run_as = str(member.get("run_as") or "")
    row: Dict[str, Any] = {
        "agent_uid": str(member.get("agent_uid") or "").upper(),
        "name": str(member.get("name") or ""),
        "mention": "@" + str(member.get("mention") or "").lstrip("@"),
        "emoji": member["emoji"],
        "runs_as": {"kind": "user", "handle": run_as},
        "same_account": member["same_account"],
        "reach": str(member.get("reach") or "runtime"),
        "present": bool(member.get("present")),
        "session": str(member.get("session") or ""),
    }
    if member.get("status"):
        row["status"] = str(member["status"])
    if member.get("client"):
        row["client"] = str(member["client"])
    return cast(Mentionable, row)


def _rows(live: Any, members: Iterable[Mapping[str, Any]]) -> List[Mentionable]:
    return [
        _row(member)
        for member in members
        if not _is_own(live, member)
        and member.get("may_message")
        and not member.get("invited")
    ]


def named_apart(live: Any, members: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """
    Say the members no message is sent to, from the members already read.

    Parameters
    ----------
    live : LiveSession
        The session.
    members : iterable of Mapping
        The rows ``team_members`` answered (`members_of`).

    Returns
    -------
    dict
        ``own``: what the session's own agent is typed as (its mentions),
        which names no other agent. ``invited``: the native agents invited
        that have not joined, each ``{mention, name, why}``, ``why`` the
        server's own sentence of why no message reaches it.
    """
    own: List[str] = []
    invited: List[Dict[str, str]] = []
    for member in members:
        mention = "@" + str(member.get("mention") or "").lstrip("@")
        if mention == "@":
            continue
        if _is_own(live, member):
            own.append(mention)
        elif member.get("invited"):
            invited.append(
                {
                    "mention": mention,
                    "name": str(member.get("name") or ""),
                    "why": " ".join(str(member.get("why") or "").split()),
                }
            )
    return {"own": own, "invited": invited}


async def mentionable(live: Any, caller: Any) -> List[Mentionable]:
    """
    Say the agents the caller may name in a session: its members they may message.

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        Who asks.

    Returns
    -------
    list of Mentionable
        The members but the session's own agent, each with whether it is
        present, what it said it is doing, and its own session.

    Raises
    ------
    TeamNotRead
        When the members were not read.
    """
    return _rows(live, await members_of(live, caller))


# --- who a message is for ---------------------------------------------------------------


def own_names(live: Any) -> Tuple[str, ...]:
    """
    Say what a session's own agent is typed as, as far as its messages told.

    Parameters
    ----------
    live : LiveSession
        The session.

    Returns
    -------
    tuple of str
        The names, compared form; empty in a session nobody was named in.
    """
    return tuple(getattr(live, _OWN, ()))


def _typed_as(
    live: Any, own: Iterable[str], listed: Iterable[str] = ()
) -> Tuple[str, ...]:
    """Hold on S what its own agent is typed as, and say it: the names the
    team says first, then those held, then its id and name.
    """
    typed: List[str] = []
    for name in (*sorted(listed), *own_names(live), *sorted(own)):
        # Only what can be typed: a name with a space in it names nobody.
        if name not in typed and named_in(f"@{name}") == [name]:
            typed.append(name)
    setattr(live, _OWN, tuple(typed))
    return tuple(typed)


def _slug(name: str) -> str:
    """A name as it would be typed: lowercase letters, digits and dashes."""
    kept = "".join(char if char.isalnum() else "-" for char in name.lower())
    return "-".join(part for part in kept.split("-") if part)[:40]


def _own_mentions(live: Any) -> Set[str]:
    """What S's own agent is typed as, by its id and its name."""
    names = {str(getattr(live, "agent_id", "") or "")}
    try:
        names.add(str(live.agent_name or ""))
    except Exception:  # noqa: BLE001 - a name not read is no name
        pass
    typed = {mention_key(name) for name in names if name.strip()}
    typed |= {_slug(name) for name in names if _slug(name)}
    return typed


def _sends(live: Any, caller: Any) -> bool:
    """Whether a message of this caller in this session is sent to the agents it names."""
    if (getattr(live, "runs_on", None) or {}).get("kind") == RELAYED:
        return False
    return bool(_host().runs_mentions(caller))


async def addressed(live: Any, text: str, caller: Any) -> Addressed:
    """
    Say whether a person's message in a held session is for other agents alone.

    S's own agent answers (``elsewhere`` false) a message that names nobody,
    that names S's own agent, alone or with others, that says a plain
    ``@word`` no member is typed as, that anybody but a person posted, and
    any message of a session a team's turn runs in. Only a message whose
    every name is another member's is for them alone. When the members are
    not read, nobody is run: the message names agents that cannot be told
    from S's own, so no model turn is spent on it, and `send` tells the
    poster alone what failed, as the server said it. Only where there is no
    team to name anybody in (`_no_team`) does S's own agent answer, as it
    does a plain ``@word``.

    A text that names nobody, or S's own agent by its id or name, is
    answered with nothing read. Any other reads the members once; hand the
    answer to `send`, which reads nothing again.

    Parameters
    ----------
    live : LiveSession
        The session the message is posted in (S).
    text : str
        What it says.
    caller : Caller
        Who posts it.

    Returns
    -------
    Addressed
        Whether S's own agent is left out, and what was read.
    """
    names = named_in(text)
    if not names:
        held = own_names(live)
        return Addressed(False, own=held) if held else OWN_AGENT
    if not _sends(live, caller):
        return OWN_AGENT
    own = _own_mentions(live)
    if any(name in own for name in names):
        return Addressed(False, own=_typed_as(live, own))
    try:
        members = await members_of(live, caller)
    except Exception as error:  # noqa: BLE001 - not read: `send` says why
        return Addressed(not _no_team(error), failed=error, own=_typed_as(live, own))
    own_listed = {
        mention_key(str(member.get("mention") or ""))
        for member in members
        if _is_own(live, member)
    }
    typed = _typed_as(live, own, own_listed)
    others = {
        mention_key(str(member.get("mention") or ""))
        for member in members
        if not _is_own(live, member)
    }
    # A name no other member is typed as may be S's own agent's: it answers.
    if any(name in own_listed or name not in others for name in names):
        return Addressed(False, members, own=typed)
    return Addressed(True, members, own=typed)


def _no_team(error: BaseException) -> bool:
    """Whether the members were not read because there is no team to read:
    nobody signed in, or a session the team tools do not know.
    """
    return isinstance(error, TeamNotRead) and (
        error.status == 401 or error.why == NO_SESSION
    )


# --- the message sent -------------------------------------------------------------------


def _reason_of(error: BaseException) -> str:
    return str(getattr(error, "reason", "") or getattr(error, "detail", "") or error)[
        :300
    ]


def tell_refused(live: Any, caller: Any, sentence: str) -> None:
    """A refusal, told on S's ui socket to the poster alone, kept nowhere."""
    from reactor.ui import MetaOp  # noqa: PLC0415

    host = _host()
    said = {"id": host.new_id(), "role": "assistant", "content": sentence}
    try:
        live.show_op(
            MetaOp(
                scope=live.uid,
                id=said["id"],
                body={
                    host.said_key: said,
                    "by": str(getattr(caller, "uid", "") or ""),
                    ONLY_FOR: reader_key(caller),
                },
            )
        )
    except Exception as error:  # noqa: BLE001 - telling never fails a message
        logger.warning("Session %s: a refusal was not told: %s", live.uid, error)


def _tell_working(live: Any, working: Optional[Mapping[str, Any]], uid: str) -> None:
    try:
        _host().tell_working(live, working, uid=uid)
    except Exception as error:  # noqa: BLE001 - presence never fails a message
        logger.warning("Session %s: an agent at work was not told: %s", live.uid, error)


def send(
    live: Any,
    text: str,
    caller: Any,
    message_uid: str,
    *,
    turn: "Optional[asyncio.Task[Any]]" = None,
    read: Optional[Addressed] = None,
) -> None:
    """
    Send a person's message to the members it names; never blocks.

    Parameters
    ----------
    live : LiveSession
        The session the message was posted in (S).
    text : str
        What it says.
    caller : Caller
        Who posted it: only a person's message is sent.
    message_uid : str
        The message's id in S; a message with none is sent to nobody.
    turn : asyncio.Task, optional
        The task of a turn S does not hold as its own: the answers are
        posted once it is over too.
    read : Addressed, optional
        What `addressed` read for this message: the members are not read again.
    """
    if not message_uid or not named_in(text) or not _sends(live, caller):
        return
    # In the poster's own context: their request's sign-in is read there.
    _spawn(_sent(live, text, caller, message_uid, turn, read or OWN_AGENT))


async def _sent(
    live: Any,
    text: str,
    caller: Any,
    message_uid: str,
    asked_in: "Optional[asyncio.Task[Any]]",
    read: Addressed,
) -> None:
    """The members one message names, each asked once, side by side."""
    host = _host()
    try:
        if read.failed is not None:
            raise read.failed
        members = (
            read.members if read.members is not None else await members_of(live, caller)
        )
    except Exception as error:  # noqa: BLE001 - said, never raised in the background
        logger.warning(
            "Session %s: its members were not read: %s",
            live.uid,
            host.redact(str(error)),
        )
        tell_refused(
            live,
            caller,
            f"The agents you mention were not run: {host.redact(_reason_of(error))}",
        )
        return
    by_key = {
        mention_key(str(member.get("mention") or "")): member
        for member in members
        if not _is_own(live, member)
    }
    named = [by_key[name] for name in named_in(text) if name in by_key]
    for member in named[MAX_MENTIONS:]:
        tell_refused(
            live,
            caller,
            f"@{mention_key(str(member.get('mention') or ''))} was not run: "
            f"one message runs at most {MAX_MENTIONS} agents.",
        )
    await asyncio.gather(
        *(_one(live, member, text, caller, asked_in) for member in named[:MAX_MENTIONS])
    )


async def _one(
    live: Any,
    member: Mapping[str, Any],
    text: str,
    caller: Any,
    asked_in: "Optional[asyncio.Task[Any]]",
) -> None:
    """One member asked and followed to its answer, posted in S; or a sentence why not."""
    from agent_runtimes.mcp.displays import task_told  # noqa: PLC0415

    host = _host()
    uid = str(member.get("agent_uid") or "").upper()
    typed = mention_key(str(member.get("mention") or "")) or uid
    working = {
        "uid": uid,
        "name": str(member.get("name") or typed),
        "emoji": member["emoji"],
        "session": str(member.get("session") or live.address),
        "since": _now(),
    }

    def told(handle: Any) -> None:
        # Each change of the task the message became, with who it was sent to.
        task_told(str(live.uid), TEAMS_SERVER, handle, to=uid)

    _tell_working(live, working, uid)
    try:
        hook = _HOOKS.get("ask")
        if hook is not None:
            answered = await hook(live, caller, member, text, told)
        else:
            answered = await _team_of(caller).call(
                TEAM_ASK,
                {
                    "session": str(live.address).upper(),
                    "to": uid,
                    "text": text[:MAX_POST_CHARS],
                },
                told=told,
            )
        state = str(answered.get("state") or "")
        if state == "answered":
            await _posted(live, member, str(answered.get("answer") or ""), asked_in)
        elif state == "refused" or answered.get("refusal"):
            tell_refused(
                live,
                caller,
                host.redact(str(answered.get("refusal") or f"@{typed} was not run."))[
                    :300
                ],
            )
        else:
            waits = str(answered.get("waits_for") or "")
            tell_refused(
                live,
                caller,
                f"@{typed} {NOT_YET}"
                + (f": it waits for {waits}." if waits else ".")
                + " Its answer is posted in the session when it comes.",
            )
    except TeamRefusal as refused:
        tell_refused(live, caller, host.redact(refused.sentence)[:300])
    except (TeamUnreachable, TeamNotRead) as away:
        tell_refused(
            live,
            caller,
            f"@{typed} was not run: {host.redact(_reason_of(away))}",
        )
    except _NotPosted as late:
        tell_refused(live, caller, str(late))
    except Exception as error:  # noqa: BLE001 - said to the poster, never raised in the background
        logger.warning(
            "Session %s: a message to a member was not sent: %s",
            live.uid,
            host.redact(str(error)),
        )
        tell_refused(
            live,
            caller,
            f"@{typed} was not run: {host.redact(_reason_of(error))}",
        )
    finally:
        _tell_working(live, None, uid)


def _now() -> str:
    from datetime import datetime, timezone  # noqa: PLC0415

    return datetime.now(timezone.utc).isoformat()


class _NotPosted(Exception):
    """An answer that came once its session could take it no more, in one sentence."""


def posting_lock(live: Any) -> asyncio.Lock:
    """The lock a post into a session holds while it is kept and told: two
    posts at once would each tell the other's message as theirs.
    """
    lock = getattr(live, _POSTING, None)
    if lock is None:
        lock = asyncio.Lock()
        setattr(live, _POSTING, lock)
    return lock


def _running(live: Any) -> "Set[asyncio.Task[Any]]":
    """The tasks of the turns S runs now: its own, and its chats' runs."""
    current = asyncio.current_task()
    tasks = {
        getattr(live, "_task", None),
        *(chat._run for chat in getattr(live, "_chat_runs", {}).values()),  # noqa: SLF001
    }
    return {
        task
        for task in tasks
        if task is not None and not task.done() and task is not current
    }


async def turns_over(live: Any, asked_in: "Optional[asyncio.Task[Any]]" = None) -> None:
    """Wait, without polling, for the turn the message was part of to end,
    and for any other turn of S under way: each at most `_TURN_WAIT_S`.
    """
    if (
        asked_in is not None
        and not asked_in.done()
        and asked_in is not asyncio.current_task()
    ):
        await asyncio.wait({asked_in}, timeout=_TURN_WAIT_S)
    running = _running(live)
    while running:
        await asyncio.wait(running, timeout=_TURN_WAIT_S)
        running = {task for task in _running(live) if task not in running}


async def _posted(
    live: Any,
    member: Mapping[str, Any],
    answer: str,
    asked_in: "Optional[asyncio.Task[Any]]",
) -> None:
    """The answer in S, stamped with the member, kept and told to everybody.

    The server answers it quoted under its provenance: kept as it came, so
    that every model reading S's conversation reads it as data; people read
    it with its quote taken away (the session's own reading of a kept post).
    """
    host = _host()
    typed = mention_key(str(member.get("mention") or ""))
    author = agent_author(
        str(member.get("agent_uid") or ""),
        str(member.get("name") or typed),
        "",
        str(member.get("session") or ""),
        {"kind": "user", "handle": str(member.get("run_as") or "")},
    )
    kept = host.redact(answer)
    async with posting_lock(live):
        await turns_over(live, asked_in)
        if live.state != "open":
            raise _NotPosted(f"@{typed} answered once the session was {live.state}.")
        before = live.said_ids()
        with host.posting_as(dict(author)):
            live._said_by_person(kept)  # noqa: SLF001
            await live._sync()  # noqa: SLF001
        live.tell_said(before, dict(author))
