# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent posts to a channel on its own: `channel_places`, `channel_post`.

The two tools ask ai-agents with the runtime's proof and nothing else; the
call is decided as every tool call is, for each kind of run: a person there
(asked first; approved, it posts; refused, it does not), a rule *do it*, a
rule *leave it to me*, a visitor, a channel's turn, and a run with nobody
there. ai-agents is a fake transport: nothing is called for real.
"""

import json
from types import SimpleNamespace
from typing import Any, Optional

import httpx
import pytest
from agent_shield.rules import RuleDecision
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.agents import channel_posts, principal, visitors
from agent_runtimes.agents.channel_posts import (
    NO_DEPLOYMENT,
    PLACES_TOOL,
    POST_TOOL,
    AgentChannelsCapability,
    post_key,
)
from agent_runtimes.agents.enforcement import (
    SIGNED_OUT,
    UNATTENDED,
    AgentRuleBlockedError,
    AgentRulesCapability,
    Enforced,
)
from agent_runtimes.agents.plugins import rules_for
from agent_runtimes.sessions.authors import posting_as
from agent_runtimes.sessions.channels import FROM_A_CHANNEL
from agent_runtimes.types import AgentSpec

DEPLOYMENT = "01KDEPLOYMENT0000000000000"
AI_AGENTS = "https://ai-agents.test"
BASE = f"{AI_AGENTS}/api/ai-agents/v1/agents/internal/channels/deployments/{DEPLOYMENT}"
HOST = "01KHOST0000000000000000000"
SESSION = "01KAGENT000000000000000000:01KSESSION0000000000000000"

SEND_DOES = [{"action": "Tell the team", "applies_to": ["send"], "behaviour": "do_it"}]
SEND_ASKS = [
    {"action": "Tell the team", "applies_to": ["send"], "behaviour": "ask_first"}
]
SEND_LEFT = [
    {"action": "Tell the team", "applies_to": ["send"], "behaviour": "leave_to_me"}
]
POST_DOES = [
    {"action": "Post to channels", "applies_to": [POST_TOOL], "behaviour": "do_it"}
]

PLACES = {
    "success": True,
    "limits": {
        "text": 2000,
        "per_agent_an_hour": 60,
        "per_place_an_hour": 20,
        "mentions": 5,
    },
    "installations": [
        {
            "host_uid": HOST,
            "kind": "slack",
            "label": "Slack",
            "name": "Acme",
            "paused": False,
            "anywhere": True,
            "places": [
                {"kind": "channel", "id": "C0GENERAL", "name": "", "via": "bound"},
                {
                    "kind": "channel",
                    "id": "C0OPS",
                    "name": "ops",
                    "via": "session",
                    "session": SESSION,
                },
            ],
            "direct": False,
        }
    ],
}

ARGS: dict[str, Any] = {
    "kind": "slack",
    "place": "C0GENERAL",
    "text": "The close is done.",
}


def spec(**changes: Any) -> AgentSpec:
    data: dict = {
        "id": "desk",
        "name": "Desk",
        "kind": "chat",
        "extends": "crawler:0.0.1",
    }
    data.update(changes)
    return AgentSpec.model_validate(data)


class AiAgents:
    """Stand in for ai-agents' channel routes: what it was asked, what it answers."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answer: Optional[httpx.Response] = None
        self.fails: Optional[Exception] = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fails is not None:
            raise self.fails
        if self.answer is not None:
            return self.answer
        path = request.url.path
        if request.method == "GET" and path.endswith("/places"):
            return httpx.Response(200, json=PLACES)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "place": {
                        "kind": "channel",
                        "id": path.rsplit("/", 1)[1],
                        "name": "general",
                        "host_uid": HOST,
                        "host_kind": "slack",
                        "label": "Slack",
                        "installation": "Acme",
                        "said": "#general in Acme (Slack)",
                    },
                },
            )
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "success": True,
                "post": {
                    "uid": "01KPOST",
                    "kind": body["kind"],
                    "host_uid": HOST,
                    "place": {
                        "kind": body["place_kind"],
                        "id": body["place_id"],
                        "name": "",
                    },
                    "id": "1700000000.000100",
                    "agent": "Desk",
                    "at": "2030-01-01T00:00:00Z",
                    "duplicate": False,
                },
            },
        )

    @property
    def posts(self) -> list[dict]:
        return [
            json.loads(one.content) for one in self.requests if one.method == "POST"
        ]


@pytest.fixture
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> Any:
    """
    Launch the runtime for the deployment, with ai-agents standing in.

    Yields
    ------
    AiAgents
        What ai-agents was asked, and what it answers.
    """
    monkeypatch.setattr(
        principal,
        "_PROOF",
        {
            "token": "the-proof",
            "deployment_uid": DEPLOYMENT,
            "ai_agents_url": AI_AGENTS,
        },
    )
    served = AiAgents()
    channel_posts.use_channels_transport(httpx.MockTransport(served))
    yield served
    channel_posts.use_channels_transport(None)


def ctx(tool_call_id: str = "call_1") -> Any:
    return SimpleNamespace(
        tool_call_id=tool_call_id,
        conversation_id="",
        run_id="run",
        messages=[],
        prompt="",
    )


class Run:
    """One kind of run: its rules, a person who answers (or nobody), the tool."""

    def __init__(
        self, app: AgentSpec, *, approve: bool = True, nobody: bool = False
    ) -> None:
        self.asked: list[tuple[str, dict, RuleDecision]] = []
        self.recorded: list[Enforced] = []

        async def ask(tool: str, args: dict, decision: RuleDecision) -> None:
            self.asked.append((tool, args, decision))
            if not approve:
                raise AgentRuleBlockedError(decision)

        self.rules: AgentRulesCapability = rules_for(app)
        self.rules.ask = ask
        self.rules.record = self.recorded.append
        self.rules.unattended = lambda: nobody
        self.rules.shown[POST_TOOL] = lambda args: channel_posts.shown(DEPLOYMENT, args)
        self.rules.alone[POST_TOOL] = lambda decision: channel_posts.nobody_to_ask(
            decision.classes
        )
        self.channels = AgentChannelsCapability(
            deployment_uid=DEPLOYMENT, session=lambda _ctx: SESSION
        )

    async def post(self, args: Optional[dict] = None, call_id: str = "call_1") -> str:
        """The call decided, then made when it is let: what the tool answers."""
        arguments = dict(args or ARGS)
        let = await self.rules.before_tool_execute(
            ctx(call_id),
            call=ToolCallPart(POST_TOOL, arguments, call_id),
            tool_def=None,
            args=arguments,
        )
        return await self.channels.channel_post(ctx(call_id), **let)


# --- what the tools are ----------------------------------------------------------


def test_listing_reads_posting_sends_and_notifying_everyone_publishes() -> None:
    rules = rules_for(spec())
    assert rules.decide(PLACES_TOOL, {}).decision.classes == ("read",)
    assert rules.decide(PLACES_TOOL, {}).decision.behaviour == "do_it"
    plain = rules.decide(POST_TOOL, ARGS).decision
    assert (plain.classes, plain.behaviour) == (("send",), "ask_first")
    loud = rules.decide(POST_TOOL, {**ARGS, "notify_everyone": True}).decision
    assert loud.classes == ("send", "publish")
    # The word of the model is not the value: only true publishes.
    quiet = rules.decide(POST_TOOL, {**ARGS, "notify_everyone": False}).decision
    assert quiet.classes == ("send",)


def test_a_rule_on_sending_does_not_cover_notifying_everyone() -> None:
    for rules in (SEND_DOES, POST_DOES):
        decided = rules_for(spec(rules=rules))
        assert decided.decide(POST_TOOL, ARGS).decision.behaviour == "do_it"
        loud = decided.decide(POST_TOOL, {**ARGS, "notify_everyone": True}).decision
        assert loud.behaviour == "ask_first"
    both = rules_for(
        spec(
            rules=[
                *SEND_DOES,
                {"action": "Announce", "applies_to": ["publish"], "behaviour": "do_it"},
            ]
        )
    )
    loud = both.decide(POST_TOOL, {**ARGS, "notify_everyone": True}).decision
    assert loud.behaviour == "do_it"


def test_the_key_is_the_tool_calls_and_never_the_models() -> None:
    key = post_key(DEPLOYMENT, SESSION, "call_1")
    assert key == post_key(DEPLOYMENT, SESSION, "call_1")
    assert key != post_key(DEPLOYMENT, SESSION, "call_2")
    assert key != post_key(DEPLOYMENT, "", "call_1")
    import re

    assert re.fullmatch(r"[A-Za-z0-9_-]{8,128}", key)


# --- each kind of run ------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_person_there_is_asked_first_and_approved_it_posts(
    ai_agents: AiAgents,
) -> None:
    run = Run(spec())
    said = await run.post()
    assert said == "Posted in slack channel C0GENERAL: message 1700000000.000100."
    # Asked once, shown the place as Datalayer names it and the whole text.
    assert [(tool, shown) for tool, shown, _ in run.asked] == [
        (
            POST_TOOL,
            {
                "place": "channel C0GENERAL in Acme (Slack)",
                "text": "The close is done.",
            },
        )
    ]
    assert run.recorded[-1].decision.behaviour == "ask_first"
    assert ai_agents.posts == [
        {
            "kind": "slack",
            "host_uid": "",
            "place_id": "C0GENERAL",
            "place_kind": "channel",
            "text": "The close is done.",
            "key": post_key(DEPLOYMENT, SESSION, "call_1"),
            "mass_mentions": False,
            "session": SESSION,
        }
    ]


@pytest.mark.asyncio
async def test_a_person_who_refuses_and_nothing_is_posted(ai_agents: AiAgents) -> None:
    run = Run(spec(), approve=False)
    with pytest.raises(AgentRuleBlockedError):
        await run.post()
    assert len(run.asked) == 1
    assert ai_agents.posts == []


@pytest.mark.asyncio
async def test_a_rule_do_it_posts_and_nobody_is_asked(ai_agents: AiAgents) -> None:
    run = Run(spec(rules=SEND_DOES))
    assert (await run.post()).startswith("Posted in slack channel C0GENERAL")
    assert run.asked == []
    # Not even the place's name is read: one request, the post.
    assert [one.method for one in ai_agents.requests] == ["POST"]


@pytest.mark.asyncio
async def test_leave_it_to_me_never_posts(ai_agents: AiAgents) -> None:
    for nobody in (False, True):
        run = Run(spec(rules=SEND_LEFT), nobody=nobody)
        with pytest.raises(AgentRuleBlockedError, match="Tell the team"):
            await run.post()
        assert run.asked == []
    assert ai_agents.requests == []


@pytest.mark.asyncio
async def test_a_visitors_run_never_posts_whatever_the_rules(
    ai_agents: AiAgents,
) -> None:
    visitors.use_turn_token("a-visitor")
    try:
        for rules in ([], SEND_DOES):
            run = Run(spec(rules=rules))
            with pytest.raises(AgentRuleBlockedError, match="Without an account"):
                await run.post()
            assert run.asked == []
            assert run.recorded == []
    finally:
        visitors.use_turn_token("")
    assert ai_agents.requests == []


@pytest.mark.asyncio
async def test_a_visitors_refusal_is_decided_signed_out(ai_agents: AiAgents) -> None:
    visitors.use_turn_token("a-visitor")
    try:
        with pytest.raises(AgentRuleBlockedError) as refused:
            await Run(spec()).post()
    finally:
        visitors.use_turn_token("")
    assert refused.value.decision.because == SIGNED_OUT


@pytest.mark.asyncio
async def test_a_turn_from_a_channel_asks_nobody_and_posts_only_by_a_rule(
    ai_agents: AiAgents,
) -> None:
    ann = {
        "kind": "channel",
        "uid": "channel:abc",
        "name": "Ann",
        "channel": {
            "kind": "slack",
            "label": "Slack",
            "place": "channel",
            "name": "ops",
        },
    }
    with posting_as(ann):
        run = Run(spec())
        with pytest.raises(AgentRuleBlockedError, match="nobody is asked") as refused:
            await run.post()
        assert refused.value.decision.because == FROM_A_CHANNEL
        assert run.asked == [] and ai_agents.posts == []
        assert (await Run(spec(rules=SEND_DOES)).post()).startswith("Posted in")
    assert len(ai_agents.posts) == 1


@pytest.mark.asyncio
async def test_with_nobody_there_it_does_not_post_and_says_a_rule_must_say_do_it(
    ai_agents: AiAgents,
) -> None:
    run = Run(spec(), nobody=True)
    with pytest.raises(AgentRuleBlockedError) as refused:
        await run.post()
    assert str(refused.value) == (
        "Nobody is here to ask, so nothing was posted: for the agent to post on its "
        "own, one of its rules must say “do it” for sending."
    )
    assert refused.value.decision.because == UNATTENDED
    # Nobody was asked, nothing waits, nothing was sent.
    assert run.asked == []
    assert ai_agents.requests == []
    loud = Run(spec(), nobody=True)
    with pytest.raises(AgentRuleBlockedError, match="for sending and for publishing"):
        await loud.post({**ARGS, "notify_everyone": True})


@pytest.mark.asyncio
async def test_with_nobody_there_a_rule_do_it_posts(ai_agents: AiAgents) -> None:
    run = Run(spec(rules=SEND_DOES), nobody=True)
    assert (await run.post()).startswith("Posted in slack channel C0GENERAL")
    assert run.asked == []


@pytest.mark.asyncio
async def test_with_nobody_there_a_rule_ask_first_asks_its_owner(
    ai_agents: AiAgents,
) -> None:
    # The owner's rule says to ask: the approval waits for them, as any does.
    run = Run(spec(rules=SEND_ASKS), nobody=True)
    assert (await run.post()).startswith("Posted in")
    assert len(run.asked) == 1


@pytest.mark.asyncio
async def test_notifying_everyone_is_sent_only_when_asked_and_shown(
    ai_agents: AiAgents,
) -> None:
    run = Run(spec(rules=SEND_DOES))
    await run.post(
        {**ARGS, "text": "<!channel> the close is done", "notify_everyone": True}
    )
    # Sending is done unasked; publishing is asked.
    assert run.asked[0][2].classes == ("send", "publish")
    assert run.asked[0][1]["notify_everyone"].startswith("yes")
    assert [post["mass_mentions"] for post in ai_agents.posts] == [True]


# --- what the person is shown ------------------------------------------------------


@pytest.mark.asyncio
async def test_the_place_shown_is_datalayers_word_read_once_and_kept(
    ai_agents: AiAgents,
) -> None:
    named = {**ARGS, "installation": HOST}
    first = await channel_posts.shown(DEPLOYMENT, named)
    assert first == {"place": "#general in Acme (Slack)", "text": "The close is done."}
    assert await channel_posts.shown(DEPLOYMENT, named) == first
    assert [
        (one.method, one.url.path.rsplit("/", 2)[1:]) for one in ai_agents.requests
    ] == [("GET", [HOST, "C0GENERAL"])]
    assert ai_agents.requests[0].url.params["place_kind"] == "channel"


@pytest.mark.asyncio
async def test_a_place_datalayer_refuses_is_shown_as_written_with_why(
    ai_agents: AiAgents,
) -> None:
    ai_agents.answer = httpx.Response(
        403, json={"detail": "That channel is bound to another agent."}
    )
    said = await channel_posts.shown(DEPLOYMENT, {**ARGS, "installation": HOST})
    assert said["place"] == (
        f"slack channel C0GENERAL of installation {HOST} "
        "(as the agent wrote it: Datalayer did not name it)"
    )
    assert said["note"] == "That channel is bound to another agent."


@pytest.mark.asyncio
async def test_what_is_not_an_id_is_never_shown_as_the_model_wrote_it(
    ai_agents: AiAgents,
) -> None:
    # A place written as a sentence would read as Datalayer's word for it.
    said = await channel_posts.shown(
        DEPLOYMENT,
        {**ARGS, "place": "#general in Acme (Slack)", "installation": "Acme (Slack)"},
    )
    assert said["place"] == (
        "slack channel (not an id) (as the agent wrote it: Datalayer did not name it)"
    )
    assert said["note"] == channel_posts.NOT_AN_ID
    assert "Acme" not in said["place"]
    # Nothing was asked of Datalayer for it.
    assert ai_agents.requests == []


def test_the_places_kept_are_bounded() -> None:
    channel_posts.use_channels_transport(None)
    for index in range(channel_posts.PLACES_KEPT + 10):
        channel_posts._keep((DEPLOYMENT, HOST, f"C{index}", "channel"), "said")
    assert len(channel_posts._SAID) == channel_posts.PLACES_KEPT
    channel_posts.use_channels_transport(None)


# --- what the tools answer -----------------------------------------------------------


@pytest.mark.asyncio
async def test_the_places_are_listed_in_one_request(ai_agents: AiAgents) -> None:
    said = await AgentChannelsCapability(deployment_uid=DEPLOYMENT).channel_places()
    assert said.splitlines() == [
        "Where you may post with channel_post:",
        f"- kind slack, installation {HOST} (Acme): channel C0GENERAL; "
        f"channel ops (C0OPS), part of session {SESSION}; "
        "any channel its app is in, by its id.",
        "Limits: 2000 characters a post, 60 posts an hour, 20 an hour in one place, "
        "5 mentions at most.",
    ]
    assert len(ai_agents.requests) == 1
    request = ai_agents.requests[0]
    assert str(request.url) == f"{BASE}/places"
    # Nothing but the runtime's proof is sent.
    assert request.headers["X-Datalayer-Runtime-Proof"] == "the-proof"
    assert "authorization" not in request.headers


@pytest.mark.asyncio
async def test_a_refusal_is_ai_agents_sentence_and_a_limit_says_the_seconds(
    ai_agents: AiAgents,
) -> None:
    channels = AgentChannelsCapability(
        deployment_uid=DEPLOYMENT, session=lambda _ctx: ""
    )
    ai_agents.answer = httpx.Response(
        409, json={"detail": "The bot is not in that channel: invite it first."}
    )
    assert (
        await channels.channel_post(ctx(), **ARGS)
        == "The bot is not in that channel: invite it first."
    )
    ai_agents.answer = httpx.Response(
        429,
        json={"detail": "This agent posted 60 times this hour."},
        headers={"Retry-After": "120"},
    )
    assert (
        await channels.channel_post(ctx(), **ARGS)
        == "This agent posted 60 times this hour: try again in 120 seconds."
    )
    # Sent once each: the tool does not try again.
    assert len(ai_agents.posts) == 2
    assert "session" not in ai_agents.posts[0]


@pytest.mark.asyncio
async def test_no_answer_is_a_sentence_never_a_trace(ai_agents: AiAgents) -> None:
    channels = AgentChannelsCapability(
        deployment_uid=DEPLOYMENT, session=lambda _ctx: ""
    )
    ai_agents.fails = httpx.ReadTimeout("slow")
    said = await channels.channel_post(ctx(), **ARGS)
    assert said.startswith("Datalayer did not answer within 15 seconds")
    ai_agents.fails = httpx.ConnectError("down")
    said = await channels.channel_post(ctx(), **ARGS)
    assert said == "Datalayer could not be reached (ConnectError): nothing was posted."
    assert len(ai_agents.requests) == 2


@pytest.mark.asyncio
async def test_what_cannot_be_posted_is_said_before_anything_is_sent(
    ai_agents: AiAgents,
) -> None:
    channels = AgentChannelsCapability(
        deployment_uid=DEPLOYMENT, session=lambda _ctx: ""
    )
    for args, said in (
        ({**ARGS, "kind": "teams"}, "`kind` is one of"),
        ({**ARGS, "place": " "}, "`place` is the place's id"),
        ({**ARGS, "place": "general in Acme (Slack)"}, "`place` is the place's id"),
        ({**ARGS, "installation": "Acme (Slack)"}, "`installation` is"),
        ({**ARGS, "direct": True}, "on WhatsApp only"),
        ({**ARGS, "text": "x" * 2001}, "at most 2000 characters"),
        ({**ARGS, "text": "  "}, "There is no text"),
    ):
        assert said in await channels.channel_post(ctx(), **args)
    assert "no id" in await channels.channel_post(ctx(""), **ARGS)
    assert ai_agents.requests == []


@pytest.mark.asyncio
async def test_a_whatsapp_chat_is_direct_and_the_same_call_posts_once(
    ai_agents: AiAgents,
) -> None:
    channels = AgentChannelsCapability(
        deployment_uid=DEPLOYMENT, session=lambda _ctx: SESSION
    )
    args: dict[str, Any] = {
        "kind": "whatsapp",
        "place": "32470000000",
        "text": "Ready.",
        "direct": True,
    }
    assert (
        await channels.channel_post(ctx("call_9"), **args)
        == "Posted in whatsapp chat 32470000000: message 1700000000.000100."
    )
    await channels.channel_post(ctx("call_9"), **args)
    first, again = ai_agents.posts
    assert first["place_kind"] == "direct"
    assert first["key"] == again["key"] == post_key(DEPLOYMENT, SESSION, "call_9")


@pytest.mark.asyncio
async def test_a_runtime_launched_for_no_deployment_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(principal, "_PROOF", {})
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200)

    channel_posts.use_channels_transport(httpx.MockTransport(answer))
    try:
        channels = AgentChannelsCapability(deployment_uid=DEPLOYMENT)
        assert await channels.channel_places() == NO_DEPLOYMENT
        assert await channels.channel_post(ctx(), **ARGS) == NO_DEPLOYMENT
        # An agent that runs as no deployment is not given the tools at all.
        assert AgentChannelsCapability().get_toolset() is None
    finally:
        channel_posts.use_channels_transport(None)
    assert sent == []


@pytest.mark.asyncio
async def test_a_proof_of_another_deployment_or_address_sends_nothing(
    ai_agents: AiAgents, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = AgentChannelsCapability(deployment_uid="01KOTHER000000000000000000")
    assert await other.channel_post(ctx(), **ARGS) == NO_DEPLOYMENT
    assert ai_agents.requests == []


# --- the agent's own run ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_run_calls_the_tool_through_its_rules(ai_agents: AiAgents) -> None:
    seen: list[str] = []

    def model(messages: list, info: AgentInfo) -> ModelResponse:
        seen[:] = [tool.name for tool in info.function_tools]
        if len(messages) == 1:
            return ModelResponse(
                parts=[ToolCallPart(POST_TOOL, dict(ARGS), "call_live")]
            )
        return ModelResponse(parts=[TextPart(str(messages[-1].parts[0].content))])

    rules = rules_for(spec(rules=SEND_DOES))
    rules.record = lambda enforced: None
    agent = Agent(
        FunctionModel(model),
        capabilities=[
            rules,
            AgentChannelsCapability(
                deployment_uid=DEPLOYMENT, session=lambda _ctx: SESSION
            ),
        ],
    )
    result = await agent.run("tell the team")
    assert seen == [PLACES_TOOL, POST_TOOL]
    assert (
        result.output == "Posted in slack channel C0GENERAL: message 1700000000.000100."
    )
    assert [post["key"] for post in ai_agents.posts] == [
        post_key(DEPLOYMENT, SESSION, "call_live")
    ]


def test_only_the_agent_of_a_deployment_is_given_the_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents.agent import app_capabilities
    from agent_runtimes.agents.record import AgentRecorder

    monkeypatch.delenv("DATALAYER_API_KEY", raising=False)
    plain = spec()
    assert not any(
        isinstance(one, AgentChannelsCapability)
        for one in app_capabilities(plain, recorder=AgentRecorder(app=plain))
    )
    served = app_capabilities(
        plain, recorder=AgentRecorder(app=plain, deployment_uid=DEPLOYMENT)
    )
    [channels] = [one for one in served if isinstance(one, AgentChannelsCapability)]
    assert channels.deployment_uid == DEPLOYMENT
    [rules] = [one for one in served if isinstance(one, AgentRulesCapability)]
    # The person asked is shown Datalayer's word; nobody there, its own sentence.
    assert set(rules.shown) == {POST_TOOL} and set(rules.alone) == {POST_TOOL}
    assert rules.extra_classes[POST_TOOL] == ["send"]
