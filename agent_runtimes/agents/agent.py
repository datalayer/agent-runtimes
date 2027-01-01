# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's agent: the agent it names, with its rules, checks and record.

Whoever runs an agent — a runtime's create route configured with its
spec, or an ``app.py`` driven in-process — builds its agent's capabilities
here and nowhere else (`app_capabilities`): its rules decide every tool call,
its checks look at what the rules let through, its record keeps what
happened, and its tools — documents, saving, learning — are the same on a
cloud runtime as in a terminal.

`SessionAgent` is what a session's code calls (``session.agent``): one agent, one
conversation, its history kept from turn to turn.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, List, Optional

from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
)
from pydantic_ai.run import AgentRunResultEvent
from pydantic_ai.settings import ModelSettings
from reactor import PluginPlatform

from agent_runtimes.agents.composer import ModeEffect
from agent_runtimes.agents.documents import AgentDocumentsCapability, knows_documents
from agent_runtimes.agents.enforcement import AgentRulesCapability
from agent_runtimes.agents.enforcement import Ask as RuleAsk
from agent_runtimes.agents.frames import (
    NO_ORGANIZATION,
    OrganizationFrames,
    frames_instructions,
)
from agent_runtimes.agents.guards import AgentChecks, AgentChecksCapability
from agent_runtimes.agents.guards import Ask as CheckAsk
from agent_runtimes.agents.loading import AgentNotRunnable
from agent_runtimes.agents.plugins import rules_for
from agent_runtimes.agents.record import AgentRecordCapability, AgentRecorder
from agent_runtimes.agents.today import today_instruction
from agent_runtimes.mcp.held_calls import held_calls_instruction
from agent_runtimes.types import AgentSpec, Agentspec

#: How a host builds the agent an agent runs, from its spec.
AgentFactory = Callable[[AgentSpec], Agent]


def run_credential(deployment_uid: str) -> str:
    """The credential an agent's Shield acts with: what it decides as, and what IAM signs its receipts for.

    A deployment's is its principal's token and nothing else (``""`` when
    there is none: never somebody else's in its place). Any other agent's
    is the person's whose request it is, else the runtime's own token; and
    where neither is held, the credential that made this runtime managed
    (``DATALAYER_API_KEY`` with ``DATALAYER_IAM_URL``,
    ``managed_policies.RuntimePolicies``): the one IAM's documents are read
    with is the one IAM signs for. Without it, an agent played in a process
    holding only an API key (a scene's member in the browser, rehearsed on
    this machine) was managed, yet signed with nothing, and every call it
    made was refused undecided.
    """
    from agent_runtimes.agents.record import token_for
    from agent_runtimes.guardrails.managed_policies import runtime_policies

    token = token_for(deployment_uid)[0]
    if token or deployment_uid.strip():
        return token or ""
    policies = runtime_policies()
    if policies.managed() is None:
        return ""
    return policies.credential_now()


def unattended_when_woken(rules: AgentRulesCapability, recorder: AgentRecorder) -> None:
    """A session nobody opened — woken by a schedule — has nobody present: it
    only reads, unless a rule says otherwise.

    Said on the rules of every agent of an agent: the one made in
    process (`app_capabilities`) and the one a runtime makes for it.
    """
    from agent_runtimes.agents.record import current_session

    rules.unattended = lambda: bool(recorder.woken(current_session()))


def nothing_done_in_a_test(
    rules: AgentRulesCapability, recorder: AgentRecorder
) -> None:
    """A session that tests the agent changes nothing: it reads, and what it
    would write, send or delete is refused, whatever its rules say.
    """
    rules.testing = lambda: recorder.purpose == "test"


def signed_as_recorded(rules: AgentRulesCapability, recorder: AgentRecorder) -> None:
    """What it sends through a connection is signed with its byline: the agent, and the person it acts for in the current
    session, by name — or *on its own* in a session nobody opened.
    """
    from agent_runtimes.agents.record import current_session
    from agent_runtimes.agents.saving import signature

    def sentence() -> str:
        session = current_session()
        on_its_own = bool(recorder.woken(session))
        return signature(
            rules.app,
            on_its_own=on_its_own,
            for_name="" if on_its_own else recorder.acts_for(session),
        )

    rules.signature = sentence


def app_capabilities(
    app: AgentSpec,
    *,
    recorder: AgentRecorder,
    agent_id: Optional[str] = None,
    ask_rule: Optional[RuleAsk] = None,
    ask_check: Optional[CheckAsk] = None,
    platform: Optional[PluginPlatform] = None,
    given: Optional[List[Any]] = None,
    organization: Optional[OrganizationFrames] = None,
    permissions: Optional[Any] = None,
) -> List[Any]:
    """The capabilities the agent an agent extends runs with, in their order.

    The one builder for every agent of an agent: the one made in
    process (the terminal, a framework's), and the one a runtime's create
    route makes for a Preview or a deployment — so a cloud runtime's agent
    has exactly what the terminal's has, saving included.

    Parameters
    ----------
    app : AgentSpec
        The agent.
    recorder : AgentRecorder
        Where its record is kept until it is sent.
    agent_id : str, optional
        The runtime's id of the agent, for the tool-approval path.
    ask_rule : callable, optional
        How the person is asked when a rule says so; the tool-approval path when unsaid.
    ask_check : callable, optional
        How the person is asked when a Gate says so; the tool-approval path when unsaid.
    platform : PluginPlatform, optional
        The Reactor platform the rules are found on; the runtime's when unsaid.
    given : list, optional
        What the runtime already made the agent with, from its agent's spec
        (its guardrails, its context usage): placed after the record, before
        the agent's own tools.
    organization : OrganizationFrames, optional
        The contexts of the organization it belongs to, which the Required
        Frame Guard reads at a session's start; none known when unsaid.
    permissions : EffectivePermissions, optional
        The skills and guards rules of its organization, teams and person
        (`agent_permissions`) it is made with, read now when unsaid: the
        guards they require run, those they disable do not, and the skills it
        was made without are kept in its record. Read again at each
        session's start, whether given here or not.

    Returns
    -------
    list
        Its rules first, then its checks — a call the rules refuse is not
        checked, and a Guard reads what the rules decided — then its record,
        what was ``given``, the tool that searches its documents when it
        names some, the tool that saves a result when a Space is granted to
        write, what it learns when it is saved on Datalayer, and the
        refusal a content filter's silence is answered with.
    """
    from agent_runtimes.agents.notifications import AgentNotifier

    # The Shield's local policy file, on a machine IAM does not manage: one that
    # cannot be read stops the agent, in the Shield's sentence.
    from agent_runtimes.guardrails.aarm import check_local_policy

    check_local_policy()
    rules = rules_for(app, agent_id=agent_id, platform=platform)
    rules.record = recorder.decided
    # What the person answered when asked is an entry of its own.
    rules.answered = recorder.answered
    rules.agentspec_uid = recorder.agentspec_uid
    unattended_when_woken(rules, recorder)
    nothing_done_in_a_test(rules, recorder)
    signed_as_recorded(rules, recorder)
    if ask_rule is not None:
        rules.ask = ask_rule
    # Who is asked before it acts is told through the channels it names,
    # as its principal on a deployment.
    notifier = AgentNotifier(
        app=app,
        recorder=recorder,
        agentspec_uid=recorder.agentspec_uid,
        deployment_uid=recorder.deployment_uid,
    )
    rules.notify = notifier.approval_asked
    # *Do it if I asked* decided from what the person approved in advance,
    # read from IAM as it acts; an agent the platform does
    # not know has none.
    if recorder.agentspec_uid:
        from agent_runtimes.agents.grants import StandingApprovals

        rules.granted = StandingApprovals(
            agentspec_uid=recorder.agentspec_uid,
            deployment_uid=recorder.deployment_uid,
            unread=recorder.approvals_unread,
        ).granted
    # Who launched it, for the Permission Guard's reading of its Policy's
    # rules: the deployment served, else the credential's account; the
    # Shield's authorizer with the same credential, read at each decision.
    from agent_shield.policy import hook_for

    from agent_runtimes.guardrails import shield_authorizer

    def credential() -> str:
        return run_credential(recorder.deployment_uid)

    # On a managed runtime its receipts are sent to the Datalayer MCP
    # gateway, which keeps them after the runtime ends, with this credential;
    # a managed runtime not given the gateway's address makes no agent.
    from agent_runtimes.guardrails.aarm_gateway import send_receipts

    send_receipts(credential)
    authorizer = shield_authorizer.runtime_authorizer(credential)
    authorize = hook_for(authorizer) if authorizer is not None else None
    # The mediator of each session decides every call (AARM): it asks
    # IAM's authorizer what the documents send it, as the run's subject;
    # IAM signs its receipts with the agent's key when the runtime is given
    # the route, and each receipt is an entry of the session's record.
    rules.subject = lambda: shield_authorizer.runtime_subject(
        credential(), recorder.deployment_uid
    )
    rules.authorize = authorize
    rules.credential = credential
    rules.receipted = recorder.receipted
    from agent_runtimes.guardrails.agent_permissions import (
        agent_permissions,
        withheld_of,
    )

    checks = AgentChecksCapability(
        checks=AgentChecks.of(
            app,
            permissions if permissions is not None else agent_permissions(),
            withheld_of(agent_id),
        ),
        agent_id=agent_id,
        agentspec_uid=recorder.agentspec_uid,
        # Read again at each session's start, so an always-on agent takes a
        # changed rule: those given here are only what it is made with.
        permissions=agent_permissions,
        ask=ask_check,
        decide=rules.decide,
        server_of=rules.server_of,
        record=recorder.checked,
        notify=notifier.approval_asked,
        answered=recorder.answered,
        # What the Required Frame Guard reads at a session's start.
        organization=organization,
        subject=lambda: shield_authorizer.runtime_subject(
            credential(), recorder.deployment_uid
        ),
        authorize=authorize,
    )
    # The model budget and the spend limit of the policies in force, soft then
    # hard, on every model request: the organization's from
    # IAM, the agent's Rules, the session's; read at every request.
    from types import SimpleNamespace

    from agent_shield.rules.bridge import VERDICT_BEHAVIOUR

    from agent_runtimes.agents.record import current_session
    from agent_runtimes.guardrails.shield_budget import ShieldBudgetCapability
    from agent_runtimes.guardrails.shield_policy import (
        deployment_said,
        deployment_spend_limit,
        policies_in_force,
    )
    from agent_runtimes.models.models import agentspec_instance_of

    # The deployment's spend limit, as ai-agents' keeper handed it in the
    # instance it launched the agent with: held for each session here, and
    # said apart from the keeper's day. Read at every request, as the
    # instance is remembered once the agent is made.
    def spend_limit() -> float:
        return deployment_spend_limit(agentspec_instance_of(agent_id))

    budget = ShieldBudgetCapability(
        policies=lambda: policies_in_force(app, spend_limit=spend_limit()),
        session=current_session,
        agent_id=agent_id,
        said=lambda decision, context, tokens, cost: deployment_said(
            decision, context, tokens=tokens, cost=cost, spend_limit=spend_limit()
        ),
        # A threshold crossed is a decision of the record, in the
        # shape every other decision is written in.
        record=lambda said: recorder.decided(
            SimpleNamespace(
                decision=SimpleNamespace(
                    tool=said["what"],
                    behaviour=VERDICT_BEHAVIOUR[said["decision"]],
                    because=f"shield_limit:{said['limit']}",
                    classes=(),
                    rule=str(said.get("limit") or ""),
                )
            )
        ),
    )
    capabilities: List[Any] = [
        rules,
        checks,
        budget,
        AgentRecordCapability(recorder=recorder),
        *(given or []),
    ]
    # Answers that may be heard are written for the ear too.
    from agent_runtimes.voice import voice_capability

    voicing = voice_capability(app)
    if voicing is not None:
        capabilities.append(voicing)
    # What it knows: the tool that searches its documents. Run
    # from a file, nothing was read for it on Datalayer, and the tool says so.
    if knows_documents(app):
        capabilities.append(
            AgentDocumentsCapability(
                app=app,
                agentspec_uid=recorder.agentspec_uid,
                deployment_uid=recorder.deployment_uid,
            )
        )
    # Approve and save: the tool that saves a result as a page of
    # a Space it is granted to write, once a person approved it.
    from agent_runtimes.agents.saving import AgentSavingCapability, saves

    if saves(app):
        capabilities.append(
            AgentSavingCapability(
                app=app,
                agentspec_uid=recorder.agentspec_uid,
                deployment_uid=recorder.deployment_uid,
                # Who it acts for: who opened the session, or nobody.
                person=recorder.opener,
                woken=recorder.woken,
                # The user the host's server signed, embedded.
                user=recorder.signed_user,
                # Who its byline names: that user, or who opened it, by name.
                named=recorder.acts_for,
            )
        )
    # Where it posts on its own: the channels its deployment is installed in
    # (Slack, Discord, WhatsApp). The person asked before a post is shown the
    # place as Datalayer names it; with nobody present, a rule must say so.
    if recorder.deployment_uid:
        from agent_runtimes.agents import channel_posts

        deployment_uid = recorder.deployment_uid
        capabilities.append(
            channel_posts.AgentChannelsCapability(deployment_uid=deployment_uid)
        )
        rules.shown[channel_posts.POST_TOOL] = lambda args: channel_posts.shown(
            deployment_uid, args
        )
        rules.alone[channel_posts.POST_TOOL] = lambda decision: (
            channel_posts.nobody_to_ask(decision.classes)
        )
    # What it learns: skills proposed for its owner to review,
    # and those approved, used — an agent saved on Datalayer only.
    if recorder.agentspec_uid:
        from agent_runtimes.agents.learning import AgentLearningCapability

        capabilities.append(
            AgentLearningCapability(
                app=app,
                agentspec_uid=recorder.agentspec_uid,
                deployment_uid=recorder.deployment_uid,
            )
        )
    # A content filter that leaves the model silent is answered with a
    # refusal, the turn kept (`capabilities.content_filter`).
    from agent_runtimes.capabilities.content_filter import with_refusal

    # Credentials are never shown to the model, last of all.
    from agent_runtimes.guardrails.credentials import credentials_withheld

    return credentials_withheld(with_refusal(capabilities))


def _agent_spec(reference: str) -> Optional[Agentspec]:
    """An agent of the catalogue: its run view."""
    from agent_runtimes.specs.agents import get_agent_spec

    return get_agent_spec(reference)


def local_agent(
    app: AgentSpec, organization: Optional[OrganizationFrames] = None
) -> Agent:
    """The agent of an agent, built in this process from its spec.

    Its model is the agent's, else its agent's; its instructions are its
    agent's prompt, the contexts it works under as its organization reads them,
    then the agent's own, as on a runtime. What
    only a runtime brings — connections to MCP servers, skills, tools, a team —
    is refused rather than left out: an agent that would run without
    what it names is not that agent.

    Parameters
    ----------
    app : AgentSpec
        The agent.
    organization : OrganizationFrames, optional
        The contexts of the organization it belongs to
        (`read_organization_frames`); the catalogue's when unsaid.

    Returns
    -------
    Agent
        A pydantic-ai agent with no capabilities: they are attached per run.

    Raises
    ------
    AgentNotRunnable
        When the agent needs a runtime, names no model, or names a
        context its organization does not have.
    """
    return _agent_from_spec(app, organization, as_browser=False)


def browser_agent(
    app: AgentSpec, organization: Optional[OrganizationFrames] = None
) -> Agent:
    """The agent of an agent as a visitor's browser plays it.

    A scene's member *in the browser* — Sales, the entry of Sales & Accounting —
    is played by the page with its model (the agent's, else its
    agent's), its agent's prompt, its contexts and its own instructions, and
    the tools the page gives it: one to ask each member it talks to over A2A
    (`useA2ATeam`). What only a runtime brings — connections, skills, backend
    tools — the browser has not, and so leaves out, where `local_agent`
    refuses: the rehearsal plays a browser member as the browser does.

    Raises
    ------
    AgentNotRunnable
        When the agent runs a team, names an agent that is not known
        here, names no model, or names a context its organization does not have.
    """
    return _agent_from_spec(app, organization, as_browser=True)


def _agent_from_spec(
    app: AgentSpec, organization: Optional[OrganizationFrames], *, as_browser: bool
) -> Agent:
    from agent_runtimes.agents.loading import agent_id_of
    from agent_runtimes.models.models import resolve_model_for_inference_provider

    run_view = agent_id_of(app)
    spec = _agent_spec(run_view) if run_view else None
    problems: List[str] = []
    needs = [
        (app.mcp_servers, "connections"),
        (app.skills, "skills"),
        (app.backend_tools, "backend tools"),
    ]
    for items, what in needs:
        if items and not as_browser:
            problems.append(
                f"{app.id} has {what}, which this process does not bring: "
                "run it on a runtime, or give the host an agent of your own."
            )
    model = app.model or (spec.model if spec is not None else "") or ""
    if not model:
        problems.append(f"{app.id} names no model.")
    if problems:
        raise AgentNotRunnable(problems)
    # As the runtime's create route builds it: its prompt (what it says over
    # the agent it extends included), then its contexts.
    frames = frames_instructions(app.context, organization or NO_ORGANIZATION)
    if spec is not None and run_view != app.id and app.system_prompt_append:
        # On the run view of the agent it extends: that agent's prompt, its
        # contexts, then what it says over that prompt.
        parts = [spec.system_prompt or "", frames, app.system_prompt_append]
    else:
        parts = [
            app.system_prompt or (spec.system_prompt if spec else "") or "",
            frames,
        ]
    instructions = "\n\n".join(part for part in parts if part)
    provider = spec.inference_provider if spec is not None else None
    return Agent(
        resolve_model_for_inference_provider(model, provider),
        instructions=[instructions, today_instruction, held_calls_instruction]
        if instructions
        else [today_instruction, held_calls_instruction],
    )


@dataclass(frozen=True)
class Answer:
    """What the agent answered in one turn."""

    text: str
    """The answer as text."""

    output: Any
    """The answer as the agent typed it; the text for a text agent."""


def _context(context: dict[str, Any], mode: str = "") -> Optional[str]:
    said = "\n".join(f"{key}: {value}" for key, value in context.items())
    return "\n\n".join(part for part in (mode, said) if part) or None


@dataclass
class SessionAgent:
    """An agent's agent in one session: its rules, checks and record attached.

    Every run is a turn of the session's conversation: the session's id is the
    run's conversation, so the record of a turn is the session's, and the
    history of earlier turns is given back to the model.
    """

    app: AgentSpec
    """The agent."""

    agent: Agent
    """The pydantic-ai agent the agent runs."""

    session_id: str
    """The session this agent answers in."""

    capabilities: List[Any] = field(default_factory=list)
    """What every run is given: `app_capabilities`."""

    history: List[ModelMessage] = field(default_factory=list)
    """The conversation so far, as the model saw it."""

    toolsets: List[Any] = field(default_factory=list)
    """What every run reaches besides the agent's own tools: on a runtime,
    the MCP servers and sandbox its agent was made with."""

    mode: ModeEffect = field(default_factory=ModeEffect)
    """What the modes the person chose tell every run, and the model it runs
    on; set by the session."""

    inference_provider: Optional[str] = None
    """Where a model the person's modes choose is called: on a
    runtime, through the provider its agent was made with — ``datalayer``,
    ai-inference — never around it."""

    agentspec_instance: Optional[dict[str, Any]] = None
    """The agent instance it serves on a runtime: a model its modes
    choose names its agent and deployment on every call, as the
    agent's own model does, so it is metered on them."""

    def _run_kwargs(
        self, context: dict[str, Any], model_settings: Optional[ModelSettings] = None
    ) -> dict[str, Any]:
        """What a run is given: its turn's context and modes, the session's
        history, and the model's settings for this call.
        """
        from agent_runtimes.models.models import resolve_model_for_inference_provider

        return {
            **({"model_settings": model_settings} if model_settings else {}),
            "conversation_id": self.session_id,
            "message_history": self.history or None,
            "instructions": _context(context, self.mode.instructions),
            "capabilities": self.capabilities,
            "toolsets": self.toolsets or None,
            **(
                {
                    "model": resolve_model_for_inference_provider(
                        self.mode.model,
                        self.inference_provider,
                        agentspec_instance=self.agentspec_instance,
                    )
                }
                if self.mode.model
                else {}
            ),
        }

    async def run(
        self,
        prompt: str,
        *,
        model_settings: Optional[ModelSettings] = None,
        **context: Any,
    ) -> Answer:
        """Ask the agent, and wait for its whole answer.

        Parameters
        ----------
        prompt : str
            What the agent is asked.
        model_settings : ModelSettings, optional
            How the model answers this call — ``{"temperature": 0,
            "max_tokens": 500, "stop_sequences": ["```"]}`` — over the
            agent's own.
        **context : Any
            What the agent is told for this turn, by name (``goal="…"``).

        Returns
        -------
        Answer
            Its answer.
        """
        result = await self.agent.run(
            prompt, **self._run_kwargs(context, model_settings)
        )
        self.history = result.all_messages()
        return Answer(text=str(result.output), output=result.output)

    async def stream(
        self,
        prompt: str,
        *,
        model_settings: Optional[ModelSettings] = None,
        **context: Any,
    ) -> AsyncIterator[str]:
        """Ask the agent, and yield its answer as it comes, piece by piece.

        Parameters
        ----------
        prompt : str
            What the agent is asked.
        model_settings : ModelSettings, optional
            How the model answers this call, over the agent's own.
        **context : Any
            What the agent is told for this turn, by name.

        Yields
        ------
        str
            The pieces of the answer's text, in order.
        """
        async with self.agent.run_stream_events(
            prompt, **self._run_kwargs(context, model_settings)
        ) as events:
            async for event in events:
                if isinstance(event, PartStartEvent) and isinstance(
                    event.part, TextPart
                ):
                    if event.part.content:
                        yield event.part.content
                elif isinstance(event, PartDeltaEvent) and isinstance(
                    event.delta, TextPartDelta
                ):
                    if event.delta.content_delta:
                        yield event.delta.content_delta
                elif isinstance(event, AgentRunResultEvent):
                    self.history = event.result.all_messages()


__all__ = [
    "AgentFactory",
    "Answer",
    "SessionAgent",
    "app_capabilities",
    "local_agent",
]
