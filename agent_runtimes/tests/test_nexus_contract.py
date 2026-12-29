# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The NEXUS contract: its builders and its limits."""

from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from agent_runtimes.nexus.contract import (
    ATTACHED,
    ATTACHED_TOKEN_S,
    CLIENTS,
    INVITE_CODE_S,
    INVITE_HOURS,
    INVITE_MAX_HOURS,
    MAX_HOPS,
    MAX_POST_CHARS,
    MENTION_DEADLINE_S,
    MENTION_OP,
    MESSAGE_ID,
    QUEUED_MENTIONS,
    REACHES,
    READ_ROWS,
    AgentPost,
    AttachedGrant,
    agent_author,
    agent_said_by,
    attached_author,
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
    assert post.uid == MESSAGE.lower() and post.hop == 0 and post.refs == []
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


def test_an_attached_agent_is_stamped_with_its_client_and_sponsor() -> None:
    """An attached agent's author names its client and its sponsor."""
    grant: AttachedGrant = {
        "agent_uid": AGENT.lower(),
        "name": "Claude Code",
        "emoji": "",
        "client": "claude-code",
        "sponsor": {"uid": "01JANN0000000000000000000A", "name": "  Ann   Lee "},
        "runs_as": {"kind": "user", "handle": "ann"},
        "session": f"{AGENT}:{SESSION}".lower(),
        "invite_uid": MESSAGE,
        "expires": "2027-01-01T00:00:00Z",
    }
    author = attached_author(grant)
    assert author["uid"] == AGENT and author["session"] == f"{AGENT}:{SESSION}"
    assert author["client"] == "claude-code"
    assert author["sponsor"] == {"uid": "01JANN0000000000000000000A", "name": "Ann Lee"}
    assert agent_said_by(author) == "Claude Code (agent), with Ann Lee"


def test_the_attached_kinds_and_deadlines_hold_together() -> None:
    """The attached kinds and deadlines are consistent."""
    assert ATTACHED == "attached" and MENTION_OP == "nexus_mention"
    assert REACHES == ("runtime", "a2a", "attached")
    assert "claude-code" in CLIENTS and "a2a" not in CLIENTS
    assert INVITE_CODE_S < ATTACHED_TOKEN_S < MENTION_DEADLINE_S * 2
    assert INVITE_HOURS < INVITE_MAX_HOURS
    assert QUEUED_MENTIONS >= 1 and READ_ROWS <= 50


def test_a_post_names_its_message_by_the_session_s_own_id() -> None:
    """A message id is the session's own (a uuid4's hex), not a ULID."""
    uid = "0123456789abcdef0123456789abcdef"
    post = AgentPost(
        uid=f" {uid} ", from_address=f"{AGENT}:{SESSION}", to_agent_uid=AGENT, text="Go"
    )
    assert post.uid == uid and re.fullmatch(MESSAGE_ID, uid)
    for bad in ("", "x" * 65, "a b", "a/b", "a:b"):
        with pytest.raises(ValidationError):
            AgentPost(
                uid=bad,
                from_address=f"{AGENT}:{SESSION}",
                to_agent_uid=AGENT,
                text="Go",
            )
