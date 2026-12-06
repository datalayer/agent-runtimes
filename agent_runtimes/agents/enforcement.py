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
- `execute_code` and `run_skill_script`, which run code on the agent's
  computer: allowed only when its permissions turn the shell on, and then
  every MCP tool the code names is decided too — without its arguments,
  which code does not show, so for the worst that tool can do;
- the tools of its files (`list_computer_files`…), which read or write;
- a few tools of the runtime itself that only look (`search_tools`,
  `load_skill`…), which are reading;
- proposing a skill and reading the approved ones (`propose_skill`,
  `use_learned_skill`), which its owner decides, and are reading;
- the tools that compose an output besides words (`write_notebook`), which
  touch nothing outside the run and are reading too — offered only in a run
  whose caller accepts their format (`agent_runtimes.output.formats`).

Anything else is unknown, and unknown is left to the person, unless the
session says what it does (`extra_classes`).

Before that, the agent is given only the tools of its servers that the
agent's connections give, at their level (`prepare_tools`,
`rules.gives`): a connection that only reads carries no tool that writes. And
only the tools of the parts of its computer its permissions turn on — browse,
files, shell, each off until it is turned on (`computer.computer_gives`): its shell off, it is shown no tool that runs code; its files off, none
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

Pure enough to test: the person is asked through `ask`, an awaitable the
runtime gives (by default the tool-approval path that exists), and every
decision is handed to `record` before it is acted on.
"""

from __future__ import annotations

import asyncio
import contextvars
from dataclasses import dataclass, field, replace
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

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import SkipToolExecution
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from agent_runtimes.agents.computer import (
    COMPUTER_CLASSES,
    SHELL_TOOLS,
    browser_toolset,
    computer_gives,
    computer_toolset,
    part_of,
    wait_until_handed_back,
)
from agent_runtimes.agents.grants import Approval, Granted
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
from agent_runtimes.agents.rules import (
    ASK_FIRST,
    BEHAVIOURS,
    DO_IT,
    IF_ASKED,
    LEAVE_TO_ME,
    SESSION_RULE,
    UNCLASSED,
    Decision,
    decision_for,
    gives,
    is_read_only,
    matches,
    signs_of,
)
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
from agent_runtimes.guardrails.common import GuardrailBlockedError
from agent_runtimes.memory.capability import MEMORY_TOOL_CLASSES
from agent_runtimes.output.formats import OUTPUT_TOOLS, outputs_toolset, tool_given
from agent_runtimes.specs.actions import BACKEND_TOOL_ACTIONS, SERVER_ACTIONS
from agent_runtimes.types import AgentSpec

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

#: Tools that run code on the agent's computer.
CODE_TOOLS: frozenset[str] = SHELL_TOOLS

#: Why a call was decided as it was, beside the reasons of `rules`.
NO_SHELL = "no_shell"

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

#: Background work with nobody present, which only reads unless a rule says otherwise.
UNATTENDED = "unattended"

#: What it says when background work would act on the world unasked.
UNATTENDED_SENTENCE = (
    "Nobody is here: in work it does on its own it only reads, unless one of "
    "its rules says otherwise. `{tool}` can {does}, and no rule of its own covers it."
)

#: What the person is asked with: the tool, its arguments, the decision.
Ask = Callable[[str, Dict[str, Any], Decision], Awaitable[Any]]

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


class AgentRuleBlockedError(GuardrailBlockedError):
    """A tool call the agent's rules leave to the person."""

    def __init__(self, decision: Decision, sentence: str = ""):
        self.decision = decision
        super().__init__(sentence or sentence_of(decision))


def sentence_of(decision: Decision) -> str:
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
    return decision.sentence


@dataclass(frozen=True)
class Enforced:
    """What was decided about one call, and about what it calls."""

    tool_name: str
    """The tool the agent called, as the runtime names it."""

    decision: Decision
    """The decision that is acted on: the strictest of `parts`."""

    parts: Tuple[Decision, ...] = ()
    """For code, `call_tool` and the like: what each tool it reaches was decided."""

    approved: Optional[Approval] = None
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

    rules: "AgentRulesCapability"
    """The rules that let it run."""

    ctx: RunContext[Any]
    """The run's context, as `execute_code` is called."""

    context: contextvars.Context
    """The turn's: its session, whether a visitor's, whether anybody is there."""

    passed: Mapping[str, Tuple[str, ...]]
    """The tools the code names that somebody approved as it was let run, by
    `server.tool`, with what they were shown it does."""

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


def code_is_running() -> bool:
    """Whether code the agent was let run is running on this runtime."""
    return bool(_CODE_RUNNING)


def code_runs() -> List[str]:
    """The agent of each run whose code is running on this runtime, by id.

    Nothing the sandbox sends says who it is: what acts in an agent's name
    from the sandbox (`routes.owner`) is bound to the one agent whose code is
    running, and to nobody when the code of several runs at once.
    """
    return [str(run.rules.agent_id or "") for run in _CODE_RUNNING]


def _no_code_running(tool_name: str) -> "AgentRuleBlockedError":
    return AgentRuleBlockedError(
        Decision(LEAVE_TO_ME, tool_name, ("write",), NO_CODE_RUNNING),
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
    runs = list(_CODE_RUNNING)
    if not runs:
        raise _no_code_running(tool_name)
    if len(runs) > 1:
        for run in runs:
            decision = (
                run.context.copy().run(run.rules.decide, tool_name, arguments).decision
            )
            if decision.behaviour != DO_IT or not is_read_only(decision.classes):
                raise AgentRuleBlockedError(
                    replace(decision, behaviour=LEAVE_TO_ME, because=SEVERAL_RUNS),
                    SEVERAL_RUNS_SENTENCE.format(tool=tool_name),
                )
    run = runs[0]
    # Its own copy: a hook's variable of one call is not another's.
    return await asyncio.get_running_loop().create_task(
        run.call(tool_name, dict(arguments), forward, server),
        context=run.context.copy(),
    )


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

    known_mcp_tools: Optional[Callable[[], Set[str]]] = None
    """The MCP tool names the runtime knows (`server__tool` among them)."""

    answered: Optional[Answered] = None
    """Told what came of asking the person: the record's approval."""

    unattended: Optional[Callable[[], bool]] = None
    """Whether the current run has nobody present — a session woken by a
    schedule: then it only reads, unless a rule says otherwise."""

    signature: Optional[Callable[[], str]] = None
    """Who wrote what the current run sends, in a sentence: the
    agent and the person it acts for, by name (`saving.signature`);
    its name alone, or *on its own* when nobody is present, when unsaid."""

    _catalogue: Dict[str, Set[str]] = field(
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

    def decide(self, tool_name: str, args: Mapping[str, Any]) -> Enforced:
        """What the agent does about a call: the decision, and its parts.

        What reaches the outside world is resolved first — an MCP tool, the
        tool `call_tool` calls, the tools code names — so that nothing the
        session says of a tool (`extra_classes`) can grant a connection the
        agent does not have. Last, the rules a person added to the
        running session tighten it: the strictest of the
        agent's behaviour and theirs on the call's classes.
        """
        return self._tightened(self._decide_app(tool_name, args))

    def _tightened(self, enforced: Enforced) -> Enforced:
        from agent_runtimes.agents.record import current_session
        from agent_runtimes.guardrails.session_rules import tightened

        decision = enforced.decision
        behaviour, by = tightened(
            current_session(), decision.classes, decision.behaviour
        )
        if by is None:
            return enforced
        return replace(
            enforced,
            decision=replace(
                decision, behaviour=behaviour, because=SESSION_RULE, rule=by
            ),
        )

    def _decide_app(self, tool_name: str, args: Mapping[str, Any]) -> Enforced:
        """The agent's own decision, before the session's rules."""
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
            return Enforced(
                tool_name, decision_for(self.app, tool_name, classes=classes)
            )
        return Enforced(tool_name, _unclassed(tool_name))

    def _decide_host(self, tool_name: str) -> Decision:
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
    ) -> Decision:
        ref = self.mcp_ref(name, server_hint)
        if ref is None:
            return _unclassed(name)
        return decision_for(self.app, ref, arguments=arguments)

    def _decide_code(self, tool_name: str, args: Mapping[str, Any]) -> Enforced:
        if not self.app.permissions.computer.shell:
            refused = Decision(LEAVE_TO_ME, tool_name, ("write",), NO_SHELL)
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
                tool_name, Decision(DO_IT, tool_name, ("write",), "default")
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

    def given(self, tool_name: str) -> bool:
        """Whether the agent is given a tool, by its runtime name.

        A tool of an MCP server is given by a connection, at its level: one
        that only reads gives only what only reads (`rules.gives`). A tool
        whose server cannot be told is not given: it could never run. A tool
        of its computer is given only when its part is on. The
        runtime's own tools and the catalogue's are given, and decided when
        they are called.
        """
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
        if part_of(tool_name) is not None or tool_name in READING_TOOLS:
            return True
        granted = company_actions(self.app, tool_name)
        if granted is not None:
            # A connection to a company that reads gives only what reads.
            classes = company_classes(tool_name) or ()
            return all(item == "read" for item in classes) or "write" in granted
        if tool_name == "call_tool" or not self._is_mcp_tool(tool_name):
            return True
        ref = self.mcp_ref(tool_name)
        return ref is not None and gives(self.app, ref)

    async def prepare_tools(
        self, ctx: RunContext[Any], tool_defs: list[ToolDefinition]
    ) -> list[ToolDefinition]:
        """Give the agent only the tools its connections and its computer give."""
        return [tool_def for tool_def in tool_defs if self.given(tool_def.name)]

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
        self, tool_name: str, args: Dict[str, Any], decision: Decision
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
        argument = signs_of(ref) if ref is not None else ""
        text = arguments.get(argument) if argument else None
        if not isinstance(text, str) or not text.strip():
            return None
        return {**arguments, argument: signed(text, self._sentence())}

    # --- acting ------------------------------------------------------------------

    async def _ask(
        self, tool_name: str, args: Dict[str, Any], decision: Decision
    ) -> None:
        if self.ask is not None:
            await self.ask(tool_name, args, decision)
            return
        from agent_runtimes.guardrails.tool_approvals import (
            ToolApprovalConfig,
            ToolApprovalManager,
        )

        if self.notify is not None:
            await self.notify(tool_name, sentence_of(decision))
        config = ToolApprovalConfig.from_env()
        config.agent_id = self.agent_id or config.agent_id
        manager = ToolApprovalManager(config)
        # What is saved is shown whole before it is, and so is
        # what is sent — the draft in full before *Approve*; any
        # other call's arguments, cut.
        whole = tool_name == SAVE_TOOL or "send" in decision.classes
        limit = DRAFT_LIMIT if whole else 500
        await manager.request_and_wait(
            tool_name=tool_name,
            tool_args={
                **{key: str(value)[:limit] for key, value in args.items()},
                **approval_marks(
                    self.app.id, self.agentspec_uid, sentence_of(decision)
                ),
            },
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
            return await self._let(ctx, call=call, tool_def=tool_def, args=args)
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
        enforced = self.decide(call.tool_name, args)
        decision = enforced.decision
        # Asked by a personal agent through the company service: a declared operation is proposed rather than made, and made
        # only in the turn its confirmation was redeemed for, with the confirmed
        # terms, once. What the Maker leaves to the person stays theirs.
        if decision.behaviour != LEAVE_TO_ME:
            performed = performs(self.app, call.tool_name, args)
            if performed:
                if self.record is not None:
                    self.record(enforced)
                await self._computer_free(call.tool_name)
                return args
            if performed is False and not is_read_only(decision.classes):
                raise AgentRuleBlockedError(
                    replace(decision, behaviour=LEAVE_TO_ME),
                    f"Only the operation the person confirmed is done in this turn: `{call.tool_name}` was not.",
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
            if self.record is not None:
                self.record(replace(enforced, decision=done))
            return args
        # A visitor without an account only reads, and nobody is asked for
        # them: whatever the rules say, anything else is not done.
        refusal = visitor_refusal(call.tool_name, decision.classes, decision.behaviour)
        for part in enforced.parts:
            refusal = refusal or visitor_refusal(
                part.tool, part.classes, part.behaviour
            )
        if refusal:
            raise AgentRuleBlockedError(
                replace(decision, behaviour=LEAVE_TO_ME, because=SIGNED_OUT), refusal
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
                raise AgentRuleBlockedError(stopped, unattended_sentence(unruled))
        # What it sends says who wrote it: signed before it is
        # asked, so that the person approves what goes out, as it goes out.
        args = self.signed(call.tool_name, args, decision)
        if decision.behaviour == IF_ASKED and self.granted is not None:
            # *Do it if I asked* rests on what the person approved in advance,
            # never on a reading of the conversation.
            approved = await self.granted(call.tool_name, args, decision)
            if approved is not None:
                enforced = replace(enforced, approved=approved)
        if self.record is not None:
            self.record(enforced)
        if (
            decision.behaviour == DO_IT
            or enforced.approved is not None
            or _approved_with_its_code(decision)
        ):
            await self._computer_free(call.tool_name)
            return args
        if decision.behaviour in (ASK_FIRST, IF_ASKED):
            # Not approved in advance: the person is asked, and what they
            # answered is an entry of the record of its own.
            await asked_and_answered(
                self._ask(call.tool_name, args, decision),
                call.tool_name,
                sentence_of(decision),
                self.answered,
            )
            await self._computer_free(call.tool_name)
            return args
        raise AgentRuleBlockedError(decision)

    async def wrap_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: Callable[[dict[str, Any]], Awaitable[Any]],
    ) -> Any:
        """While code it was let run runs, its sandbox's calls are of this turn."""
        if call.tool_name not in CODE_TOOLS:
            return await handler(args)
        running = CodeRun(
            self,
            ctx,
            contextvars.copy_context(),
            {
                part.tool: part.classes
                for part in self.decide(call.tool_name, args).parts
                if part.behaviour in (ASK_FIRST, IF_ASKED)
            },
        )
        _CODE_RUNNING.append(running)
        try:
            return await handler(args)
        finally:
            _CODE_RUNNING.remove(running)

    async def _computer_free(self, tool_name: str) -> None:
        """A call to a tool of its computer waits while a person has it."""
        if part_of(tool_name) is not None:
            await wait_until_handed_back(self.agent_id)


def _approved_with_its_code(decision: Decision) -> bool:
    """Whether the person approved this tool, for no more than it does here, as
    they were shown the code that calls it.
    """
    classes = _PASSED_WITH_ITS_CODE.get().get(decision.tool)
    return classes is not None and set(decision.classes) <= set(classes)


def _acts(decision: Decision) -> bool:
    """Whether a decision is about acting on the world: anything but reading."""
    return any(item != "read" for item in decision.classes)


def _unruled(enforced: "Enforced", tool_name: str) -> Optional[Decision]:
    """The first part of a call that acts and that no rule of its own covers,
    or None: what background work does not do. Its own computer —
    its shell, its files — is its own, and code is decided by the tools it
    names.
    """
    if part_of(tool_name) is not None and not enforced.parts:
        return None
    for decision in enforced.parts or (enforced.decision,):
        if _acts(decision) and not decision.rule:
            return decision
    return None


def unattended_sentence(decision: Decision) -> str:
    """Why background work did not do something, in a sentence."""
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


def _serves(server: str, name: str) -> bool:
    """Whether a server of the catalogue says it serves a tool of that name."""
    actions = SERVER_ACTIONS.get(server)
    if actions is None:
        return False
    return name in actions.tools or any(
        ("*" in pattern or "?" in pattern) and matches(name, pattern)
        for pattern in actions.tools
    )


def _unclassed(name: str) -> Decision:
    return Decision(LEAVE_TO_ME, name, (), UNCLASSED)


def _strictest(decisions: Sequence[Decision]) -> Decision:
    return max(decisions, key=lambda decision: BEHAVIOURS.index(decision.behaviour))


__all__ = [
    "CODE_TOOLS",
    "NO_SHELL",
    "READING_TOOLS",
    "AgentRuleBlockedError",
    "AgentRulesCapability",
    "Enforced",
    "code_is_running",
    "code_runs",
    "sentence_of",
    "through_the_code_run",
]
