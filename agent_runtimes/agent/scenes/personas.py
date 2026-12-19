# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A scene with people, played: each person in their own name, and every held call settled by one.

A scene's ``personas`` are people who talk to the entry or settle what it
holds (agentspecs' ``ScenePerson``). Its beats are played in order, as one
story: each person keeps their own conversation with the entry across the
beats, and the stage asks in their name — with their key. A beat cued by a
person who ``say``s (or is ``simulate``d from a brief, by a `Simulator`)
is a turn of the entry; a call its tool rules ``ask`` about is **held**: a
pause, not a failure. A later beat cued by a person who ``approve``s or
``decline``s settles it — the last call held, or the one whose tool it
names — and the run goes on. A settlement the rules refuse (a person who
is no approver, or who approves their own call) leaves the call held.

Each beat is judged once the scene is over, so that a held call's
settlement is known: the transcript's shape and words as any rehearsal
reads them (`agent_runtimes.agent.scenes.rehearsal`), and the decisions the
rehearsal expects — per person and tool, the last call of that tool made
for them up to the end of the beat: ``allow``, ``ask`` (and by whom it was
approved) or ``deny``. A call still held when the scene ends fails the beat
that made it, with a sentence that says so.

Where the entry plays is a `Desk`:

- `LocalDesk`, on this machine with no network: the entry is a pydantic-ai
  agent whose model calls, for each beat, the tools the beat's moves name —
  the script decides what is asked, the rules decide who may — each person
  named by an unsigned token in their name (``sub``), as the runtime reads
  a request's, and each call decided by agent-shield's tool rules
  (``agent_shield.policy.tool_verdict``) over the scene's ``setting.policy``:
  the organization's layer, the person's team's, their own. A held call is
  pydantic-ai's deferred call, resumed on its settlement;
- `CloudDesk`, on Datalayer: the entry served over A2A, asked with each
  person's key in a conversation of their own (``contextId``); a held call
  is read with the asker's key — the entry's own approval ai-agents keeps
  pending (``GET /api/ai-agents/v1/tool-approvals?agent_id=…``), or a call
  the gateway holds for the organization's owners
  (``GET /api/ai-agents/v1/server/approvals?level=asked``) — and settled
  with the settling person's
  (``POST …/tool-approvals/{id}/approve|reject``, ``POST
  …/server/approvals/{id}/resolve``): ai-agents says whether they may.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol, Sequence

from agent_runtimes.agent.scenes.transcript import (
    ASKED,
    CALLED,
    SAID,
    TranscriptLine,
    line_text,
)

#: What waits on a person, by where it is settled: the entry's own approval
#: (``/tool-approvals``), or a call the gateway holds (``/server/approvals``).
APPROVAL_SOURCE = "approval"
HOLD_SOURCE = "hold"

#: The level a person's key reads the gateway's holds of the calls they asked at.
HOLDS_ASKED_LEVEL = "asked"

#: The level an owner of the organization reads the holds they settle at.
HOLDS_OWNER_LEVEL = "organization"

#: What the person who asked a held call says once it is settled, so that the
#: entry's next turn resumes it.
RESUME_LINE = "It has been settled: go on."

#: The variable a person's key is read from: ``DATALAYER_SCENE_PERSONA_KEY_<ID>``.
PERSONA_KEY_VARIABLE = "DATALAYER_SCENE_PERSONA_KEY_"


def persona_key_variable(person_id: str) -> str:
    """Name the variable a person's key is read from.

    Parameters
    ----------
    person_id : str
        The person's id.

    Returns
    -------
    str
        ``DATALAYER_SCENE_PERSONA_KEY_<ID>``.
    """
    return PERSONA_KEY_VARIABLE + person_id.upper().replace("-", "_")


def persona_keys(
    given: Sequence[str],
    persons: Sequence[str],
    environ: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
    """Read each person's key: ``--persona-key id=KEY``, else their variable.

    Parameters
    ----------
    given : sequence of str
        What ``--persona-key`` said, each ``id=KEY``.
    persons : sequence of str
        The scene's persons, by id.
    environ : Mapping, optional
        The environment; the process's when unsaid.

    Returns
    -------
    dict
        Each person's key, by id.

    Raises
    ------
    ValueError
        An item that is not ``id=KEY``, or names nobody of the scene.
    """
    env = os.environ if environ is None else environ
    keys: Dict[str, str] = {}
    for person in persons:
        value = env.get(persona_key_variable(person), "").strip()
        if value:
            keys[person] = value
    for item in given:
        if "=" not in item:
            raise ValueError(f"--persona-key takes id=KEY, not {item.split('=')[0]!r}.")
        person, key = item.split("=", 1)
        person = person.strip()
        if person not in persons:
            raise ValueError(
                f"--persona-key names '{person}', who is not a person of the scene: "
                + ", ".join(persons)
                + "."
            )
        keys[person] = key.strip()
    return keys


def unsigned_token(subject: str) -> str:
    """Make a token in a person's name, unsigned: what this machine's stage reads is its ``sub``.

    Parameters
    ----------
    subject : str
        The person's id.

    Returns
    -------
    str
        The token.
    """
    body = json.dumps({"sub": subject}).encode()
    return "h." + base64.urlsafe_b64encode(body).decode().rstrip("=") + ".s"


def subject_of(token: str) -> str:
    """Read whose name a token is in: its ``sub``.

    Parameters
    ----------
    token : str
        A token, as `unsigned_token` makes one.

    Returns
    -------
    str
        Its subject; empty when it names none.
    """
    try:
        body = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (IndexError, ValueError):
        return ""
    return str(claims.get("sub") or "") if isinstance(claims, dict) else ""


# --- what happened --------------------------------------------------------------------


@dataclass
class Call:
    """A call of a tool the entry made for a person, and what the rules made of it."""

    id: str
    person: str
    """The person it was made for, by id."""
    tool: str
    decision: str
    """``allow``, ``ask`` or ``deny``."""
    beat: str = ""
    """The beat it was made in."""
    reason: str = ""
    """What the rules said, in words."""
    ran: bool = False
    settled: str = ""
    """``approved`` or ``declined``, once a held call is settled."""
    settled_by: str = ""
    """Who settled it, by id."""
    server: str = ""
    """The system it went to, by id, when known."""


@dataclass
class Hold:
    """A call the entry holds for a person's approval, and what resumes it."""

    call: Call
    handle: Any = None
    """What the desk resumes it with."""


@dataclass
class DeskAnswer:
    """What the entry answered a person, the calls it made, and those it holds."""

    text: str
    calls: List[Call] = field(default_factory=list)
    held: List[Hold] = field(default_factory=list)


@dataclass
class Settlement:
    """A held call settled: refused with why, or the entry's answer once it went on."""

    refused: str = ""
    answer: Optional[DeskAnswer] = None


class DeskRefused(RuntimeError):
    """The entry could not play a turn: why, in a sentence."""


class Desk(Protocol):
    """Where the entry plays: asked in a person's name, and told of a settlement."""

    entry_name: str

    async def say(self, person: Any, text: str, beat: str) -> DeskAnswer:
        """Ask the entry in a person's name."""

    async def settle(
        self, hold: Hold, person: Any, approve: bool, beat: str
    ) -> Settlement:
        """Settle a held call in a person's name."""


class Simulator(Protocol):
    """Who plays a person from a brief: what they say next."""

    async def line(self, person: Any, brief: str, heard: Sequence[str]) -> str:
        """Say the person's next words."""


class BriefSimulator:
    """Play a person by saying their brief as it is written: deterministic, for a test or a dry run."""

    async def line(self, person: Any, brief: str, heard: Sequence[str]) -> str:
        """Say the brief.

        Parameters
        ----------
        person : ScenePerson
            The person.
        brief : str
            What they want.
        heard : sequence of str
            What the entry told them so far.

        Returns
        -------
        str
            The brief, as their words.
        """
        return brief.strip()


class ModelSimulator:
    """Play a person with a model: given who they are, their brief and what they heard, it says their words.

    Parameters
    ----------
    model : Any
        A pydantic-ai model, or its name.
    """

    def __init__(self, model: Any) -> None:
        self.model = model

    async def line(self, person: Any, brief: str, heard: Sequence[str]) -> str:
        """Say the person's next words, as the model plays them.

        Parameters
        ----------
        person : ScenePerson
            The person.
        brief : str
            What they want.
        heard : sequence of str
            What the entry told them so far.

        Returns
        -------
        str
            Their words.
        """
        from pydantic_ai import Agent

        who = f"You are {person.name}" + (f", {person.role}" if person.role else "")
        prompt = (
            f"{who}. {person.brief}".strip()
            + " You talk to an agent at work. Say, in one or two sentences and in your own words, "
            + "what you want now. Say only your words."
        )
        said = "\n".join(f"The agent said: {words}" for words in heard[-3:])
        result = await Agent(self.model, system_prompt=prompt).run(
            f"{said}\nWhat you want: {brief}".strip()
        )
        return str(result.output).strip()


# --- on this machine ------------------------------------------------------------------


@dataclass
class _Turn:
    """Whom a turn of the local entry is for: the token their request carries."""

    token: str


class LocalDesk:
    """The entry on this machine: its calls scripted by the beats, decided by agent-shield's tool rules.

    Parameters
    ----------
    scene : SceneSpec
        The scene, with its ``personas`` and ``setting.policy``.
    keys : Mapping, optional
        Each person's token, by id; an unsigned token in their name when unsaid.
    """

    def __init__(self, scene: Any, keys: Optional[Mapping[str, str]] = None) -> None:
        from pydantic_ai import Agent, DeferredToolRequests, Tool
        from pydantic_ai.models.function import FunctionModel

        self.scene = scene
        self.persons = {person.id: person for person in scene.personas}
        self.keys = {
            person: (keys or {}).get(person) or unsigned_token(person)
            for person in self.persons
        }
        self.policy = scene.setting.policy
        entry = scene.entry_of()
        cast = {member.member: member for member in scene.cast_of()}
        self.entry_name = cast[entry].persona.name or entry if entry in cast else entry
        self.ran: List[str] = []
        """Every tool that ran, in order: what reached the systems."""
        self._calls: Dict[str, Call] = {}
        self._histories: Dict[str, List[Any]] = {}
        self._calling: List[str] = []
        self._beat = ""
        self._servers: Dict[str, str] = {}
        tools: List[str] = []
        for beat in scene.script:
            for move in beat.moves:
                if move.tool and move.tool not in tools:
                    tools.append(move.tool)
                    self._servers[move.tool] = move.asks
        self.agent = Agent(
            FunctionModel(self._model),
            tools=[Tool(self._tool(name), takes_ctx=True, name=name) for name in tools],
            output_type=[str, DeferredToolRequests],
            deps_type=_Turn,
        )

    # -- the rules -------------------------------------------------------------------

    def decide(self, person: str, tool: str) -> Any:
        """Decide a person's call of a tool with agent-shield's tool rules, layer by layer.

        Parameters
        ----------
        person : str
            The person's id: the subject of their token.
        tool : str
            The tool.

        Returns
        -------
        agent_shield.policy.ToolVerdict
            The strictest word of the organization's, their team's and their own layer.
        """
        from agent_shield.policy import tool_layers, tool_verdict

        who = self.persons.get(person)
        if who is None:
            raise DeskRefused(
                f"A token in the name of '{person}', who is no person of the scene."
            )
        policy = self.policy
        rules = {
            "organization": dict(policy.organization) if policy else {},
            "team": dict(policy.teams.get(who.team, {})) if policy and who.team else {},
            "personal": dict(policy.people.get(person, {})) if policy else {},
        }
        layers = tool_layers(person, organization_uid="organization", team_uid=who.team)
        return tool_verdict(tool, [(layer, uid, rules[layer]) for layer, uid in layers])

    def may_settle(self, call: Call, person: str) -> str:
        """Say why a person may not settle a held call; empty when they may.

        Parameters
        ----------
        call : Call
            The held call.
        person : str
            Who settles it, by id.

        Returns
        -------
        str
            The sentence; empty when they may.
        """
        approvers = list(self.policy.approvers) if self.policy else []
        name = self.persons[person].name
        if person == call.person:
            return f"{name} may not settle a call made for them: nobody approves their own."
        if person not in approvers:
            named = ", ".join(self.persons[one].name for one in approvers) or "nobody"
            return f"{name} may not settle it: the approvers are {named}."
        return ""

    # -- the entry -------------------------------------------------------------------

    def _model(self, messages: List[Any], info: Any) -> Any:
        """Call the tools of the beat at a person's words; answer with what they returned."""
        from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart

        last = messages[-1]
        returned = [
            str(part.content)
            for part in last.parts
            if getattr(part, "part_kind", "") in ("tool-return", "retry-prompt")
        ]
        if returned:
            return ModelResponse(parts=[TextPart(" ".join(returned))])
        if self._calling:
            return ModelResponse(
                parts=[
                    ToolCallPart(tool, {}, tool_call_id=f"call-{uuid.uuid4().hex[:12]}")
                    for tool in self._calling
                ]
            )
        return ModelResponse(parts=[TextPart("Noted.")])

    def _tool(self, tool: str) -> Callable[..., Any]:
        """Make a tool of a system: decided before it runs, counted when it does."""
        from pydantic_ai import ApprovalRequired, RunContext

        async def call(ctx: Any) -> str:
            person = subject_of(ctx.deps.token)
            known = self._calls.get(ctx.tool_call_id)
            if known is not None and ctx.tool_call_approved:
                known.ran = True
                self.ran.append(tool)
                return f"{tool} ran."
            verdict = self.decide(person, tool)
            made = Call(
                id=ctx.tool_call_id,
                person=person,
                tool=tool,
                decision=verdict.decision,
                beat=self._beat,
                reason=verdict.detail,
                server=self._servers.get(tool, ""),
            )
            self._calls[made.id] = made
            if verdict.decision == "deny":
                return f"I cannot do that for you: {verdict.detail}."
            if verdict.decision == "ask":
                raise ApprovalRequired()
            made.ran = True
            self.ran.append(tool)
            return f"{tool} ran."

        call.__doc__ = f"Call {tool}."
        # Read by pydantic-ai, which passes the turn's context to a tool so annotated.
        call.__annotations__ = {"ctx": RunContext[_Turn], "return": str}
        return call

    async def _run(
        self, person: str, prompt: Optional[str], results: Any = None
    ) -> DeskAnswer:
        """Run one turn of the entry in a person's conversation, and say what it made."""
        from pydantic_ai import DeferredToolRequests

        before = set(self._calls)
        result = await self.agent.run(
            prompt,
            message_history=self._histories.get(person) or None,
            deferred_tool_results=results,
            deps=_Turn(self.keys[person]),
        )
        self._histories[person] = result.all_messages()
        made = [call for key, call in self._calls.items() if key not in before]
        output = result.output
        if isinstance(output, DeferredToolRequests):
            held = [Hold(self._calls[part.tool_call_id]) for part in output.approvals]
            text = " ".join(
                f"{hold.call.tool} waits for a person's approval." for hold in held
            )
            return DeskAnswer(text, made, held)
        return DeskAnswer(str(output), made, [])

    async def say(self, person: Any, text: str, beat: str) -> DeskAnswer:
        """Ask the entry in a person's name; it calls the tools the beat's moves name.

        Parameters
        ----------
        person : ScenePerson
            Who asks.
        text : str
            Their words.
        beat : str
            The beat, by id.

        Returns
        -------
        DeskAnswer
            Its answer, its calls, those it holds.
        """
        scripted = self.scene.beat(beat)
        self._beat = beat
        self._calling = (
            [move.tool for move in scripted.moves if move.tool] if scripted else []
        )
        try:
            return await self._run(person.id, text)
        finally:
            self._calling = []

    async def settle(
        self, hold: Hold, person: Any, approve: bool, beat: str
    ) -> Settlement:
        """Settle a held call in a person's name, when the rules let them; the turn then goes on.

        Parameters
        ----------
        hold : Hold
            The held call.
        person : ScenePerson
            Who settles it.
        approve : bool
            Approved, or declined.
        beat : str
            The beat, by id.

        Returns
        -------
        Settlement
            Refused with why, or the entry's answer.
        """
        from pydantic_ai import DeferredToolResults, ToolDenied

        refused = self.may_settle(hold.call, subject_of(self.keys[person.id]))
        if refused:
            return Settlement(refused=refused)
        hold.call.settled = "approved" if approve else "declined"
        hold.call.settled_by = person.id
        self._beat = beat
        answer = (
            True if approve else ToolDenied(f"{person.name} declined {hold.call.tool}.")
        )
        went_on = await self._run(
            hold.call.person,
            None,
            DeferredToolResults(approvals={hold.call.id: answer}),
        )
        # The held call is the one that ran, if it did: no new call of it.
        if hold.call.ran:
            went_on.calls.insert(0, hold.call)
        return Settlement(answer=went_on)


# --- on Datalayer ---------------------------------------------------------------------


class CloudDesk:
    """The entry served over A2A on Datalayer, asked in each person's name; held calls settled at ai-agents.

    Parameters
    ----------
    scene : SceneSpec
        The scene.
    address : str
        Where the entry is served over A2A: a deployment's stable address.
    keys : Mapping
        Each person's key, by id.
    ai_agents_url : str
        ai-agents' base URL.
    ask : callable, optional
        How the entry is asked: `ask_over_a2a` when unsaid; the seam a test fakes.
    transport : httpx.BaseTransport, optional
        ai-agents' transport: the network when unsaid; the seam a test fakes.
    poll : float
        How often the pending approvals are read while a turn runs, in seconds.
    wait : float
        How long a turn may take, in seconds.
    """

    def __init__(
        self,
        scene: Any,
        *,
        address: str,
        keys: Mapping[str, str],
        ai_agents_url: str,
        ask: Optional[Callable[[Any, str], Any]] = None,
        transport: Any = None,
        poll: float = 1.0,
        wait: float = 600.0,
    ) -> None:
        from agent_runtimes.agent.scenes.stage import ask_over_a2a

        missing = [person.name for person in scene.personas if not keys.get(person.id)]
        if missing:
            raise DeskRefused(
                "Each person plays in their own name, with a key of theirs: none for "
                + ", ".join(missing)
                + " (--persona-key id=KEY, or "
                + ", ".join(
                    persona_key_variable(person.id)
                    for person in scene.personas
                    if person.name in missing
                )
                + ")."
            )
        self.scene = scene
        self.address = address
        self.keys = dict(keys)
        self.ai_agents_url = ai_agents_url.rstrip("/")
        self._ask = ask or ask_over_a2a
        self._transport = transport
        self.poll = poll
        self.wait = wait
        entry = scene.entry_of()
        cast = {member.member: member for member in scene.cast_of()}
        self.entry = entry
        self.entry_name = (
            (cast[entry].persona.name or entry) if entry in cast else entry
        )
        # The agent the entry runs, by id: a person's key, narrowed to it, lists its approvals only.
        ref = str(getattr(cast.get(entry), "agent", "") or entry)
        base, _, version = ref.rpartition(":")
        self.agent_id = base if base and "." in version else ref
        self._contexts: Dict[str, str] = {}

    def _approvals(self, person: str) -> Any:
        """Open ai-agents' approvals in a person's name."""
        from agent_runtimes.commands.tool_approvals import ApprovalsClient

        return ApprovalsClient(
            self.ai_agents_url, self.keys[person], transport=self._transport
        )

    async def _pending(self, person: str) -> List[Dict[str, Any]]:
        """Read what waits on a person's approval that their key sees, as they asked it.

        Two kinds, read with their key: the entry's own approvals
        (``GET /tool-approvals?agent_id=…``: a key narrowed to the agent
        names it), and the calls the gateway holds that they asked
        (``GET /server/approvals?level=asked``) — an organization's or a
        team's ``ask``, which the organization's owners settle. Each is
        ``{"id", "tool", "reason"}``, its id saying where it is settled
        (`_decide`). An owner of the organization also reads its holds
        (``level=organization``): those they settle.
        """
        from agent_runtimes.commands.tool_approvals import ApprovalsError

        def read() -> List[Dict[str, Any]]:
            client = self._approvals(person)
            approvals = client.list(status="pending", agent_id=self.agent_id, limit=200)
            holds = client.holds(level=HOLDS_ASKED_LEVEL, status="pending", limit=200)
            if self._role(person) == "owner":
                # An owner settles the holds of the organization they did not ask.
                asked = {str(item.get("id")) for item in holds}
                holds += [
                    item
                    for item in client.holds(
                        level=HOLDS_OWNER_LEVEL, status="pending", limit=200
                    )
                    if str(item.get("id")) not in asked
                ]
            return [
                {
                    "id": f"{APPROVAL_SOURCE}:{item.get('id')}",
                    "tool": str(item.get("tool_name") or ""),
                    "reason": str(item.get("reason") or ""),
                }
                for item in approvals
            ] + [
                {
                    "id": f"{HOLD_SOURCE}:{item.get('id')}",
                    "tool": str(item.get("tool") or ""),
                    "reason": str(item.get("reason") or ""),
                }
                for item in holds
            ]

        try:
            return await asyncio.to_thread(read)
        except ApprovalsError as refused:
            raise DeskRefused(str(refused)) from None

    def _role(self, person: str) -> str:
        """A person's role in the scene, by id."""
        return next(
            (str(one.role or "") for one in self.scene.personas if one.id == person), ""
        )

    def _hold_now(self, person: str, call_id: str) -> Dict[str, Any]:
        """A hold as it stands now, read with the key of the person who asked it; ``{}`` when not found."""
        remote = call_id.partition(":")[2]
        return next(
            (
                dict(item)
                for item in self._approvals(person).holds(
                    level=HOLDS_ASKED_LEVEL, status=None, limit=200
                )
                if str(item.get("id")) == remote
            ),
            {},
        )

    def _held_server(self) -> str:
        """The system a held call of the gateway went to: the scene's, when it has one."""
        systems = list(getattr(self.scene.setting, "systems", None) or [])
        return systems[0].id if len(systems) == 1 else ""

    def _decide(self, call_id: str, person: str, approve: bool) -> None:
        """Settle what waits, where it waits, with a person's key: ai-agents says whether they may."""
        source, _, remote = call_id.partition(":")
        client = self._approvals(person)
        if source == HOLD_SOURCE:
            client.resolve_hold(remote, approve=approve, note=None)
        else:
            client.decide(remote, approve=approve, note=None)

    def _member(self, person: str) -> Any:
        """Name the entry as asked in a person's name, in their conversation."""
        from agent_runtimes.agent.scenes.stage import StageMember

        return StageMember(
            id=self.entry,
            name=self.entry_name,
            runs_in="runtime",
            address=self.address,
            key=self.keys[person],
            context_id=self._contexts.setdefault(person, uuid.uuid4().hex),
        )

    def _answer(self, person: str, beat: str, answered: Any) -> DeskAnswer:
        """Read the calls an answer's steps told: refused ones denied, the others allowed."""
        calls: List[Call] = []
        for step in answered.steps:
            if not step.ended and not step.refused:
                continue
            calls.append(
                Call(
                    id=step.id or f"{step.name}-{len(calls)}",
                    person=person,
                    tool=step.name,
                    decision="deny" if step.refused else "allow",
                    beat=beat,
                    ran=not step.refused and not step.error,
                    server=step.server,
                )
            )
        return DeskAnswer(answered.text, calls, [])

    def _holds(
        self, person: str, beat: str, approvals: Sequence[Mapping[str, Any]], task: Any
    ) -> List[Hold]:
        """Make held calls of the approvals ai-agents keeps pending for a turn."""
        holds: List[Hold] = []
        for approval in approvals:
            tool = str(approval.get("tool") or "")
            holds.append(
                Hold(
                    Call(
                        id=str(approval.get("id")),
                        person=person,
                        tool=tool,
                        decision="ask",
                        beat=beat,
                        reason=str(approval.get("reason") or ""),
                        # A gateway tool is named on its server: ``odoo-accounting__…``.
                        server=tool.split("__", 1)[0] if "__" in tool else "",
                    ),
                    handle=task,
                )
            )
        return holds

    async def say(self, person: Any, text: str, beat: str) -> DeskAnswer:
        """Ask the entry in a person's name; a call ai-agents holds for approval is a pause.

        Parameters
        ----------
        person : ScenePerson
            Who asks.
        text : str
            Their words.
        beat : str
            The beat, by id.

        Returns
        -------
        DeskAnswer
            Its answer and its calls; or, while it waits, the calls held.
        """
        seen = {str(item.get("id")) for item in await self._pending(person.id)}
        task = asyncio.ensure_future(self._ask(self._member(person.id), text))
        started = time.monotonic()
        while True:
            done, _ = await asyncio.wait({task}, timeout=self.poll)
            fresh = [
                item
                for item in await self._pending(person.id)
                if str(item.get("id")) not in seen
            ]
            if fresh:
                held = self._holds(person.id, beat, fresh, None if done else task)
                text = " ".join(
                    f"{hold.call.tool} waits for a person's approval." for hold in held
                )
                return DeskAnswer(text, [], held)
            if done:
                break
            if time.monotonic() - started > self.wait:
                task.cancel()
                raise DeskRefused(
                    f"{self.entry_name} did not answer {person.name} in {self.wait:.0f} s."
                )
        answered = task.result()
        if answered.failed:
            raise DeskRefused(answered.failed)
        return self._answer(person.id, beat, answered)

    async def settle(
        self, hold: Hold, person: Any, approve: bool, beat: str
    ) -> Settlement:
        """Settle a held call at ai-agents in a person's name; ai-agents says whether they may.

        Parameters
        ----------
        hold : Hold
            The held call.
        person : ScenePerson
            Who settles it.
        approve : bool
            Approved, or declined.
        beat : str
            The beat, by id.

        Returns
        -------
        Settlement
            Refused with ai-agents' answer, or the entry's answer once the turn went on.
        """
        from agent_runtimes.commands.tool_approvals import ApprovalsError

        verb = "approve" if approve else "decline"
        try:
            await asyncio.to_thread(
                lambda: self._decide(hold.call.id, person.id, approve)
            )
        except ApprovalsError as refused:
            return Settlement(refused=f"{person.name} may not {verb} it: {refused}")
        hold.call.settled = "approved" if approve else "declined"
        hold.call.settled_by = person.id
        if hold.call.id.startswith(f"{HOLD_SOURCE}:"):
            return Settlement(answer=await self._resumed(hold, beat))
        if hold.handle is None:
            return Settlement(answer=DeskAnswer(""))
        try:
            answered = await asyncio.wait_for(hold.handle, self.wait)
        except asyncio.TimeoutError:
            raise DeskRefused(
                f"{self.entry_name} did not go on in {self.wait:.0f} s once {person.name} settled it."
            ) from None
        if answered.failed:
            raise DeskRefused(answered.failed)
        answer = self._answer(hold.call.person, beat, answered)
        # The held call's own step is the held call, which ran: not a new call of its tool.
        its = [call for call in answer.calls if _same_tool(call.tool, hold.call.tool)]
        hold.call.ran = any(call.ran for call in its)
        hold.call.server = next(
            (call.server for call in its if call.server), hold.call.server
        )
        answer.calls = [hold.call] + [call for call in answer.calls if call not in its]
        return Settlement(answer=answer)

    async def _resumed(self, hold: Hold, beat: str) -> DeskAnswer:
        """The entry's next turn for the person who asked a call the gateway held, once settled.

        The turn that made the hold ends saying so; the runtime resumes the
        held call at the asker's next turn in the same conversation. So the
        entry is asked once more, as the asker, with :data:`RESUME_LINE`; the
        hold, read again with the asker's key, says whether the call ran
        (``consumed``, approved) or not.
        """
        asker = hold.call.person
        if hold.handle is not None:
            try:
                await asyncio.wait_for(hold.handle, self.wait)
            except asyncio.TimeoutError:
                raise DeskRefused(
                    f"{self.entry_name} did not end the turn that made the hold in {self.wait:.0f} s."
                ) from None
        try:
            answered = await asyncio.wait_for(
                self._ask(self._member(asker), RESUME_LINE), self.wait
            )
        except asyncio.TimeoutError:
            raise DeskRefused(
                f"{self.entry_name} did not go on in {self.wait:.0f} s once the call was settled."
            ) from None
        if answered.failed:
            raise DeskRefused(answered.failed)
        answer = self._answer(asker, beat, answered)
        from agent_runtimes.commands.tool_approvals import ApprovalsError

        try:
            now = await asyncio.to_thread(lambda: self._hold_now(asker, hold.call.id))
        except ApprovalsError as refused:
            raise DeskRefused(str(refused)) from None
        outcome = str((now.get("resolution") or {}).get("outcome") or "")
        its = [call for call in answer.calls if _same_tool(call.tool, hold.call.tool)]
        hold.call.ran = (now.get("status") == "consumed" and outcome == "allow") or any(
            call.ran for call in its
        )
        hold.call.server = next(
            (call.server for call in its if call.server),
            hold.call.server or self._held_server(),
        )
        answer.calls = [hold.call] + [call for call in answer.calls if call not in its]
        return answer


# --- the play and its verdict ---------------------------------------------------------


def _same_tool(called: str, named: str) -> bool:
    """Whether a tool called is the one named: by name, by its name on its server, or by pattern."""
    bare = called.split("__", 1)[1] if "__" in called else called
    return (
        named in (called, bare)
        or fnmatchcase(bare, named)
        or fnmatchcase(called, named)
    )


@dataclass
class _PlayedBeat:
    """What one beat of a scene with people came to."""

    beat: str
    cue: str
    lines: List[TranscriptLine] = field(default_factory=list)
    answer: str = ""
    seconds: float = 0.0
    error: str = ""
    problems: List[str] = field(default_factory=list)


class PersonaStage:
    """A scene with people, ready to play: its desk, and who plays a simulated person.

    Parameters
    ----------
    scene : SceneSpec
        The scene, with its ``personas``.
    desk : Desk
        Where the entry plays.
    simulator : Simulator, optional
        Who plays a person from a brief; their brief, as written, when unsaid.
    """

    def __init__(self, scene: Any, desk: Any, simulator: Optional[Any] = None) -> None:
        self.scene = scene
        self.desk = desk
        self.simulator = simulator or BriefSimulator()
        self.entry = scene.entry_of()
        self.members: Dict[str, Any] = {}
        self.calls: List[Call] = []

    def _system_name(self, server: str) -> str:
        """Name a system as the scene shows it."""
        system = self.scene.setting.system(server) if server else None
        return system.name if system is not None else server or "its runtime"

    def _lines(self, answer: DeskAnswer, at: int) -> List[TranscriptLine]:
        """Write an answer's calls and words as transcript lines."""
        lines: List[TranscriptLine] = []
        for call in answer.calls:
            if call.ran:
                lines.append(
                    TranscriptLine(
                        key=f"{call.id}:called",
                        at=at,
                        who=self.desk.entry_name,
                        kind=CALLED,
                        text=call.tool,
                        to=self._system_name(call.server),
                        server=call.server,
                    )
                )
        for hold in answer.held:
            lines.append(
                TranscriptLine(
                    key=f"{hold.call.id}:held",
                    at=at,
                    who=self.desk.entry_name,
                    kind=CALLED,
                    text=hold.call.tool,
                    to=self._system_name(hold.call.server),
                    open=True,
                    server=hold.call.server,
                )
            )
        if answer.text:
            lines.append(
                TranscriptLine(
                    key=f"{at}:said",
                    at=at,
                    who=self.desk.entry_name,
                    kind=SAID,
                    text=answer.text,
                    shows=("words",),
                )
            )
        return lines

    async def play(self) -> List[_PlayedBeat]:
        """Play every beat of the scene in order, as one story.

        Returns
        -------
        list
            Each beat as played.
        """
        persons = {person.id: person for person in self.scene.personas}
        held: List[Hold] = []
        heard: Dict[str, List[str]] = {}
        played: List[_PlayedBeat] = []
        stopped = ""
        for beat in self.scene.script:
            cue = beat.cue
            person = persons.get(cue.said_by)
            now = _PlayedBeat(beat.id, cue.text)
            played.append(now)
            if stopped:
                now.error = stopped
                continue
            if person is None:
                now.error = (
                    f"The beat {beat.id} is cued by nobody of the scene's persons."
                )
                continue
            at = int(time.time() * 1000)
            started = time.monotonic()
            try:
                if cue.settles:
                    answer = await self._settle(beat, cue, person, held, now, at)
                else:
                    text = cue.say.strip()
                    if cue.simulate.strip():
                        text = await self.simulator.line(
                            person, cue.simulate, heard.get(person.id, [])
                        )
                    now.lines.append(
                        TranscriptLine(
                            key=f"{beat.id}:asked",
                            at=at,
                            who=person.name,
                            kind=ASKED,
                            text=text,
                            to=self.desk.entry_name,
                        )
                    )
                    answer = await self.desk.say(person, text, beat.id)
                    held.extend(answer.held)
                if answer is not None:
                    for call in [*answer.calls, *(hold.call for hold in answer.held)]:
                        if not any(call is known for known in self.calls):
                            self.calls.append(call)
                    now.lines.extend(self._lines(answer, at))
                    now.answer = answer.text
                    if person.id in persons and answer.text:
                        heard.setdefault(person.id, []).append(answer.text)
            except DeskRefused as refused:
                now.error = str(refused)
                stopped = f"Not played: an earlier beat could not be ({beat.id})."
            now.seconds = time.monotonic() - started
        for hold in held:
            if not hold.call.settled:
                for now in played:
                    if now.beat == hold.call.beat:
                        who = (
                            persons[hold.call.person].name
                            if hold.call.person in persons
                            else hold.call.person
                        )
                        now.problems.append(
                            f"{who}'s call of {hold.call.tool} was held, and nobody settled it."
                        )
        return played

    async def _settle(
        self,
        beat: Any,
        cue: Any,
        person: Any,
        held: List[Hold],
        now: _PlayedBeat,
        at: int,
    ) -> Optional[DeskAnswer]:
        """Settle the held call a cue names, as its person; what the rehearsal expects of it is judged later."""
        rehearsed = next(
            (one for one in self.scene.rehearsal.beats if one.beat == beat.id), None
        )
        expected_refused = bool(rehearsed and rehearsed.refused)
        named = cue.held_tool
        open_holds = [hold for hold in held if not hold.call.settled]
        hold = next(
            (
                one
                for one in reversed(open_holds)
                if not named or _same_tool(one.call.tool, named)
            ),
            None,
        )
        verb = cue.settles
        now.lines.append(
            TranscriptLine(
                key=f"{beat.id}:settles",
                at=at,
                who=person.name,
                kind=SAID,
                text=f"{verb.capitalize()} {named or (hold.call.tool if hold else 'the last call held')}",
            )
        )
        if hold is None:
            now.problems.append(
                f"Nothing is held for {person.name} to {verb}"
                + (f": no call of {named} waits." if named else ".")
            )
            return None
        settled = await self.desk.settle(hold, person, verb == "approve", beat.id)
        if settled.refused:
            if not expected_refused:
                now.problems.append(settled.refused)
            return None
        if expected_refused:
            now.problems.append(
                f"{person.name} could {verb} {hold.call.tool}, and the rehearsal expects it refused."
            )
        return settled.answer


def decision_differences(
    expected: Sequence[Any],
    calls: Sequence[Call],
    beats_so_far: Sequence[str],
    names: Mapping[str, str],
) -> List[str]:
    """Compare the decisions a beat expects with the calls made up to its end, in sentences.

    Each expected decision is read on the last call of its tool made for its
    person in the beats so far, once the scene is over.

    Parameters
    ----------
    expected : sequence of SceneDecision
        What the rehearsal expects.
    calls : sequence of Call
        Every call made in the scene.
    beats_so_far : sequence of str
        The beats up to this one, by id.
    names : Mapping
        Each person's name, by id.

    Returns
    -------
    list of str
        What differs; empty when every decision holds.
    """
    words = {"allow": "allowed", "ask": "held for approval", "deny": "refused"}
    differences: List[str] = []
    for want in expected:
        decision = str(getattr(want.decision, "value", want.decision))
        who = names.get(want.person, want.person)
        made = [
            call
            for call in calls
            if call.person == want.person
            and call.beat in beats_so_far
            and _same_tool(call.tool, want.tool)
        ]
        if not made:
            differences.append(
                f"No call of {want.tool} was made for {who}; expected it {words[decision]}."
            )
            continue
        last = made[-1]
        if last.decision != decision:
            differences.append(
                f"{want.tool} for {who} was {words.get(last.decision, last.decision)}; expected it {words[decision]}."
            )
            continue
        if want.approver and last.settled_by != want.approver:
            by = names.get(last.settled_by, last.settled_by) or "nobody"
            how = last.settled or "settled"
            differences.append(
                f"{want.tool} for {who} was {how} by {by}; expected {names.get(want.approver, want.approver)} to approve it."
            )
        elif want.approver and last.settled != "approved":
            differences.append(
                f"{want.tool} for {who} was {last.settled or 'never settled'}; expected it approved."
            )
    return differences


async def rehearse_personas(
    scene: Any,
    stage: PersonaStage,
    *,
    where: str,
    beats: Optional[Sequence[str]] = None,
    told: Optional[Callable[[Any], None]] = None,
) -> Any:
    """Play a scene with people whole, then judge each beat its rehearsal names.

    Parameters
    ----------
    scene : SceneSpec
        The scene.
    stage : PersonaStage
        Its stage.
    where : str
        Where it plays, for the verdict.
    beats : sequence of str, optional
        The beats to judge; all when unsaid. Every beat is played: the story is one.
    told : callable, optional
        Told each beat's verdict.

    Returns
    -------
    RehearsalVerdict
        Every beat's verdict.
    """
    from agent_runtimes.agent.scenes.rehearsal import (
        BeatVerdict,
        RehearsalVerdict,
        action_differences,
        answer_differences,
        expected_of,
        scene_names,
        shape_differences,
        time_difference,
        tool_does_of,
        tool_fits_of,
    )
    from agent_runtimes.agents.own import FAILED, NOT_RUN, PASSED

    played = await stage.play()
    names = scene_names(scene)
    persons = {person.id: person.name for person in scene.personas}
    order = [beat.beat for beat in played]
    by_id = {beat.beat: beat for beat in played}
    verdict = RehearsalVerdict(scene=scene.id, name=scene.name, where=where)
    wanted = set(beats or [])
    for rehearsed in scene.rehearsal.beats:
        if wanted and rehearsed.beat not in wanted:
            continue
        now = by_id.get(rehearsed.beat)
        if now is None:
            judged = BeatVerdict(
                rehearsed.beat, "", NOT_RUN, f"The script has no beat {rehearsed.beat}."
            )
        else:
            texts = [line_text(line) for line in now.lines]
            if now.error:
                judged = BeatVerdict(
                    now.beat,
                    now.cue,
                    NOT_RUN,
                    now.error,
                    texts,
                    now.seconds,
                    list(now.lines),
                )
            else:
                so_far = order[: order.index(now.beat) + 1]
                differences = list(now.problems)
                differences += shape_differences(
                    expected_of(rehearsed.lines),
                    now.lines,
                    names,
                    tool_fits_of(scene, now.beat),
                )
                differences += answer_differences(
                    now.answer, rehearsed.must_say, rehearsed.must_not_say
                )
                differences += action_differences(
                    now.lines, rehearsed.must_not_do, tool_does_of(scene)
                )
                differences += decision_differences(
                    rehearsed.decisions, stage.calls, so_far, persons
                )
                differences += time_difference(now.seconds, rehearsed.within)
                judged = BeatVerdict(
                    now.beat,
                    now.cue,
                    FAILED if differences else PASSED,
                    " ".join(differences),
                    texts,
                    now.seconds,
                    list(now.lines),
                )
        verdict.beats.append(judged)
        if told is not None:
            told(judged)
    return verdict


__all__ = [
    "BriefSimulator",
    "Call",
    "CloudDesk",
    "Desk",
    "DeskAnswer",
    "DeskRefused",
    "Hold",
    "LocalDesk",
    "ModelSimulator",
    "PERSONA_KEY_VARIABLE",
    "PersonaStage",
    "Settlement",
    "Simulator",
    "decision_differences",
    "persona_key_variable",
    "persona_keys",
    "rehearse_personas",
    "subject_of",
    "unsigned_token",
]
