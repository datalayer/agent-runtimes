# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A call the Datalayer MCP gateway holds for a person's approval, read and resumed.

The gateway decides each call for the person who asked: a call its rules
``ask`` about is held until a person who may settles it — an owner of the
organization, or a person the rules name; never the person who asked. It
answers the held call with a task (``{"task": {"taskId", "status":
"working", …}, "resultType": "task"}``) to an agent of the platform and to a
client that says it reads tasks, and any other with a tool's error that says
what waits and where, its facts under :data:`HELD_META_KEY` (:func:`held_of`
reads both).

Three things make that a pause, not a failure:

- **One session per conversation.** Every request of a gateway toolset says
  the conversation it belongs to (:data:`SESSION_HEADER`): the gateway keeps
  its holds under that session and the person, so the same call made again
  in the same conversation finds its hold, settled or not.
- **The held answer read as one.** :class:`HeldAnswers` turns the task the
  gateway answers a ``tools/call`` with into a tool's result that says the
  call is held and who settles it (:func:`held_sentence`), marked
  :data:`HELD_META_KEY`; the toolset (`displays.DisplayMCPToolset`) gives the
  model that sentence and the turn ends as any other.
- **Resumed at the next turn.** The held call — its server, tool, exact
  arguments and task — is remembered for the person and the conversation
  (:func:`remember`). At the start of the next turn of that conversation
  (:func:`resume`), each is read once at ai-agents with the asker's own
  token: approved, the identical call is made once more, in the same
  session, and the gateway runs it (its own claim of the hold is what keeps
  it from running twice); declined, the model is told; still waiting, it is
  told that too and the call stays remembered. What happened is told to the
  model in that turn's instructions (:func:`held_calls_instruction`).

Remembered in this process's memory only: a runtime restarted forgets the
calls it held, which then wait at the gateway until they expire or are
asked again.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

import httpx

logger = logging.getLogger(__name__)

__all__ = [
    "HELD_META_KEY",
    "HeldAnswers",
    "HeldCall",
    "SESSION_HEADER",
    "forget_held",
    "held_of",
    "held_calls_instruction",
    "held_sentence",
    "remember",
    "remembered",
    "resume",
    "use_status",
    "use_whose",
]

#: The header the gateway keeps a conversation's holds under (`aarm_gateway.session_key`).
SESSION_HEADER = "X-Datalayer-Agent-Session"

#: Where a tool's result says the gateway holds the call: its task's id.
HELD_META_KEY = "io.datalayer/held"

#: A hold's state, as :func:`resume` reads it.
APPROVED, DECLINED, PENDING, ACTED = "approved", "declined", "pending", "acted"


#: Whose a held call is to settle: the person's who asked (a step-up of their
#: own: a tool that changed since they approved it, or their own rule), or an
#: organization's owners (its rules, or a team's, hold a member's call).
OWN, ORGANIZATION = "own", "organization"

_NOT_AGAIN = (
    "Say so plainly and do not call it again: how it was settled is told "
    "at the next turn of this conversation."
)


def held_sentence(tool: str, whose: str = "") -> str:
    """
    Say what the model is told of a call the gateway holds, by whose it is to settle.

    Parameters
    ----------
    tool : str
        The tool, as the model called it.
    whose : str
        :data:`OWN` when the person who asked approves it themselves,
        :data:`ORGANIZATION` when an organization's owners do, ``""`` when it
        could not be read: then nobody is named who may not be the one.

    Returns
    -------
    str
        The tool's result, as the model reads it.
    """
    head = f"'{tool}' was not run: Datalayer holds it for an approval, and nothing was changed yet. "
    if whose == OWN:
        who = (
            "It is the person's own to approve: the tool changed since they "
            "approved it, or their own rules ask first. They approve it where "
            "they are asked: in the terminal chat (`/approve`), with `agent "
            "approvals approve`, or in Approvals on datalayer.ai. "
        )
    elif whose == ORGANIZATION:
        who = (
            "The organization's rules hold it: an owner of the organization "
            "settles it, and the person who asked cannot approve it themselves. "
        )
    else:
        who = (
            "Whoever its rules name settles it: the person who asked when the "
            "tool changed or their own rules ask first, an owner of the "
            "organization when its rules hold it. "
        )
    return head + who + _NOT_AGAIN


async def _whose_at_ai_agents(bearer: str, task_id: str) -> str:
    """Read whose a held call is to settle, as ai-agents lists it for the person who asked."""
    from agent_runtimes.commands.tool_approvals import (
        LEVEL_ASKED,
        LEVEL_PERSONAL,
        ApprovalsClient,
        _resolve_base_url,
    )

    def read() -> str:
        client = ApprovalsClient(_resolve_base_url(None), bearer)
        for level, whose in ((LEVEL_ASKED, ORGANIZATION), (LEVEL_PERSONAL, OWN)):
            if any(
                str(hold.get("taskId") or "") == task_id
                for hold in client.holds(level=level, status="pending", limit=200)
            ):
                return whose
        return ""

    return await asyncio.to_thread(read)


#: How it is read whose a held call is; replaced by a test.
_whose: Dict[str, Callable[[str, str], Awaitable[str]]] = {"of": _whose_at_ai_agents}


def use_whose(reader: Optional[Callable[[str, str], Awaitable[str]]]) -> None:
    """Say who answers whose a held call is: ai-agents, or a test; ``None`` for ai-agents."""
    _whose["of"] = reader or _whose_at_ai_agents


def _task_of(result: Any) -> str:
    """The task id of a ``tools/call`` answered with a task, or ``""``."""
    if not isinstance(result, dict) or result.get("resultType") != "task":
        return ""
    task = result.get("task")
    return str(task.get("taskId") or "") if isinstance(task, dict) else ""


def held_of(result: Any) -> Optional[Dict[str, Any]]:
    """
    Say what a ``tools/call`` was answered when the gateway holds it.

    Parameters
    ----------
    result : Any
        The result, as it was on the wire.

    Returns
    -------
    dict or None
        What the gateway says of the hold: ``taskId``, and for a client that
        reads no task ``approval_id``, ``approval_url``, ``expires_at`` and
        ``text``, its sentence. ``None`` for any other answer, a call that
        runs as a task included: that one has no ``task`` beside its
        ``resultType``.
    """
    if not isinstance(result, dict):
        return None
    if result.get("resultType") == "task":
        return {"taskId": _task_of(result)} if "task" in result else None
    facts = (result.get("_meta") or {}).get(HELD_META_KEY)
    if not result.get("isError") or not isinstance(facts, dict):
        return None
    said = [
        str(part.get("text") or "")
        for part in result.get("content") or []
        if isinstance(part, dict) and part.get("type") == "text"
    ]
    return {**facts, "text": "\n".join(said)}


class HeldAnswers(httpx.AsyncBaseTransport):
    """A gateway toolset's transport: a ``tools/call`` answered with a task becomes a held result.

    Only a JSON answer is read, as the gateway sends a hold; every other
    answer passes as it came. The result is marked an error at the protocol
    level, so that no output schema is asked of it, and the toolset reads its
    mark (:data:`HELD_META_KEY`) before anything raises.
    """

    def __init__(self, inner: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        if request.method != "POST" or not response.headers.get(
            "content-type", ""
        ).startswith("application/json"):
            return response
        try:
            asked = json.loads(request.content or b"null")
        except ValueError:
            return response
        if not isinstance(asked, dict) or asked.get("method") != "tools/call":
            return response
        body = await response.aread()
        try:
            answer = json.loads(body or b"null")
        except ValueError:
            answer = None
        task = _task_of(answer.get("result")) if isinstance(answer, dict) else ""
        if not task:
            return httpx.Response(
                response.status_code,
                headers=response.headers,
                content=body,
                request=request,
                extensions=response.extensions,
            )
        tool = str((asked.get("params") or {}).get("name") or "")
        bearer = request.headers.get("authorization", "")
        bearer = bearer[7:].strip() if bearer.lower().startswith("bearer ") else ""
        whose = ""
        if bearer:
            try:
                whose = await _whose["of"](bearer, task)
            except Exception as error:  # noqa: BLE001 - said without naming who
                logger.warning("Whose a held call is could not be read: %s", error)
        answer["result"] = {
            "content": [{"type": "text", "text": held_sentence(tool, whose)}],
            "isError": True,
            "_meta": {HELD_META_KEY: {"taskId": task}},
            # Required since 2026-07-28, and unread before.
            "resultType": "complete",
        }
        headers = {
            key: value
            for key, value in response.headers.items()
            if key.lower() not in ("content-length", "content-encoding")
        }
        return httpx.Response(
            response.status_code,
            headers=headers,
            content=json.dumps(answer).encode(),
            request=request,
        )

    async def aclose(self) -> None:
        await self._inner.aclose()


@dataclass(frozen=True)
class HeldCall:
    """A call the gateway holds: where, what, and its task."""

    server: str
    tool: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    task_id: str = ""


#: (asker, conversation) -> task id -> the call. Process memory only.
_HELD: Dict[tuple[str, str], Dict[str, HeldCall]] = {}

#: What this turn's model is told of the calls held before it.
_TOLD: ContextVar[str] = ContextVar("held_calls_told", default="")


def _asker(bearer: str) -> str:
    """Whose a token is, unverified, as a key: its subject's digest."""
    from agent_runtimes.agents.acting import _claims_of

    try:
        subject = str(_claims_of(bearer).get("sub") or "")
    except ValueError:
        return ""
    return hashlib.sha256(subject.encode()).hexdigest() if subject else ""


def remember(bearer: str, conversation: str, call: HeldCall) -> None:
    """Remember a held call for the person a token names, in a conversation."""
    asker = _asker(bearer)
    if not asker or not conversation or not call.task_id:
        return
    _HELD.setdefault((asker, conversation), {})[call.task_id] = call


def remembered(bearer: str, conversation: str) -> List[HeldCall]:
    """The calls held for a person in a conversation."""
    return list(_HELD.get((_asker(bearer), conversation), {}).values())


def forget_held() -> None:
    """Forget every held call: a test, or a runtime told to."""
    _HELD.clear()


async def _ask_ai_agents(bearer: str, task_ids: Sequence[str]) -> Dict[str, str]:
    """Each task's hold as ai-agents lists them for this person.

    Their calls an organization holds for its owners (``asked``), and the
    holds that are their own (``personal``): a step-up they answer themselves
    (a tool whose definition changed). The gateway reads the answer to one of
    those off its approval when the call is made again, so its hold still
    reads pending once answered: what the person answered is read off the
    tool approval that asked it, by its task.
    """
    from agent_runtimes.commands.tool_approvals import (
        LEVEL_ASKED,
        LEVEL_PERSONAL,
        ApprovalsClient,
        ApprovalsError,
        _resolve_base_url,
    )

    def read() -> tuple[List[Dict[str, Any]], Dict[str, str]]:
        client = ApprovalsClient(_resolve_base_url(None), bearer)
        own = client.holds(level=LEVEL_PERSONAL, status=None, limit=200)
        holds = [*client.holds(level=LEVEL_ASKED, status=None, limit=200), *own]
        answered: Dict[str, str] = {}
        if any(
            str(hold.get("taskId") or "") in task_ids
            and str(hold.get("status") or "") == "pending"
            for hold in own
        ):
            try:
                answered = {
                    str(record.get("task_id")): str(record.get("status") or "")
                    for record in client.list(status=None, limit=200)
                    if record.get("task_id")
                }
            except ApprovalsError as refused:
                # Not read: the call stays held, and is read again next turn.
                logger.warning("A step-up's approval could not be read: %s", refused)
        return holds, answered

    holds, answered = await asyncio.to_thread(read)
    states: Dict[str, str] = {}
    for item in holds:
        task = str(item.get("taskId") or "")
        if task not in task_ids:
            continue
        status = str(item.get("status") or "")
        outcome = str((item.get("resolution") or {}).get("outcome") or "")
        if status == "pending":
            answer = answered.get(task, "pending")
            if answer in ("approved", "approved_with_changes"):
                states[task] = APPROVED
            elif answer in ("rejected", "expired"):
                states[task] = DECLINED
            else:
                states[task] = PENDING
        elif status in ("claimed", "consumed"):
            # Another call acted on it already: it is not made again.
            states[task] = ACTED
        else:
            states[task] = APPROVED if outcome == "allow" else DECLINED
    return states


#: How the holds are read; replaced by a test.
_status: Dict[str, Callable[[str, Sequence[str]], Awaitable[Dict[str, str]]]] = {
    "of": _ask_ai_agents
}


def use_status(
    reader: Optional[Callable[[str, Sequence[str]], Awaitable[Dict[str, str]]]],
) -> None:
    """Who answers how the holds stand: ai-agents, or a test; ``None`` for ai-agents."""
    _status["of"] = reader or _ask_ai_agents


def _text_of(value: Any) -> str:
    """A tool's result, as the model is told it."""
    return value if isinstance(value, str) else json.dumps(value, default=str)


async def resume(bearer: str, conversation: str, toolsets: Sequence[Any]) -> str:
    """
    Read once each call held for this person in this conversation; make the approved ones once.

    Parameters
    ----------
    bearer : str
        The token of the person asking in this turn.
    conversation : str
        The conversation, as the gateway's session names it.
    toolsets : Sequence[Any]
        This turn's toolsets: an approved call is made with the gateway's
        toolset of its server, as this turn reaches it.

    Returns
    -------
    str
        What the model is told this turn, also kept for
        :func:`held_calls_instruction`; ``""`` when nothing was held.
    """
    _TOLD.set("")
    key = (_asker(bearer), conversation)
    held = _HELD.get(key)
    if not bearer or not conversation or not held:
        return ""
    try:
        states = await _status["of"](bearer, list(held))
    except Exception as error:  # noqa: BLE001 - said; the calls stay remembered
        logger.warning(
            "The held calls of this conversation could not be read: %s", error
        )
        return ""
    told: List[str] = []
    for task_id, state in states.items():
        # Taken before anything is called: a turn that started meanwhile
        # finds it gone, and the call is made once.
        call = held.pop(task_id, None) if state != PENDING else held.get(task_id)
        if call is None:
            continue
        if state == PENDING:
            told.append(
                f"'{call.tool}', asked earlier in this conversation, still waits "
                "for an approval: it has not run."
            )
            continue
        if state == ACTED:
            told.append(
                f"'{call.tool}', asked earlier in this conversation, was already acted "
                "on by another call: it is not made again."
            )
            continue
        if state == DECLINED:
            told.append(
                f"'{call.tool}', asked earlier in this conversation, was declined: "
                "it did not run and nothing was changed."
            )
            continue
        toolset = next(
            (ts for ts in toolsets if str(getattr(ts, "id", "") or "") == call.server),
            None,
        )
        if toolset is None:
            told.append(
                f"'{call.tool}' was approved, and could not be made again in this "
                f"turn: its server {call.server} is not reached in it."
            )
            continue
        try:
            async with toolset:
                value = await toolset.direct_call_tool(call.tool, dict(call.arguments))
        except Exception as error:  # noqa: BLE001 - said to the model, in its words
            told.append(
                f"'{call.tool}' was approved, and when made again it failed: {error}"
            )
            continue
        told.append(
            f"'{call.tool}', asked earlier in this conversation, was approved and "
            f"has now run once, with the same arguments. Its result: {_text_of(value)}"
        )
    if not held:
        _HELD.pop(key, None)
    said = "\n".join(told)
    _TOLD.set(said)
    return said


def held_calls_instruction() -> str:
    """What this turn's model is told of the calls held before it, for an agent's instructions."""
    told = _TOLD.get()
    return (
        "Calls held for an approval earlier in this conversation, as they stand "
        f"now:\n{told}\nTell the person what happened to them."
        if told
        else ""
    )
