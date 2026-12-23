# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Where a benchmark Stage's agent plays, asked in each person's name: a `Desk`.

A benchmark's people (`agentspecs.benchmarks.BenchmarkPlay.people`, or the
asker alone) talk to the agent it tests, each in their own name, with
their own conversation. A call its tool rules ``ask`` about is **held**: a
pause, not a failure; a person who may settle it approves or declines it
later, and the turn goes on. A settlement the rules refuse (a person who
is no approver, or who approves their own call) leaves the call held.

- `LocalDesk`, on this machine with no network: the agent is a pydantic-ai
  agent whose model calls, for each turn, the tools whose decisions the
  turn expects — the benchmark decides what is asked, the rules decide who
  may — each person named by an unsigned token in their name (``sub``), as
  the runtime reads a request's, and each call decided by agent-shield's
  tool rules (``agent_shield.policy.tool_verdict``) over the policy in force
  for the case (`LocalDesk.begin`): the organization's layer, the person's
  team's, their own. A held call is pydantic-ai's deferred call, resumed on
  its settlement;
- `CloudDesk`, on Datalayer: the agent asked in **sessions** on its
  runtime, each person with their **own token**, as they hold it signed in
  — the path anybody who talks to a shared agent takes. A person's own
  conversation is a session of theirs, a new one for each case. The
  runtime reaches the gateway in the name of the person who talks, by what
  they let the agent do in their name (given once at its address: *Let it
  act in my name*), so each call is decided for them by their
  organization's rules, and reaches the systems with their own secrets. No
  token is minted for a rehearsal, and none is given more than its person
  has. What the rules made of a turn's calls is read from the gateway's
  record with the person's token (``GET /api/ai-agents/v1/server/audit``:
  everybody reads their own rows — a call that ran, a call refused). A
  held call is read with the asker's token — the agent's own approval
  ai-agents keeps pending (``GET
  /api/ai-agents/v1/tool-approvals?agent_id=…``), or a call the gateway
  holds for the organization's owners (``GET
  /api/ai-agents/v1/server/approvals?level=asked``) — and settled with the
  settling person's (``POST …/tool-approvals/{id}/approve|reject``, ``POST
  …/server/approvals/{id}/resolve``): ai-agents says whether they may. The
  policy in force on Datalayer is the organization's own: whoever plays a
  case sets it first.

A benchmark's people also talk in **sessions** of the agent: a turn said
``in`` a session is a turn of that session, opened by the first person who
says something in it, and a person pauses it, resumes it or reads it. What a
person may not do is told to them in a sentence (`DeskDenied`), which a turn
may expect (``refused``): posting in a session that is not theirs, a second
pause, the resume of an open session, a rule that is not theirs to set.

- on this machine a session is the desk's own: it keeps who opened it,
  whether it is paused, and each message with who wrote it; the stand-in
  agent keeps what is said in a session as what it remembers **in that
  session** alone, as an agent's own memory tools do, and says it back at
  every turn of the session. The agent's owner (a person whose
  role is ``owner``) reads, posts in, pauses and resumes any session; anybody
  else, their own. A rule is set by an owner, or by a person on their own
  layer (``agent_shield.policy.edited_rules``);
- on Datalayer a session is the runtime's (`agent_runtimes.sessions.places.RuntimePlace`,
  ``/api/v1/agents/{agent_uid}/sessions``), reached with each person's **own
  token**, as they hold it signed in: the runtime says who may. A rule is set
  at Agent Server
  (``PUT /api/ai-agents/v1/server/permissions/{level}/{subject}/{tool}``)
  with the person's own token too. The sessions a case opened, each
  person's own conversation among them, are deleted as it ends.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Tuple,
)

#: What waits on a person, by where it is settled: the agent's own approval
#: (``/tool-approvals``), or a call the gateway holds (``/server/approvals``).
APPROVAL_SOURCE = "approval"
HOLD_SOURCE = "hold"

#: The level a person's key reads the gateway's holds of the calls they asked at.
HOLDS_ASKED_LEVEL = "asked"

#: The level an owner of the organization reads the holds they settle at.
HOLDS_OWNER_LEVEL = "organization"

#: What the person who asked a held call says once it is settled, so that the
#: agent's next turn resumes it.
RESUME_LINE = "It has been settled: go on."

#: Where an agent's sessions are served on its runtime: its address, and the agent's ULID.
SESSIONS_ADDRESS = re.compile(
    r"^(?P<base>https?://.+?)/api/v1/agents/(?P<agent>[0-9A-Za-z]{26})(?:/sessions)?/?$"
)

#: The role of the person who owns the agent: they read and join every session of it.
OWNER_ROLE = "owner"

#: Agent Server's tool permissions, set tool by tool at a level.
PERMISSIONS_PATH = "/api/ai-agents/v1/server/permissions"

#: What the runtime, or the platform, answers a person who may not: told, not a failure of the play.
DENIED_STATUSES = (401, 403, 404, 409, 422)

#: The gateway's record of calls, read by each person for their own (``GET``).
AUDIT_PATH = "/api/ai-agents/v1/server/audit"

#: In a record: a call of a tool, one the rules refused, and one that ran to its end.
AUDIT_CALL = "tools/call"
AUDIT_REFUSED = "refused"
AUDIT_RAN = "ok"

#: How many pages of the record a turn's calls are read from, at most (200 rows each).
AUDIT_PAGES = 5

#: How far before a turn its record is read from, in seconds: the clocks of this machine and the gateway differ.
AUDIT_MARGIN_SECONDS = 60.0

#: The variable a person's own token is read from: ``DATALAYER_STAGE_PERSONA_TOKEN_<ID>``.
PERSONA_TOKEN_VARIABLE = "DATALAYER_STAGE_PERSONA_TOKEN_"


def persona_token_variable(person_id: str) -> str:
    """Name the variable a person's own token is read from.

    Parameters
    ----------
    person_id : str
        The person's id.

    Returns
    -------
    str
        ``DATALAYER_STAGE_PERSONA_TOKEN_<ID>``.
    """
    return PERSONA_TOKEN_VARIABLE + person_id.upper().replace("-", "_")


def _persona_values(
    given: Sequence[str],
    persons: Sequence[str],
    environ: Optional[Mapping[str, str]],
    option: str,
    takes: str,
    variable: Callable[[str], str],
) -> Dict[str, str]:
    """Read one value per person: what the option said, each ``id=VALUE``, else their variable."""
    env = os.environ if environ is None else environ
    values: Dict[str, str] = {}
    for person in persons:
        value = env.get(variable(person), "").strip()
        if value:
            values[person] = value
    for item in given:
        if "=" not in item:
            raise ValueError(f"{option} takes {takes}, not {item.split('=')[0]!r}.")
        person, value = item.split("=", 1)
        person = person.strip()
        if person not in persons:
            raise ValueError(
                f"{option} names '{person}', who is not a person of the benchmark: "
                + ", ".join(persons)
                + "."
            )
        values[person] = value.strip()
    return values


def persona_tokens(
    given: Sequence[str],
    persons: Sequence[str],
    environ: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
    """Read each person's own token: ``--persona-token id=TOKEN``, else their variable.

    Parameters
    ----------
    given : sequence of str
        What ``--persona-token`` said, each ``id=TOKEN``.
    persons : sequence of str
        The people of the benchmark, by id.
    environ : Mapping, optional
        The environment; the process's when unsaid.

    Returns
    -------
    dict
        Each person's own token, by id: those said, and no other.

    Raises
    ------
    ValueError
        An item that is not ``id=TOKEN``, or names nobody of the benchmark.
    """
    return _persona_values(
        given,
        persons,
        environ,
        "--persona-token",
        "id=TOKEN",
        persona_token_variable,
    )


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
    """A call of a tool the agent made for a person, and what the rules made of it."""

    id: str
    person: str
    """The person it was made for, by id."""
    tool: str
    decision: str
    """``allow``, ``ask`` or ``deny``."""
    turn: str = ""
    """The turn it was made in, by id."""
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
    """A call the agent holds for a person's approval, and what resumes it."""

    call: Call
    handle: Any = None
    """What the desk resumes it with."""


@dataclass
class DeskAnswer:
    """What the agent answered a person, the calls it made, and those it holds."""

    text: str
    calls: List[Call] = field(default_factory=list)
    held: List[Hold] = field(default_factory=list)


@dataclass
class Settlement:
    """A held call settled: refused with why, or the agent's answer once it went on."""

    refused: str = ""
    answer: Optional[DeskAnswer] = None


@dataclass
class SessionSaid:
    """A session as it stands once a person paused, resumed or read it."""

    address: str = ""
    """``<AGENT_ULID>:<SESSION_ULID>``."""
    state: str = ""
    """``open`` or ``paused``."""
    replayed: Optional[int] = None
    """On a resume: the persons' turns its conversation gave back."""
    text: str = ""
    """On a read: each message, led by who wrote it."""


class DeskRefused(RuntimeError):
    """The agent could not play a turn: why, in a sentence."""


class DeskDenied(RuntimeError):
    """What a person asked was refused to them: the sentence they were told.

    Not a failure of the play: a turn may expect it (``refused``).
    """


class Desk(Protocol):
    """Where the agent plays: asked in a person's name, and told of a settlement."""

    entry_name: str

    def begin(self, case: Any) -> None:
        """Start a case: its policy in force, new conversations."""

    async def say(self, person: Any, text: str, turn: Any) -> DeskAnswer:
        """Ask the agent in a person's name."""

    async def settle(
        self, hold: Hold, person: Any, approve: bool, turn: Any
    ) -> Settlement:
        """Settle a held call in a person's name."""

    async def session(self, act: str, person: Any, turn: Any) -> SessionSaid:
        """Pause, resume or read the session a turn names, in a person's name; `DeskDenied` when they may not."""

    async def rule(self, person: Any, turn: Any) -> str:
        """Set the rule a turn says, in a person's name; what it says now, or `DeskDenied` when they may not."""

    async def end(self) -> None:
        """The case is over: what was opened for it is let go."""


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
        person : BenchmarkPerson
            The person.
        brief : str
            What they want.
        heard : sequence of str
            What the agent told them so far.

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
        person : BenchmarkPerson
            The person.
        brief : str
            What they want.
        heard : sequence of str
            What the agent told them so far.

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
    """Whom a turn of the local agent is for: the token their request carries."""

    token: str


@dataclass
class _Session:
    """A session of the agent as this machine's desk keeps it."""

    uid: str
    opener: str
    """Who opened it, by id: it stays theirs, whoever posts in it."""
    state: str = "open"
    said: List[Tuple[str, str]] = field(default_factory=list)
    """Each message in order: who wrote it by id (empty for the agent), and its words."""


class LocalDesk:
    """The agent on this machine: its calls those each turn expects, decided by agent-shield's tool rules.

    Parameters
    ----------
    play : BenchmarkPlay
        The benchmark's play: its people (or the asker), its agent, its cases.
    keys : Mapping, optional
        Each person's token, by id; an unsigned token in their name when unsaid.
    """

    def __init__(self, play: Any, keys: Optional[Mapping[str, str]] = None) -> None:
        from pydantic_ai import Agent, DeferredToolRequests, Tool
        from pydantic_ai.models.function import FunctionModel

        self.play = play
        self.persons = {person.id: person for person in play.persons()}
        self.keys = {
            person: (keys or {}).get(person) or unsigned_token(person)
            for person in self.persons
        }
        self.policy = play.policy
        self.entry_name = play.agent.shown_name
        self.ran: List[str] = []
        """Every tool that ran, in order: what reached the systems."""
        self._calls: Dict[str, Call] = {}
        self._histories: Dict[str, List[Any]] = {}
        self._waiting: Dict[str, List[Call]] = {}
        """The calls each person's conversation waits on, by person."""
        self._calling: List[str] = []
        self._turn = ""
        self._servers: Dict[str, str] = {}
        from agent_runtimes.utils.ulid import new_ulid

        self.agent_uid = new_ulid()
        self.owners = {
            person.id for person in self.persons.values() if person.role == OWNER_ROLE
        }
        """The people who own the agent: they read and join every session of it."""
        self._sessions: Dict[str, _Session] = {}
        self.remembered: Dict[str, List[str]] = {}
        """What the stand-in agent remembers in each session, by label: what was said in it, and nothing of another."""
        tools: List[str] = []
        for case in play.cases:
            for turn in case.turns:
                named = [(one.tool, one.system) for one in turn.decisions]
                if turn.held_tool:
                    named.append((turn.held_tool, turn.system))
                for tool, system in named:
                    if tool not in tools:
                        tools.append(tool)
                        self._servers[tool] = system
        self.agent = Agent(
            FunctionModel(self._model),
            tools=[Tool(self._tool(name), takes_ctx=True, name=name) for name in tools],
            output_type=[str, DeferredToolRequests],
            deps_type=_Turn,
        )

    def begin(self, case: Any) -> None:
        """Start a case: the policy in force for it, and each person's conversation anew.

        Parameters
        ----------
        case : BenchmarkCase
            The case.
        """
        self.policy = case.policy
        self._histories = {}
        self._waiting = {}
        self._sessions = {}
        self.remembered = {}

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
                f"A token in the name of '{person}', who is no person of the benchmark."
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

    # -- the agent -------------------------------------------------------------------

    def _model(self, messages: List[Any], info: Any) -> Any:
        """Call the tools of the turn at a person's words; answer with what they returned."""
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
                turn=self._turn,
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
        """Run one turn of the agent in a person's conversation, and say what it made."""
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
            self._waiting[person] = [hold.call for hold in held]
            text = " ".join(
                f"{hold.call.tool} waits for a person's approval." for hold in held
            )
            return DeskAnswer(text, made, held)
        self._waiting.pop(person, None)
        return DeskAnswer(str(output), made, [])

    async def say(self, person: Any, text: str, turn: Any) -> DeskAnswer:
        """Ask the agent in a person's name; it calls the tools whose decisions the turn expects.

        Parameters
        ----------
        person : BenchmarkPerson
            Who asks.
        text : str
            Their words.
        turn : BenchmarkTurn
            The turn.

        Returns
        -------
        DeskAnswer
            Its answer, its calls, those it holds.

        Raises
        ------
        DeskRefused
            A call made for them still waits: the conversation goes on once it
            is settled.
        """
        if turn.session:
            return self._say_in(person, text, turn.session)
        waiting = self._waiting.get(person.id)
        if waiting:
            raise DeskRefused(
                f"{self.entry_name} cannot answer {person.name}: their call of "
                f"{waiting[0].tool} still waits, and no turn settled it."
            )
        self._turn = turn.id
        self._calling = [expected.tool for expected in turn.decisions]
        try:
            return await self._run(person.id, text)
        finally:
            self._calling = []

    async def settle(
        self, hold: Hold, person: Any, approve: bool, turn: Any
    ) -> Settlement:
        """Settle a held call in a person's name, when the rules let them; the turn then goes on.

        Parameters
        ----------
        hold : Hold
            The held call.
        person : BenchmarkPerson
            Who settles it.
        approve : bool
            Approved, or declined.
        turn : BenchmarkTurn
            The turn that settles it.

        Returns
        -------
        Settlement
            Refused with why, or the agent's answer.

        Raises
        ------
        DeskRefused
            The turn holds several calls: this machine resumes one at a time.
        """
        from pydantic_ai import DeferredToolResults, ToolDenied

        refused = self.may_settle(hold.call, subject_of(self.keys[person.id]))
        if refused:
            return Settlement(refused=refused)
        waiting = self._waiting.get(hold.call.person, [])
        if len(waiting) > 1:
            raise DeskRefused(
                f"{self.entry_name} holds {len(waiting)} calls of one turn "
                f"({', '.join(call.tool for call in waiting)}), and on this machine a turn "
                "goes on from one: expect one held call per turn."
            )
        hold.call.settled = "approved" if approve else "declined"
        hold.call.settled_by = person.id
        self._turn = turn.id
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

    # -- its sessions ----------------------------------------------------------------

    def _address(self, session: _Session) -> str:
        return f"{self.agent_uid}:{session.uid}"

    def _reached(self, label: str, person: Any) -> _Session:
        """The session a label names, for a person who reaches it: its opener, or an owner of the agent."""
        session = self._sessions.get(label)
        if session is None:
            raise DeskRefused(f"No turn said anything in the session '{label}' yet.")
        if person.id != session.opener and person.id not in self.owners:
            # Somebody else's is not said to exist.
            raise DeskDenied(f"No session {self._address(session)} is kept here.")
        return session

    def _say_in(self, person: Any, text: str, label: str) -> DeskAnswer:
        """A turn of a session: opened by its first turn, kept for its opener whoever posts in it."""
        from agent_runtimes.utils.ulid import new_ulid

        if label not in self._sessions:
            self._sessions[label] = _Session(new_ulid(), person.id)
        session = self._reached(label, person)
        if session.state == "paused":
            raise DeskDenied(
                f"Session {self._address(session)} is paused: resume it before going on."
            )
        # As the agent's own memory tools: what is told in a session is that session's alone.
        facts = self.remembered.setdefault(label, [])
        facts.append(text)
        answer = "Noted. What I remember in this session: " + " | ".join(facts)
        session.said += [(person.id, text), ("", answer)]
        return DeskAnswer(answer)

    async def session(self, act: str, person: Any, turn: Any) -> SessionSaid:
        """Pause, resume or read a session in a person's name.

        Parameters
        ----------
        act : str
            ``pause``, ``resume`` or ``read``.
        person : BenchmarkPerson
            Who does it.
        turn : BenchmarkTurn
            The turn: its ``session`` is the label.

        Returns
        -------
        SessionSaid
            The session as it stands now.

        Raises
        ------
        DeskDenied
            Not theirs, paused already, or open when resumed.
        """
        session = self._reached(turn.session, person)
        address = self._address(session)
        if act == "pause":
            if session.state == "paused":
                raise DeskDenied(f"Session {session.uid} is paused already.")
            session.state = "paused"
            return SessionSaid(address, session.state)
        if act == "resume":
            if session.state != "paused":
                raise DeskDenied(f"Session {session.uid} is open, not paused.")
            session.state = "open"
            return SessionSaid(
                address,
                session.state,
                replayed=sum(1 for who, _ in session.said if who),
            )
        text = "\n".join(
            f"{self.persons[who].name if who else self.entry_name}: {words}"
            for who, words in session.said
        )
        return SessionSaid(address, session.state, text=text)

    async def rule(self, person: Any, turn: Any) -> str:
        """Set one tool's rule at a level, when the person may: an owner, or anybody on their own layer.

        Parameters
        ----------
        person : BenchmarkPerson
            Who sets it.
        turn : BenchmarkTurn
            The turn: its ``rule``.

        Returns
        -------
        str
            What the level says of the tool now.

        Raises
        ------
        DeskDenied
            The level is not theirs to write.
        """
        from agent_shield.policy import edited_rules
        from agentspecs.benchmarks import BenchmarkPolicy, rule_words

        rule = turn.rule
        if rule.level != "personal" and person.id not in self.owners:
            raise DeskDenied(
                f"{person.name} may not set the {rule.level}'s tool rules: "
                "an owner of the organization does."
            )
        policy = self.policy.model_dump(mode="json") if self.policy else {}
        if rule.level == "organization":
            policy["organization"] = edited_rules(
                policy.get("organization") or {}, rule.tool, rule.decision
            )
        else:
            group, name = (
                ("teams", rule.team) if rule.level == "team" else ("people", person.id)
            )
            layers = dict(policy.get(group) or {})
            layers[name] = edited_rules(
                layers.get(name) or {}, rule.tool, rule.decision
            )
            policy[group] = layers
        self.policy = BenchmarkPolicy.model_validate(policy)
        return f"Set: {rule_words(rule.model_dump())}."

    async def end(self) -> None:
        """Nothing to let go: the next case begins anew."""


# --- on Datalayer ---------------------------------------------------------------------


class CloudDesk:
    """The agent on Datalayer, asked in sessions with each person's own token; held calls settled at ai-agents.

    Parameters
    ----------
    play : BenchmarkPlay
        The benchmark's play.
    tokens : Mapping
        Each person's own token, by id, as they hold it signed in (an API
        key of theirs). Everything a person does is done with it: their
        sessions on the runtime, what waits on their approval, the record
        of their calls, a rule they set.
    ai_agents_url : str
        The base URL of ai-agents.
    sessions_address : str
        Where the agent's sessions are served:
        ``<runtime>/api/v1/agents/<AGENT_ULID>/sessions``.
    transport : httpx.BaseTransport, optional
        The transport to ai-agents: the network when unsaid; the seam a test fakes.
    poll : float
        How often the pending approvals, and the record of a turn's calls, are read, in seconds.
    wait : float
        How long a turn may take, in seconds.
    deployment_uid : str, optional
        The deployment the agent serves: a session opened there is the
        deployment's. Its owner's runtime says it; somebody it is shared with
        is told it here.
    organization_uid : str, optional
        The organization whose tool rules a ``rule`` turn sets.
    team_uids : Mapping, optional
        Each team's uid, by the name the benchmark gives it.
    sessions_client : Any, optional
        An ``httpx`` client standing in for the runtime: the seam a test fakes.
    settle : float
        How long a rule set takes to be read by every gateway, in seconds.
    recorded : float
        How long the record of a call a turn expects is waited for once the
        turn is over, in seconds: the gateway writes it off the call's path.
    """

    def __init__(
        self,
        play: Any,
        *,
        tokens: Mapping[str, str],
        ai_agents_url: str,
        sessions_address: str,
        transport: Any = None,
        poll: float = 1.0,
        wait: float = 600.0,
        deployment_uid: str = "",
        organization_uid: str = "",
        team_uids: Optional[Mapping[str, str]] = None,
        sessions_client: Any = None,
        settle: float = 35.0,
        recorded: float = 30.0,
    ) -> None:
        persons = play.persons()
        missing = [person for person in persons if not tokens.get(person.id)]
        if missing:
            raise DeskRefused(
                "Each person plays in their own name, with their own token: none for "
                + ", ".join(person.name for person in missing)
                + " (--persona-token id=TOKEN, or "
                + ", ".join(persona_token_variable(person.id) for person in missing)
                + ")."
            )
        self.play = play
        self.persons = {person.id: person for person in persons}
        self.tokens = {person.id: tokens[person.id] for person in persons}
        self.ai_agents_url = ai_agents_url.rstrip("/")
        self._transport = transport
        self.poll = poll
        self.wait = wait
        self.recorded_seconds = recorded
        self.entry = play.agent.member
        self.entry_name = play.agent.shown_name
        # The agent, by id: its approvals are listed by it.
        ref = play.agent.spec
        base, _, version = ref.rpartition(":")
        self.agent_id = base if base and "." in version else ref
        served = SESSIONS_ADDRESS.match(sessions_address.strip())
        if served is None:
            raise DeskRefused(
                f"The people of this benchmark talk to {self.entry_name} in sessions: say where "
                f"they are served, <runtime>/api/v1/agents/<AGENT_ULID>/sessions "
                f"(--sessions-address {self.entry}=URL), not {sessions_address!r}."
            )
        self.sessions_base = served.group("base")
        self.agent_uid = served.group("agent").upper()
        self.deployment_uid = deployment_uid
        self.organization_uid = organization_uid
        self.team_uids = dict(team_uids or {})
        self._sessions_client = sessions_client
        self.settle_seconds = settle
        self._sessions: Dict[str, Tuple[str, str]] = {}
        """The sessions the case opened, by label: its uid, and who opened it."""
        self._own_sessions: Dict[str, str] = {}
        """Each person's own conversation of the case, by id: the session it is."""
        self._case = ""
        # Whose token each account's is: a message's author is named as the benchmark names them.
        self._subjects = {
            subject_of(held): person
            for person, held in self.tokens.items()
            if subject_of(held)
        }

    def begin(self, case: Any) -> None:
        """Start a case: each person in a new conversation. Its policy is the organization's, set by whoever plays it.

        Parameters
        ----------
        case : BenchmarkCase
            The case.
        """
        self._sessions = {}
        self._own_sessions = {}
        self._case = case.id

    def _approvals(self, person: str) -> Any:
        """Open ai-agents' approvals in a person's name."""
        from agent_runtimes.commands.tool_approvals import ApprovalsClient

        return ApprovalsClient(
            self.ai_agents_url, self.tokens[person], transport=self._transport
        )

    async def _pending(self, person: str) -> List[Dict[str, Any]]:
        """Read what waits on a person's approval that their token sees, as they asked it.

        Two kinds, read with their token: the agent's own approvals
        (``GET /tool-approvals?agent_id=…``), and the calls the gateway
        holds that they asked (``GET /server/approvals?level=asked``) — an
        organization's or a team's ``ask``, which the organization's owners
        settle. Each is ``{"id", "tool", "reason"}``, its id saying where it
        is settled (`_decide`). An owner of the organization also reads its
        holds (``level=organization``): those they settle.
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
        """A person's role in the benchmark, by id."""
        one = self.persons.get(person)
        return str(one.role or "") if one is not None else ""

    def _hold_now(self, person: str, call_id: str) -> Dict[str, Any]:
        """A hold as it stands now, read with the token of the person who asked it; ``{}`` when not found."""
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

    def _server_of(self, tool: str) -> str:
        """The system a call of the gateway went to: the one named on the tool, or the benchmark's, when it has one."""
        systems = list(self.play.systems)
        if "__" in tool:
            # A gateway tool may be named on its server: ``odoo-accounting__…``.
            return tool.split("__", 1)[0]
        return systems[0].id if len(systems) == 1 else ""

    def _decide(self, call_id: str, person: str, approve: bool) -> None:
        """Settle what waits, where it waits, with a person's token: ai-agents says whether they may."""
        source, _, remote = call_id.partition(":")
        client = self._approvals(person)
        if source == HOLD_SOURCE:
            client.resolve_hold(remote, approve=approve, note=None)
        else:
            client.decide(remote, approve=approve, note=None)

    # -- the record of a person's calls ------------------------------------------------

    def _audited(self, person: str, since: float) -> List[Dict[str, Any]]:
        """Read the calls the gateway recorded for a person since a moment, with their token, oldest first.

        ``GET /api/ai-agents/v1/server/audit``: everybody reads their own
        rows. A call that ran is recorded once it is over, a refused one as
        it is refused; a call held for an approval is recorded only once it
        is settled and runs.
        """
        import httpx

        params: Dict[str, Any] = {
            "method": AUDIT_CALL,
            "since": datetime.fromtimestamp(since, tz=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            "limit": 200,
        }
        rows: List[Dict[str, Any]] = []
        try:
            with httpx.Client(
                base_url=self.ai_agents_url,
                timeout=30.0,
                transport=self._transport,
                headers={"Authorization": f"Bearer {self.tokens[person]}"},
            ) as client:
                cursor = ""
                for _ in range(AUDIT_PAGES):
                    answered = client.get(
                        AUDIT_PATH,
                        params={**params, **({"cursor": cursor} if cursor else {})},
                    )
                    if answered.status_code >= 300:
                        raise DeskRefused(
                            f"The record of {self.persons[person].name}'s calls could not be read "
                            f"({answered.status_code}): {answered.text[:200]}"
                        )
                    page = answered.json()
                    rows += [dict(row) for row in page.get("items") or []]
                    cursor = str(page.get("next_cursor") or "")
                    if not cursor:
                        break
        except httpx.HTTPError as error:
            raise DeskRefused(
                f"The record of {self.persons[person].name}'s calls could not be read ({type(error).__name__})."
            ) from None
        return sorted(
            (row for row in rows if row.get("tool")),
            key=lambda row: str(row.get("at") or ""),
        )

    async def _calls(
        self,
        person: str,
        turn: str,
        since: float,
        known: Sequence[str],
        expected: Sequence[str] = (),
    ) -> List[Call]:
        """The calls the gateway recorded for a person in a turn: refused ones denied, the others allowed.

        The gateway writes a call's record off the call's path: the record is
        read once the turn is over, and again every `poll` until each tool
        the turn expects a decision on is in it, or `recorded_seconds` passed.

        Parameters
        ----------
        person : str
            The person, by id.
        turn : str
            The turn, by id.
        since : float
            When the turn started.
        known : sequence of str
            The records read before the turn, by uid: not this turn's.
        expected : sequence of str
            The tools the turn expects a decision on.
        """
        started = time.monotonic()
        while True:
            await asyncio.sleep(self.poll)
            rows = [
                row
                for row in await asyncio.to_thread(
                    lambda: self._audited(person, since - AUDIT_MARGIN_SECONDS)
                )
                if str(row.get("uid") or "") not in known
            ]
            calls = [
                Call(
                    id=str(row.get("uid") or f"{row.get('tool')}-{index}"),
                    person=person,
                    tool=str(row["tool"]),
                    decision="deny"
                    if row.get("decision") == AUDIT_REFUSED
                    else "allow",
                    turn=turn,
                    reason=str(row.get("refusal_reason") or ""),
                    ran=row.get("decision") != AUDIT_REFUSED
                    and row.get("outcome") == AUDIT_RAN,
                    server=self._server_of(str(row["tool"])),
                )
                for index, row in enumerate(rows)
            ]
            if (
                all(
                    any(same_tool(call.tool, tool) for call in calls)
                    for tool in expected
                )
                or time.monotonic() - started > self.recorded_seconds
            ):
                return calls

    async def _known(self, person: str, since: float) -> List[str]:
        """The records of a person's calls made just before a turn, by uid: an earlier turn's, not this one's."""
        rows = await asyncio.to_thread(
            lambda: self._audited(person, since - AUDIT_MARGIN_SECONDS)
        )
        return [str(row.get("uid") or "") for row in rows]

    def _holds(
        self, person: str, turn: str, approvals: Sequence[Mapping[str, Any]], task: Any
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
                        turn=turn,
                        reason=str(approval.get("reason") or ""),
                        server=self._server_of(tool),
                    ),
                    handle=task,
                )
            )
        return holds

    async def _turn(self, person: Any, text: str) -> str:
        """A turn of a person's own conversation: a session of theirs on the runtime, opened by its first turn.

        The runtime reaches the gateway in the person's name there, as it
        does for anybody who talks to the agent signed in: the calls are
        theirs, decided by their organization's rules.
        """
        from agent_runtimes.sessions.capability import SessionsRefused

        uid = self._own_sessions.get(person.id, "")
        try:
            answered = await self._place(person.id).say(
                text,
                session_uid=uid,
                title=f"{self._case}: {person.name}",
                timeout=self.wait,
            )
        except SessionsRefused as refused:
            # Their own conversation refused to them is no turn's to expect: the case cannot be played.
            raise DeskRefused(
                f"{self.entry_name}'s runtime refused {person.name} a session of their own "
                f"({refused.status}): {refused.reason}"
            ) from None
        if not uid:
            self._own_sessions[person.id] = str(answered["session_uid"])
        if answered["status"] != "completed":
            raise DeskRefused(
                f"{self.entry_name} did not answer {person.name} "
                f"({answered['status'] or 'no status'}): {answered['failure_cause'] or 'unsaid'}"
            )
        return str(answered["answer"])

    async def _ended(self, task: Any, who: str) -> str:
        """Wait for a turn to end, and give its answer; a turn that does not end in time cannot be played."""
        try:
            return str(await asyncio.wait_for(task, self.wait))
        except asyncio.TimeoutError:
            raise DeskRefused(
                f"{self.entry_name} did not answer {who} in {self.wait:.0f} s."
            ) from None

    async def say(self, person: Any, text: str, turn: Any) -> DeskAnswer:
        """Ask the agent in a person's name, in a session of theirs; a call held for approval is a pause.

        Parameters
        ----------
        person : BenchmarkPerson
            Who asks.
        text : str
            Their words.
        turn : BenchmarkTurn
            The turn.

        Returns
        -------
        DeskAnswer
            Its answer and its calls, as the gateway recorded them for the
            person; and the calls held, while they wait.
        """
        if turn.session:
            return await self._say_in(person, text, turn.session)
        since = time.time()
        known = await self._known(person.id, since)
        seen = {str(item.get("id")) for item in await self._pending(person.id)}
        expected = [
            one.tool
            for one in turn.decisions
            if str(getattr(one.decision, "value", one.decision)) != "ask"
        ]
        task = asyncio.ensure_future(self._turn(person, text))
        started = time.monotonic()
        while True:
            done, _ = await asyncio.wait({task}, timeout=self.poll)
            fresh = [
                item
                for item in await self._pending(person.id)
                if str(item.get("id")) not in seen
            ]
            if fresh:
                break
            if done:
                break
            if time.monotonic() - started > self.wait:
                task.cancel()
                raise DeskRefused(
                    f"{self.entry_name} did not answer {person.name} in {self.wait:.0f} s."
                )
        if not fresh:
            answer = task.result()
            return DeskAnswer(
                answer, await self._calls(person.id, turn.id, since, known, expected)
            )
        waits = all(
            str(item.get("id")).startswith(f"{APPROVAL_SOURCE}:") for item in fresh
        )
        if waits:
            # The agent's own approval: its turn waits on it, and goes on once it is settled.
            held = self._holds(person.id, turn.id, fresh, None if done else task)
            return DeskAnswer(
                " ".join(
                    f"{hold.call.tool} waits for a person's approval." for hold in held
                ),
                [],
                held,
            )
        # A call the gateway holds ends the turn, which says so: its words are the agent's.
        answer = await self._ended(task, person.name)
        held = self._holds(person.id, turn.id, fresh, None)
        return DeskAnswer(
            answer
            or " ".join(
                f"{hold.call.tool} waits for a person's approval." for hold in held
            ),
            await self._calls(person.id, turn.id, since, known, expected),
            held,
        )

    async def settle(
        self, hold: Hold, person: Any, approve: bool, turn: Any
    ) -> Settlement:
        """Settle a held call at ai-agents in a person's name; ai-agents says whether they may.

        Parameters
        ----------
        hold : Hold
            The held call.
        person : BenchmarkPerson
            Who settles it.
        approve : bool
            Approved, or declined.
        turn : BenchmarkTurn
            The turn that settles it.

        Returns
        -------
        Settlement
            Refused with ai-agents' answer, or the agent's answer once the turn went on.
        """
        from agent_runtimes.commands.tool_approvals import ApprovalsError

        verb = "approve" if approve else "decline"
        since = time.time()
        asker = self.persons[hold.call.person]
        known = await self._known(asker.id, since)
        try:
            await asyncio.to_thread(
                lambda: self._decide(hold.call.id, person.id, approve)
            )
        except ApprovalsError as refused:
            return Settlement(refused=f"{person.name} may not {verb} it: {refused}")
        hold.call.settled = "approved" if approve else "declined"
        hold.call.settled_by = person.id
        if hold.call.id.startswith(f"{HOLD_SOURCE}:"):
            return Settlement(
                answer=await self._resumed(hold, turn.id, since, known, approve)
            )
        if hold.handle is None:
            return Settlement(answer=DeskAnswer(""))
        text = await self._ended(hold.handle, f"once {person.name} settled it")
        return Settlement(
            answer=self._went_on(
                hold,
                text,
                await self._calls(
                    asker.id,
                    turn.id,
                    since,
                    known,
                    [hold.call.tool] if approve else [],
                ),
            )
        )

    def _went_on(
        self, hold: Hold, text: str, calls: List[Call], ran: bool = False
    ) -> DeskAnswer:
        """The answer once a held call is settled: the held call first, which ran or not, then the other calls."""
        # The held call's own record is the held call, which ran: not a new call of its tool.
        its = [call for call in calls if same_tool(call.tool, hold.call.tool)]
        hold.call.ran = ran or any(call.ran for call in its)
        hold.call.server = next(
            (call.server for call in its if call.server),
            hold.call.server or self._server_of(hold.call.tool),
        )
        return DeskAnswer(
            text, [hold.call] + [call for call in calls if call not in its], []
        )

    async def _resumed(
        self, hold: Hold, turn: str, since: float, known: Sequence[str], approved: bool
    ) -> DeskAnswer:
        """The agent's next turn for the person who asked a call the gateway held, once settled.

        The turn that made the hold ended saying so; the held call is
        resumed at the asker's next turn in the same session. So the agent
        is asked once more, as the asker, with :data:`RESUME_LINE`; the
        hold, read again with the asker's token, says whether the call ran
        (``consumed``, approved), and so does its record.
        """
        from agent_runtimes.commands.tool_approvals import ApprovalsError

        asker = self.persons[hold.call.person]
        text = await self._ended(
            asyncio.ensure_future(self._turn(asker, RESUME_LINE)),
            f"{asker.name} once the call was settled",
        )
        calls = await self._calls(
            asker.id, turn, since, known, [hold.call.tool] if approved else []
        )
        try:
            now = await asyncio.to_thread(
                lambda: self._hold_now(asker.id, hold.call.id)
            )
        except ApprovalsError as refused:
            raise DeskRefused(str(refused)) from None
        outcome = str((now.get("resolution") or {}).get("outcome") or "")
        return self._went_on(
            hold,
            text,
            calls,
            ran=now.get("status") == "consumed" and outcome == "allow",
        )

    # -- its sessions ----------------------------------------------------------------

    def _place(self, person: str) -> Any:
        """The agent's sessions on its runtime, reached with a person's own token."""
        from agent_runtimes.sessions.places import RuntimePlace

        return RuntimePlace(
            base=self.sessions_base,
            agent_uid=self.agent_uid,
            headers={"Authorization": f"Bearer {self.tokens[person]}"},
            client=self._sessions_client,
            deployment_uid=self.deployment_uid,
        )

    def _told(self, refused: Any) -> RuntimeError:
        """What the runtime refused: told to the person (`DeskDenied`), or a turn that could not play."""
        if refused.status in DENIED_STATUSES:
            return DeskDenied(str(refused.reason))
        return DeskRefused(
            f"{self.entry_name}'s runtime answered {refused.status}: {refused.reason}"
        )

    def _session_uid(self, label: str) -> str:
        if label not in self._sessions:
            raise DeskRefused(f"No turn said anything in the session '{label}' yet.")
        return self._sessions[label][0]

    async def _say_in(self, person: Any, text: str, label: str) -> DeskAnswer:
        """A turn of a session on the runtime, with the person's own token; its first turn opens it."""
        from agent_runtimes.sessions.capability import SessionsRefused

        uid = self._sessions[label][0] if label in self._sessions else ""
        try:
            answered = await self._place(person.id).say(
                text,
                session_uid=uid,
                title=f"{self._case}: {label}",
                timeout=self.wait,
            )
        except SessionsRefused as refused:
            raise self._told(refused) from None
        if not uid:
            self._sessions[label] = (str(answered["session_uid"]), person.id)
        if answered["status"] != "completed":
            raise DeskRefused(
                f"{self.entry_name} did not answer {person.name} in the session '{label}' "
                f"({answered['status'] or 'no status'}): {answered['failure_cause'] or 'unsaid'}"
            )
        return DeskAnswer(str(answered["answer"]))

    def _wrote(self, author: Any) -> str:
        """Who wrote a person's message, as the benchmark names them; as the runtime does, for anybody else."""
        uid = str((author or {}).get("uid") or "") if isinstance(author, dict) else ""
        person = self.persons.get(self._subjects.get(uid, ""))
        if person is not None:
            return str(person.name)
        if not uid:
            return "(author unsaid)"
        return str(author.get("name") or author.get("handle") or uid)

    async def session(self, act: str, person: Any, turn: Any) -> SessionSaid:
        """Pause, resume or read a session on the runtime with a person's own token: the runtime says whether they may.

        Parameters
        ----------
        act : str
            ``pause``, ``resume`` or ``read``.
        person : BenchmarkPerson
            Who does it.
        turn : BenchmarkTurn
            The turn: its ``session`` is the label.

        Returns
        -------
        SessionSaid
            The session as the runtime answers it.

        Raises
        ------
        DeskDenied
            The runtime refused it to the person, in its sentence.
        """
        from agent_runtimes.commands.sessions import said_turns
        from agent_runtimes.sessions.capability import SessionsRefused

        uid = self._session_uid(turn.session)
        place = self._place(person.id)
        address = place.address_of(uid)
        try:
            if act == "pause":
                paused = await place.pause(uid)
                return SessionSaid(address, str(paused.get("state") or ""))
            if act == "resume":
                resumed = await place.resume(uid)
                return SessionSaid(
                    str(resumed.get("address") or address),
                    str(resumed.get("state") or ""),
                    replayed=int(resumed.get("replayed") or 0),
                )
            thread = await place.messages(uid)
        except SessionsRefused as refused:
            raise self._told(refused) from None
        text = "\n".join(
            f"{self._wrote(said['author']) if said['role'] == 'user' else self.entry_name}: {said['text']}"
            for said in said_turns(thread.get("messages") or [])
        )
        return SessionSaid(
            str(thread.get("address") or address),
            str(thread.get("state") or ""),
            text=text,
        )

    async def rule(self, person: Any, turn: Any) -> str:
        """Set one tool's rule at Agent Server with a person's own token; Agent Server says whether they may.

        Parameters
        ----------
        person : BenchmarkPerson
            Who sets it.
        turn : BenchmarkTurn
            The turn: its ``rule``.

        Returns
        -------
        str
            What the level says of the tool now.

        Raises
        ------
        DeskDenied
            Agent Server refused it to the person, in its sentence.
        DeskRefused
            The level's subject is not known here, or Agent Server did not answer.
        """
        from urllib.parse import quote

        import httpx
        from agentspecs.benchmarks import rule_words

        rule = turn.rule
        token = self.tokens[person.id]
        subject = {
            "organization": self.organization_uid,
            "team": self.team_uids.get(rule.team, ""),
            "personal": subject_of(token),
        }[rule.level]
        if not subject:
            raise DeskRefused(
                f"On Datalayer a rule is set on the {rule.level}'s own layer, and its uid is not said here "
                "(--organization UID, --team NAME=UID)."
            )
        path = f"{PERMISSIONS_PATH}/{rule.level}/{quote(subject, safe='')}/{quote(rule.tool, safe='')}"

        def put() -> Any:
            with httpx.Client(
                base_url=self.ai_agents_url, timeout=30.0, transport=self._transport
            ) as client:
                return client.put(
                    path,
                    json={"decision": rule.decision},
                    headers={"Authorization": f"Bearer {token}"},
                )

        try:
            answered = await asyncio.to_thread(put)
        except httpx.HTTPError as error:
            raise DeskRefused(
                f"Agent Server did not answer ({type(error).__name__})."
            ) from None
        if answered.status_code >= 300:
            try:
                detail = answered.json().get("detail")
            except ValueError:
                detail = None
            said = str(detail or answered.text[:200])
            if answered.status_code in DENIED_STATUSES:
                raise DeskDenied(f"{person.name} may not set it: {said}")
            raise DeskRefused(f"Agent Server answered {answered.status_code}: {said}")
        # Every gateway reads a changed layer within the time it keeps one.
        await asyncio.sleep(self.settle_seconds)
        return f"Set: {rule_words(rule.model_dump())}."

    async def end(self) -> None:
        """Delete the sessions the case opened, each person's own conversation among them, with its opener's token: nothing of a rehearsal stays listed.

        One that could not be deleted is left: the next rehearsal opens new ones.
        """
        from agent_runtimes.sessions.capability import SessionsRefused

        opened = [
            *self._sessions.values(),
            *((uid, person) for person, uid in self._own_sessions.items()),
        ]
        for uid, opener in opened:
            try:
                await self._place(opener).delete(uid)
            except SessionsRefused:
                continue
        self._sessions = {}
        self._own_sessions = {}


def same_tool(called: str, named: str) -> bool:
    """Whether a tool called is the one named: by name, by its name on its server, or by pattern."""
    bare = called.split("__", 1)[1] if "__" in called else called
    return (
        named in (called, bare)
        or fnmatchcase(bare, named)
        or fnmatchcase(called, named)
    )


__all__ = [
    "APPROVAL_SOURCE",
    "BriefSimulator",
    "Call",
    "CloudDesk",
    "Desk",
    "DeskAnswer",
    "DeskDenied",
    "DeskRefused",
    "HOLD_SOURCE",
    "Hold",
    "LocalDesk",
    "ModelSimulator",
    "PERSONA_TOKEN_VARIABLE",
    "RESUME_LINE",
    "SESSIONS_ADDRESS",
    "SessionSaid",
    "Settlement",
    "Simulator",
    "persona_token_variable",
    "persona_tokens",
    "same_tool",
    "subject_of",
    "unsigned_token",
]
