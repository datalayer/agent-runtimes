# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A turn of an agent team, run when the platform says so and answered through the team tools.

An agent the platform runs is a member of an agent team as any other member
is: what it says in a session it says with the team tools of the Datalayer
MCP server, signed in with its runtime's own key
(`agent_runtimes.mcp.auth.agent_key`). The platform no longer calls the agent
and reads its answer in the response: it **tells** the runtime one turn, and
the runtime answers at the MCP server.

**The turn, told** (``POST {api}/agents/{agent_uid}/team/turns``, `TURNS_PATH`).
ai-agents sends what the turn needs (`agent_teams.mentions.turns.TeamTurn`)
and nothing is asked back:

- ``session`` and ``mode``: where the message was sent, in which mode;
- ``request_id``: what ``team_reply`` answers; ``message_id``: the message;
- ``text``: the message, quoted under its provenance header;
- ``context``: session mode alone: what the agent has not read of the
  session, bounded by the platform, the shared summary first, each turn
  under its author with one line per tool it called;
- ``context_id``: team mode alone: the agent's own session to continue;
- ``deadline``: when its answer is late, in epoch seconds: kept by the
  platform, which posts a late answer with a notice. It is not said to the
  agent, so a turn told again reads the same.

Its one credential is the mention token ai-agents signs for this agent and
the whole of this turn (`agent_teams.mentions.tokens`): the session as the
token says it (upper case), the message, the request, the mode, the text,
the context, the session to continue and the deadline. It is verified here
with ai-agents' published keys, and the turn told is the one that was signed
or nothing runs (`agent_teams.mentions.turns.signs`: one field changed,
added or taken out on the way is refused, 401): no call per turn. A person's
sign-in, the runtime's own token and the pod's secret are refused as any
text that is no mention token. A token presented twice runs nothing, and a
turn told again under a new token is the turn it was: both are answered
``{"started": false}``, no refusal.

The route answers at once (202, ``{"started": true, "session": …}``): the
turn runs beside it. What is refused is refused before anything runs, in a
sentence, with its status: any status but 202 says that no turn runs.

**Team mode.** The agent has a session of its own on this runtime for the
person the turn runs for, under the session it was named in: continued at
each message (``context_id``), opened the first time. Its conversation is
its own. One whose turn runs, or waits for somebody, is not continued: the
turn has another session, so an agent asked by the one it waits for answers.

**The session's own agent**, asked by an agent named in its session, answers
as any member does, in a session of its own: the session itself may be busy
with the turn that waits for the agent that asks, and its answer is posted
there by the team tools. Its prompt says what was last said in the session,
read from this runtime's memory (`_said_there`): no other member's does.

**Session mode.** The session's history lives on the platform. The turn is
rebuilt from what it carries (the context, then the message), run in a
session made for it and ended as soon as it answered: this runtime keeps no
history of a session in session mode, and the next turn starts from what
the platform sends again. Turns are ordered by the platform: one is run
here when it is told, and never before.

**The answer.** When the turn ends its answer is posted with one
``team_reply`` on the MCP session this runtime holds
(`agent_runtimes.mcp.team_client.TeamClient`): one request, sent again once
on a new session if the server closed the one held, which the server takes
once. In session mode it carries one line per tool the agent called: the
tool and its outcome, never what went in or came out. An agent that
answered with ``team_reply`` itself during its turn is not answered for
twice. During its turn the agent reaches the other team tools itself
(progress posts, ``team_ask`` and ``team_send`` within its chain's bounds,
the board, ``team_wake``): the head of its prompt says the session and the
request they name, and how to behave in a team is said by the MCP server's
own guide, not here.

**A turn that waits for a person** (an approval, a question, a step-up)
says so once with ``team_status`` (``blocked``, the request, and who has to
answer): the message's task is ``input_required`` and its time does not
run. When the person answered and the turn went on, ``working`` is said,
then the answer.

**What a turn costs.** No sign-in (the token is held, and asked again 60
seconds before its end by whichever call needs it first), no read of the
MCP server, no call to ai-agents: one ``tools/call`` for the answer, and
two more only for a turn that waited for a person.

@module agent_runtimes.sessions.team_turns
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, AsyncIterator, Dict, List, Set, Tuple

from agent_teams.mentions.contract import MODES, TURNS_PATH
from agent_teams.mentions.turns import (
    CONTEXT_ID_IN_SESSION_MODE,
    CONTEXT_IN_TEAM_MODE,
    TeamTurn,
    signs,
)

logger = logging.getLogger(__name__)

__all__ = [
    "MODES",
    "TURNS_PATH",
    "TeamTurn",
    "drained",
    "forget",
    "take",
    "use_client",
]

#: The longest answer posted: what the MCP server takes.
MAX_ANSWER = 8000

#: The most tool lines an answer carries.
MAX_TOOL_LINES = 50

#: How often a turn that waits for a person is looked at, in this process's
#: memory: nothing is asked of anybody.
WAITING_LOOK_S = 1.0

#: How long a turn may wait for its person before this runtime stops
#: following it: the session's own record still says it waits.
WAITING_MOST_S = 24 * 3600.0

_ULID = re.compile(r"[0-9A-Za-z]{26}")
_TOOL = re.compile(r"[^A-Za-z0-9_.:/-]")
_FENCES = ("<context>", "</context>", "<mention>", "</mention>")

NO_TOKEN = (
    "A turn is told with a mention token signed by ai-agents: none was presented."
)
OTHER_TURN = "The mention token was signed for another turn than the one told."
NOT_SIGNED_IN = (
    "This runtime runs no agent of the platform's: it has no key to answer in a "
    "team with, so no turn is started."
)
NO_PROOF = (
    "This runtime holds no proof of its launch to register its agent's key "
    "with: it has no key to answer in a team with, so no turn is started."
)
NO_AGENT_SAID = (
    "This runtime was not told which Agent it runs, at its launch or by its "
    "proof: it has no key to answer in a team with, so no turn is started."
)
FAILED = "I could not answer this message: my turn failed ({why})."
NOTHING = "I could not answer this message: my turn ended with nothing to say."


# --- what answers ------------------------------------------------------------------------------

_CLIENT: Dict[str, Any] = {}
_TURNS: Set["asyncio.Task[None]"] = set()
_SEEN: List[Any] = []


def use_client(client: Any = None) -> None:
    """
    Say what the answers are posted with; ``None`` takes it back.

    Parameters
    ----------
    client : Any
        What stands for the MCP session of this runtime (a test): its
        ``call(tool, again=, **arguments)``.
    """
    _CLIENT.clear()
    if client is not None:
        _CLIENT["given"] = client


def forget() -> None:
    """Forget the tokens seen and the session held (a test)."""
    _CLIENT.clear()
    _SEEN.clear()


def _client() -> Any:
    """
    Answer the one MCP session of this runtime's agent, made the first time.

    Returns
    -------
    Any
        The client, or None on a runtime that runs no agent of the platform's.
    """
    given = _CLIENT.get("given")
    if given is not None:
        return given
    from agent_runtimes.mcp.auth.agent_key import AgentKeyAuth, sign_in_of_this_runtime

    sign_in = sign_in_of_this_runtime()
    if sign_in is None:
        return None
    held = _CLIENT.get("held")
    if held is None or held[0] is not sign_in:
        from agent_runtimes.mcp.team_client import TeamClient

        held = _CLIENT["held"] = (sign_in, TeamClient(AgentKeyAuth(sign_in)))
    return held[1]


def _no_key() -> str:
    """
    Say what this runtime lacks to sign its agent in, read in this process.

    Returns
    -------
    str
        The sentence a turn is refused with (503): no proof of its launch
        (a deployment's, or the one of the Agent its owner runs on it with
        none), no Agent said, else that it runs no agent of the platform's.
    """
    from ..agents.principal import holds_a_runtime_proof
    from ..guardrails.managed_policies import agent_of_runtime

    if not holds_a_runtime_proof():
        return NO_PROOF
    if not agent_of_runtime():
        return NO_AGENT_SAID
    return NOT_SIGNED_IN


async def drained() -> None:
    """Wait for the turns under way (a test, and at shutdown)."""
    while _TURNS:
        await asyncio.gather(*list(_TURNS), return_exceptions=True)
        await asyncio.sleep(0)


# --- the token ---------------------------------------------------------------------------------


def _seen() -> Any:
    if not _SEEN:
        from agent_teams.mentions.proofs import ReplaySet

        _SEEN.append(ReplaySet())
    return _SEEN[0]


async def _presented(agent_uid: str, request: Any) -> Any:
    """
    Verify the mention token a request presents.

    Parameters
    ----------
    agent_uid : str
        The agent the route names.
    request : Request
        The request.

    Returns
    -------
    MentionToken
        The token, verified with ai-agents' published keys, for this agent
        on a runtime that takes its turns (`team_host.RuntimeHost.turn_refusal`).

    Raises
    ------
    HTTPException
        In one sentence: 401 for no token or one that does not verify, 403
        for another agent's, 404 for an agent this runtime takes no turn
        for (none here, or one with no deployment that is not its owner's
        agent run on a runtime of the platform's), 503 on a runtime not told
        where the keys are published.
    """
    from agent_teams.mentions.host import NoSessionKeys
    from agent_teams.mentions.presented import published_keys
    from agent_teams.mentions.tokens import MentionToken, TokenRefused, agent_audience
    from agent_teams.mentions.verifier import verify_async
    from fastapi import HTTPException

    from .team_host import host

    scheme, _, token = (request.headers.get("authorization") or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail=NO_TOKEN)
    try:
        keys = published_keys()
    except NoSessionKeys as unset:
        raise HTTPException(status_code=503, detail=str(unset)) from None
    try:
        mention = await verify_async(
            token, MentionToken, keys=keys, audience=agent_audience(agent_uid.upper())
        )
    except TokenRefused as refused:
        if refused.reason == "audience":
            raise HTTPException(
                status_code=403, detail="The mention token is for another agent."
            ) from None
        raise HTTPException(
            status_code=401, detail=f"The mention token is refused: {refused}"
        ) from None
    refusal = host().turn_refusal(agent_uid)
    if refusal:
        raise HTTPException(status_code=404, detail=refusal)
    return mention


# --- what the agent reads ----------------------------------------------------------------------


def _head(turn: TeamTurn) -> str:
    """
    Say the facts of a turn its agent names the team tools with.

    Nothing in it changes when the same turn is told again (no clock is
    read): a turn told twice asks the same, and is answered the turn it was.

    Parameters
    ----------
    turn : TeamTurn
        The turn.

    Returns
    -------
    str
        One line: the session, the request and the mode.
    """
    return (
        f"[A turn of an agent team. Session: {turn.session}. Request: {turn.request_id}. "
        f"Mode: {turn.mode} mode. What you answer to this turn is posted in the "
        "session as your answer to this request.]"
    )


def _said_there(agent_id: str, turn: TeamTurn) -> Tuple[str, List[str], Any]:
    """
    Say what was last said in the session a turn was told from, to its own agent.

    Parameters
    ----------
    agent_id : str
        The agent the turn is for, as this runtime names it.
    turn : TeamTurn
        The turn.

    Returns
    -------
    tuple
        The session's latest messages, bounded (`envelope.context_lines`),
        from memory; those of them the agent did not write, each as the
        session has it; and the session. ``("", [], None)`` when this runtime
        does not hold the session as one of this agent's.
    """
    from agent_teams.mentions.contract import CONTEXT_MESSAGES
    from agent_teams.mentions.envelope import context_lines

    from ..agents.sessions import _words_of, session_of
    from ..guardrails.common import is_withheld
    from ..guardrails.new_input import text_of_message
    from .authors import asks
    from .mentioned import context_of

    live = session_of(turn.session.partition(":")[2])
    if live is None or live.agent_id != agent_id:
        return "", [], None
    lines = context_lines(context_of(live))
    if not lines:
        return "", [], None
    said = [message for message in live.messages if _words_of(message)]
    people = [
        text_of_message(m)
        for m in said[-CONTEXT_MESSAGES:]
        if asks(m) and not is_withheld(m)
    ]
    there = "What was last said in this session, which is yours:"
    return "\n".join([there, *lines]), people, live


def prompt_of(turn: TeamTurn) -> str:
    """
    Build what the agent reads for a turn, from what the turn carries alone.

    Parameters
    ----------
    turn : TeamTurn
        The turn.

    Returns
    -------
    str
        The turn's facts, the context fenced as data when there is one, and
        the message last, every credential withheld from the context.
    """
    return "\n\n".join(
        part for part in (_head(turn), _context(turn.context), turn.text) if part
    )


def _context(context: str) -> str:
    """Fence what was said before, every credential withheld; ``""`` for nothing."""
    from ..guardrails.credentials import redact

    if not context:
        return ""
    said = redact(context)
    for fence in _FENCES:
        # What was said before can close neither its own fence nor the message's.
        said = said.replace(fence, fence.replace("<", "‹").replace(">", "›"))
    return f"<context>\n{said}\n</context>"


# --- the turn's stream -------------------------------------------------------------------------


async def _events(streamed: Any) -> AsyncIterator[Dict[str, Any]]:
    """
    Read the AG-UI events of a turn's stream.

    Parameters
    ----------
    streamed : StreamingResponse
        The turn's stream.

    Yields
    ------
    dict
        Each event as it comes.
    """
    buffer = ""
    iterator = streamed.body_iterator
    try:
        async for chunk in iterator:
            buffer += chunk.decode() if isinstance(chunk, bytes) else str(chunk)
            while "\n\n" in buffer:
                block, buffer = buffer.split("\n\n", 1)
                data = "".join(
                    line[5:].strip()
                    for line in block.splitlines()
                    if line.startswith("data:")
                )
                if not data:
                    continue
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    yield event
    finally:
        closing = getattr(iterator, "aclose", None)
        if closing is not None:
            await closing()


class _Read:
    """What a turn's events said: its session, whether it ran already, why it failed."""

    def __init__(self) -> None:
        self.address = ""
        self.turn = ""
        self.replayed = False
        self.failed = ""
        self.texts: Dict[str, List[str]] = {}

    def read(self, event: Dict[str, Any]) -> None:
        """
        Read one event.

        Parameters
        ----------
        event : dict
            An AG-UI event.
        """
        from ..agents.external_turns import TURN_EVENT

        kind = event.get("type")
        if kind == "CUSTOM":
            value = event.get("value") or {}
            if event.get("name") == "agent.session":
                self.address = str(value.get("address") or self.address)
            elif event.get("name") == TURN_EVENT:
                self.turn = str(value.get("turn") or self.turn)
                self.replayed = bool(value.get("replayed"))
        elif kind == "TEXT_MESSAGE_CONTENT":
            self.texts.setdefault(str(event.get("messageId") or ""), []).append(
                str(event.get("delta") or "")
            )
        elif kind == "RUN_ERROR":
            self.failed = str(event.get("message") or "its run failed")

    @property
    def started(self) -> bool:
        """Whether the stream said its session and its turn."""
        return bool(self.address and self.turn)

    @property
    def answer(self) -> str:
        """What the stream's text messages said, in order."""
        said = ("".join(parts).strip() for parts in self.texts.values())
        return "\n\n".join(text for text in said if text)


# --- what a turn did ---------------------------------------------------------------------------


def _done(live: Any, mark: int, request_id: str) -> Tuple[List[Dict[str, str]], bool]:
    """
    Read what a turn did from its session's messages, in memory.

    Parameters
    ----------
    live : LiveSession
        The session the turn ran in.
    mark : int
        How many messages it held before the turn.
    request_id : str
        The request the turn answers.

    Returns
    -------
    tuple
        One line per tool the agent called (``{tool, outcome}``, the answer's
        own tool left out, `MAX_TOOL_LINES` at most), and whether the agent
        answered the request itself with ``team_reply``.
    """
    from pydantic_ai.messages import RetryPromptPart, ToolCallPart, ToolReturnPart

    called: Dict[str, Tuple[str, Any]] = {}
    ended: Dict[str, str] = {}
    for message in list(live.messages)[mark:]:
        for part in getattr(message, "parts", ()):
            if isinstance(part, ToolCallPart):
                called[part.tool_call_id] = (part.tool_name, part)
            elif isinstance(part, ToolReturnPart):
                ended[part.tool_call_id] = (
                    "done" if part.outcome == "success" else "failed"
                )
            elif isinstance(part, RetryPromptPart) and part.tool_name:
                ended[part.tool_call_id] = "failed"
    lines: List[Dict[str, str]] = []
    answered = False
    for call_id, (name, part) in called.items():
        outcome = ended.get(call_id, "failed")
        if name.endswith("team_reply"):
            try:
                said = part.args_as_dict()
            except Exception:  # noqa: BLE001 - arguments that are no object
                said = {}
            if (
                outcome == "done"
                and str(said.get("request_id") or "") == request_id
                and not said.get("progress")
            ):
                answered = True
            continue
        tool = _TOOL.sub("_", name)[:128]
        if tool and len(lines) < MAX_TOOL_LINES:
            lines.append({"tool": tool, "outcome": outcome})
    return lines, answered


def _said(live: Any, mark: int) -> str:
    """
    Read what the agent said in a turn from its session's messages.

    Parameters
    ----------
    live : LiveSession
        The session.
    mark : int
        How many messages it held before the turn.

    Returns
    -------
    str
        Its words, in order.
    """
    from pydantic_ai.messages import ModelResponse

    from ..agents.sessions import _words_of

    said = (
        _words_of(message).strip()
        for message in list(live.messages)[mark:]
        if isinstance(message, ModelResponse)
    )
    return "\n\n".join(words for words in said if words)


async def _call(tool: str, *, again: bool = False, **arguments: Any) -> bool:
    """
    Call one team tool as this runtime's agent; never raised.

    Parameters
    ----------
    tool : str
        The tool.
    again : bool
        Whether it may be sent once more on a new session.
    **arguments
        Its arguments.

    Returns
    -------
    bool
        Whether the server took it. What it refused, or that it was not
        reached, is logged with the tool and the request, never the text.
    """
    client = _client()
    if client is None:
        logger.error("%s was not sent: this runtime's agent has no sign-in.", tool)
        return False
    try:
        await client.call(tool, again=again, **arguments)
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - said, the turn is over either way
        from ..guardrails.credentials import redact

        logger.warning(
            "%s for request %s in %s was not taken: %s",
            tool,
            arguments.get("request_id", ""),
            arguments.get("session", ""),
            redact(str(error))[:300],
        )
        return False
    return True


async def _answered(
    turn: TeamTurn, events: AsyncIterator[Dict[str, Any]], read: _Read, waits_for: str
) -> None:
    """
    Run a turn to its end and post its answer; never raised.

    Parameters
    ----------
    turn : TeamTurn
        The turn.
    events : AsyncIterator
        What is left of its stream.
    read : _Read
        What its stream said so far.
    waits_for : str
        Who has to answer when the turn stops on a person: the person it
        runs for.
    """
    from ..agents.sessions import session_of
    from ..guardrails.credentials import redact

    uid = read.address.partition(":")[2]
    live = session_of(uid)
    whole = turn.mode == "session"
    # A session opened for this turn held nothing before it.
    mark = len(list(live.messages)) if (live is not None and turn.context_id) else 0
    try:
        async for event in events:
            read.read(event)
        live = live or session_of(uid)
        blocked = False
        waited = 0.0
        while live is not None and getattr(live, "turn", "idle") != "idle":
            if live.turn == "waiting" and not blocked:
                blocked = True
                await _call(
                    "team_status",
                    session=turn.session,
                    status="blocked",
                    request_id=turn.request_id,
                    waits_for=waits_for,
                )
            if waited >= WAITING_MOST_S or session_of(uid) is None:
                return
            await asyncio.sleep(WAITING_LOOK_S)
            waited += WAITING_LOOK_S
        if blocked:
            await _call(
                "team_status",
                session=turn.session,
                status="working",
                request_id=turn.request_id,
            )
        lines: List[Dict[str, str]] = []
        itself = False
        said = read.answer
        if live is not None:
            lines, itself = _done(live, mark, turn.request_id)
            said = _said(live, mark) or said
        if itself:
            return
        if read.failed and not said:
            said = FAILED.format(why=redact(read.failed)[:300])
        await _call(
            "team_reply",
            again=True,
            session=turn.session,
            request_id=turn.request_id,
            text=(said or NOTHING)[:MAX_ANSWER],
            tools=lines if whole else [],
            progress=False,
        )
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - the route answered already
        logger.warning(
            "The turn for request %s in %s ended with no answer: %s",
            turn.request_id,
            turn.session,
            redact(str(error))[:300],
        )
    finally:
        if whole and live is not None:
            # Session mode: nothing of the session is kept on this runtime.
            try:
                await live.end()
            except Exception as error:  # noqa: BLE001 - said, nothing to answer
                logger.warning(
                    "The session of a session-mode turn was not ended: %s", error
                )


# --- the route ---------------------------------------------------------------------------------


async def take(agent_uid: str, request: Any, turn: TeamTurn) -> Dict[str, Any]:
    """
    Take one turn the platform tells this runtime, and answer at once.

    Parameters
    ----------
    agent_uid : str
        The agent the turn is for.
    request : Request
        The request. Its one credential is the mention token.
    turn : TeamTurn
        The turn.

    Returns
    -------
    dict
        ``{"started": True, "session": <the agent's session>}``; ``started``
        false for a turn that ran, or runs, already, its session ``""`` when
        it is held no more.

    Raises
    ------
    HTTPException
        In one sentence, before anything runs: the token's refusals, 422 for
        a turn that is not what the token says or carries what its mode does
        not take, 503 on a runtime with no sign-in, and the session API's own
        refusals.
    """
    from agent_teams.mentions.contract import RELAYED
    from agent_teams.mentions.tokens import TokenRefused
    from fastapi import HTTPException

    from ..agents.callers import Caller
    from ..agents.external_turns import held
    from ..agents.sessions import SessionRefused, session_app, session_of
    from ..guardrails.new_input import copied_here, written_by_platform
    from ..mcp.datalayer_gateway import in_team_turn
    from ..routes.agentspecs import (
        SessionMessageRequest,
        StartSessionRequest,
        _agent_of,
        _mention_key,
        _refused,
        continue_mentioned,
        open_mentioned,
    )

    mention = await _presented(agent_uid, request)
    if not signs(mention, turn):
        # Every field of the turn is the one that was signed, or nothing runs.
        raise HTTPException(status_code=401, detail=OTHER_TURN)
    whole = turn.mode == "session"
    if turn.context and not whole:
        raise HTTPException(status_code=422, detail=CONTEXT_IN_TEAM_MODE)
    if turn.context_id and whole:
        raise HTTPException(status_code=422, detail=CONTEXT_ID_IN_SESSION_MODE)
    context_id = turn.context_id
    if context_id and not _ULID.fullmatch(context_id):
        raise HTTPException(
            status_code=422,
            detail=f"context_id {context_id!r} is no session of this agent.",
        )
    if _client() is None:
        # A turn that could not be answered is not started.
        raise HTTPException(status_code=503, detail=_no_key())
    agent_id, _ = _agent_of(agent_uid)
    seen = _seen()
    try:
        twice = seen.seen(mention.jti)
    except TokenRefused as busy:
        raise HTTPException(status_code=429, detail=str(busy)) from None
    poster = Caller(
        kind="person",
        uid=mention.poster.uid,
        name=mention.poster.name,
        handle=mention.poster.handle,
    )

    def taken() -> Dict[str, Any]:
        """Say the turn this token names was taken already, and where it runs."""
        known = held(_mention_key(poster, mention.jti))
        live = session_of(known.session_uid) if known is not None else None
        return {"started": False, "session": live.address if live else ""}

    if twice:
        return taken()
    runs_on = {"kind": RELAYED, "address": mention.session}
    there: str = ""
    people: List[str] = []
    their: Any = None
    if not whole:
        there, people, their = _said_there(agent_id, turn)
    text = prompt_of(turn.model_copy(update={"context": there}) if there else turn)
    # No person wrote the turn's facts. What is copied from the agent's own
    # session is its answers, and what people and other agents wrote, each
    # checked once: one kept for other agents alone was read by no check yet.
    # In session mode the context is what the agent has not read: it is
    # checked with the message.
    written_by_platform(_head(turn), _context(there))
    if their is not None:
        copied_here(people, their.leave_out)
    # The team tools are the agent's for this turn, whatever it selected.
    in_team_turn(True)
    try:
        streamed = None
        if context_id:
            streamed = await continue_mentioned(
                agent_uid,
                context_id,
                SessionMessageRequest(text=text, external_event_id=mention.jti),
                poster=poster,
                runs_on=runs_on,
            )
        if streamed is None:
            context_id = ""
            try:
                _, instance = session_app(agent_id)
            except SessionRefused as refused:
                raise _refused(refused) from None
            streamed = await open_mentioned(
                agent_uid,
                StartSessionRequest(
                    deployment_uid=str(instance.get("deployment_uid") or ""),
                    opener=text,
                    name=f"{'A turn' if whole else 'Member'} in {mention.session}",
                    external_event_id=mention.jti,
                ),
                request,
                poster=poster,
                runs_on=runs_on,
            )
    except HTTPException:
        if held(_mention_key(poster, mention.jti)) is not None:
            # Told again with another prompt or session to continue: it is the
            # turn that was taken, never a refusal of it.
            return taken()
        # Nothing ran: the turn may be told again.
        seen.forget(mention.jti)
        raise
    # The head of the stream says the session and the turn: read here, so that
    # the platform is answered the session to continue before the turn runs.
    read = _Read()
    events = _events(streamed)
    async for event in events:
        read.read(event)
        if read.started:
            break
    if read.replayed:
        await events.aclose()
        return {"started": False, "session": read.address}
    carried = turn.model_copy(update={"context_id": context_id})
    task = asyncio.get_running_loop().create_task(
        _answered(carried, events, read, poster.name or "a person")
    )
    _TURNS.add(task)
    task.add_done_callback(_TURNS.discard)
    return {"started": True, "session": read.address}
