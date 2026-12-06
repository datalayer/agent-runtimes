# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""/agentspec: the spec of the agent you talk to, emoji and name first."""

from __future__ import annotations

from agent_runtimes.chat.commands import _BUILTIN_GROUPS
from agent_runtimes.chat.commands.agentspec import heading_of, spec_lines

SPEC = {
    "id": "assistant",
    "name": "Assistant",
    "emoji": "🤖",
    "description": "A helpful assistant.",
    "model": "bedrock:us.anthropic.claude-sonnet-5-5",
    "tags": ["general"],
    "mcp_servers": [{"id": "tavily"}, {"id": "github"}],
    "skills": [],
    "codemode": True,
    "system_prompt": "You are " + "helpful " * 40,
    "welcome_message": "Hello!",
}


def test_the_heading_says_the_emoji_and_the_name() -> None:
    assert heading_of(SPEC, "assistant") == "🤖  Assistant"
    assert heading_of({}, "assistant") == "assistant"


def test_the_fields_are_said_in_order_empty_ones_left_out() -> None:
    lines = spec_lines(SPEC)
    labels = [line.split(":")[0].strip() for line in lines]
    assert labels == [
        "Id",
        "Description",
        "Model",
        "Tags",
        "MCP servers",
        "Codemode",
        "Welcome",
        "System prompt",
    ]
    assert any(line.endswith("tavily, github") for line in lines)
    assert any(line.endswith("on") and "Codemode" in line for line in lines)
    prompt = next(line for line in lines if "System prompt" in line)
    assert prompt.endswith("…")


def test_unknown_fields_follow() -> None:
    lines = spec_lines({"id": "a", "author": "Datalayer"})
    assert lines[-1].split() == ["Author:", "Datalayer"]


def test_it_is_listed_with_the_agents() -> None:
    assert "agentspec" in dict(_BUILTIN_GROUPS)["Agents"]
