# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Every level of the policy IAM serves is enforced on every tool call, and only ever tightens.

The organization's, a team's and the agent's own document each decide what
the agent's rules decided, through the session's mediator: the strictest of
them all stands, whichever level said it.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from itertools import product
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence

import pytest
from agent_shield.aarm import LocalSigner, Mediator
from agent_shield.aarm.mediator import AgentIdentity
from agent_shield.acp.proxy import SessionState
from agent_shield.acp.workspace import Workspace
from agent_shield.policy import (
    Action,
    Context,
    Dogwood,
    Limits,
    Policy,
    Rule,
    Threshold,
    default_policy,
)
from agent_shield.policy.aarm import Aarm, ContextRule, Modify
from agent_shield.policy.model import Mcp, Network
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from agent_runtimes.agents import visitors
from agent_runtimes.agents.enforcement import (
    AgentRuleBlockedError,
    AgentRulesCapability,
)
from agent_runtimes.guardrails import aarm
from agent_runtimes.guardrails.levels import PlatformDefault, lending_the_fewest
from agent_runtimes.guardrails.managed_policies import runtime_policies
from agent_runtimes.sessions.authors import posting_as
from agent_runtimes.sessions.channels import CHANNEL
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE

from .test_agent_policies import (  # noqa: F401 - `iam` is a fixture
    AGENT,
    ORG,
    SHIELD_AGENT,
    Iam,
    iam,
    served_documents,
)

ECHO = "runtime-echo"
SEARCH = "google-workspace__search_gmail_messages"
VERDICTS = ("allow", "ask", "deny")
SCOPES = ("organization", "team", "session")
HOLD = ContextRule(name="hold", decision="step_up", after=["sensitive"])
BEHAVIOUR = {"allow": "do_it", "ask": "ask_first", "deny": "leave_to_me"}


def strictest(*verdicts: str) -> str:
    return max(verdicts, key=VERDICTS.index)


def level(scope: str, verdict: Optional[str] = None, **fields: Any) -> Policy:
    rules = (
        [Rule(name=f"the {scope}'s", decision=verdict, classes=["read"])]
        if verdict
        else []
    )
    return Policy(scope=scope, rules=rules, **fields)


class Desk:
    """An agent whose rule on reading is one verdict, and the documents in force."""

    def __init__(
        self,
        verdict: str = "allow",
        *documents: Policy,
        managed: bool = False,
        approve: bool = True,
        **options: Any,
    ) -> None:
        app = AGENT_CATALOGUE["inbox-triage"]
        rule = app.rules[0].model_copy(
            update={
                "action": "Read",
                "applies_to": ["read"],
                "behaviour": BEHAVIOUR[verdict],
            }
        )
        app = app.model_copy(
            update={
                "rules": [rule],
                "backend_tools": [f"{ECHO}:0.0.1"],
                "permissions": app.permissions.model_copy(
                    update={
                        "computer": app.permissions.computer.model_copy(
                            update={"browse": True, "files": True, "shell": True}
                        )
                    }
                ),
            }
        )
        self.asked: List[str] = []
        self.receipts: List[Dict[str, Any]] = []

        async def ask(tool: str, args: dict, decision: Any) -> None:
            self.asked.append(tool)
            if not approve:
                raise AgentRuleBlockedError(decision)

        if not managed:
            options["documents"] = lambda: list(documents)
        self.rules = AgentRulesCapability(
            app=app,
            ask=ask,
            known_mcp_tools=lambda: {SEARCH},
            receipted=self.receipts.append,
            **options,
        )

    async def call(
        self, tool: str = ECHO, tool_def: Any = None, **args: Any
    ) -> Dict[str, Any]:
        """The call as pydantic-ai makes it: decided, then told what it returned."""
        call = ToolCallPart(tool, args)
        ran = await self.rules.before_tool_execute(
            None, call=call, tool_def=tool_def, args=dict(args)
        )
        await self.rules.after_tool_execute(
            None, call=call, tool_def=tool_def, args=ran, result={"ok": True}
        )
        return ran

    async def verdict(self, tool: str = ECHO, **args: Any) -> str:
        """`allow` when it ran unasked, `ask` when a person was asked, `deny` when it did not run."""
        before = len(self.asked)
        try:
            await self.call(tool, **args)
        except AgentRuleBlockedError:
            return "deny"
        return "ask" if len(self.asked) > before else "allow"


# --- each level, and the agent's rules ---------------------------------------------


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.parametrize(("document", "rules"), list(product(VERDICTS, VERDICTS)))
@pytest.mark.asyncio
async def test_the_strictest_of_a_level_and_the_agent_s_rules_stands(
    scope: str, document: str, rules: str
) -> None:
    desk = Desk(rules, level(scope, document))
    assert await desk.verdict() == strictest(document, rules)
    assert desk.receipts


@pytest.mark.parametrize(("higher", "lower"), list(product(VERDICTS, VERDICTS)))
@pytest.mark.parametrize(
    "scopes",
    [
        ("organization", "team"),
        ("organization", "session"),
        ("team", "session"),
        ("team", "team"),
    ],
)
@pytest.mark.asyncio
async def test_the_strictest_of_two_levels_stands(
    scopes: tuple, higher: str, lower: str
) -> None:
    desk = Desk("allow", level(scopes[0], higher), level(scopes[1], lower))
    assert await desk.verdict() == strictest(higher, lower)


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.parametrize("rules", ("ask", "deny"))
@pytest.mark.asyncio
async def test_no_context_rule_of_a_level_lifts_what_the_agent_s_rules_say(
    scope: str, rules: str
) -> None:
    lifts = ContextRule(
        name="let it", decision="allow", after=[aarm.RUNTIME_LABEL], classes=["read"]
    )
    desk = Desk(rules, level(scope, aarm=Aarm(context=[lifts])))
    assert await desk.verdict() == rules


@pytest.mark.asyncio
async def test_a_level_that_says_nothing_of_a_class_changes_nothing() -> None:
    sends = Policy(
        scope="session", rules=[Rule(name="s", decision="deny", classes=["send"])]
    )
    assert await Desk("allow", sends).verdict() == "allow"


@pytest.mark.asyncio
async def test_the_person_reads_which_level_asks_and_a_no_is_a_no() -> None:
    desk = Desk("allow", level("organization", "allow"), level("session", "ask"))
    assert await desk.verdict() == "ask"
    asked, answered = desk.receipts
    assert (asked["decision"], answered["decision"]) == ("STEP_UP", "ALLOW")
    assert await Desk("allow", level("session", "ask"), approve=False).verdict() == (
        "deny"
    )
    with pytest.raises(AgentRuleBlockedError, match="session rule 'the session's'"):
        await Desk(
            "allow", level("organization", "allow"), level("session", "deny")
        ).call()


@pytest.mark.parametrize(
    ("tool", "classes"),
    [
        (ECHO, ["read"]),
        (SEARCH, ["read"]),
        ("read_computer_file", ["read"]),
        ("execute_code", ["execute"]),
        ("open_page", ["read"]),
        ("list_skills", ["read"]),
    ],
)
@pytest.mark.asyncio
async def test_every_kind_of_tool_is_held_to_the_agent_s_own_policy(
    tool: str, classes: List[str]
) -> None:
    args = {"url": "https://a.example/"} if tool == "open_page" else {}
    if tool == "execute_code":
        args = {"code": "print(1)"}
    refuses = Policy(
        scope="session", rules=[Rule(name="no", decision="deny", classes=classes)]
    )
    assert await Desk("allow").verdict(tool, **args) != "deny"
    assert await Desk("allow", refuses).verdict(tool, **args) == "deny"


@pytest.mark.asyncio
async def test_a_tool_the_page_runs_is_held_to_it_too() -> None:
    desk = Desk(
        "allow", Policy(scope="session", rules=[Rule(name="n", decision="deny")])
    )
    desk.rules.app = desk.rules.app.model_copy(update={"frontend_tools": []})
    page = ToolDefinition(name="show_cell", kind="external")
    from agent_runtimes.agents import enforcement

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(enforcement, "runs_in_the_page", lambda *_: True)
        with pytest.raises(AgentRuleBlockedError):
            await desk.call("show_cell", page)


# --- from what IAM serves to a held call --------------------------------------------


def served(scope: str, subject: str, version: int, **fields: Any) -> Dict[str, Any]:
    """A document as IAM's `/mcp-policies/shield/agents/{uid}` serves it."""
    expires = datetime.now(timezone.utc) + timedelta(minutes=10)
    return {
        "scope": scope,
        "version": version,
        "limits": {},
        "network": {"fetch": []},
        "mcp": {"allow": []},
        "harnesses": {"admit": [], "credentials": "account"},
        "authorize": [],
        "expires": expires.isoformat(),
        "subject": subject,
        **{"rules": [], **fields},
    }


@pytest.fixture
def unsigned(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sign receipts with a local key: IAM's signing route is another test's."""
    from agent_runtimes.agents import enforcement

    monkeypatch.setattr(enforcement, "receipt_signer", lambda *_, **__: LocalSigner())
    monkeypatch.setattr(
        enforcement, "receipt_agent_id", lambda *_, **options: options["local"]
    )


@pytest.mark.asyncio
async def test_the_agent_s_own_policy_as_iam_serves_it_holds_its_calls_with_one_read(
    iam: Iam,  # noqa: F811
    unsigned: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
    monkeypatch.setattr(type(runtime_policies()), "ensure_watching", lambda _: None)
    asks = {
        "name": "Drill",
        "decision": "ask",
        "classes": ["read"],
        "kinds": [],
        "where": "any",
        "paths": [],
        "commands": [],
    }
    iam.answers[SHIELD_AGENT] = served_documents(
        served("organization", ORG, 1879220076553437184),
        served("session", AGENT, 1879220076553437185, rules=[asks]),
        expires=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    desk = Desk("allow", managed=True)
    for _ in range(5):
        assert await desk.verdict() == "ask"
    assert iam.paths() == [f"{SHIELD_AGENT}{AGENT}"]
    scopes = [row["scope"] for row in desk.receipts[0]["policy"]["documents"]]
    assert scopes == ["organization", "session", "session"]


# --- nobody there --------------------------------------------------------------------


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.asyncio
async def test_what_a_level_asks_about_is_not_done_for_a_visitor_nor_from_a_channel(
    scope: str,
) -> None:
    desk = Desk("allow", level(scope, "ask"))
    entered = visitors.enter_visitor_run("01VISITOR")
    try:
        assert await desk.verdict() == "deny"
    finally:
        visitors.leave_visitor_run(entered)
    with posting_as({"kind": CHANNEL, "channel": {"label": "Slack"}}):
        with pytest.raises(AgentRuleBlockedError, match="nobody is asked"):
            await desk.call()
    assert desk.asked == []
    assert [row["decision"] for row in desk.receipts] == ["STEP_UP", "DENY"] * 2


@pytest.mark.asyncio
async def test_what_a_level_asks_about_waits_in_work_nobody_opened() -> None:
    desk = Desk(
        "allow", level("session", "ask"), approve=False, unattended=lambda: True
    )
    assert await desk.verdict() == "deny"
    assert desk.asked == [ECHO]


# --- its limits, its rules in time, its servers and its hosts ------------------------


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.asyncio
async def test_a_level_s_limit_counts_the_session_s_calls(scope: str) -> None:
    two = Limits(tool_calls=Threshold(soft=1, hard=2))
    desk = Desk("allow", level("organization", "allow"), level(scope, limits=two))
    said = [await desk.verdict() for _ in range(4)]
    assert said == ["allow", "ask", "deny", "deny"]


@pytest.mark.asyncio
async def test_a_stricter_level_s_warning_does_not_stand_for_a_limit_reached() -> None:
    desk = Desk(
        "allow",
        level("organization", limits=Limits(tool_calls=Threshold(soft=0, hard=9))),
        level("session", limits=Limits(tool_calls=Threshold(soft=0, hard=0))),
    )
    assert await desk.verdict() == "deny"


@pytest.mark.asyncio
async def test_the_bytes_it_writes_are_counted() -> None:
    desk = Desk(
        "allow",
        level("session", limits=Limits(bytes_written=Threshold(soft=5, hard=8))),
    )
    desk.rules.app.rules[0].applies_to.append("write")
    assert await desk.verdict("write_computer_file", path="a", content="12345") == (
        "allow"
    )
    assert await desk.verdict("write_computer_file", path="b", content="1234") == (
        "deny"
    )


@pytest.mark.parametrize(
    ("limits", "tool", "args"),
    [
        (Limits(tool_calls=Threshold(soft=0, hard=1)), ECHO, {}),
        (
            Limits(bytes_written=Threshold(soft=0, hard=8)),
            "write_computer_file",
            {"path": "a", "content": "12345"},
        ),
    ],
)
@pytest.mark.asyncio
async def test_two_calls_approved_together_do_not_both_take_the_last_place(
    limits: Limits, tool: str, args: Dict[str, Any]
) -> None:
    desk = Desk("allow", level("session", limits=limits))
    desk.rules.app.rules[0].applies_to.append("write")
    both = asyncio.Event()

    async def ask(name: str, given: dict, decision: Any) -> None:
        desk.asked.append(name)
        if len(desk.asked) == 2:
            both.set()
        await both.wait()

    desk.rules.ask = ask
    ended = await asyncio.gather(
        *(desk.call(tool, **args) for _ in range(2)), return_exceptions=True
    )
    # Both were asked about, and both had their yes: a yes lifts no hard limit.
    assert len(desk.asked) == 2
    refused = [one for one in ended if isinstance(one, AgentRuleBlockedError)]
    assert len(refused) == 1 and "over the hard limit" in str(refused[0])
    assert desk.receipts[-1]["decision"] == "DENY"


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.asyncio
async def test_a_level_s_rules_in_time_read_what_the_session_did(scope: str) -> None:
    action = 'Datalayer::Action::"google-workspace___search_gmail_messages"'
    once = f"""
@id("all") permit (principal, action, resource);
@id("searched once an hour") forbid (principal, action == {action}, resource)
when temporal {{ formerly within 1h {action}::response{{ eventResource: resource }} }};
"""
    desk = Desk("allow", level(scope, dogwood=Dogwood(policies=once)))
    assert await desk.verdict(ECHO) == "allow"
    assert await desk.verdict(SEARCH) == "allow"
    assert await desk.verdict(SEARCH) == "deny"
    assert await desk.verdict(ECHO) == "allow"


@pytest.mark.asyncio
async def test_a_soft_limit_is_asked_about_until_the_person_says_yes() -> None:
    warned = level("session", limits=Limits(tool_calls=Threshold(soft=0, hard=9)))
    refused = Desk("allow", warned, approve=False)
    assert [await refused.verdict() for _ in range(2)] == ["deny", "deny"]
    assert refused.asked == [ECHO, ECHO]
    allowed = Desk("allow", warned)
    assert [await allowed.verdict() for _ in range(2)] == ["ask", "allow"]


@pytest.mark.asyncio
async def test_a_soft_limit_nobody_could_be_asked_about_is_asked_about_later() -> None:
    warned = level("session", limits=Limits(tool_calls=Threshold(soft=0, hard=9)))
    desk = Desk("allow", warned)
    entered = visitors.enter_visitor_run("01VISITOR")
    try:
        assert await desk.verdict() == "deny"
    finally:
        visitors.leave_visitor_run(entered)
    assert await desk.verdict() == "ask"


@pytest.mark.parametrize("tool", [SEARCH, "execute_code"])
@pytest.mark.asyncio
async def test_a_call_given_back_to_the_model_to_retry_ended_in_an_error(
    tool: str,
) -> None:
    from pydantic_ai.exceptions import ToolRetryError
    from pydantic_ai.messages import RetryPromptPart

    rules: Any = Desk("allow").rules
    args = {"code": "print(1)"} if tool == "execute_code" else {}
    call = ToolCallPart(tool, args)

    async def fails(ran: Dict[str, Any]) -> Any:
        await rules.before_tool_execute(
            None,
            call=call,
            tool_def=None,
            args=dict(ran),
        )
        raise ToolRetryError(RetryPromptPart("the server answered an error"))

    with pytest.raises(ToolRetryError):
        await rules.wrap_tool_execute(
            None,
            call=call,
            tool_def=None,
            args=args,
            handler=fails,
        )
    assert rules._outcomes == {}
    kinds = [row["kind"] for row in rules._mediators().use_of("").history.rows()]
    assert kinds == ["request", "error"]


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.asyncio
async def test_a_level_lends_only_the_servers_it_lists(scope: str) -> None:
    listed = level(scope, mcp=Mcp(allow=["tavily"]))
    assert await Desk("allow", listed).verdict(SEARCH) == "deny"
    assert await Desk("allow", listed).verdict(ECHO) == "allow"
    fits = level(scope, mcp=Mcp(allow=["google-workspace"]))
    assert await Desk("allow", fits).verdict(SEARCH) == "allow"


@pytest.mark.asyncio
async def test_a_page_is_opened_only_on_the_hosts_every_level_lists() -> None:
    desk = Desk(
        "allow",
        level("organization", network=Network(fetch=["*.example", "b.test"])),
        level("session", network=Network(fetch=["a.example"])),
    )
    assert await desk.verdict("open_page", url="https://a.example/x") == "allow"
    assert await desk.verdict("open_page", url="https://b.test/") == "deny"


def test_a_page_reached_by_a_link_is_held_to_the_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents.browser import policy_refusal_of

    listed = [level("session", network=Network(fetch=["a.example"]))]
    monkeypatch.setattr(aarm, "managed_documents", lambda: listed)
    assert policy_refusal_of("https://a.example/") == ""
    assert "b.example" in policy_refusal_of("https://b.example/")


@pytest.mark.asyncio
async def test_a_class_a_level_sends_to_the_authorizer_is_sent() -> None:
    from agent_shield.policy.authorize import Authorization

    asked: List[Any] = []

    def refuses(request: Any) -> Authorization:
        asked.append(request)
        return Authorization(verdict="deny", reason="not theirs", authorizer="iam")

    desk = Desk("allow", level("session", authorize=["read"]), authorize=refuses)
    assert await desk.verdict() == "deny"
    # Once a call, however many levels there are.
    assert len(asked) == 1


def test_a_native_tool_is_not_offered_where_a_level_asks_or_lists_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents.ceiling import policy_refusal

    documents = [level("organization", "allow")]
    monkeypatch.setattr(aarm, "managed_documents", lambda: documents)
    assert policy_refusal("web_search") is None
    assert policy_refusal("web_fetch") is None
    documents.append(level("session", network=Network(fetch=["a.example"])))
    assert "lists the hosts" in (policy_refusal("web_fetch") or "")
    assert policy_refusal("web_search") is None
    documents.append(level("session", "ask"))
    assert "ask me first" in (policy_refusal("web_search") or "")


def test_a_native_tool_is_not_offered_where_a_level_counts_the_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents.ceiling import policy_refusal

    once = Limits(tool_calls=Threshold(soft=0, hard=1))
    documents = [level("organization", "allow"), level("team", limits=once)]
    monkeypatch.setattr(aarm, "managed_documents", lambda: documents)
    refused = policy_refusal("web_search") or ""
    assert "the team policy limits the calls of a session" in refused


@pytest.mark.parametrize(
    ("section", "said"),
    [
        (Aarm(context=[HOLD]), "rule 'hold'"),
        (Aarm(context=[HOLD.model_copy(update={"tools": ["native___web_*"]})]), "hold"),
        (Aarm(context=[HOLD.model_copy(update={"classes": ["send"]})]), ""),
        (Aarm(context=[HOLD.model_copy(update={"decision": "allow"})]), ""),
        (Aarm(modify=[Modify(name="clean", redact=True)]), "rule 'clean'"),
    ],
)
def test_a_native_tool_is_not_offered_where_a_level_holds_it_by_what_the_session_did(
    monkeypatch: pytest.MonkeyPatch, section: Aarm, said: str
) -> None:
    from agent_runtimes.agents.ceiling import policy_refusal

    documents = [level("organization", "allow"), level("team", aarm=section)]
    monkeypatch.setattr(aarm, "managed_documents", lambda: documents)
    refused = policy_refusal("web_search")
    assert said in (refused or "") if said else refused is None


@pytest.mark.parametrize("change", ["deny", "ask"])
@pytest.mark.asyncio
async def test_a_level_changed_during_a_run_holds_from_its_next_request(
    monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    documents = [level("organization", "allow")]
    monkeypatch.setattr(aarm, "managed_documents", lambda: documents)
    rules = Desk().rules
    request = SimpleNamespace(
        model_request_parameters=SimpleNamespace(
            native_tools=[SimpleNamespace(kind="web_search")]
        )
    )
    assert await rules.before_model_request(None, request) is request
    documents.append(level("session", change))
    with pytest.raises(AgentRuleBlockedError, match="not offered"):
        await rules.before_model_request(None, request)


# --- a native agent --------------------------------------------------------------------


@pytest.mark.parametrize(("own", "rules"), list(product(VERDICTS, VERDICTS)))
def test_a_native_agent_is_held_to_every_level_too(own: str, rules: str) -> None:
    from agent_runtimes.adapters.acp_agent import ACPAgent

    session = SimpleNamespace(
        session_id="s",
        policies=[level("session", own), level("team", rules), PlatformDefault.made()],
        outcomes={},
        mediator=Mediator(signer=LocalSigner(), agent=AgentIdentity(id="a")),
        all_session_rules=lambda: [Rule(name="mine", decision="allow")],
    )
    agent = ACPAgent.__new__(ACPAgent)
    agent._agent_id, agent._runtime_of = "native", {"s": "01SESSION"}
    agent._governed(session, "01SESSION")
    # The agent's own policy stays beside the platform's default.
    assert len(session.policies_in_force()) == 3
    assert [rule.name for rule in session.policies_in_force()[0].rules] == [
        "the session's"
    ]
    action = Action(
        kind="fs_read", action_class="read", title="Read", path="a", inside=True
    )
    outcome = agent._outcome(
        session,
        action,
        Context(workspace="/w"),
        "1",
    )
    assert outcome.verdict == strictest(own, rules)
    assert session.outcomes["1"] is outcome


def native(*policies: Policy, mine: Sequence[Rule] = ()) -> Any:
    """Give a native agent's Shield and a session of it under documents, with a person's rules for the session."""
    from agent_runtimes.adapters.acp_agent import ACPAgent

    session = SessionState(
        session_id="s", workspace=Workspace("."), policies=list(policies)
    )
    session.mediator = Mediator(signer=LocalSigner(), agent=AgentIdentity(id="a"))
    agent = ACPAgent.__new__(ACPAgent)
    agent._agent_id, agent._runtime_of = f"native-{id(agent)}", {"s": "01SESSION"}
    agent._governed(session, "01SESSION")
    session.rules_from = lambda: list(mine)
    return agent, session


READS = Action(kind="fs_read", action_class="read", title="Read", path="a", inside=True)


def test_a_document_named_as_the_platform_s_default_is_still_a_level() -> None:
    """Hold a native agent to a document of IAM's whose rules end with the default's own names."""
    refuses = Rule(name="no reading", decision="deny", classes=["read"])
    own = Policy(scope="session", rules=[refuses, *default_policy().rules])
    mine = Rule(name="mine", decision="allow", classes=["read"])
    agent, session = native(own, PlatformDefault.made(), mine=[mine])
    first, second = session.policies_in_force()
    assert first.rules[0].name == "no reading"
    assert [rule.name for rule in second.rules][0] == "mine"
    outcome = agent._outcome(session, READS, Context(workspace="/w"), "1")
    assert outcome.verdict == "deny"
    # The default alone is what a person's rule loosens.
    agent, session = native(PlatformDefault.made(), mine=[mine])
    outcome = agent._outcome(session, READS, Context(workspace="/w"), "1")
    assert outcome.verdict == "allow"


def test_the_platform_s_default_is_known_through_a_copy() -> None:
    from agent_runtimes.guardrails.levels import is_platform_default
    from agent_runtimes.guardrails.shield_policy import datalayer_default, policies_of

    assert is_platform_default(datalayer_default())
    assert [is_platform_default(policy) for policy in policies_of()] == [True]
    lent = lending_the_fewest([datalayer_default()], [])
    assert is_platform_default(lent[0].model_copy(update={"rules": []}))
    said = default_policy().model_dump()
    assert not is_platform_default(Policy.model_validate(said))
    assert PlatformDefault.made().model_dump() == said


@pytest.mark.asyncio
async def test_a_native_agent_is_asked_about_a_soft_limit_until_the_person_says_yes() -> (
    None
):
    from acp.schema import (
        AllowedOutcome,
        PermissionOption,
        RequestPermissionResponse,
        ToolCallUpdate,
    )

    warned = level(
        "session", "allow", limits=Limits(tool_calls=Threshold(soft=0, hard=9))
    )
    agent, session = native(level("organization", "allow"), warned)
    agent.unavailable = None
    agent.lent_files = SimpleNamespace(protects=lambda _: False)
    agent.pinned_workspace = agent.harness_permissions = None
    agent.audit = SimpleNamespace(write=lambda *_, **__: None)
    answers = iter(["no", "yes"])

    async def request_permission(**_: Any) -> Any:
        return RequestPermissionResponse(
            outcome=AllowedOutcome(outcome="selected", option_id=next(answers))
        )

    agent._face = SimpleNamespace(request_permission=request_permission)
    options = [
        PermissionOption(option_id="yes", name="Allow", kind="allow_once"),
        PermissionOption(option_id="no", name="Refuse", kind="reject_once"),
    ]

    async def call(key: str) -> str:
        decision = agent.decide(session, READS, key=key)
        if decision.verdict == "ask":
            await agent.ask_person(
                session,
                READS,
                decision,
                ToolCallUpdate(tool_call_id=key),
                options,
                key=key,
            )
        return str(decision.verdict)

    # A call refused by another level asks nobody of the limit it crosses.
    refuses = level("team", "deny")
    session.policies = [*session.policies, refuses]
    assert await call("0") == "deny"
    session.policies = [policy for policy in session.policies if policy is not refuses]
    # Said no, asked again; said yes, asked no more.
    assert [await call(key) for key in "123"] == ["ask", "ask", "allow"]


def test_a_native_agent_is_lent_the_servers_every_level_lists() -> None:
    lent = lending_the_fewest(
        [
            level("organization", mcp=Mcp(allow=["a", "b"])),
            level("team"),
            level("session", mcp=Mcp(allow=["b"])),
        ],
        ["a", "b"],
    )
    assert [policy.mcp.allow for policy in lent] == [["b"], [], ["b"]]


@pytest.mark.parametrize("pattern", ["google-*", "Google-Workspace", "*"])
def test_a_native_agent_is_lent_the_servers_a_level_names_by_pattern(
    pattern: str,
) -> None:
    from agent_shield.acp.proxy import lend_mcp_servers

    names = ["google-workspace", "tavily"]
    servers = [SimpleNamespace(name=name) for name in names]
    organization = level("organization", mcp=Mcp(allow=[pattern]))
    rules = level("team", mcp=Mcp(allow=["google-workspace"]))
    for documents in ([organization, rules], [rules, organization]):
        lent = lending_the_fewest(documents, names)
        assert lend_mcp_servers(servers, lent) == ([servers[0]], ["tavily"])
    # A level that lists some alone is read the same way.
    alone = lend_mcp_servers(servers, lending_the_fewest([organization], names))[0]
    assert servers[0] in alone


def test_levels_that_lend_no_server_in_common_lend_none() -> None:
    from agent_shield.acp.proxy import lend_mcp_servers

    lent = lending_the_fewest(
        [
            level("organization", mcp=Mcp(allow=["a"])),
            level("session", mcp=Mcp(allow=["b"])),
        ],
        ["a", "b"],
    )
    servers = [SimpleNamespace(name="a"), SimpleNamespace(name="b")]
    assert lend_mcp_servers(servers, lent) == ([], ["a", "b"])


def test_a_native_agent_every_level_does_not_admit_is_refused() -> None:
    from agent_shield.policy.model import Harnesses

    from agent_runtimes.guardrails.shield_policy import harness_refusal

    policies = [
        level("organization", harnesses=Harnesses(admit=["codex", "claude-code"])),
        level("session", harnesses=Harnesses(admit=["codex"])),
    ]
    assert harness_refusal(policies, "codex") is None
    assert "session policy" in (harness_refusal(policies, "claude-code") or "")
