# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A team seat's work happens inside an agent session.

On the platform a seat is a child execution worked by this runtime's A2A
worker — an agent made from the seat's registration, a harness behind the
Shield or a model with a prompt. Its task is **a turn of a
session**: at the seat's first task the worker opens an agent session of the
team's agent (``agent_runtimes.orchestration.teams.team_app``) with
``runs_on: {kind: team_run, execution_id, seat}`` and answers its uid to the
control plane in the task result's metadata; the control plane carries the
uid on the seat's next task, which the worker resumes — the session held
here, or held again from the agent's store — and the run's end ends it. The
seat's conversation is thereby a session's like any other, and a swap, a
fork, an export act on it unchanged.

What is refused, in a sentence: a session handed for another run than the
one the task names; a seat of a team the catalogue does not have; a handed
session nobody can find.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..context.delegation import (
    execution_of,
    run_execution,
    seat_of,
    session_meta,
    session_of_meta,
)

logger = logging.getLogger(__name__)


class SeatRefused(RuntimeError):
    """What stops a seat's task from running in a session, in a sentence."""


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(part.get("text") or "") for part in content if isinstance(part, Mapping)
        )
    return str(content or "")


def history_of(messages: List[Any]) -> List[Dict[str, Any]]:
    """The session's messages (Pydantic AI's) as an adapter's conversation
    history: ``{role, content, agent?}``, its words only.
    """
    from ..agents.sessions import _id_of, _spoken_turns
    from ..guardrails.common import STOPPED_KEY

    agents = {
        _id_of(message): str(
            (getattr(message, "metadata", None) or {}).get("agent") or ""
        )
        for message in messages
    }
    history: List[Dict[str, Any]] = []
    for message, turn in zip(
        [m for m in messages if _spoken_turns([m])], _spoken_turns(messages)
    ):
        item: Dict[str, Any] = dict(turn)
        stopped = (getattr(message, "metadata", None) or {}).get(STOPPED_KEY)
        if stopped:
            item[STOPPED_KEY] = stopped
        agent = agents.get(_id_of(message), "")
        if agent:
            item["agent"] = agent
        history.append(item)
    return history


async def _drained(stream: Any) -> None:
    async for _ in stream:
        pass


async def _resumed(live: Any) -> None:
    """A seat's session opened again on this worker: the record's and the hooks' part of
    ``LiveSession.resume`` — a ``session`` entry with ``state: open`` and ``runs_on``
    rewritten — without its replay on a socket a seat does not have.
    """
    from ..agents.sessions import run_hooks

    held = not live.resumed
    live.state = "open"
    live.turn = "idle"
    await run_hooks("resume", live, {"held": held, "runs_on": live.runs_on})
    live.recorder.forget_started(live.uid)
    live.recorder.start(live.uid, resumed=True, facts=live.facts())
    await live.recorder.flush(live.uid)
    await live._sync()


@dataclass
class SeatRun:
    """One task of a seat, as a turn of its session."""

    live: Any
    team_id: str
    seat: str
    #: The team run: the root execution.
    execution_id: str
    asked: str
    #: Whether the session was opened by this task (its first) or resumed.
    opened: bool
    _calls: Dict[str, Dict[str, Any]] = field(default_factory=dict, init=False)

    @property
    def uid(self) -> str:
        return str(self.live.uid)

    def history(self) -> List[Dict[str, Any]]:
        """The conversation before this turn, for the adapter."""
        return history_of(list(self.live.messages)[:-1])

    def tool_called(self, called: Mapping[str, Any]) -> None:
        self._calls[str(called.get("id") or "")] = dict(called)

    def tool_answered(self, answered: Mapping[str, Any]) -> None:
        """A tool row in the record: the call and its result, as the audit keeps one."""
        from ..agents.record import _short

        called = self._calls.pop(str(answered.get("id") or ""), {})
        name = str(called.get("name") or answered.get("name") or "")
        if not name:
            return
        self.live.recorder.add(
            "tool_call",
            f"{name} called",
            {
                "tool": name,
                "arguments": _short(called.get("arguments")),
                "result": _short(
                    answered.get("result") or answered.get("error") or "", 300
                ),
                **({"error": True} if answered.get("error") else {}),
            },
        )

    async def answered(self, text: str) -> Dict[str, Any]:
        """The turn is over: its answer kept, the record sent. What the task result says of the session."""
        from ..agents.record import _short
        from ..agents.sessions import _new_id

        if text:
            self.live._said_by_agent(_new_id(), text)
        recorder = self.live.recorder
        recorder.turned(self.asked, text)
        recorder.ended("answered", _short(text, 300), {"length": len(text)})
        await recorder.flush(self.uid)
        self.live.turn = "idle"
        await self.live._sync()
        return self.meta()

    async def failed(
        self,
        reason: str,
        *,
        done: Sequence[str] = (),
        withheld: bool = False,
        texts: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """The turn stopped: said in the session and on the record, sent.

        ``done`` is what it said and did before, for its next task to read;
        ``withheld``, that a check stopped what was asked, which is then left
        out of the conversation, as is each earlier message it stopped
        (``texts``).
        """
        from ..agents.record import _short
        from ..agents.sessions import _new_id
        from ..guardrails.common import STOPPED_KEY, WITHHELD
        from ..sessions.stopped import FAILED, withhold

        # What it was asked is never left with no answer.
        withhold(self.live.history.messages, texts)
        if withheld:
            self.live._withhold_asked()
        for words in (*done, reason):
            self.live._said_by_agent(_new_id(), words)
        self.live.history.messages[-1].metadata[STOPPED_KEY] = FAILED
        recorder = self.live.recorder
        # The task's turn is kept though it stopped: a seat session whose
        # only turn was refused is still a session of one turn.
        recorder.turned(WITHHELD if withheld else self.asked, f"Stopped: {reason}")
        recorder.ended(
            "stopped", f"Stopped: {_short(reason, 300)}", {"error": _short(reason, 300)}
        )
        await recorder.flush(self.uid)
        self.live.turn = "idle"
        await self.live._sync()
        return self.meta()

    def meta(self) -> Dict[str, Any]:
        return session_meta(self.uid, self.seat, self.execution_id)


def _caller_of(credential: Optional[str]) -> Any:
    """Who the seat's session is opened as: the person — or the principal — the
    execution's token names, else the machine itself.

    The token is the execution's own: the control plane exchanged it for the
    run and the route that carried the task authenticated the request
    it came on; the worker already acts with it. Its claims say whose name the
    session is in; the platform is not asked a second time (a pool pod's
    worker has no IAM to ask in every setting).
    """
    from ..agents.callers import (
        LOCAL,
        Caller,
        _unverified_claims,
        person_handle,
        person_name,
    )

    if not credential:
        return LOCAL
    claims = _unverified_claims(credential)
    subject = str(claims.get("sub") or claims.get("uid") or "")
    if not subject:
        raise SeatRefused(
            "The execution's token names nobody to open the seat's session as."
        )
    agent = str(claims.get("agent_uid") or "")
    if agent and agent == subject:
        return Caller(
            kind="principal",
            uid=agent,
            agentspec_uid=str(claims.get("agentspec_uid") or ""),
        )
    return Caller(
        kind="person",
        uid=subject,
        name=person_name(claims),
        handle=person_handle(claims),
    )


async def seat_run(
    agent: Any,
    agent_id: Optional[str],
    meta: Any,
    credential: Optional[str],
    prompt: str,
) -> Optional[SeatRun]:
    """
    The seat's session for a task, opened or resumed, with the task as its next turn.

    Parameters
    ----------
    agent : Any
        The adapter the worker runs: its ``spec_id`` names what the session is bound to.
    agent_id : str | None
        The id the agent is served under here.
    meta : Any
        The task message's metadata: the execution, the seat and the session the delegation names.
    credential : str | None
        The execution's token, which the session is opened with.
    prompt : str
        The task, which becomes the turn.

    Returns
    -------
    SeatRun | None
        The turn, or ``None`` when the task is nobody's seat (no session then).

    Raises
    ------
    SeatRefused
        A seat of a team the catalogue lacks; a session handed for another
        run; a handed session that cannot be found or resumed.
    """
    seat = seat_of(meta)
    if seat is None:
        return None
    execution = run_execution() or {}
    root = str(execution.get("rootExecutionId") or execution_of(meta) or "")
    if not root:
        return None
    from ..agents.loading import load_agent
    from ..agents.sessions import (
        SessionRefused,
        held_from_store,
        new_session,
        session_of,
    )
    from ..specs.teams import get_team_spec
    from .teams import seat_instance, seat_runs_on, team_app

    team = get_team_spec(seat["team"])
    if team is None:
        raise SeatRefused(
            f"The task names seat {seat['seat']!r} of team {seat['team']!r}, which the catalogue does not have."
        )
    if seat["seat"] != "supervisor" and all(
        one.id != seat["seat"] for one in team.agents
    ):
        raise SeatRefused(f"Team {team.id} has no seat {seat['seat']!r}.")
    app = load_agent(team_app(team))
    instance = seat_instance(team)
    runs_on = seat_runs_on(root, seat["seat"])
    uid = session_of_meta(meta) or ""
    bound = str(getattr(agent, "spec_id", "") or "")
    caller = _caller_of(credential)
    acts_as = {"kind": str(caller.kind), "uid": str(caller.uid or "")}
    opened = False
    try:
        live = session_of(uid) if uid else None
        if live is not None:
            theirs = str((live.runs_on or {}).get("execution_id") or "")
            if (live.runs_on or {}).get("kind") != "team_run" or theirs != root:
                raise SeatRefused(
                    f"Session {uid} is not this run's: it runs "
                    + (f"on team run {theirs}" if theirs else "elsewhere")
                    + f", and the task names run {root}."
                )
            if live.state == "paused":
                await _resumed(live)
        elif uid:
            live = await held_from_store(
                agent_id=agent_id or bound or "seat",
                app=app,
                instance=instance,
                opened_by=caller,
                acts_as=acts_as,
                uid=uid,
                runs_on=runs_on,
            )
            if bound:
                live.bound_agent = bound
            await _resumed(live)
        else:
            live = await new_session(
                agent_id=agent_id or bound or "seat",
                app=app,
                instance=instance,
                opened_by=caller,
                acts_as=acts_as,
                runs_on=runs_on,
            )
            if bound:
                live.bound_agent = bound
            await _drained(live.open(head=""))
            opened = True
    except SessionRefused as refused:
        raise SeatRefused(refused.reason) from None
    live.turn = "running"
    live._said_by_person(prompt)
    live.recorder.start(live.uid, facts=live.facts())
    live.recorder.ran(live.uid)
    return SeatRun(
        live=live,
        team_id=team.id,
        seat=seat["seat"],
        execution_id=root,
        asked=prompt,
        opened=opened,
    )


__all__ = ["SeatRefused", "SeatRun", "history_of", "seat_run"]
