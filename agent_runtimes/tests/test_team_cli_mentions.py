# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``@`` at the prompt completes the agents one may mention in the session.

The mentionable route is read once (mocked here: its route belongs to the
runtime), a reader shared to read mentions nobody, and the completer filters
on the client, never calling the route again.
"""

from __future__ import annotations

from typing import Any, List, cast

import httpx
import pytest
from agent_teams.mentions.contract import (
    MENTIONABLE_PATH,
    MENTIONABLE_ROWS,
    Mentionable,
)
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from agent_runtimes.chat.mentions import (
    MentionCompleter,
    MentionsRefused,
    mention_of,
    mentionable_url,
    read_mentionable,
)
from agent_runtimes.sessions.shared import SHARED_TO_READ

SESSIONS = "http://rt/api/v1/agents/01JLEAD/sessions"

RESEARCHER: Mentionable = {
    "agent_uid": "01JRESEARCHER",
    "name": "Researcher",
    "mention": "researcher",
    "emoji": "🔬",
    "runs_as": {"kind": "user", "handle": "ada"},
    "same_account": True,
}
REVIEWER: Mentionable = {
    "agent_uid": "01JREVIEWER",
    "name": "Reviewer",
    "mention": "@reviewer",
    "emoji": "",
    "runs_as": {"kind": "organization", "handle": "acme"},
    "same_account": False,
}


def _client(status: int, body: Any, calls: List[httpx.Request]) -> httpx.Client:
    """Client."""

    def answer(request: httpx.Request) -> httpx.Response:
        """Answer."""
        calls.append(request)
        return httpx.Response(status, json=body)

    return httpx.Client(transport=httpx.MockTransport(answer))


def test_the_route_is_the_contracts() -> None:
    """The route is the contracts."""
    assert mentionable_url(SESSIONS + "/", "01JS") == (
        "http://rt/api/v1"
        + MENTIONABLE_PATH.format(agent_uid="01JLEAD", session_uid="01JS")
    )


def test_one_read_says_the_agents_capped() -> None:
    """One read says the agents capped."""
    calls: List[httpx.Request] = []
    many = [dict(RESEARCHER, agent_uid=f"A{i}") for i in range(MENTIONABLE_ROWS + 5)]
    agents = read_mentionable(
        mentionable_url(SESSIONS, "01JS"),
        {"Authorization": "Bearer t"},
        client=_client(200, {"agents": many}, calls),
    )
    assert len(agents) == MENTIONABLE_ROWS
    assert len(calls) == 1
    assert calls[0].headers["Authorization"] == "Bearer t"


def test_a_reader_mentions_nobody_and_a_refusal_is_said() -> None:
    """A reader mentions nobody and a refusal is said."""
    assert read_mentionable("http://rt/x", {}, client=_client(403, {}, [])) == []
    # Shared to read, as the runtime says it: nobody is mentioned, nothing is said.
    reader = _client(403, {"detail": SHARED_TO_READ}, [])
    assert read_mentionable("http://rt/x", {}, client=reader) == []
    # Any other refusal is its sentence: what the MCP server refused.
    sentence = "team_members needs the scope teams:read."
    with pytest.raises(MentionsRefused) as refused:
        read_mentionable(
            "http://rt/x", {}, client=_client(403, {"detail": sentence}, [])
        )
    assert str(refused.value) == sentence
    with pytest.raises(MentionsRefused, match="answered 500"):
        read_mentionable("http://rt/x", {}, client=_client(500, {}, []))


def _completions(completer: MentionCompleter, text: str) -> List[Any]:
    """Completions."""
    return list(completer.get_completions(Document(text), CompleteEvent()))


def test_at_completes_the_agents_filtered_as_typed() -> None:
    """At completes the agents filtered as typed."""
    completer = MentionCompleter()
    assert _completions(completer, "@") == []
    completer.feed([RESEARCHER, REVIEWER])
    both = _completions(completer, "ask @")
    assert [c.text for c in both] == ["@researcher ", "@reviewer "]
    assert both[0].start_position == -1
    assert both[0].display_text == "🔬 @researcher"
    assert "runs as ada" in both[0].display_meta_text
    # Another account's agent gets the mention's text only, and says so.
    assert "gets the mention only" in both[1].display_meta_text
    # An agent attached to the session reads all of it, and says so.
    completer.feed(
        [
            cast(
                Mentionable,
                {**REVIEWER, "mention": "@claude-code", "reach": "attached"},
            )
        ]
    )
    [coding] = _completions(completer, "@cl")
    assert "reads the whole session (agent attached)" in (coding.display_meta_text)
    assert "mention only" not in coding.display_meta_text
    completer.feed([RESEARCHER, REVIEWER])
    assert [c.text for c in _completions(completer, "hi @rev")] == ["@reviewer "]
    assert _completions(completer, "@rev")[0].start_position == -4
    # Not a mention: an address, or no @ under the cursor.
    assert _completions(completer, "mail ada@re") == []
    assert _completions(completer, "hello") == []


def test_a_mention_is_its_at_and_name() -> None:
    """A mention is its at and name."""
    assert mention_of(RESEARCHER) == "@researcher"
    assert mention_of(REVIEWER) == "@reviewer"
    assert mention_of({"name": "Writer"}) == "@Writer"


def test_the_own_agent_is_no_unlisted_name_and_an_invited_one_is_refused_here() -> None:
    """What the same read says beside who may be named: the session's own
    agent, named, is nobody the runtime is asked about; a native agent
    invited that has not joined is refused before anything is posted."""
    from agent_runtimes.commands.sessions import invited_names, unlisted_names

    why = "Its sponsor has not approved its key yet."
    body = {
        "agents": [RESEARCHER],
        "own": ["@Drill-Cloud"],
        "invited": [{"mention": "@claude", "name": "Claude", "why": why}],
    }
    agents = read_mentionable("http://rt/x", {}, client=_client(200, body, []))
    assert agents == [RESEARCHER]
    assert agents.own == {"drill-cloud"} and agents.invited == {"claude": why}  # type: ignore[attr-defined]
    text = "@drill-cloud ask @researcher, then @claude and @nobody"
    assert unlisted_names(text, agents) == ["claude", "nobody"]
    assert invited_names(text, agents) == [
        f"@claude was invited and has not joined: {why} Nothing was posted."
    ]
    assert invited_names("@researcher hello", agents) == []
    # A plain list says neither.
    assert unlisted_names("@drill-cloud hi", [RESEARCHER]) == ["drill-cloud"]
    assert invited_names(text, [RESEARCHER]) == []
