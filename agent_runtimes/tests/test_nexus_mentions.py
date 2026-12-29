# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The agents a person's message names: exact ``@name``, at most three, never S's own."""

from __future__ import annotations

from typing import List

from agent_runtimes.nexus.contract import MAX_MENTIONS, Mentionable
from agent_runtimes.nexus.mentions import mention_key, mentions_of, named_in

OWN = "01JAAAAAAAAAAAAAAAAAAAAAAA"


def _agent(name: str, uid: str) -> Mentionable:
    return {
        "agent_uid": uid,
        "name": name.title(),
        "mention": f"@{name}",
        "emoji": "",
        "runs_as": {"kind": "user", "handle": "ada"},
        "same_account": True,
    }


KNOWN: List[Mentionable] = [
    _agent("researcher", "01JBBBBBBBBBBBBBBBBBBBBBBB"),
    _agent("writer", "01JCCCCCCCCCCCCCCCCCCCCCCC"),
    _agent("coder", "01JDDDDDDDDDDDDDDDDDDDDDDD"),
    _agent("reviewer", "01JEEEEEEEEEEEEEEEEEEEEEEE"),
    _agent("lead", OWN),
]


def _names(found: List[Mentionable]) -> List[str]:
    return [agent["mention"] for agent in found]


def test_a_name_is_an_at_not_glued_to_a_word_and_an_email_names_nobody() -> None:
    assert named_in("@Researcher, look at ada@example.com (and @writer.)") == [
        "researcher",
        "writer",
    ]
    assert named_in("no mention here") == []
    assert named_in("@researcher @RESEARCHER") == ["researcher"]
    assert mention_key("@Writer.") == "writer"


def test_exact_names_in_order_each_once() -> None:
    found = mentions_of("@writer then @researcher and @writer again", KNOWN)
    assert _names(found) == ["@writer", "@researcher"]
    # A prefix is no match.
    assert mentions_of("@research this", KNOWN) == []


def test_at_most_three_and_never_the_sessions_own_agent() -> None:
    found = mentions_of("@lead @researcher @writer @coder @reviewer", KNOWN, own=OWN)
    assert _names(found) == ["@researcher", "@writer", "@coder"]
    assert len(found) == MAX_MENTIONS
    assert mentions_of("@lead", KNOWN, own=OWN.lower()) == []
