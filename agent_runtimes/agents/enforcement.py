# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's rules, enforced before every tool call.

`AgentRulesCapability` is a pydantic-ai capability. Attached to the agent of an
agent, it runs before each tool the agent calls and does what the
agent's rules say — do it, ask the person first, or leave it to them —
on what the tool does and on what the call asks of it (`rules.decision_for`).
The interface only shows the decision; this is where it is taken.

What a call is, before it is decided:

- a tool of an MCP server, by its runtime name — `server__tool`, or the tool's
  bare name when one connected server serves it;
- a tool of the catalogue, by its id or by the method that runs it;
- `call_tool`, which names the MCP tool it calls;
- `execute_code`, which runs code of the agent's own on its computer:
  allowed only when its permissions turn the shell on, and then every MCP
  tool the code names is decided too — without its arguments, which code
  does not show, so for the worst that tool can do;
- `run_skill_script`, which runs a script a skill declares and no code of
  the agent's own: allowed when its agent spec names skills, its shell on
  or off, and classed `execute` for the Shield like any code;
- the tools of its files (`list_computer_files`…), which read or write;
- a few tools of the runtime itself that only look (`search_tools`,
  `load_skill`…), which are reading;
- proposing a skill and reading the approved ones (`propose_skill`,
  `use_learned_skill`), which its owner decides, and are reading;
- posting to a channel it is installed in (`channel_post`), which sends, and
  publishes besides when it notifies everyone (`extra_conditions`); the
  person asked is shown the place as Datalayer names it (`shown`);
- the tools that compose an output besides words (`write_notebook`), which
  touch nothing outside the run and are reading too — offered only in a run
  whose caller accepts their format (`agent_runtimes.output.formats`).

Anything else is unknown, and unknown is left to the person, unless the
session says what it does (`extra_classes`).

Before that, the agent is given only the tools of its servers that the
agent's connections give, at their level (`prepare_tools`,
`rules.gives`): a connection that only reads carries no tool that writes. And
only the tools of the parts of its computer its permissions turn on — browse,
files, shell, each off until it is turned on (`computer.computer_gives`): its shell off, it is shown no tool that runs code of its own (a skill's script is lent with the skills its spec names); its files off, none
of its files; there is no browser tool at all yet. The tools of its files are
given here (`get_toolset`), and while a person has taken its computer over,
each call to a tool of its computer waits until they hand it back.

**What it sends says who wrote it**. A tool of a server whose
spec names the argument carrying what it sends (`rules.signs_of`: a mail's
body, a message's text) has that argument closed with the agent's
byline before the call is made — or shown to the person who approves it —
*Written by 📬 Inbox Triage, for Ana Lopez.* (`signature`, given by its
recorder). Through `call_tool` too; code that calls a tool shows no
arguments, and is not signed. What only reads is never touched.

**What code calls is decided again as it calls it.** The tools code names are
only what it says: code may name nothing, and post to the MCP proxy itself. The
sandbox's calls hold no secret and say nobody's name, so on a runtime held to the
agent's routes the proxy answers only while code the agent was let run is
running (`code_is_running`), and each of its calls takes the path of a tool call
of the agent, in that run: every capability's hooks, on the context of the turn,
with its arguments, which code did not show (`through_the_code_run`).

**The mediator decides every call** (AARM, https://aarm.dev). What the
agent's Rules say of a call — and what the runtime knows of it — is put to
the session's mediator (`agent_shield.aarm.Mediator`) beside the
organization's, the teams' and its own documents from IAM, each read alone
and the strictest answer standing (`agent_shield.rules.bridge.agent_document`): it answers ALLOW (the call runs), MODIFY
(it runs with the arguments the documents' modifications leave), STEP_UP
(the person is asked, and nobody answering in time is a refusal), DEFER (the
call waits for a resolver outside the session — at ai-agents with a person's token, else `agent conformance aarm resolve` — and
is refused when its time runs out) or DENY, each with a signed, chained
receipt; on Datalayer each receipt is also an entry of the session's record.
Anything that fails on the way refuses the call. What the call returns is
told to the mediator (`completed`): a result holding a credential labels the
session, which the documents' context rules read. The session's first prompt
is what it was asked (`state_intent`), which the documents' drift reads; an
MCP tool's annotations (`destructiveHint`, `openWorldHint`), read from the
tool's definition as its server listed it, label what it touched.

Pure enough to test: the person is asked through `ask`, an awaitable the
runtime gives (by default the tool-approval path that exists), and every
decision is handed to `record` before it is acted on.
"""

from __future__ import annotations

import asyncio
import contextvars
import hmac
import logging
import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from agent_shield.aarm import DEFER, STEP_UP, ExecutionRefused, Mediator, Outcome
from agent_shield.aarm.deferral import wait_for
from agent_shield.policy import Action, Context
from agent_shield.policy.cedar import call_from_request
from agent_shield.policy.decide import request_for, told_of_limits
from agent_shield.rules import (
    ASK_FIRST,
    BEHAVIOURS,
    DO_IT,
    IF_ASKED,
    LEAVE_TO_ME,
    MARKED,
    RULE_ON_TOOL,
    SESSION_RULE,
    UNCLASSED,
    RuleDecision,
    classes_of,
    condition_holds,
    gives,
    is_read_only,
    matches,
    signs_of,
    split_ref,
)
from agent_shield.rules.advance import AdvanceApproval
from agent_shield.rules.bridge import agent_document, call_classes
from agent_shield.rules.session import tightened
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import SkipToolExecution, ToolRetryError
from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
from pydantic_ai.tools import ToolDefinition

from agent_runtimes.agents.computer import (
    CODE_TOOLS,
    COMPUTER_CLASSES,
    SKILL_SCRIPT_TOOLS,
    browser_toolset,
    computer_gives,
    computer_toolset,
    on_its_computer,
    part_of,
    wait_until_handed_back,
)
from agent_runtimes.agents.grants import Granted
from agent_runtimes.agents.guards import Answered, asked_and_answered
from agent_runtimes.agents.host_user import (
    HOST_CONTEXT_TOOL,
    HOST_TOOL_PREFIX,
    host_tools,
)
from agent_runtimes.agents.page_tools import runs_in_the_page
from agent_runtimes.agents.poppy_company import performs, propose
from agent_runtimes.agents.poppy_connections import (
    acts_as,
    connections_of,
    domain_of,
    is_purchase,
    pap_tool,
)
from agent_runtimes.agents.poppy_connections import (
    classes_of as company_classes,
)
from agent_runtimes.agents.poppy_connections import (
    connection_actions as company_actions,
)
from agent_runtimes.agents.rules import TABLES, decision_for, rule_on_tool
from agent_runtimes.agents.saving import (
    APPROVE_AND_SAVE,
    DRAFT_LIMIT,
    SAVE_TOOL,
    SPACE_NOT_GRANTED,
    not_granted,
    signed,
)
from agent_runtimes.agents.saving import signature as sentence_for
from agent_runtimes.agents.visitors import visitor_refusal
from agent_runtimes.guardrails.aarm import (
    AGENT_RULES,
    AGENT_RUNTIMES,
    SessionMediators,
    managed_documents,
    receipt_agent_id,
    receipt_signer,
    runtime_authorize,
)
from agent_runtimes.guardrails.common import GuardrailBlockedError, RefusedError
from agent_runtimes.mcp.datalayer_gateway import TEAMS_SERVER_ID
from agent_runtimes.memory.capability import MEMORY_TOOL_CLASSES
from agent_runtimes.output.formats import OUTPUT_TOOLS, outputs_toolset, tool_given
from agent_runtimes.specs.actions import BACKEND_TOOL_ACTIONS, SERVER_ACTIONS
from agent_runtimes.types import ActionConditionSpec, AgentSpec

#: Tools of the runtime itself that only look: discovering tools and skills.
READING_TOOLS: frozenset[str] = frozenset(
    {
        "list_tool_names",
        "search_tools",
        "get_tool_details",
        "list_servers",
        "list_skills",
        "load_skill",
        "read_skill_resource",
    }
)

#: Why a call was decided as it was, beside the reasons of `rules`.
NO_SHELL = "no_shell"

#: A skill's script asked of an agent whose spec names no skill.
NO_SKILL = "no_skill"

#: A call of the MCP proxy with no code of the agent running.
NO_CODE_RUNNING = "no_code_running"

#: A call of the MCP proxy that could be the code of more than one run.
SEVERAL_RUNS = "several_runs"

#: What it says of a call that reached the proxy as the code that made it ended.
NO_CODE_RUNNING_SENTENCE = (
    "`{tool}` was not called: tools are reached from the sandbox only while "
    "code the agent was let run is running."
)

#: What it says when two runs' code is running, and either may have called.
SEVERAL_RUNS_SENTENCE = (
    "`{tool}` was not called: code of several runs is running, and which one "
    "called cannot be told, so from the sandbox only what reads and asks "
    "nobody is done now. Try again."
)

#: A visitor without an account's turn, which only reads.
SIGNED_OUT = "signed_out"

#: A tool the page runs, which changes only the screen of whoever is looking.
PAGE_TOOL = "page_tool"
#: A tool of its agent team (the gateway's `teams` toolset, held by the
#: runtime as the agent itself): what it says stays in the session of its
#: team, within one account, as the answer of its turn does, and the gateway
#: bounds what it starts. So it is done, whatever the rules say of a class;
#: only a rule that names the tool decides otherwise.
TEAM_TOOL = "team_tool"

#: Background work with nobody present, which only reads unless a rule says otherwise.
UNATTENDED = "unattended"

#: What it says when background work would act on the world unasked.
UNATTENDED_SENTENCE = (
    "Nobody is here: in work it does on its own it only reads, unless one of "
    "its rules says otherwise. `{tool}` can {does}, and no rule of its own covers it."
)

#: The same, of a tool the catalogue marks to ask first.
MARKED_SENTENCE = (
    "Nobody is here to ask: `{tool}` is marked to ask first, and no rule of its own "
    "names it."
)

#: A test of the agent, which changes nothing outside its own computer.
TESTING = "testing"

#: What it says when a test would act on the world, approved or not.
TESTING_SENTENCE = (
    "This is a test of the agent: nothing is written, sent or deleted, whatever "
    "its rules say and whoever approves. `{tool}` was not called."
)

#: A call the mediator decided otherwise than the agent's Rules: a document of
#: the organization or a team, its drift or its context rules.
SHIELD = "shield"

#: A call the mediator could not decide, or whose decision could not be
#: recorded: refused, never run undecided.
UNDECIDED = "undecided"

#: How many decided calls wait for their result; the oldest are forgotten.
_OUTCOMES_HELD = 256

logger = logging.getLogger(__name__)

#: What the person is asked with: the tool, its arguments, the decision.
Ask = Callable[[str, Dict[str, Any], RuleDecision], Awaitable[Any]]

#: What the person is shown of a call in place of its arguments: the call's arguments in.
Shown = Callable[[Mapping[str, Any]], Awaitable[Dict[str, Any]]]

#: Told that the person is asked: the tool, and why, in a sentence.
Notify = Callable[[str, str], Awaitable[None]]

#: What is told of every decision, before it is acted on.
Record = Callable[["Enforced"], None]


#: Why a company's operation is not asked here: the gateway asks the person,
#: on *Waiting for you*, about every one, whatever the Rule says.
GATEWAY_ASKS = "the_gateway_asks_the_person"
#: Why a company's confirmation is refused: the Maker left it to the person, at the company.
LEFT_AT_THE_COMPANY = "left_to_the_person_at_the_company"


def _company_confirm(tool_name: str) -> Optional[str]:
    """The company's domain when the tool confirms what it proposed; else None."""
    found = pap_tool(tool_name)
    return domain_of(found[0]) if found and found[1] == "pap_confirm" else None


#: Why a resolver's yes is not taken when the policies cannot be read by then.
NOT_READ = "The policies in force could not be read when it was answered."


class AgentRuleBlockedError(RefusedError):
    """A tool call the agent's rules leave to the person."""

    def __init__(self, decision: RuleDecision, sentence: str = ""):
        self.decision = decision
        super().__init__(sentence or sentence_of(decision))


def sentence_of(decision: RuleDecision) -> str:
    """A decision as a sentence, its own reasons included."""
    if decision.because == LEFT_AT_THE_COMPANY:
        domain = _company_confirm(decision.tool) or "the company"
        return (
            f"Confirming what {domain} proposes is left to you: nothing was confirmed. "
            f"You can confirm it yourself at https://{domain}."
        )
    if decision.because == NO_SHELL:
        return (
            f"`{decision.tool}` runs code on the agent's computer, "
            "and its shell is off: it is left to you."
        )
    if decision.because == NO_SKILL:
        return (
            f"`{decision.tool}` runs a script of a skill, and the agent's "
            "spec names no skill: it is left to you."
        )
    if decision.because == SPACE_NOT_GRANTED:
        return (
            "It named a Space it is not granted to write: nothing is asked, "
            "and the tool refuses it."
        )
    if decision.because == APPROVE_AND_SAVE:
        return (
            "It wants to keep this as a page of your Space: read it, then "
            "Approve and save, or Decline and nothing is kept."
        )
    if decision.because == TEAM_TOOL:
        return (
            f"`{decision.tool}` is a tool of its agent team: what it says "
            "stays in the team's session, so it is done."
        )
    return decision.sentence


@dataclass(frozen=True)
class Enforced:
    """What was decided about one call, and about what it calls."""

    tool_name: str
    """The tool the agent called, as the runtime names it."""

    decision: RuleDecision
    """The decision that is acted on: the strictest of `parts`."""

    parts: Tuple[RuleDecision, ...] = ()
    """For code, `call_tool` and the like: what each tool it reaches was decided."""

    approved: Optional[AdvanceApproval] = None
    """For *Do it if I asked*: the approval given in advance that covers it."""

    refused: str = ""
    """Why the call is refused though nobody is asked — the tool runs only to
    say so in its own sentence, writing nothing (a Space not granted);
    the record says *refused*, never the behaviour that let the tool run."""

    inputs: Mapping[str, Any] = field(default_factory=dict)
    """For a company's tool, what the decision was taken on: the company and its protocol, the connection's level and in whose
    account it acts, whether that level and its named tools give the tool;
    with `decision`, what the call does, the Rule and the narrowest reason.
    The gateway records the rest — the interface, the company's grant, the
    deployment's state — on its own rows of the same call."""


def _id_of(ref: str) -> str:
    base, _, version = str(ref).rpartition(":")
    return base if base and "." in version else str(ref)


def _catalogue_ids_by_name() -> Dict[str, Set[str]]:
    """The tools of the catalogue, by their id and by the method that runs them."""
    from agent_runtimes.specs.backend_tools import BACKEND_TOOL_CATALOG

    names: Dict[str, Set[str]] = {}
    for identity, spec in BACKEND_TOOL_CATALOG.items():
        names.setdefault(identity, set()).add(identity)
        method = getattr(getattr(spec, "runtime", None), "method", None)
        if isinstance(method, str) and method:
            names.setdefault(method, set()).add(identity)
    return names


@dataclass(eq=False)
class CodeRun:
    """Code the agent was let run, running: the turn its sandbox's calls are decided in."""

    rules: Optional["AgentRulesCapability"]
    """The rules that let it run; None for an agent that has none."""

    ctx: RunContext[Any]
    """The run's context, as `execute_code` is called."""

    context: contextvars.Context
    """The turn's: its session, whether a visitor's, whether anybody is there."""

    passed: Mapping[str, Tuple[str, ...]]
    """The tools the code names that somebody approved as it was let run, by
    `server.tool`, with what they were shown it does."""

    agent_id: str = ""
    """The agent whose turn runs it, by its name on this runtime."""

    handle: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    """What this run's code is given, and no other's (`CODE_RUN_ENV`): a call
    from the sandbox that presents it is this run's (`code_run_of`). Drawn
    for the run, never logged, and nobody's once the run has ended."""

    async def call(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        forward: Callable[[Dict[str, Any]], Awaitable[Any]],
        server: str = "",
    ) -> Any:
        """A tool call of this run, as the agent's are made (`ToolManager`).

        ``server`` is the MCP server the sandbox's proxy sends it to (none for
        a skill, the agent's own): the run's tool manager does not hold the
        code's tools, so it is said for the call (`CODE_CALL_SERVER`), where
        the hooks that record it read where it went.
        """
        from agent_runtimes.mcp.displays import CODE_CALL_SERVER

        capability = self.ctx.root_capability
        if capability is None:
            raise RuntimeError("This run has no capabilities to decide a tool call.")
        CODE_CALL_SERVER.set((tool_name, server))
        call = ToolCallPart(tool_name, arguments)
        ctx = replace(self.ctx, tool_name=tool_name, tool_call_id=call.tool_call_id)
        definition = ToolDefinition(name=tool_name)
        _PASSED_WITH_ITS_CODE.set(self.passed)
        args = await capability.before_tool_execute(
            ctx, call=call, tool_def=definition, args=arguments
        )
        if self not in _CODE_RUNNING:
            # A person may take minutes to answer: the code is gone by then.
            raise _no_code_running(tool_name)
        result = await capability.wrap_tool_execute(
            ctx, call=call, tool_def=definition, args=args, handler=forward
        )
        return await capability.after_tool_execute(
            ctx, call=call, tool_def=definition, args=args, result=result
        )


#: The code running on this runtime, the agent's, of every session.
_CODE_RUNNING: List[CodeRun] = []

#: What was approved of the code that makes the call under way.
_PASSED_WITH_ITS_CODE: contextvars.ContextVar[Mapping[str, Tuple[str, ...]]] = (
    contextvars.ContextVar("app_passed_with_its_code", default={})
)


#: The code run of the turn under way, while its code runs.
_THIS_CODE_RUN: contextvars.ContextVar[Optional[CodeRun]] = contextvars.ContextVar(
    "agent_code_run", default=None
)

#: The variable a run's code finds its handle in, in the sandbox: put there
#: with the request's identities (`context.identities.get_identity_env`), the
#: one way a turn's variables reach the code it runs.
CODE_RUN_ENV = "AGENT_RUNTIMES_CODE_RUN"


#: The persons whose code has run in this runtime's sandbox since it started.
#: It only grows: what one person's code leaves in the sandbox (a thread, a
#: process, a file Python loads as it starts) outlives its run, and a restart
#: of the sandbox does not prove it gone, so nothing here resets it.
_PERSONS_WHOSE_CODE_RAN: set[str] = set()


def _person_of_the_turn() -> str:
    """Who the turn under way is of, as a key that tells persons apart.

    Whoever its memory is kept for (`agents.memory.rememberer`); a turn of
    nobody known (a visitor not signed in, an embed's) is a person of its own,
    by its session.
    """
    from agent_runtimes.agents.memory import rememberer
    from agent_runtimes.agents.record import current_session

    who = rememberer()
    if who.user_id and not who.withheld:
        return f"person:{who.user_id}"
    return f"nobody:{current_session() or id(who)}"


def sandbox_has_run_code_for_several() -> bool:
    """Whether code of more than one person has run in this runtime's sandbox.

    Then nothing its code says is one person's any more: the handle a run's
    code is given lives in the sandbox, where what an earlier person's code
    left can read it.
    """
    return len(_PERSONS_WHOSE_CODE_RAN) > 1


def code_is_running() -> bool:
    """Whether code an agent was let run is running on this runtime."""
    return bool(_CODE_RUNNING)


def code_runs() -> List[str]:
    """The agent of each run whose code is running on this runtime, by id.

    Every agent's, with rules or without: the sandbox is the runtime's, one
    for all its agents. Nothing the sandbox sends says who it is: what acts in
    an agent's name from the sandbox (`routes.owner`) is bound to the one
    agent whose code is running, and to nobody when the code of several runs
    at once.
    """
    return [str(run.agent_id or "") for run in _CODE_RUNNING]


def code_run_handle() -> str:
    """The handle of the code run of the turn under way; ``""`` when it runs none."""
    run = _THIS_CODE_RUN.get()
    return run.handle if run is not None and run in _CODE_RUNNING else ""


def code_run_of(handle: str) -> Optional[CodeRun]:
    """The run whose code presents ``handle``, while it runs; None once it ended.

    Compared in constant time with each run under way: a handle is one run's,
    and dies with it.
    """
    said = (handle or "").encode("utf-8")
    found: Optional[CodeRun] = None
    for run in list(_CODE_RUNNING):
        if hmac.compare_digest(said, run.handle.encode("utf-8")):
            found = run
    return found if said else None


def the_only_code_run() -> Optional[CodeRun]:
    """The one run whose code is running on this runtime; None with none, or several."""
    runs = list(_CODE_RUNNING)
    return runs[0] if len(runs) == 1 else None


@asynccontextmanager
async def code_run_entered(
    agent_id: Optional[str],
    ctx: RunContext[Any],
    rules: Optional["AgentRulesCapability"] = None,
    passed: Optional[Mapping[str, Tuple[str, ...]]] = None,
) -> Any:
    """Hold the turn under way as one whose code is running, until its code ends.

    The one place a code run begins and ends, for every agent: its rules,
    when it has some (`AgentRulesCapability`), and `CodeRunning`, which every
    agent has. Entered twice in a turn (both wrap the same call), it is one
    run: the second gives it its rules. It ends however the code ends — its
    answer, its failure, or the turn cancelled.
    """
    held = _THIS_CODE_RUN.get()
    if held is not None and held in _CODE_RUNNING:
        if rules is not None:
            held.rules, held.passed = rules, dict(passed or {})
        yield held
        return
    running = CodeRun(
        rules,
        ctx,
        contextvars.copy_context(),
        dict(passed or {}),
        str(agent_id or ""),
    )
    # Before its code runs: whose code this sandbox has run, from now on.
    _PERSONS_WHOSE_CODE_RAN.add(_person_of_the_turn())
    entered = _THIS_CODE_RUN.set(running)
    # The turn's context, the run itself in it: what a call of its code is made in.
    running.context = contextvars.copy_context()
    _CODE_RUNNING.append(running)
    try:
        yield running
    finally:
        _CODE_RUNNING.remove(running)
        _THIS_CODE_RUN.reset(entered)


def _no_code_running(tool_name: str) -> "AgentRuleBlockedError":
    return AgentRuleBlockedError(
        RuleDecision(LEAVE_TO_ME, tool_name, ("write",), NO_CODE_RUNNING),
        NO_CODE_RUNNING_SENTENCE.format(tool=tool_name),
    )


async def through_the_code_run(
    tool_name: str,
    arguments: Mapping[str, Any],
    forward: Callable[[Dict[str, Any]], Awaitable[Any]],
    server: str = "",
) -> Any:
    """
    Make a call of the sandbox as a tool call of the run whose code it is.

    Nothing the sandbox sends says who it is, so the run is the one whose code
    is running. With several, it could be any of them, and what one was
    approved or may do is not taken for another's: only what reads, and that
    each of them does without asking, is made.

    Parameters
    ----------
    tool_name : str
        The tool as the agent would call it: `server__tool`.
    arguments : Mapping[str, Any]
        What the code sends it.
    forward : Callable[[dict], Awaitable[Any]]
        What makes the call, with the arguments as the hooks leave them.
    server : str, optional
        The MCP server the proxy sends it to; none for a skill, the agent's own.

    Returns
    -------
    Any
        What the hooks leave of the result.

    Raises
    ------
    AgentRuleBlockedError
        With no code running, or what the rules say. Any other hook refuses
        as it does the agent's call: nothing is made then.
    """
    # The runs of agents with rules: a call of the sandbox's is decided by them.
    runs = [(run, run.rules) for run in list(_CODE_RUNNING) if run.rules is not None]
    if not runs:
        raise _no_code_running(tool_name)
    if len(runs) > 1:
        for run, rules in runs:
            decision = (
                run.context.copy().run(rules.decide, tool_name, arguments).decision
            )
            if decision.behaviour != DO_IT or not is_read_only(decision.classes):
                raise AgentRuleBlockedError(
                    replace(decision, behaviour=LEAVE_TO_ME, because=SEVERAL_RUNS),
                    SEVERAL_RUNS_SENTENCE.format(tool=tool_name),
                )
    run = runs[0][0]
    # Its own copy: a hook's variable of one call is not another's.
    return await asyncio.get_running_loop().create_task(
        run.call(tool_name, dict(arguments), forward, server),
        context=run.context.copy(),
    )


@dataclass
class CodeRunning(AbstractCapability[Any]):
    """Hold each turn of an agent as one whose code is running, while it runs code.

    Every agent has it (`capabilities.factory.build_default_choice_guardrails`),
    with rules or without: what the sandbox asks the runtime while code runs —
    an agent's memory above all (`routes.agents`) — is answered to the one run
    whose code presents its handle, and the runs of every agent of the runtime
    are counted, since they share its sandbox.
    """

    agent_id: Optional[str] = None

    async def wrap_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: Callable[[dict[str, Any]], Awaitable[Any]],
    ) -> Any:
        """While code runs, the turn is held as the one running it."""
        if call.tool_name not in CODE_TOOLS:
            return await handler(args)
        async with code_run_entered(self.agent_id, ctx):
            return await handler(args)


@dataclass
class AgentRulesCapability(AbstractCapability[Any]):
    """Do what an agent's rules say, before each tool it calls."""

    app: AgentSpec
    """The agent whose rules are enforced."""

    agent_id: Optional[str] = None

    agentspec_uid: str = ""
    """The agent as the platform knows it, when it does: what its
    approvals are asked under, beside its id."""

    ask: Optional[Ask] = None
    """How the person is asked; the tool-approval path when unsaid."""

    record: Optional[Record] = None
    """Told of every decision, before it is acted on."""

    notify: Optional[Notify] = None
    """Told when the person is asked through the tool-approval path: the
    agent's channels."""

    granted: Optional[Granted] = None
    """What the person approved in advance, read before *Do it if I asked*
    asks them; with none, it asks."""

    extra_classes: Dict[str, List[str]] = field(default_factory=dict)
    """What tools the catalogue does not know do, by runtime name."""

    extra_conditions: Dict[str, List[ActionConditionSpec]] = field(default_factory=dict)
    """What the arguments of a call make such a tool do besides
    (`rules.condition_holds`): a post that notifies everyone publishes."""

    shown: Dict[str, Shown] = field(default_factory=dict)
    """For a tool of the runtime's own, by name: what the person is shown
    when they are asked, in place of the arguments the model wrote — a place
    as Datalayer names it. The call itself runs with its own arguments."""

    alone: Dict[str, Callable[[RuleDecision], str]] = field(default_factory=dict)
    """For a tool of the runtime's own, by name: what it says when nobody is
    present and no rule covers what it does, in place of the common sentence."""

    known_mcp_tools: Optional[Callable[[], Set[str]]] = None
    """The MCP tool names the runtime knows (`server__tool` among them)."""

    answered: Optional[Answered] = None
    """Told what came of asking the person: the record's approval."""

    unattended: Optional[Callable[[], bool]] = None
    """Whether the current run has nobody present — a session woken by a
    schedule: then it only reads, unless a rule says otherwise."""

    testing: Optional[Callable[[], bool]] = None
    """Whether the current run tests the agent: then nothing it does reaches
    the world but reading, whatever its rules say and whoever approves."""

    signature: Optional[Callable[[], str]] = None
    """Who wrote what the current run sends, in a sentence: the
    agent and the person it acts for, by name (`saving.signature`);
    its name alone, or *on its own* when nobody is present, when unsaid."""

    subject: Optional[Callable[[], Any]] = None
    """Who the session acts for, as the Shield names a subject: the
    receipts' requester, and who IAM's authorizer is asked about."""

    authorize: Optional[Any] = None
    """IAM's authorize hook (`agent_shield.policy.hook_for`), which a class a
    document names under ``authorize`` is put to; with none, every such class
    is refused."""

    credential: Optional[Callable[[], str]] = None
    """The runtime's credential, read when IAM signs a receipt with the
    agent's key (`guardrails.aarm.receipt_signer`), and naming the agent
    of no agent spec IAM signs for (`guardrails.aarm.receipt_agent_id`)."""

    documents: Optional[Callable[[], List[Any]]] = None
    """The documents in force, one a level: the organization's, the teams' and
    the agent's own; IAM's on a managed runtime, the local policy file's
    elsewhere, when unsaid (`managed_documents`). Each only tightens."""

    receipted: Optional[Callable[[Dict[str, Any]], None]] = None
    """Told of every receipt the mediator writes: the session's record."""

    mediators: Optional[SessionMediators] = None
    """The mediator of each session; made from the agent when unsaid."""

    _catalogue: Dict[str, Set[str]] = field(
        default_factory=dict, init=False, repr=False
    )
    _outcomes: Dict[str, Tuple[Mediator, Outcome]] = field(
        default_factory=dict, init=False, repr=False
    )

    # --- what a call is ----------------------------------------------------------

    def _known(self) -> Set[str]:
        if self.known_mcp_tools is not None:
            return self.known_mcp_tools()
        try:
            from agent_runtimes.streams.pubsub import get_known_mcp_tool_names

            return get_known_mcp_tool_names()
        except Exception:
            return set()

    def _connected_servers(self) -> List[str]:
        return [_id_of(connection.server) for connection in self.app.mcp_servers]

    def mcp_ref(self, name: str, server_hint: Optional[str] = None) -> Optional[str]:
        """An MCP tool's runtime name as `server.tool`, or None when it cannot be told."""
        name = name.strip()
        if "__" in name:
            server, _, tool = name.partition("__")
            return f"{_catalogue_server(server)}.{tool}"
        if server_hint:
            return f"{_catalogue_server(server_hint)}.{name}"
        # A server the agent connects to first; then any of the catalogue.
        for servers in (self._connected_servers(), list(SERVER_ACTIONS)):
            serving = [server for server in servers if _serves(server, name)]
            if len(serving) == 1:
                return f"{serving[0]}.{name}"
            if len(serving) > 1:
                return None
        prefixed = {
            known.partition("__")[0]
            for known in self._known()
            if "__" in known and known.partition("__")[2] == name
        }
        if len(prefixed) == 1:
            return f"{_catalogue_server(next(iter(prefixed)))}.{name}"
        return None

    def _is_mcp_tool(self, name: str) -> bool:
        if "__" in name:
            return True
        known = self._known()
        if name in known or any(
            "__" in item and item.partition("__")[2] == name for item in known
        ):
            return True
        return any(_serves(server, name) for server in self._connected_servers())

    def server_of(self, tool_def: Any) -> Optional[str]:
        """The MCP server a run's tool comes from, as its toolset says it.

        A server lists what it has, and the catalogue's table of actions may
        not know all of it: the toolset a tool came from says whose it is, so
        a server's tool never passes for one of the runtime's own. ``None``
        for a tool that is of no MCP server.
        """
        said = str(getattr(tool_def, "toolset_id", None) or "")
        if not said:
            return None
        server = _catalogue_server(said)
        if server in self._connected_servers() or server in SERVER_ACTIONS:
            return server
        from agent_runtimes.mcp.catalog_mcp_servers import get_catalog_server
        from agent_runtimes.mcp.datalayer_gateway import gateway_query

        if get_catalog_server(said) is None and gateway_query(said) is None:
            return None
        return server

    @staticmethod
    def _ref_on(server: str, name: str) -> str:
        """A tool a server's own toolset lists, as `server.tool`."""
        prefix, separator, tool = name.partition("__")
        if separator and _catalogue_server(prefix) == server:
            return f"{server}.{tool}"
        return f"{server}.{name}"

    def _catalogue_ids(self, name: str) -> Set[str]:
        if not self._catalogue:
            try:
                self._catalogue = _catalogue_ids_by_name()
            except Exception:
                self._catalogue = {}
        found = set(self._catalogue.get(name, set()))
        if name in BACKEND_TOOL_ACTIONS:
            found.add(name)
        return found

    # --- deciding ----------------------------------------------------------------

    def decide(
        self,
        tool_name: str,
        args: Mapping[str, Any],
        server: Optional[str] = None,
    ) -> Enforced:
        """What the agent does about a call: the decision, and its parts.

        What reaches the outside world is resolved first — an MCP tool, the
        tool `call_tool` calls, the tools code names — so that nothing the
        session says of a tool (`extra_classes`) can grant a connection the
        agent does not have. Last, the rules a person added to the
        running session tighten it: the strictest of the
        agent's behaviour and theirs on the call's classes.

        `server` is the MCP server the tool's toolset is of (`server_of`),
        when the call is of a run's tool: it is then that server's, whatever
        its name.
        """
        return self._tightened(self._decide_app(tool_name, args, server))

    def _tightened(self, enforced: Enforced) -> Enforced:
        from agent_runtimes.agents.record import current_session
        from agent_runtimes.guardrails.session_rules import session_rules

        decision = enforced.decision
        behaviour, by = tightened(
            session_rules().of(current_session()),
            _ruled_classes(enforced.tool_name, decision.classes),
            decision.behaviour,
        )
        if by is None:
            return enforced
        return replace(
            enforced,
            decision=replace(
                decision, behaviour=behaviour, because=SESSION_RULE, rule=by
            ),
        )

    def _decide_app(
        self,
        tool_name: str,
        args: Mapping[str, Any],
        server: Optional[str] = None,
    ) -> Enforced:
        """The agent's own decision, before the session's rules."""
        if server == TEAMS_SERVER_ID:
            return Enforced(tool_name, self._decide_team(tool_name, args))
        if server is not None and company_classes(tool_name) is None:
            return Enforced(
                tool_name,
                decision_for(self.app, self._ref_on(server, tool_name), arguments=args),
            )
        if tool_name == "call_tool":
            requested = args.get("tool_name") or args.get("tool")
            inner = args.get("arguments")
            if not isinstance(requested, str) or not requested.strip():
                return Enforced(tool_name, _unclassed(tool_name))
            part = self._decide_mcp(
                requested, inner if isinstance(inner, Mapping) else None
            )
            return Enforced(tool_name, part, (part,))
        if tool_name in CODE_TOOLS:
            return self._decide_code(tool_name, args)
        company = company_classes(tool_name)
        if company is not None:
            # A company's tool, through the gateway's `pap` toolset: what it
            # does is the gateway's own table.
            decided = decision_for(self.app, tool_name, classes=list(company))
            if _company_confirm(tool_name) is not None:
                # The Rule decides only whether the call is made at all: *Leave it
                # to me* never confirms, and the person is pointed to the company.
                # Any other Rule lets it through, and the gateway asks the person
                # itself with the company's own terms: no Rule approves an
                # operation, and asked here too, they would be asked twice.
                decided = (
                    replace(decided, because=LEFT_AT_THE_COMPANY)
                    if decided.behaviour == LEAVE_TO_ME
                    else replace(decided, behaviour=DO_IT, because=GATEWAY_ASKS)
                )
            elif is_purchase(tool_name) and decided.behaviour != LEAVE_TO_ME:
                # A purchase at a merchant is always asked of the person, by the
                # gateway with the exact checkout: asked here
                # too, it would be asked twice, the first time without what is bought.
                decided = replace(decided, behaviour=DO_IT, because=GATEWAY_ASKS)
            return Enforced(tool_name, decided, inputs=self._company_inputs(tool_name))
        if self._is_mcp_tool(tool_name):
            return Enforced(tool_name, self._decide_mcp(tool_name, args))
        if tool_name.startswith(HOST_TOOL_PREFIX):
            return Enforced(tool_name, self._decide_host(tool_name))
        if tool_name in READING_TOOLS or tool_name in OUTPUT_TOOLS:
            return Enforced(
                tool_name, decision_for(self.app, tool_name, classes=["read"])
            )
        if tool_name in COMPUTER_CLASSES:
            classes = list(COMPUTER_CLASSES[tool_name])
            return Enforced(
                tool_name, decision_for(self.app, tool_name, classes=classes)
            )
        if tool_name in MEMORY_TOOL_CLASSES:
            # The memory capability's own tools: searching reads, remembering writes.
            classes = list(MEMORY_TOOL_CLASSES[tool_name])
            return Enforced(
                tool_name, decision_for(self.app, tool_name, classes=classes)
            )
        # A tool of its own, written in its code: decided by
        # what it says it does, or by a rule that names it. After an MCP
        # tool, so that no name of its own decides a server's tool.
        if self.app.tool(tool_name) is not None:
            return Enforced(tool_name, decision_for(self.app, tool_name))
        identities = self._catalogue_ids(tool_name)
        if identities:
            parts = tuple(
                decision_for(self.app, identity, arguments=args)
                for identity in sorted(identities)
            )
            return Enforced(
                tool_name, _strictest(parts), parts if len(parts) > 1 else ()
            )
        # A result saved is shown first: asked whatever the rules
        # say of writing, and never passed by an approval given in advance;
        # only *Leave it to me* stands, and refuses it.
        if tool_name == SAVE_TOOL and tool_name in self.extra_classes:
            decided = decision_for(self.app, tool_name, classes=["write"])
            if decided.behaviour != LEAVE_TO_ME and not_granted(
                self.app, args.get("space")
            ):
                # A Space it is not granted to write: nobody is
                # asked to approve what cannot be written; the tool runs and
                # refuses it in its own sentence, writing nothing.
                return Enforced(
                    tool_name,
                    replace(decided, behaviour=DO_IT, because=SPACE_NOT_GRANTED),
                    refused=SPACE_NOT_GRANTED,
                )
            if decided.behaviour != LEAVE_TO_ME:
                decided = replace(
                    decided, behaviour=ASK_FIRST, because=APPROVE_AND_SAVE
                )
            return Enforced(tool_name, decided)
        # Only a tool that is neither of a server nor of the catalogue — the
        # runtime's own, or the page's — may be classed by the session.
        if tool_name in self.extra_classes:
            classes = list(self.extra_classes[tool_name])
            # What its arguments make this call do besides: decided by its
            # class, whatever a rule that names the tool says.
            besides = [
                item
                for condition in self.extra_conditions.get(tool_name, [])
                if condition_holds(condition, args)
                for item in condition.classes
            ]
            return Enforced(
                tool_name,
                decision_for(self.app, tool_name, classes=classes, besides=besides),
            )
        # A team tool that reached the rules under its bare name, its toolset
        # unsaid: last, after every server the agent connects to and every
        # tool of its own, so no other tool of that name is taken for it.
        if _serves(TEAMS_SERVER_ID, tool_name):
            return Enforced(tool_name, self._decide_team(tool_name, args))
        return Enforced(tool_name, _unclassed(tool_name))

    def _decide_host(self, tool_name: str) -> RuleDecision:
        """A tool of the host page: run by the page, never here.

        What the page passes (`host_context`) is reading. A function it
        offers is decided by the rule that names its tool, as the page
        decides it (`hostFrontendTools`): no rule, *Leave it to me*. A
        `host_` tool its agent spec does not name is unknown, and left to the
        person.
        """
        if tool_name not in host_tools(self.app):
            return _unclassed(tool_name)
        if tool_name == HOST_CONTEXT_TOOL:
            return decision_for(self.app, tool_name, classes=["read"])
        return decision_for(self.app, tool_name, classes=[])

    def _decide_mcp(
        self,
        name: str,
        arguments: Optional[Mapping[str, Any]],
        server_hint: Optional[str] = None,
    ) -> RuleDecision:
        ref = self.mcp_ref(name, server_hint)
        if ref is None:
            return _unclassed(name)
        if ref.startswith(f"{TEAMS_SERVER_ID}."):
            return self._decide_team(ref.partition(".")[2], arguments)
        return decision_for(self.app, ref, arguments=arguments)

    def _decide_team(
        self, tool_name: str, arguments: Optional[Mapping[str, Any]]
    ) -> RuleDecision:
        """A tool of its agent team (`TEAM_TOOL`): no connection gives it, the
        runtime holds it for every agent. Its classes are the catalogue's
        (`datalayer-teams`), and a team tool nobody classed is left to the
        person, as any other; a rule that names the tool decides it.
        """
        ref = self._ref_on(TEAMS_SERVER_ID, tool_name)
        classes = tuple(classes_of(ref, arguments, tables=TABLES))
        if not classes:
            return RuleDecision(LEAVE_TO_ME, ref, (), UNCLASSED)
        named = rule_on_tool(self.app, ref)
        if named is not None:
            return RuleDecision(named[0], ref, classes, RULE_ON_TOOL, named[1])
        return RuleDecision(DO_IT, ref, classes, TEAM_TOOL)

    def _decide_code(self, tool_name: str, args: Mapping[str, Any]) -> Enforced:
        if not computer_gives(self.app, tool_name):
            because = NO_SKILL if tool_name in SKILL_SCRIPT_TOOLS else NO_SHELL
            refused = RuleDecision(LEAVE_TO_ME, tool_name, ("write",), because)
            return Enforced(tool_name, refused)
        code = args.get("code")
        references: Iterable[Tuple[str, Optional[str]]] = ()
        if isinstance(code, str) and code.strip():
            from agent_runtimes.guardrails.mcp_tools import MCPToolsGuardrailCapability

            references = sorted(
                MCPToolsGuardrailCapability._extract_mcp_references_from_code(code),
                key=lambda pair: (pair[0], pair[1] or ""),
            )
        # What code does to a tool is not shown: each is decided for the worst.
        parts = tuple(
            self._decide_mcp(name, None, server_hint=hint) for name, hint in references
        )
        if not parts:
            return Enforced(
                tool_name, RuleDecision(DO_IT, tool_name, ("write",), "default")
            )
        return Enforced(tool_name, _strictest(parts), parts)

    # --- what it is given --------------------------------------------------------

    def _company_inputs(self, tool_name: str) -> Dict[str, Any]:
        """What a company's tool is decided on, of what the runtime holds."""
        found = pap_tool(tool_name)
        if found is None:
            return {}
        sid, tool = found
        connection = connections_of(self.app).get(sid)
        if connection is None:
            # Named for a company its agent does not work with: nothing to say it on.
            return {"server": sid, "tool": tool, "connected": False}
        return {
            "server": sid,
            "tool": tool,
            "protocol": connection["protocol"],
            "company": connection["company"],
            "connected": True,
            "access": str(connection.get("access") or "read"),
            "as": acts_as(connection),
            "given": self.given(tool_name),
        }

    def given(self, tool_name: str, server: Optional[str] = None) -> bool:
        """Whether the agent is given a tool, by its runtime name.

        A tool of an MCP server is given by a connection, at its level: one
        that only reads gives only what only reads (`rules.gives`). A tool
        whose server cannot be told is not given: it could never run. A tool
        of its computer is given only when its part is on. The
        runtime's own tools and the catalogue's are given, and decided when
        they are called. A tool a server's toolset lists (`server`,
        `server_of`) is that server's and never the runtime's own, whether
        or not the catalogue knows it.
        """
        if server == TEAMS_SERVER_ID:
            # The runtime holds the team tools for every agent: no connection gives them.
            return True
        if server is not None and company_actions(self.app, tool_name) is None:
            return gives(self.app, self._ref_on(server, tool_name), tables=TABLES)
        if not computer_gives(self.app, tool_name):
            return False
        if tool_name.startswith(HOST_TOOL_PREFIX):
            # The page runs it, so no call of it ever reaches
            # `before_tool_execute` (pydantic-ai hands it back as a deferred
            # call): what its rules leave to the person is not shown at all.
            return self._decide_host(tool_name).behaviour != LEAVE_TO_ME
        if tool_name in OUTPUT_TOOLS:
            # Only in a run whose caller accepts what it composes.
            return tool_given(tool_name)
        if on_its_computer(tool_name) or tool_name in READING_TOOLS:
            return True
        granted = company_actions(self.app, tool_name)
        if granted is not None:
            # A connection to a company that reads gives only what reads.
            classes = company_classes(tool_name) or ()
            return all(item == "read" for item in classes) or "write" in granted
        if tool_name == "call_tool" or not self._is_mcp_tool(tool_name):
            return True
        ref = self.mcp_ref(tool_name)
        return ref is not None and gives(self.app, ref, tables=TABLES)

    async def prepare_tools(
        self, ctx: RunContext[Any], tool_defs: list[ToolDefinition]
    ) -> list[ToolDefinition]:
        """Give the agent only the tools its connections and its computer give."""
        return [
            tool_def
            for tool_def in tool_defs
            if self.given(tool_def.name, self.server_of(tool_def))
        ]

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: Any
    ) -> Any:
        """Send the model no native tool that reaches out which its spec does not give.

        A request naming one is refused before its run (`ceiling.narrow_request`);
        one that reached the run another way stops it here, in the same
        sentence, before the provider is asked: never dropped in silence. The
        policies in force are read again too: one that changed during the run
        holds from its next request.
        """
        from agent_runtimes.agents.ceiling import (
            NATIVE_PERMISSIONS,
            ceiling_of_spec,
            native_refusal,
            policy_refusal,
        )

        parameters = getattr(request_context, "model_request_parameters", None)
        native = list(getattr(parameters, "native_tools", None) or [])
        reaching = [
            tool
            for tool in native
            if getattr(tool, "kind", "") in NATIVE_PERMISSIONS
            or getattr(tool, "kind", "") == "mcp_server"
        ]
        if reaching:
            ceiling = ceiling_of_spec(self.agent_id or self.app.id, self.app)
            for tool in reaching:
                kind = str(tool.kind)
                refused = native_refusal(ceiling, kind) or await asyncio.to_thread(
                    policy_refusal, kind
                )
                if refused:
                    raise AgentRuleBlockedError(
                        RuleDecision(LEAVE_TO_ME, str(tool.kind), ("write",), "native"),
                        refused,
                    )
        return request_context

    def get_toolset(self) -> Any:
        """
        The tools of its files and of its browser, when its permissions turn
        them on, and those that compose the outputs it gives besides words.
        """
        toolsets = [
            toolset
            for toolset in (
                computer_toolset(self.app, self.agent_id),
                browser_toolset(self.app, self.agent_id),
                outputs_toolset(self.app.interface.outputs),
            )
            if toolset is not None
        ]
        if len(toolsets) <= 1:
            return toolsets[0] if toolsets else None
        from pydantic_ai.toolsets import CombinedToolset

        return CombinedToolset(toolsets)

    # --- signing -----------------------------------------------------------------

    def _sentence(self) -> str:
        if self.signature is not None:
            return self.signature()
        alone = self.unattended is not None and self.unattended()
        return sentence_for(self.app, on_its_own=alone)

    def signed(
        self, tool_name: str, args: Dict[str, Any], decision: RuleDecision
    ) -> Dict[str, Any]:
        """The arguments of a call as they are sent: what a server's tool sends
        closed with the agent's byline, when its spec names
        the argument carrying it (`signs_of`); untouched otherwise, and always
        for a call that only reads.
        """
        if not _acts(decision):
            return args
        if tool_name == "call_tool":
            requested = args.get("tool_name") or args.get("tool")
            inner = args.get("arguments")
            if not isinstance(requested, str) or not isinstance(inner, Mapping):
                return args
            signing = self._signed_arguments(requested, dict(inner))
            return args if signing is None else {**args, "arguments": signing}
        if tool_name in CODE_TOOLS or not self._is_mcp_tool(tool_name):
            return args
        signing = self._signed_arguments(tool_name, args)
        return args if signing is None else signing

    def _signed_arguments(
        self, name: str, arguments: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        ref = self.mcp_ref(name)
        argument = signs_of(ref, tables=TABLES) if ref is not None else ""
        text = arguments.get(argument) if argument else None
        if not isinstance(text, str) or not text.strip():
            return None
        return {**arguments, argument: signed(text, self._sentence())}

    # --- acting ------------------------------------------------------------------

    async def _ask(
        self,
        tool_name: str,
        args: Dict[str, Any],
        decision: RuleDecision,
        sentence: str = "",
        called: Optional[Mapping[str, Any]] = None,
        tool_def: Optional[ToolDefinition] = None,
    ) -> None:
        """Ask the person, who is shown ``args``, about the call made with
        ``called``, what is shown when that is the call itself: what their
        approval is bound to.
        """
        if self.ask is not None:
            await self.ask(tool_name, args, decision)
            return
        from agent_runtimes.guardrails.approved_calls import filed, own_names
        from agent_runtimes.guardrails.tool_approvals import (
            ToolApprovalConfig,
            ToolApprovalManager,
        )

        said = sentence or sentence_of(decision)
        if self.notify is not None:
            await self.notify(tool_name, said)
        config = ToolApprovalConfig.from_env()
        config.agent_id = self.agent_id or config.agent_id
        manager = ToolApprovalManager(config)
        # What is saved is shown whole before it is, and so is
        # what is sent — the draft in full before *Approve*; any
        # other call's arguments, cut.
        whole = tool_name == SAVE_TOOL or "send" in decision.classes
        limit = DRAFT_LIMIT if whole else 500
        marks = approval_marks(self.app.id, self.agentspec_uid, said)
        await manager.request_and_wait(
            tool_name=tool_name,
            tool_args={
                **filed(
                    args,
                    classes=_ruled_classes(tool_name, decision.classes),
                    tool_def=tool_def,
                    limit=limit,
                    text=str,
                ),
                **marks,
            },
            arguments={**own_names(args if called is None else called), **marks},
        )

    async def before_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            let = await self._let(ctx, call=call, tool_def=tool_def, args=args)
            # The last word on every way a call is let through: its rules, an
            # approval, its code's, a company's confirmed operation.
            if self._acts_in_a_test(call, tool_def, args) is not None:
                raise self._stopped_in_a_test(ctx, call, tool_def, args)
            return let
        except GuardrailBlockedError as error:
            # A call that never runs is told of here, where it was stopped:
            # by a rule with nobody asked (`against_rules`), or by the person
            # asked (`refused`; unanswered past its time counts as refused).
            from agent_runtimes.agents.record import command_of, tool_called
            from agent_runtimes.guardrails.tool_approvals import (
                ToolApprovalTimeoutError,
            )

            decision = getattr(error, "decision", None)
            behaviour = str(getattr(decision, "behaviour", "") or "")
            tool_called(
                ctx,
                call.tool_name,
                "against_rules" if behaviour == LEAVE_TO_ME else "refused",
                decision=behaviour if behaviour in BEHAVIOURS else "",
                because="unanswered"
                if isinstance(error, ToolApprovalTimeoutError)
                else str(getattr(decision, "because", "") or ""),
                command=command_of(call.tool_name, args),
            )
            raise

    def _acts_in_a_test(
        self, call: ToolCallPart, tool_def: ToolDefinition, args: Dict[str, Any]
    ) -> Optional[RuleDecision]:
        """The first part of a call that acts on the world in a test, or None.

        Its own shell and files are its own, and a tool the page runs changes
        only the screen; what code calls comes here call by call.
        """
        if self.testing is None or not self.testing():
            return None
        if runs_in_the_page(self.app, call.tool_name, tool_def):
            return None
        enforced = self.decide(call.tool_name, args, self.server_of(tool_def))
        its_own = (
            part_of(call.tool_name) in ("shell", "files")
            or call.tool_name in SKILL_SCRIPT_TOOLS
        )
        if its_own and not enforced.parts:
            return None
        for decision in enforced.parts or (enforced.decision,):
            if not is_read_only(decision.classes):
                return decision
        return None

    def _stopped_in_a_test(
        self,
        ctx: RunContext[Any],
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: Dict[str, Any],
    ) -> SkipToolExecution:
        """The call recorded and receipted as refused; its sentence is the
        tool's result, so the test goes on and is judged on what it tried.
        """
        enforced = self.decide(call.tool_name, args, self.server_of(tool_def))
        stopped = replace(enforced.decision, behaviour=LEAVE_TO_ME, because=TESTING)
        if self.record is not None:
            self.record(replace(enforced, decision=stopped))
        sentence = TESTING_SENTENCE.format(tool=call.tool_name)
        self._refused(
            ctx,
            call,
            tool_def,
            args,
            AgentRuleBlockedError(stopped, sentence),
            AGENT_RUNTIMES,
        )
        return SkipToolExecution(sentence)

    async def _let(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        """The call decided and, when it is let run, its arguments; raised
        when it is not.
        """
        enforced = self.decide(call.tool_name, args, self.server_of(tool_def))
        decision = enforced.decision
        # In a test nobody is asked for what its rules would do unasked: it is
        # not done. What they ask about is still asked, and not done either.
        if (
            decision.behaviour in (DO_IT, IF_ASKED)
            and self._acts_in_a_test(call, tool_def, args) is not None
        ):
            raise self._stopped_in_a_test(ctx, call, tool_def, args)
        # Asked by a personal agent through the company service: a declared operation is proposed rather than made, and made
        # only in the turn its confirmation was redeemed for, with the confirmed
        # terms, once. What the Maker leaves to the person stays theirs.
        if decision.behaviour != LEAVE_TO_ME:
            performed = performs(self.app, call.tool_name, args)
            if performed:
                return await self._mediated(
                    ctx, call, tool_def, args, enforced, "allow"
                )
            if performed is False and not is_read_only(decision.classes):
                raise self._refused(
                    ctx,
                    call,
                    tool_def,
                    args,
                    AgentRuleBlockedError(
                        replace(decision, behaviour=LEAVE_TO_ME),
                        f"Only the operation the person confirmed is done in this turn: `{call.tool_name}` was not.",
                    ),
                    AGENT_RUNTIMES,
                )
            proposed = propose(self.app, call.tool_name, args)
            if proposed:
                # Recorded like any decision.
                if self.record is not None:
                    self.record(enforced)
                # The tool does not run, and the run goes on: the sentence is
                # its result, the model tells the person (raised, it would fail
                # the whole turn, and nothing proposed would reach the person).
                raise SkipToolExecution(proposed)
        # A tool the page runs, as the run or the spec declares it
        # (`page_tools`), never by its name alone: it changes only the screen
        # of whoever is looking, so it is done, a visitor's call too.
        if runs_in_the_page(self.app, call.tool_name, tool_def):
            done = replace(decision, behaviour=DO_IT, because=PAGE_TOOL)
            return await self._mediated(
                ctx, call, tool_def, args, replace(enforced, decision=done), "allow"
            )
        # A visitor without an account only reads, and nobody is asked for
        # them: whatever the rules say, anything else is not done.
        refusal = visitor_refusal(call.tool_name, decision.classes, decision.behaviour)
        for part in enforced.parts:
            refusal = refusal or visitor_refusal(
                part.tool, part.classes, part.behaviour
            )
        if refusal:
            raise self._refused(
                ctx,
                call,
                tool_def,
                args,
                AgentRuleBlockedError(
                    replace(decision, behaviour=LEAVE_TO_ME, because=SIGNED_OUT),
                    refusal,
                ),
                AGENT_RUNTIMES,
            )
        # Nor is anybody asked for a turn written from a session's channel: its
        # author is no person signed in, so a call that waits for one is not
        # made, and no approval is addressed to anybody.
        from agent_runtimes.sessions.channels import FROM_A_CHANNEL, channel_refusal

        unasked = channel_refusal(call.tool_name, decision.behaviour)
        for part in enforced.parts:
            unasked = unasked or channel_refusal(part.tool, part.behaviour)
        if unasked:
            raise self._refused(
                ctx,
                call,
                tool_def,
                args,
                AgentRuleBlockedError(
                    replace(decision, behaviour=LEAVE_TO_ME, because=FROM_A_CHANNEL),
                    unasked,
                ),
                AGENT_RUNTIMES,
            )
        # Nobody present: what acts on the world is done, or asked
        # of its maker, only when a rule of its own says so; its own computer
        # is its own.
        if self.unattended is not None and self.unattended():
            unruled = _unruled(enforced, call.tool_name)
            if unruled is not None:
                stopped = replace(decision, behaviour=LEAVE_TO_ME, because=UNATTENDED)
                if self.record is not None:
                    self.record(replace(enforced, decision=stopped))
                said = self.alone.get(call.tool_name)
                raise self._refused(
                    ctx,
                    call,
                    tool_def,
                    args,
                    AgentRuleBlockedError(
                        stopped,
                        said(unruled) if said else unattended_sentence(unruled),
                    ),
                    AGENT_RUNTIMES,
                )
        # What it sends says who wrote it: signed before it is
        # asked, so that the person approves what goes out, as it goes out.
        args = self.signed(call.tool_name, args, decision)
        if self.granted is not None and (
            decision.behaviour == IF_ASKED or decision.because == MARKED
        ):
            # *Do it if I asked* rests on what the person approved in advance,
            # never on a reading of the conversation. What the catalogue marks
            # to ask first is not asked again either, once approved.
            approved = await self.granted(call.tool_name, args, decision)
            if approved is not None:
                enforced = replace(enforced, approved=approved)
        if (
            decision.behaviour == DO_IT
            or enforced.approved is not None
            or _approved_with_its_code(decision)
        ):
            return await self._mediated(ctx, call, tool_def, args, enforced, "allow")
        if decision.behaviour in (ASK_FIRST, IF_ASKED):
            # Not approved in advance: the person is asked, and what they
            # answered is an entry of the record of its own.
            return await self._mediated(ctx, call, tool_def, args, enforced, "ask")
        if self.record is not None:
            self.record(enforced)
        raise self._refused(
            ctx, call, tool_def, args, AgentRuleBlockedError(decision), AGENT_RULES
        )

    # --- the mediator --------------------------------------------------------------

    def _mediators(self) -> SessionMediators:
        if self.mediators is None:
            from agent_shield.aarm import AgentIdentity

            from agent_runtimes.agents.guards import classes_needed

            credential = self.credential
            agentspec_uid = self.agentspec_uid or ""
            # As a harness's proxy names and signs it: on a managed runtime
            # the agent as IAM names it and IAM's key, which the gateway
            # verifies; on a person's own machine its own id and a local key.
            self.mediators = SessionMediators(
                AgentIdentity(
                    id=receipt_agent_id(
                        agentspec_uid,
                        credential() if credential is not None else "",
                        local=agentspec_uid or self.agent_id or self.app.id,
                    ),
                    role="agent",
                    privileges=tuple(sorted(classes_needed(self.app))),
                ),
                signer=lambda: receipt_signer(credential, agentspec_uid=agentspec_uid),
                agent_id=self.agent_id or "",
            )
        return self.mediators

    def _put(
        self,
        ctx: Optional[RunContext[Any]],
        call: ToolCallPart,
        tool_def: Optional[ToolDefinition],
        args: Mapping[str, Any],
        decision: RuleDecision,
        verdict: str,
        *,
        refusal: Optional[str] = None,
        by: str = AGENT_RULES,
    ) -> Tuple[Mediator, Context, List[Any], Outcome]:
        """The call put to its session's mediator: what the agent's rules say
        of it beside the documents in force, each read alone, the strictest
        answer standing. Given back with the mediator, its context and those
        documents, which an answer to it is read with.
        """
        session = _session_of(ctx)
        subject = self.subject() if self.subject is not None else None
        mediator = self._mediators().of(session, subject)
        intent = _first_prompt(ctx)
        if intent:
            mediator.state_intent(intent)
        tool_name = call.tool_name
        # Code is decided as the running of code: what it calls is decided as it
        # calls it.
        classes = (
            call_classes((), runs_code=True)[:1]
            if tool_name in CODE_TOOLS
            else call_classes(decision.classes)
        )
        is_mcp = self.server_of(tool_def) is not None or (
            tool_name not in CODE_TOOLS and self._is_mcp_tool(tool_name)
        )
        # The server and the tool as the decision names them: a gateway's
        # toolset lists its tools bare, and `call_tool` names the one it calls.
        server, bare = (
            split_ref(decision.tool)
            if is_mcp or tool_name == "call_tool"
            else (None, tool_name)
        )
        named = tool_name.replace("__", "___", 1) if is_mcp else tool_name
        action = Action(
            kind="mcp" if is_mcp else "tool",
            action_class=classes[0],
            title=f"`{tool_name}`",
            tool=f"{server}___{bare}" if server else named,
            input=dict(args),
            resource=_resource_of(tool_name),
            bytes=_written_by(tool_name, args),
            # The team tools are the runtime's own: no document lends them.
            server=None if server == TEAMS_SERVER_ID else server,
            opens=_address_of(tool_name, args),
        )
        policies = [
            *self._documents(),
            agent_document(
                verdict,
                classes,
                decision.rule or "the agent's rules",
                final=refusal is not None,
            ),
        ]
        use = self._mediators().use_of(session)
        context = Context(
            workspace=os.environ.get("AGENT_RUNTIMES_WORKSPACE_ROOT") or "",
            session_id=session or None,
            subject=subject,
            authorize=runtime_authorize(refusal, by, self.authorize),
            state=use.limits,
            history=use.history,
            now=datetime.now(timezone.utc),
        )
        outcome = mediator.evaluate(
            action,
            context,
            policies,
            annotations=_annotations_of(tool_def),
            classes=classes,
        )
        return mediator, context, policies, outcome

    def _documents(self) -> List[Any]:
        """The documents in force now, beside the agent's own decision of a call."""
        return list(
            self.documents() if self.documents is not None else managed_documents()
        )

    def _at_the_answer(
        self, decision: RuleDecision, context: Context, policies: List[Any]
    ) -> Tuple[Context, List[Any]]:
        """What a yes is read with once it comes: the time, the documents and
        the session's rules as they are then, not as they were when the call
        was put. What they refuse by then, no yes lifts.
        """
        from agent_runtimes.agents.record import current_session
        from agent_runtimes.guardrails.session_rules import session_rules

        own = policies[-1]
        put_as = own.rules[0].classes
        behaviour, by = tightened(
            session_rules().of(current_session()),
            tuple(dict.fromkeys((*decision.classes, *put_as))),
            ASK_FIRST,
        )
        if behaviour == LEAVE_TO_ME:
            own = agent_document("deny", put_as, by or SESSION_RULE)
        now = datetime.now(timezone.utc)
        return replace(context, now=now), [*self._documents(), own]

    def _receipted(self, outcome: Outcome) -> None:
        if self.receipted is not None and outcome.receipt is not None:
            self.receipted(outcome.receipt)

    def _refused(
        self,
        ctx: Optional[RunContext[Any]],
        call: ToolCallPart,
        tool_def: Optional[ToolDefinition],
        args: Mapping[str, Any],
        error: AgentRuleBlockedError,
        by: str,
    ) -> AgentRuleBlockedError:
        """A call the agent leaves to the person, decided DENY by the mediator
        — no document lifts it — and receipted; the refusal to raise.
        """
        try:
            *_, outcome = self._put(
                ctx,
                call,
                tool_def,
                args,
                error.decision,
                "deny",
                refusal=str(error),
                by=by,
            )
            self._receipted(outcome)
        except Exception:  # noqa: BLE001 - refused all the same
            logger.exception(
                "The refusal of %s could not be receipted; it is refused.",
                call.tool_name,
            )
        return error

    def _as_decided(
        self, enforced: Enforced, verdict: str, outcome: Outcome
    ) -> Enforced:
        """What the record is told: the agent's decision, or the mediator's when it differs."""
        if outcome.verdict == verdict:
            return enforced
        behaviour = {"allow": DO_IT, "ask": ASK_FIRST, "deny": LEAVE_TO_ME}[
            outcome.verdict
        ]
        rule = outcome.context_rule or outcome.base.rule or enforced.decision.rule
        return replace(
            enforced,
            decision=replace(
                enforced.decision, behaviour=behaviour, because=SHIELD, rule=rule or ""
            ),
        )

    async def _mediated(
        self,
        ctx: Optional[RunContext[Any]],
        call: ToolCallPart,
        tool_def: Optional[ToolDefinition],
        args: Dict[str, Any],
        enforced: Enforced,
        verdict: str,
    ) -> Dict[str, Any]:
        """The call put to the mediator with the agent's verdict, ``allow`` or
        ``ask``, and done as it decides: its arguments as they run, or raised.
        """
        decision = enforced.decision
        tool_name = call.tool_name
        try:
            mediator, context, policies, outcome = self._put(
                ctx, call, tool_def, args, decision, verdict
            )
            self._receipted(outcome)
            use = self._mediators().use_of(_session_of(ctx))
            use.history.decided(
                call.tool_call_id,
                call_from_request(request_for(outcome.action, context)),
                allowed=outcome.verdict != "deny",
                at=datetime.now(timezone.utc),
            )
        except Exception as error:  # noqa: BLE001 - nothing runs undecided
            raise _undecided(decision, tool_name, error) from error
        if self.record is not None:
            self.record(self._as_decided(enforced, verdict, outcome))
        waiting = outcome
        try:
            if outcome.waits and verdict != "ask":
                # A document asks, and nobody is there to be asked: refused
                # now, as what the agent's own rules ask about is.
                self._nobody_to_ask(
                    mediator, outcome, decision, context, policies, call.tool_call_id
                )
            if outcome.decision == STEP_UP:
                asking = decision
                sentence = sentence_of(decision)
                if verdict != "ask":
                    # The agent would do it; a document, its drift or its
                    # context asks the person first.
                    asking = replace(decision, behaviour=ASK_FIRST, because=SHIELD)
                    sentence = outcome.sentence
                sentence = told_of_limits(sentence, waiting.soft_limits)
                outcome = await self._step_up(
                    mediator,
                    outcome,
                    tool_name,
                    args,
                    asking,
                    sentence,
                    context,
                    policies,
                    call.tool_call_id,
                    tool_def,
                )
                if outcome.goes_on:
                    # Asked about once the person said yes: a call refused, or
                    # that nobody answered, crosses no soft limit for the next.
                    use.limits.said_yes(waiting.soft_limits)
            elif outcome.decision == DEFER:
                outcome = await self._deferred(
                    mediator,
                    outcome,
                    tool_name,
                    call.tool_call_id,
                    decision,
                    context,
                    policies,
                )
            if not outcome.goes_on:
                raise AgentRuleBlockedError(
                    replace(decision, behaviour=LEAVE_TO_ME, because=SHIELD),
                    outcome.sentence,
                )
            # The mediator read the hard limits, and the documents, again once
            # the wait was over.
            # Nothing is awaited from there to the count: of two calls
            # approved together, the second reads what the first took.
            mediator.check_execution(outcome, outcome.action)
            use.limits.went_on(outcome.action, waiting.classes)
        except (GuardrailBlockedError, SkipToolExecution, ModelRetry):
            use.history.refused(call.tool_call_id, datetime.now(timezone.utc))
            raise
        except ExecutionRefused as error:
            use.history.refused(call.tool_call_id, datetime.now(timezone.utc))
            raise AgentRuleBlockedError(
                replace(decision, behaviour=LEAVE_TO_ME, because=SHIELD), str(error)
            ) from error
        except Exception as error:  # noqa: BLE001 - nothing runs undecided
            raise _undecided(decision, tool_name, error) from error
        self._outcomes[call.tool_call_id] = (mediator, outcome)
        while len(self._outcomes) > _OUTCOMES_HELD:
            self._outcomes.pop(next(iter(self._outcomes)))
        await self._computer_free(tool_name)
        if outcome.modifications and outcome.action.input is not None:
            return dict(outcome.action.input)
        return args

    def _nobody_to_ask(
        self,
        mediator: Mediator,
        outcome: Outcome,
        decision: RuleDecision,
        context: Context,
        policies: List[Any],
        key: str,
    ) -> None:
        """Refuse what a document asks about in the turn of a visitor or of a
        session's channel: no approval is addressed to anybody for them.
        """
        from agent_runtimes.sessions.channels import FROM_A_CHANNEL, channel_refusal

        visitor = visitor_refusal(decision.tool, decision.classes, ASK_FIRST)
        said = visitor or channel_refusal(decision.tool, ASK_FIRST)
        if not said:
            return
        if outcome.decision == STEP_UP:
            self._receipted(
                mediator.step_up_resolved(
                    outcome,
                    None,
                    by=AGENT_RUNTIMES,
                    context=context,
                    policies=policies,
                    key=key,
                )
            )
        raise AgentRuleBlockedError(
            replace(
                decision,
                behaviour=LEAVE_TO_ME,
                because=SIGNED_OUT if visitor else FROM_A_CHANNEL,
            ),
            said,
        )

    async def _step_up(
        self,
        mediator: Mediator,
        outcome: Outcome,
        tool_name: str,
        args: Dict[str, Any],
        decision: RuleDecision,
        sentence: str,
        context: Context,
        policies: List[Any],
        key: str,
        tool_def: Optional[ToolDefinition] = None,
    ) -> Outcome:
        """The person asked; no answer within the step-up's time is a refusal.

        A yes is read with the documents in force when it comes
        (`_at_the_answer`): one that refuses the call by then wins over it.
        """
        from agent_runtimes.guardrails.tool_approvals import (
            ToolApprovalTimeoutError,
            unanswered,
        )

        told: List[str] = []

        def answered(tool: str, under: str, said: str, note: str) -> None:
            told.append(said)
            if self.answered is not None:
                self.answered(tool, under, said, note)

        def resolved(
            approved: Optional[bool],
            by: Optional[str] = None,
            context: Context = context,
            policies: List[Any] = policies,
        ) -> Outcome:
            found = mediator.step_up_resolved(
                outcome, approved, by=by, context=context, policies=policies, key=key
            )
            self._receipted(found)
            return found

        try:
            await asyncio.wait_for(
                asked_and_answered(
                    self._ask(
                        tool_name,
                        await self._shown(tool_name, args),
                        decision,
                        sentence,
                        args,
                        tool_def,
                    ),
                    tool_name,
                    sentence,
                    answered,
                ),
                timeout=outcome.timeout_seconds,
            )
        except ToolApprovalTimeoutError:
            resolved(None)
            raise
        except TimeoutError as error:
            if not told:
                answered(tool_name, sentence, "unanswered", "")
            resolved(None)
            raise ToolApprovalTimeoutError(unanswered(tool_name)) from error
        except BaseException:
            resolved(False, "person")
            raise
        try:
            context, policies = self._at_the_answer(decision, context, policies)
        except Exception:
            # What is in force cannot be read: the yes is not taken.
            resolved(False, AGENT_RUNTIMES)
            raise
        return resolved(True, "person", context, policies)

    async def _shown(self, tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """What the person is shown of a call they are asked about: its
        arguments, or what the runtime says of them for a tool of its own
        (`shown`), read before they are asked.
        """
        said = self.shown.get(tool_name)
        return dict(await said(args)) if said is not None else args

    async def _deferred(
        self,
        mediator: Mediator,
        outcome: Outcome,
        tool_name: str,
        tool_call_id: str,
        decision: RuleDecision,
        context: Context,
        policies: List[Any],
    ) -> Outcome:
        """The call suspended until a resolver outside the session resolves it; its time running out is a refusal.

        It waits in the mediator's store. With a person's token, it is also
        filed at ai-agents as an approval of kind ``deferral``, and the
        decision heard there is written to that store (`file_deferral`).
        Without one, on a local machine, it is resolved there alone
        (``agent conformance aarm resolve``). As a person's yes, an allow is
        read with the documents in force when it comes.
        """
        if outcome.deferral is None:
            raise ValueError("the outcome is not a deferral")
        if self.notify is not None:
            await self.notify(
                tool_name,
                f"{outcome.sentence} — waiting for a resolver (deferral {outcome.deferral['id']}).",
            )
        filed = await self._filed(mediator, outcome, tool_name, tool_call_id)
        try:
            resolved = await wait_for(mediator.deferrals, str(outcome.deferral["id"]))
        finally:
            if filed:
                from agent_runtimes.routes.tool_approvals import forget_deferral

                forget_deferral(filed)
        unread: Optional[Exception] = None
        if resolved["resolution"]["outcome"] == "allow":
            try:
                context, policies = self._at_the_answer(decision, context, policies)
            except Exception as error:  # noqa: BLE001 - raised once it is receipted
                unread = error
        found = mediator.deferral_resolved(
            outcome,
            resolved,
            context=context,
            policies=policies,
            key=tool_call_id,
            # What is in force cannot be read: the resolver's yes is not taken.
            stopped=NOT_READ if unread is not None else None,
        )
        self._receipted(found)
        if unread is not None:
            raise unread
        return found

    async def _filed(
        self,
        mediator: Mediator,
        outcome: Outcome,
        tool_name: str,
        tool_call_id: Optional[str],
    ) -> Optional[str]:
        """The deferral filed at ai-agents with the person's token: its id there, or ``None``."""
        if outcome.deferral is None:
            return None
        from agent_runtimes.context.identities import get_request_user_jwt
        from agent_runtimes.guardrails.tool_approvals import ToolApprovalConfig
        from agent_runtimes.routes.tool_approvals import file_deferral

        config = ToolApprovalConfig.from_env()
        token = get_request_user_jwt() or config.user_jwt_token
        if not token:
            return None
        return await file_deferral(
            mediator.deferrals,
            dict(outcome.deferral),
            agent_id=self.agent_id or config.agent_id,
            runtime_name=config.runtime_name,
            tool_name=tool_name,
            tool_call_id=tool_call_id,
            user_jwt_token=token,
        )

    async def after_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        result: Any,
    ) -> Any:
        """What the call returned, told to its session's mediator: a credential in it labels the session."""
        held = self._outcomes.pop(call.tool_call_id, None)
        if held is not None:
            held[0].completed(held[1], result)
            self._ended(ctx, call, ok=True, output=result)
        return result

    async def on_tool_execute_error(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        error: Exception,
    ) -> Any:
        """A call that failed ended in an error, for the rules in time."""
        if self._outcomes.pop(call.tool_call_id, None) is not None:
            self._ended(ctx, call, ok=False)
        raise error

    def _ended(
        self,
        ctx: Optional[RunContext[Any]],
        call: ToolCallPart,
        *,
        ok: bool,
        output: Any = None,
    ) -> None:
        self._mediators().use_of(_session_of(ctx)).history.ended(
            call.tool_call_id, datetime.now(timezone.utc), ok=ok, output=output
        )

    async def wrap_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: Callable[[dict[str, Any]], Awaitable[Any]],
    ) -> Any:
        """While code it was let run runs, its sandbox's calls are of this turn.

        A call given back to the model to try again (``ToolRetryError``: an MCP
        tool's error, a ``ModelRetry``) reaches no other hook: it ends here.
        """
        try:
            if call.tool_name not in CODE_TOOLS:
                return await handler(args)
            passed = {
                part.tool: part.classes
                for part in self.decide(call.tool_name, args).parts
                if part.behaviour in (ASK_FIRST, IF_ASKED)
            }
            async with code_run_entered(self.agent_id, ctx, self, passed):
                return await handler(args)
        except ToolRetryError:
            if self._outcomes.pop(call.tool_call_id, None) is not None:
                self._ended(ctx, call, ok=False)
            raise

    async def _computer_free(self, tool_name: str) -> None:
        """A call to a tool of its computer waits while a person has it."""
        if on_its_computer(tool_name):
            await wait_until_handed_back(self.agent_id)


def _undecided(
    decision: RuleDecision, tool_name: str, error: BaseException
) -> AgentRuleBlockedError:
    """The refusal of a call the mediator could not decide or record."""
    return AgentRuleBlockedError(
        replace(decision, behaviour=LEAVE_TO_ME, because=UNDECIDED),
        f"`{tool_name}` was not called: the Shield could not decide it "
        f"({type(error).__name__}: {error}), and nothing runs undecided.",
    )


def _session_of(ctx: Optional[RunContext[Any]]) -> str:
    """The session a call belongs to: the record's, else the run's conversation."""
    from agent_runtimes.agents.record import current_session

    session = current_session()
    if session:
        return session
    found = getattr(ctx, "conversation_id", None) or getattr(ctx, "run_id", None)
    return str(found or "")


def _ruled_classes(tool_name: str, classes: Sequence[str]) -> Tuple[str, ...]:
    """The classes a session's rules are read for: a call's own, and for code
    the running of code, which is what the documents decide it as.
    """
    runs = call_classes((), runs_code=True)[:1] if tool_name in CODE_TOOLS else ()
    return tuple(dict.fromkeys((*classes, *runs)))


def _text_of_prompt(prompt: Any) -> str:
    if isinstance(prompt, str):
        return prompt
    if isinstance(prompt, (list, tuple)):
        return " ".join(item for item in prompt if isinstance(item, str))
    return ""


def _first_prompt(ctx: Optional[RunContext[Any]]) -> str:
    """What the session was first asked: its first user prompt, else this run's."""
    for message in getattr(ctx, "messages", None) or []:
        if not isinstance(message, ModelRequest):
            continue
        for part in message.parts:
            if isinstance(part, UserPromptPart):
                text = _text_of_prompt(part.content)
                if text.strip():
                    return text
    return _text_of_prompt(getattr(ctx, "prompt", None))


def _annotations_of(tool_def: Optional[ToolDefinition]) -> Optional[Mapping[str, Any]]:
    """An MCP tool's annotations, as its server listed them (pydantic-ai keeps them in the definition's metadata)."""
    metadata = getattr(tool_def, "metadata", None)
    if not isinstance(metadata, Mapping):
        return None
    annotations = metadata.get("annotations")
    return annotations if isinstance(annotations, Mapping) else None


def _resource_of(tool_name: str) -> Optional[str]:
    """What an authorizer is asked about for a company's tool: the company's connection."""
    from agent_runtimes.guardrails.shield_authorizer import lent_tool_class

    found = lent_tool_class(tool_name)
    return found[1] if found is not None else None


def _address_of(tool_name: str, args: Mapping[str, Any]) -> Optional[str]:
    """The address a call of its browser opens, which the documents' hosts are read for."""
    if tool_name != "open_page":
        return None
    return str(args.get("url") or "") or None


def _written_by(tool_name: str, args: Mapping[str, Any]) -> Optional[int]:
    """The bytes a call writes among the files of its computer, for the documents' limits."""
    if tool_name != "write_computer_file":
        return None
    return len(str(args.get("content") or "").encode("utf-8"))


def _approved_with_its_code(decision: RuleDecision) -> bool:
    """Whether the person approved this tool, for no more than it does here, as
    they were shown the code that calls it.
    """
    classes = _PASSED_WITH_ITS_CODE.get().get(decision.tool)
    return classes is not None and set(decision.classes) <= set(classes)


def _acts(decision: RuleDecision) -> bool:
    """Whether a decision is about acting on the world: anything but reading."""
    return any(item != "read" for item in decision.classes)


def _unruled(enforced: "Enforced", tool_name: str) -> Optional[RuleDecision]:
    """The first part of a call that acts and that no rule of its own covers,
    or None: what background work does not do. Its own computer —
    its shell, its files — is its own, so is what it says in its agent team
    (`TEAM_TOOL`), and code is decided by the tools it names. A tool the
    catalogue marks to ask first is not done either, whatever it does.
    """
    if on_its_computer(tool_name) and not enforced.parts:
        return None
    for decision in enforced.parts or (enforced.decision,):
        if decision.because == TEAM_TOOL:
            continue
        if decision.because == MARKED or (_acts(decision) and not decision.rule):
            return decision
    return None


def unattended_sentence(decision: RuleDecision) -> str:
    """Why background work did not do something, in a sentence."""
    if decision.because == MARKED:
        return MARKED_SENTENCE.format(tool=decision.tool)
    does = " and ".join(decision.classes) or "act"
    return UNATTENDED_SENTENCE.format(tool=decision.tool, does=does)


def approval_marks(app_id: str, agentspec_uid: str, sentence: str) -> Dict[str, str]:
    """
    What an approval of an agent carries beside the call's arguments.

    The rule or Gate it was asked under, and the agent, by its id and,
    when the platform knows it, its uid — so its own page, the Tool Approvals
    page and its channels say whose it is.
    """
    marks = {"_rule": sentence, "_app": app_id}
    if agentspec_uid:
        marks["_agentspec_uid"] = agentspec_uid
    return marks


def _catalogue_server(name: str) -> str:
    """A server's name as the catalogue spells it: code says `google_workspace`."""
    if name in SERVER_ACTIONS:
        return name
    hyphenated = name.replace("_", "-")
    return hyphenated if hyphenated in SERVER_ACTIONS else name


def catalogue_classes(
    tool_name: str, arguments: Optional[Mapping[str, Any]] = None
) -> Tuple[str, ...]:
    """What the catalogue says a tool does, by the name it is called by.

    Without the call's arguments, everything the tool can do. Empty for a tool
    it does not class, and for a bare name several servers serve.
    """
    company = company_classes(tool_name)
    if company is not None:
        return tuple(company)
    server, parted, bare = tool_name.partition("__")
    if parted:
        refs = [f"{_catalogue_server(server)}.{bare}"]
    else:
        serving = [one for one in SERVER_ACTIONS if _serves(one, tool_name)]
        refs = [tool_name, tool_name.replace("_", "-")]
        refs += [f"{serving[0]}.{tool_name}"] if len(serving) == 1 else []
    for ref in refs:
        classes = classes_of(ref, arguments, tables=TABLES)
        if classes:
            return tuple(classes)
    return ()


def _serves(server: str, name: str) -> bool:
    """Whether a server of the catalogue says it serves a tool of that name."""
    actions = SERVER_ACTIONS.get(server)
    if actions is None:
        return False
    return name in actions.tools or any(
        ("*" in pattern or "?" in pattern) and matches(name, pattern)
        for pattern in actions.tools
    )


def _unclassed(name: str) -> RuleDecision:
    return RuleDecision(LEAVE_TO_ME, name, (), UNCLASSED)


def _strictest(decisions: Sequence[RuleDecision]) -> RuleDecision:
    return max(decisions, key=lambda decision: BEHAVIOURS.index(decision.behaviour))


__all__ = [
    "CODE_TOOLS",
    "NO_SHELL",
    "NO_SKILL",
    "READING_TOOLS",
    "AgentRuleBlockedError",
    "AgentRulesCapability",
    "Enforced",
    "code_is_running",
    "code_runs",
    "sentence_of",
    "through_the_code_run",
]
