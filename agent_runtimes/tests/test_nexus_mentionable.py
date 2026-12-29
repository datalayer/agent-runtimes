# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who may be mentioned in a session (`nexus.mentionable`, `routes.nexus`).

Anybody who may post in a session gets, in one bounded read, the agents
ai-agents says they may open a session of (asked with their own token, held
a while), and the coding agents attached to the session. Somebody the
session is shared with to read gets a 403, anybody else a 404.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List, Tuple, cast

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents.callers import LOCAL, Caller
from agent_runtimes.agents.opening import NotLetIn
from agent_runtimes.context.identities import set_request_user_jwt
from agent_runtimes.nexus import mentionable as module
from agent_runtimes.nexus.contract import MENTIONABLE_PATH, Mentionable
from agent_runtimes.nexus.mentionable import mention_of, mentionable_for
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    DEPLOYED,
    DEPLOYMENT,
    _open,
    owned,
)
from agent_runtimes.tests.test_session_shared_joins import (  # noqa: F401 - fixtures
    Platform,
    platform,
)

#: S's own agent, as an address names it.
OWN = "01JS0AGENT0000000000000000"


def _row(agent_uid: str, name: str, handle: str, same: bool) -> Mentionable:
    """Say an agent as ai-agents offers it."""
    return {
        "agent_uid": agent_uid,
        "name": name,
        "mention": f"@{name.lower()}",
        "emoji": "",
        "runs_as": {"kind": "user", "handle": handle},
        "same_account": same,
    }


class AiAgents:
    """The ai-agents service, as asked who may be mentioned."""

    def __init__(self) -> None:
        """Offer four agents, refuse nothing, ask nothing yet."""
        self.asked: List[Tuple[str, str]] = []
        self.down = False
        self.rows = [
            _row("01JCR1T1C00000000000000000", "Critic", "bob", False),
            _row("01JP1ANNER0000000000000000", "Planner", "org-1", False),
            _row("01JRESEARCHER0000000000000", "Researcher", "ada", True),
            _row("01JWR1TER00000000000000000", "Writer", "bob", False),
        ]

    async def __call__(self, address: str, bearer: str) -> List[Mentionable]:
        """Answer the list, and count it."""
        self.asked.append((address, bearer))
        if self.down:
            raise NotLetIn(503, "ai-agents could not be asked who may be mentioned.")
        return [cast(Mentionable, dict(row)) for row in self.rows]


@pytest.fixture()
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> Iterator[AiAgents]:
    """Answer who may be mentioned in place of ai-agents.

    The agents other tests of the process left on this runtime are none of
    these tests' (`test_nexus_here` reads them).

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Holds this runtime's undeployed agents to none.

    Yields
    ------
    AiAgents
        What ai-agents is asked.
    """
    from agent_runtimes.nexus import here

    monkeypatch.setattr(here, "_undeployed", lambda: {})
    said = AiAgents()
    module.use_lister(said)
    yield said
    module.use_lister(None)


class Live:
    """Hold the session S, of Ada's notes assistant."""

    agent_id = "notes-assistant"
    agent_uid = OWN
    uid = "01JS0000000000000000000000"
    address = f"{OWN}:01JS0000000000000000000000"


def _for(caller: Any) -> List[Dict[str, Any]]:
    """Answer what a caller may mention in S."""

    async def asked() -> List[Dict[str, Any]]:
        """Ask it inside a request of theirs."""
        # The caller's own token, as the route holds it for the request.
        # The machine itself, as the runtime's own person's.
        set_request_user_jwt(
            caller.uid
            if caller.kind == "person"
            else "the-machines-person"
            if caller.kind == "local"
            else None
        )
        return [dict(row) for row in await mentionable_for(Live(), caller)]

    return asyncio.run(asked())


def _person(person: str) -> Caller:
    """Name a person, their handle their uid."""
    return Caller(kind="person", uid=person, handle=person)


def test_ai_agents_is_asked_once_with_the_posters_own_token(
    ai_agents: AiAgents,
) -> None:
    """Ask ai-agents as the poster, once a while, and offer what it answers."""
    rows = _for(_person("ada"))
    assert [row["mention"] for row in rows] == [
        "@critic",
        "@planner",
        "@researcher",
        "@writer",
    ]
    assert ai_agents.asked == [(Live.address, "ada")]
    by = {row["mention"]: row for row in rows}
    assert by["@researcher"]["same_account"] is True
    assert by["@writer"]["reach"] == "runtime"
    # Held a while: asked again, nothing is asked of ai-agents.
    _for(_person("ada"))
    assert len(ai_agents.asked) == 1
    # Another poster is asked about with their own token.
    _for(_person("bob"))
    assert ai_agents.asked[-1] == (Live.address, "bob")


def test_an_invited_coding_agent_is_never_offered_and_is_said_invited_from_the_same_answer(
    ai_agents: AiAgents,
) -> None:
    """ai-agents lists a coding agent invited into S (``reach: invited``): never
    offered to mention, read for the relay from the answer already read, and
    left out once the session's ledger holds it reached."""
    import time as clock

    from agent_runtimes.nexus.mentionable import invited_for
    from agent_runtimes.sessions import attached

    renamed = "01JNEXUSC1AUDE000000000000"
    ai_agents.rows.append(
        {
            **_row(renamed, "Nexus Claude", "ada", False),
            "mention": "@nexus-claude",
            "reach": "invited",  # type: ignore[typeddict-item]
        }
    )
    assert "@nexus-claude" not in [row["mention"] for row in _for(_person("ada"))]

    def invited() -> List[str]:
        async def asked() -> List[str]:
            set_request_user_jwt("ada")
            return [row["mention"] for row in await invited_for(Live(), _person("ada"))]

        return asyncio.run(asked())

    assert invited() == ["@nexus-claude"]
    assert len(ai_agents.asked) == 1
    attached.LEDGER[Live.uid] = {
        renamed: attached._Attached(
            author={
                "kind": "agent",
                "uid": renamed,
                "name": "Nexus Claude",
                "handle": None,
                "emoji": "",
                "session": Live.uid,
                "runs_as": {"kind": "user", "handle": "ada"},
            },
            expires_at=clock.time() + 600,
        )
    }
    try:
        assert invited() == []
    finally:
        attached.forget(Live.uid)


def test_s_own_agent_is_never_offered(ai_agents: AiAgents) -> None:
    """Drop S's own agent, should ai-agents name it."""
    ai_agents.rows.append(_row(OWN, "Notes", "ada", True))
    assert "@notes" not in [row["mention"] for row in _for(_person("ada"))]


def test_ai_agents_unanswered_answers_no_list_rather_than_a_wrong_one(
    ai_agents: AiAgents,
) -> None:
    """Refuse a list ai-agents did not answer."""
    ai_agents.down = True
    with pytest.raises(NotLetIn) as refused:
        _for(_person("carol"))
    assert refused.value.status == 503


def test_the_machine_is_asked_about_as_its_person_and_a_visitor_mentions_none(
    ai_agents: AiAgents,
) -> None:
    """Ask for the machine with its person's token; offer a visitor none."""
    assert len(_for(LOCAL)) == 4
    assert ai_agents.asked == [(Live.address, "the-machines-person")]
    assert _for(Caller(kind="visitor", uid="v")) == []
    assert len(ai_agents.asked) == 1


def test_the_answer_is_capped(
    ai_agents: AiAgents, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cap the answer at its rows."""
    monkeypatch.setattr(module, "MENTIONABLE_ROWS", 2)
    assert [row["mention"] for row in _for(LOCAL)] == ["@critic", "@planner"]


def test_two_agents_of_one_name_are_told_apart() -> None:
    """Tell apart two agents a name gives one mention."""
    taken: set = set()
    first = mention_of("Data Scout!", taken, "01JA00000000000000000000AB")
    second = mention_of("data  scout", taken, "01JA00000000000000000000CD")
    assert (first, second) == ("@data-scout", "@data-scout-00cd")
    assert mention_of("🔬", taken, "01JA00000000000000000000EF") == "@agent"


# --- the route ------------------------------------------------------------------


def _mentionable(client: TestClient, session: str, person: str) -> Any:
    """Ask the route as a person."""
    path = MENTIONABLE_PATH.format(
        agent_uid=agent_uid_of("notes-assistant"), session_uid=uid(session)
    )
    return client.get(f"/api/v1{path}", headers=as_(person))


def test_the_route_answers_who_may_post_and_refuses_a_reader(
    ai_agents: AiAgents,
    owned: Runtime,  # noqa: F811 - the fixture
    platform: Platform,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """Answer who may post, refuse a reader, hide the session from others."""
    _open(remote, "nexus-bob", "bob")
    # Its person.
    answer = _mentionable(remote, "nexus-bob", "bob")
    assert answer.status_code == 200, answer.text
    mentions = [row["mention"] for row in answer.json()["agents"]]
    assert mentions == ["@critic", "@planner", "@researcher", "@writer"]
    # Somebody it is not shared with is not told it exists.
    assert _mentionable(remote, "nexus-bob", "carol").status_code == 404
    # Shared to write in: they may post, so they mention.
    platform.share("nexus-bob", "bob", "carol")
    shared = _mentionable(remote, "nexus-bob", "carol")
    assert shared.status_code == 200, shared.text
    assert len(shared.json()["agents"]) == 4
    # Shared to read: told why, mentions nobody.
    platform.share("nexus-bob", "bob", "carol", level="view")
    read = _mentionable(remote, "nexus-bob", "carol")
    assert read.status_code == 403
    assert "read" in read.json()["detail"]


def _attached_row(name: str, mention: str, sponsor: str, tail: str) -> Dict[str, Any]:
    """Say an attached coding agent as the session's ledger offers it."""
    return {
        "agent_uid": f"01JATTACHED000000000000{tail}",
        "name": name,
        "mention": mention,
        "emoji": "🤖",
        "runs_as": {"kind": "user", "handle": sponsor},
        "same_account": False,
        "reach": "attached",
    }


def test_attached_agents_are_offered_beside_the_runtimes_never_colliding(
    ai_agents: AiAgents, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Offer the attached agents, sorted with the rest, renamed when they collide."""
    from agent_runtimes.sessions import attached

    offered = [
        _attached_row("Claude Code", "@claude-code", "ann", "ABC"),
        _attached_row("Researcher", "@researcher", "Ann.B", "DEF"),
    ]
    monkeypatch.setattr(attached, "mentionables", lambda live: list(offered))
    rows = _for(_person("ada"))
    assert [(row["mention"], row.get("reach")) for row in rows] == [
        ("@claude-code", "attached"),
        ("@critic", "runtime"),
        ("@planner", "runtime"),
        ("@researcher", "runtime"),
        ("@researcher-ann-b", "attached"),
        ("@writer", "runtime"),
    ]
    assert len({row["mention"] for row in rows}) == len(rows)
    # Read from memory: ai-agents is asked once, for its own list.
    assert len(ai_agents.asked) == 1
    # Capped with the rest; a visitor mentions none of them.
    monkeypatch.setattr(module, "MENTIONABLE_ROWS", 3)
    assert [row["mention"] for row in _for(LOCAL)] == [
        "@claude-code",
        "@critic",
        "@planner",
    ]
    assert _for(Caller(kind="visitor", uid="v")) == []
