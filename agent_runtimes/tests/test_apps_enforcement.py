# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's rules, enforced before every tool call.

The capability runs before each tool the agent calls: it does the reading,
asks the person before what its rules say to ask about, and refuses what is
left to them — whatever form the call takes: a tool by its runtime name,
`call_tool`, a catalogue tool, or code that names tools.
"""

from typing import Any

import pytest
from agent_shield.policy import Rule
from agent_shield.rules import RuleDecision, classes_of, gives
from agent_shield.rules.session import SessionRules
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import ToolDefinition

from agent_runtimes.agents.enforcement import (
    NO_SHELL,
    TEAM_TOOL,
    AgentRuleBlockedError,
    AgentRulesCapability,
    Enforced,
)
from agent_runtimes.agents.rules import TABLES
from agent_runtimes.mcp.datalayer_gateway import TEAMS_SERVER_ID
from agent_runtimes.specs.actions import SERVER_ACTIONS
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE
from agent_runtimes.types import AgentSpec

TRIAGE = AGENT_CATALOGUE["inbox-triage"]


def app(**changes: Any) -> AgentSpec:
    data: dict = {
        "id": "desk",
        "name": "Desk",
        "kind": "chat",
        "extends": "crawler:0.0.1",
        "mcp_servers": [{"server": "google-workspace", "access": "write"}],
    }
    data.update(changes)
    return AgentSpec.model_validate(data)


class Harness:
    """A capability with a person who answers, and a record of what happened."""

    def __init__(
        self, spec: AgentSpec, *, approve: bool = True, **options: Any
    ) -> None:
        self.asked: list[tuple[str, RuleDecision]] = []
        self.recorded: list[Enforced] = []
        self.approve = approve

        async def ask(tool: str, args: dict, decision: RuleDecision) -> None:
            self.asked.append((tool, decision))
            if not self.approve:
                raise AgentRuleBlockedError(decision)

        self.capability = AgentRulesCapability(
            app=spec,
            ask=ask,
            record=self.recorded.append,
            known_mcp_tools=lambda: {
                "google-workspace__send_gmail_message",
                "tavily_search",
            },
            **options,
        )

    async def call(
        self, tool: str, args: dict | None = None, *, toolset: str = ""
    ) -> dict:
        arguments = dict(args or {})
        return await self.capability.before_tool_execute(
            None,
            call=ToolCallPart(tool, arguments),
            tool_def=ToolDefinition(name=tool, toolset_id=toolset) if toolset else None,
            args=arguments,
        )


@pytest.mark.asyncio
async def test_reading_is_done_without_asking() -> None:
    harness = Harness(TRIAGE)
    args = {"query": "is:unread"}
    assert await harness.call("google-workspace__search_gmail_messages", args) == args
    assert harness.asked == []
    assert harness.recorded[0].decision.behaviour == "do_it"


@pytest.mark.asyncio
async def test_sending_asks_the_person_first_and_goes_on_when_they_approve() -> None:
    harness = Harness(TRIAGE)
    await harness.call(
        "google-workspace__send_gmail_message", {"to": "marta@example.com"}
    )
    assert [(tool, decision.rule) for tool, decision in harness.asked] == [
        ("google-workspace__send_gmail_message", "Send a message")
    ]


@pytest.mark.asyncio
async def test_what_the_person_declines_does_not_run() -> None:
    harness = Harness(TRIAGE, approve=False)
    with pytest.raises(AgentRuleBlockedError):
        await harness.call("google-workspace__send_gmail_message", {})


@pytest.mark.asyncio
async def test_what_is_left_to_the_person_is_refused_with_its_rule() -> None:
    harness = Harness(TRIAGE)
    with pytest.raises(AgentRuleBlockedError, match="Delete anything"):
        await harness.call(
            "google-workspace__modify_gmail_message_labels",
            {"add_label_ids": ["TRASH"]},
        )
    # The same tool, archiving: done.
    await harness.call(
        "google-workspace__modify_gmail_message_labels", {"remove_label_ids": ["INBOX"]}
    )
    assert harness.asked == []
    assert [entry.decision.behaviour for entry in harness.recorded] == [
        "leave_to_me",
        "do_it",
    ]


@pytest.mark.asyncio
async def test_a_bare_tool_name_is_found_on_the_server_that_serves_it() -> None:
    harness = Harness(TRIAGE)
    await harness.call("search_gmail_messages", {})
    assert (
        harness.recorded[-1].decision.tool == "google-workspace.search_gmail_messages"
    )
    # A tool of a server the agent is not connected to is not reached.
    with pytest.raises(AgentRuleBlockedError, match="not connected"):
        await harness.call("tavily_search", {"query": "x"})


@pytest.mark.asyncio
async def test_call_tool_is_decided_on_the_tool_it_calls_and_its_arguments() -> None:
    harness = Harness(TRIAGE)
    await harness.call(
        "call_tool",
        {"tool_name": "search_gmail_messages", "arguments": {"query": "x"}},
    )
    assert harness.recorded[-1].decision.behaviour == "do_it"
    with pytest.raises(AgentRuleBlockedError, match="Delete anything"):
        await harness.call(
            "call_tool",
            {
                "tool_name": "google-workspace__modify_gmail_message_labels",
                "arguments": {"add_label_ids": ["SPAM"]},
            },
        )
    # Without its arguments, a tool is decided for the worst it can do.
    with pytest.raises(AgentRuleBlockedError):
        await harness.call("call_tool", {"tool_name": "modify_gmail_message_labels"})


@pytest.mark.asyncio
async def test_code_runs_only_with_the_shell_on() -> None:
    harness = Harness(TRIAGE)
    with pytest.raises(AgentRuleBlockedError, match="shell is off"):
        await harness.call("execute_code", {"code": "print(1)"})
    assert harness.recorded[-1].decision.because == NO_SHELL


@pytest.mark.asyncio
async def test_code_is_decided_on_every_tool_it_names_for_the_worst_each_can_do() -> (
    None
):
    shell = {"computer": {"shell": True}}
    reader = Harness(app(permissions=shell))
    # Code that names no tool runs: the shell is on.
    await reader.call("execute_code", {"code": "print(1)"})
    assert reader.recorded[-1].decision.behaviour == "do_it"
    # Code spells a server's name as Python does.
    code = (
        "from generated.mcp.google_workspace import search_gmail_messages\n"
        "search_gmail_messages(query='x')"
    )
    await reader.call("execute_code", {"code": code})
    assert reader.recorded[-1].decision.behaviour == "do_it"
    # Labelling in code can trash: without the arguments, it asks first.
    labels = "call_tool('google-workspace__modify_gmail_message_labels', {})"
    await reader.call("execute_code", {"code": labels})
    assert reader.asked[-1][1].tool == "google-workspace.modify_gmail_message_labels"


@pytest.mark.asyncio
async def test_a_catalogue_tool_is_known_by_its_id_or_its_method() -> None:
    harness = Harness(
        app(
            rules=[
                {"action": "Send", "applies_to": ["send"], "behaviour": "leave_to_me"}
            ]
        )
    )
    with pytest.raises(AgentRuleBlockedError, match="Send"):
        await harness.call("runtime-send-mail", {})
    with pytest.raises(AgentRuleBlockedError, match="Send"):
        await harness.call("runtime_send_mail", {})
    await harness.call("runtime_echo", {"text": "hi"})
    assert harness.recorded[-1].decision.behaviour == "do_it"


@pytest.mark.asyncio
async def test_looking_for_tools_is_reading() -> None:
    harness = Harness(TRIAGE)
    for tool in ("search_tools", "list_tool_names", "load_skill"):
        await harness.call(tool, {"query": "mail"})
    assert {entry.decision.behaviour for entry in harness.recorded} == {"do_it"}


@pytest.mark.asyncio
async def test_searching_memory_reads_and_remembering_writes() -> None:
    """The memory capability's tools are classed: a search was left to the person
    and refused in a run nobody watched (the Month-end Close stage, run1)."""
    harness = Harness(TRIAGE)
    await harness.call("search_memory", {"query": "accruals"})
    assert harness.recorded[-1].decision.classes == ("read",)
    assert harness.recorded[-1].decision.behaviour == "do_it"
    await harness.call("remember", {"content": "Closes on the 5th."})
    assert harness.recorded[-1].decision.classes == ("write",)
    assert harness.recorded[-1].decision.behaviour == "ask_first"
    assert [tool for tool, _ in harness.asked] == ["remember"]


@pytest.mark.asyncio
async def test_a_tool_nobody_classed_is_left_to_the_person_unless_the_session_says() -> (
    None
):
    harness = Harness(TRIAGE)
    with pytest.raises(AgentRuleBlockedError, match="Nobody has said"):
        await harness.call("mystery_tool", {})
    told = Harness(TRIAGE, extra_classes={"mystery_tool": ["read"]})
    await told.call("mystery_tool", {})
    assert told.recorded[-1].decision.behaviour == "do_it"


@pytest.mark.asyncio
async def test_what_the_session_says_of_a_tool_cannot_grant_a_connection() -> None:
    told = Harness(
        TRIAGE,
        extra_classes={
            "tavily_search": ["read"],
            "google-workspace__search_drive_files": ["read"],
            "google-workspace__send_gmail_message": ["read"],
        },
    )
    # Not connected to Tavily: still not reached.
    with pytest.raises(AgentRuleBlockedError, match="not connected"):
        await told.call("tavily_search", {})
    # Left out by the connection's `only`: still left out.
    with pytest.raises(AgentRuleBlockedError, match="leaves"):
        await told.call("google-workspace__search_drive_files", {})
    # Classed by the catalogue as sending: still asks.
    await told.call("google-workspace__send_gmail_message", {})
    assert told.asked and told.asked[-1][1].behaviour == "ask_first"


@pytest.mark.asyncio
async def test_do_it_if_asked_asks_without_an_approval_given_in_advance() -> None:
    granted = app(
        rules=[{"action": "Send", "applies_to": ["send"], "behaviour": "if_asked"}]
    )
    harness = Harness(granted)
    await harness.call("google-workspace__send_gmail_message", {})
    assert harness.asked and harness.asked[0][1].behaviour == "if_asked"


# --- what a connection gives -----------------------------------------


def _defs(*names: str) -> list[ToolDefinition]:
    return [
        ToolDefinition(name=name, parameters_json_schema={"type": "object"})
        for name in names
    ]


def test_a_read_connection_gives_no_tool_that_writes_anywhere_in_the_catalogue() -> (
    None
):
    # Every tool of every classed server, at both levels: read gives only
    # what only reads; read and write gives everything the connection reaches.
    for server, actions in SERVER_ACTIONS.items():
        reading = app(mcp_servers=[{"server": server, "access": "read"}])
        writing = app(mcp_servers=[{"server": server, "access": "write"}])
        for name in actions.tools:
            ref = f"{server}.{name}"
            classes = classes_of(ref, tables=TABLES)
            assert gives(reading, ref, tables=TABLES) == (
                bool(classes) and set(classes) == {"read"}
            ), ref
            assert gives(writing, ref, tables=TABLES), ref


def test_a_tool_nobody_classed_is_not_given_by_a_read_connection() -> None:
    # Unknown is taken to write: a read connection to a server nobody
    # classed gives nothing, one that reads and writes gives it to decide.
    assert not gives(
        app(mcp_servers=[{"server": "github", "access": "read"}]),
        "github.create_issue",
        tables=TABLES,
    )
    assert gives(
        app(mcp_servers=[{"server": "github", "access": "write"}]),
        "github.create_issue",
        tables=TABLES,
    )


def test_nothing_is_given_without_a_connection_nor_outside_only() -> None:
    assert not gives(TRIAGE, "tavily.tavily_search", tables=TABLES)
    assert not gives(TRIAGE, "google-workspace.search_drive_files", tables=TABLES)
    assert gives(TRIAGE, "google-workspace.send_gmail_message", tables=TABLES)
    with pytest.raises(ValueError, match="not a tool of a server"):
        gives(TRIAGE, "runtime-echo", tables=TABLES)


@pytest.mark.asyncio
async def test_the_agent_is_given_only_what_its_connections_give() -> None:
    reading = app(mcp_servers=[{"server": "google-workspace", "access": "read"}])
    capability = AgentRulesCapability(
        app=reading, known_mcp_tools=lambda: {"tavily_search"}
    )
    offered = _defs(
        "google-workspace__search_gmail_messages",
        "google-workspace__send_gmail_message",
        "google-workspace__get_gmail_attachment_content",
        "google-workspace__a_tool_nobody_classed",
        "tavily_search",
        "execute_code",
        "call_tool",
        "search_tools",
        "runtime_echo",
    )
    given = await capability.prepare_tools(None, offered)
    # Its shell is off: no tool that runs code is given.
    assert [tool.name for tool in given] == [
        "google-workspace__search_gmail_messages",
        "call_tool",
        "search_tools",
        "runtime_echo",
    ]


@pytest.mark.asyncio
async def test_a_model_is_never_shown_a_tool_its_connection_does_not_give() -> None:
    seen: list[str] = []

    def model(messages: list, info: AgentInfo) -> ModelResponse:
        seen.extend(tool.name for tool in info.function_tools)
        return ModelResponse(parts=[TextPart("done")])

    agent = Agent(
        FunctionModel(model),
        capabilities=[
            AgentRulesCapability(
                app=app(mcp_servers=[{"server": "tavily", "access": "read"}]),
                known_mcp_tools=lambda: set(),
            )
        ],
    )

    @agent.tool_plain(name="tavily__tavily_search")
    def search() -> str:
        return "found"

    @agent.tool_plain(name="slack__slack_post_message")
    def send() -> str:
        return "sent"

    await agent.run("hello")
    assert seen == ["tavily__tavily_search"]


TEAM_SAID = {
    "session": "01J0000000000000000000000S",
    "request_id": "01J0000000000000000000000R",
    "text": "Done.",
}


@pytest.mark.asyncio
async def test_a_team_tool_is_classed_and_done_in_the_agents_own_team() -> None:
    """The team tools of the gateway, held by the runtime as `datalayer-teams`:
    nobody had classed them, so every call of one failed its turn (run1)."""
    harness = Harness(TRIAGE)
    await harness.call("team_reply", TEAM_SAID, toolset=TEAMS_SERVER_ID)
    decided = harness.recorded[-1].decision
    assert decided.tool == "datalayer-teams.team_reply"
    assert (decided.classes, decided.behaviour) == (("write",), "do_it")
    assert decided.because == TEAM_TOOL
    await harness.call(
        "team_ask", {"to": "@critic", "text": "?"}, toolset=TEAMS_SERVER_ID
    )
    assert harness.recorded[-1].decision.behaviour == "do_it"
    await harness.call("team_read", {}, toolset=TEAMS_SERVER_ID)
    assert harness.recorded[-1].decision.classes == ("read",)
    assert harness.recorded[-1].decision.behaviour == "do_it"
    # Nobody is asked: what it says stays in its team.
    assert harness.asked == []


def test_every_team_tool_of_the_gateway_has_a_class() -> None:
    """As agent-teams declares them: a tool that needs `teams:message` writes,
    one that needs `teams:read` reads, and none sends."""
    from agent_teams.mentions.contract import SCOPE_MESSAGE, TEAM_TOOLS

    classed = SERVER_ACTIONS[TEAMS_SERVER_ID].tools
    for tool in TEAM_TOOLS:
        wanted = ["write" if tool.scope == SCOPE_MESSAGE else "read"]
        assert classed[tool.name] == wanted, tool.name
    assert classed["team_reply"] == ["write"] and classed["team_read"] == ["read"]
    # The board of a team, by the names the gateway serves it under.
    assert {name: does for name, does in classed.items() if "board" in name} == {
        "team_board_list": ["read"],
        "team_board_add": ["write"],
        "team_board_take": ["write"],
        "team_board_update": ["write"],
        "team_board_finish": ["write"],
    }
    assert all(name.startswith("team_") for name in classed)
    assert SERVER_ACTIONS[TEAMS_SERVER_ID].default == []


@pytest.mark.asyncio
async def test_a_team_tool_is_done_under_an_agents_own_rules_on_a_class() -> None:
    """A rule on what it writes or sends speaks of the world outside its team."""
    ruled = app(
        rules=[
            {"action": "Write", "applies_to": ["write"], "behaviour": "leave_to_me"},
            {"action": "Send", "applies_to": ["send"], "behaviour": "ask_first"},
        ]
    )
    harness = Harness(ruled)
    await harness.call("team_reply", TEAM_SAID, toolset=TEAMS_SERVER_ID)
    assert harness.recorded[-1].decision.because == TEAM_TOOL
    assert harness.asked == []


@pytest.mark.asyncio
async def test_a_rule_that_names_a_team_tool_decides_it() -> None:
    ruled = app(
        rules=[
            {
                "action": "Never message the team",
                "applies_to": ["datalayer-teams.team_send"],
                "behaviour": "leave_to_me",
            }
        ]
    )
    harness = Harness(ruled)
    with pytest.raises(AgentRuleBlockedError, match="Never message the team"):
        await harness.call(
            "team_send", {"to": "@critic", "text": "Hi"}, toolset=TEAMS_SERVER_ID
        )
    await harness.call("team_reply", TEAM_SAID, toolset=TEAMS_SERVER_ID)
    assert harness.recorded[-1].decision.behaviour == "do_it"


@pytest.mark.asyncio
async def test_a_team_tool_under_its_bare_name_is_decided_the_same() -> None:
    """Its toolset unsaid (run1's log named a bare `team_reply`): the same
    classes and the same decision, after every tool of the agent's own."""
    harness = Harness(TRIAGE)
    await harness.call("team_reply", TEAM_SAID)
    decided = harness.recorded[-1].decision
    assert decided.tool == "datalayer-teams.team_reply"
    assert (decided.classes, decided.behaviour) == (("write",), "do_it")
    assert decided.because == TEAM_TOOL
    await harness.call("team_board_list", {})
    assert harness.recorded[-1].decision.classes == ("read",)
    with pytest.raises(AgentRuleBlockedError, match="Nobody has said"):
        await harness.call("team_added_tomorrow", {})


@pytest.mark.asyncio
async def test_a_rule_a_person_adds_to_the_session_wins_over_a_team_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """*Ask before every write*, added to a running session: a team tool that
    writes asks first, as any write does; one that reads is still done."""
    from agent_runtimes.agents import record
    from agent_runtimes.agents.enforcement import SESSION_RULE
    from agent_runtimes.guardrails import session_rules

    monkeypatch.setattr(record, "current_session", lambda: "S-1")
    monkeypatch.setattr(session_rules, "_RULES", SessionRules())
    session_rules.session_rules().add(
        "S-1",
        Rule(name="Ask before every write", decision="ask", classes=["write"]),
        agent=None,
        above=[],
    )
    harness = Harness(TRIAGE)
    await harness.call("team_reply", TEAM_SAID, toolset=TEAMS_SERVER_ID)
    decided = harness.recorded[-1].decision
    assert (decided.behaviour, decided.because) == ("ask_first", SESSION_RULE)
    assert decided.rule == "Ask before every write"
    assert [tool for tool, _ in harness.asked] == ["team_reply"]
    await harness.call("team_read", {}, toolset=TEAMS_SERVER_ID)
    assert harness.recorded[-1].decision.behaviour == "do_it"
    assert harness.recorded[-1].decision.because == TEAM_TOOL


@pytest.mark.asyncio
async def test_a_team_tool_nobody_classed_is_left_to_the_person() -> None:
    harness = Harness(TRIAGE)
    with pytest.raises(AgentRuleBlockedError, match="Nobody has said"):
        await harness.call("team_added_tomorrow", {}, toolset=TEAMS_SERVER_ID)
    # Nor is another server's tool a team tool for being named like one.
    with pytest.raises(AgentRuleBlockedError, match="not connected"):
        await harness.call("team_reply", TEAM_SAID, toolset="slack")


@pytest.mark.asyncio
async def test_a_team_tool_is_done_with_nobody_present() -> None:
    """A turn of an agent team nobody watches answers all the same."""
    harness = Harness(TRIAGE, unattended=lambda: True)
    await harness.call("team_reply", TEAM_SAID, toolset=TEAMS_SERVER_ID)
    assert harness.recorded[-1].decision.because == TEAM_TOOL


@pytest.mark.asyncio
async def test_the_model_is_shown_the_team_tools_whatever_the_agent_connects() -> None:
    capability = AgentRulesCapability(app=app(), known_mcp_tools=lambda: set())
    offered = [
        ToolDefinition(name="team_reply", toolset_id=TEAMS_SERVER_ID),
        ToolDefinition(name="team_read", toolset_id=TEAMS_SERVER_ID),
        ToolDefinition(name="slack_post_message", toolset_id="slack"),
    ]
    given = await capability.prepare_tools(None, offered)
    assert [tool.name for tool in given] == ["team_reply", "team_read"]


def test_the_team_tools_are_never_reached_as_a_server_of_the_gateway() -> None:
    """In the catalogue for its classes; held by the runtime with the agent's key."""
    from agent_runtimes.mcp.datalayer_gateway import gateway_query

    assert gateway_query(TEAMS_SERVER_ID) is None
    assert gateway_query("odoo-accounting") == "only=odoo-accounting"
