# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The NEXUS contract: its builders and its limits."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from agent_runtimes.nexus.contract import (
    MAX_HOPS,
    MAX_POST_CHARS,
    AgentPost,
    agent_author,
    agent_said_by,
)

AGENT = "01JAGENT000000000000000000"
SESSION = "01JSESSION0000000000000000"
MESSAGE = "01JMESSAGE0000000000000000"


def test_an_agent_author_is_stamped_trimmed_and_uppercased() -> None:
    author = agent_author(
        AGENT.lower(),
        "  Re  searcher ",
        " 🔬 ",
        f"{AGENT}:{SESSION}".lower(),
        {"kind": "user", "handle": "ada"},
    )
    assert author == {
        "kind": "agent",
        "uid": AGENT,
        "name": "Re searcher",
        "handle": None,
        "emoji": "🔬",
        "session": f"{AGENT}:{SESSION}",
        "runs_as": {"kind": "user", "handle": "ada"},
    }
    assert agent_said_by(author) == "Re searcher (agent)"


def test_only_an_agent_is_said_by_as_one() -> None:
    assert agent_said_by({"kind": "person", "name": "Ann"}) == ""
    assert agent_said_by(None) == ""


def test_a_post_holds_its_limits() -> None:
    post = AgentPost(
        uid=MESSAGE.lower(),
        from_address=f"{AGENT}:{SESSION}",
        to_agent_uid=AGENT,
        text="Review this.",
    )
    assert post.uid == MESSAGE and post.hop == 0 and post.refs == []
    with pytest.raises(ValidationError):
        AgentPost(
            uid=MESSAGE,
            from_address=f"{AGENT}:{SESSION}",
            to_agent_uid=AGENT,
            text="x" * (MAX_POST_CHARS + 1),
        )
    with pytest.raises(ValidationError):
        AgentPost(
            uid=MESSAGE,
            from_address=f"{AGENT}:{SESSION}",
            to_agent_uid=AGENT,
            text="Go",
            hop=MAX_HOPS + 1,
        )
    with pytest.raises(ValidationError):
        AgentPost(uid=MESSAGE, from_address=AGENT, to_agent_uid=AGENT, text="Go")
