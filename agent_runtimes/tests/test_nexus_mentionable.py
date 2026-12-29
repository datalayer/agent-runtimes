# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who may be mentioned in a session (`nexus.mentionable`, `routes.nexus`).

Anybody who may post in a session gets, in one bounded read, the other agents
of the runtime they may use: their own, and those of another account that
lets them in — asked of ai-agents once per deployment, never per agent.
Somebody the session is shared with to read gets a 403, anybody else a 404.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List, Tuple

import jwt
import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import opening, principal
from agent_runtimes.agents.callers import LOCAL, Caller
from agent_runtimes.agents.opening import NotLetIn
from agent_runtimes.context.identities import set_request_user_jwt
from agent_runtimes.nexus import mentionable as module
from agent_runtimes.nexus.contract import MENTIONABLE_PATH
from agent_runtimes.nexus.mentionable import mention_of, mentionable_for
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    as_,
    events_of,
    principal_token_of,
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

#: Bob's deployment, made of two agents.
BOBS = "dep-bob"
#: An organization's deployment.
ORGS = "dep-org"


def _spec(agent_id: str, name: str) -> Dict[str, Any]:
    """Name the notes assistant's spec otherwise."""
    return {**ASSISTANT, "id": agent_id, "name": name}


def _held(deployment: str, token: str) -> None:
    """Hold a deployment's principal token here."""
    principal.forget_principal_token(deployment)
    principal.give_principal_token(
        deployment, token, expires_in=3600, principal_uid=f"principal-{deployment}"
    )


def _org_token(org: str) -> str:
    """Give the token of a principal of an organization's deployment."""
    return jwt.encode(
        {"sub": "p", "agent_uid": "p", "account_uid": org, "org_uid": org},
        "signed-by-iam-and-verified-by-the-services",
        algorithm="HS256",
    )


class Opener:
    """The ai-agents service, as asked whether a deployment lets a caller in."""

    def __init__(self) -> None:
        """Ask nothing yet, and refuse nobody."""
        self.asked: List[Tuple[str, str]] = []
        self.refuses: Dict[str, int] = {}

    async def ask(self, deployment: str, bearer: str) -> Tuple[int, str]:
        """Answer whether a deployment lets the bearer in, and count it."""
        self.asked.append((deployment, bearer))
        status = self.refuses.get(deployment, 200)
        return status, "" if status == 200 else f"Not {deployment} ({status})."


@pytest.fixture()
def several(owned: Runtime) -> Iterator[Opener]:  # noqa: F811 - the fixture
    """Make Ada's notes assistant (S's agent) and researcher, Bob's writer
    and critic, and an organization's planner. ai-agents lets everybody in
    unless a test says otherwise, and counts what it is asked.

    Yields
    ------
    Opener
        What ai-agents is asked.
    """
    owned.make("researcher", _spec("researcher", "Researcher"), DEPLOYED)
    bobs = {**DEPLOYED, "deployment_uid": BOBS}
    owned.make("writer", _spec("writer", "Writer"), bobs)
    owned.make("critic", _spec("critic", "Critic"), bobs)
    owned.make(
        "planner", _spec("planner", "Planner"), {**DEPLOYED, "deployment_uid": ORGS}
    )
    _held(BOBS, principal_token_of("bob"))
    _held(ORGS, _org_token("org-1"))
    said = Opener()
    opening.use_opener(said.ask)
    yield said
    principal.forget_principal_token(BOBS)
    principal.forget_principal_token(ORGS)


class Live:
    """Hold the session S, of Ada's notes assistant."""

    agent_id = "notes-assistant"
    uid = "01JS0000000000000000000000"


def _for(caller: Any) -> List[Dict[str, Any]]:
    """Answer what a caller may mention in S."""

    async def asked() -> List[Dict[str, Any]]:
        """Ask it inside a request of theirs."""
        # The caller's own token, as the route holds it for the request.
        set_request_user_jwt(caller.uid or None)
        return [dict(row) for row in await mentionable_for(Live(), caller)]

    return asyncio.run(asked())


def _person(person: str) -> Caller:
    """Name a person, their handle their uid."""
    return Caller(kind="person", uid=person, handle=person)


def test_the_callers_own_agents_cost_no_request_and_others_one_per_deployment(
    several: Opener,
) -> None:
    """Ask ai-agents only of another account's deployments, once each."""
    rows = _for(_person("ada"))
    assert [row["mention"] for row in rows] == [
        "@critic",
        "@planner",
        "@researcher",
        "@writer",
    ]
    # Never S's own agent; her researcher asked of nobody; Bob's two agents
    # asked about once, the organization's once.
    assert sorted(deployment for deployment, _ in several.asked) == [BOBS, ORGS]
    by = {row["mention"]: row for row in rows}
    assert by["@researcher"]["agent_uid"] == agent_uid_of("researcher")
    assert by["@researcher"]["runs_as"] == {"kind": "user", "handle": "ada"}
    assert by["@researcher"]["same_account"] is True
    assert by["@writer"]["same_account"] is False
    assert by["@writer"]["runs_as"] == {"kind": "user", "handle": "bob"}
    assert by["@planner"]["runs_as"] == {"kind": "organization", "handle": "org-1"}
    assert set(by["@writer"]) == {
        "agent_uid",
        "name",
        "mention",
        "emoji",
        "runs_as",
        "same_account",
        "reach",
    }
    assert by["@writer"]["reach"] == "runtime"


def test_a_deployment_that_refuses_the_caller_offers_none_of_its_agents(
    several: Opener,
) -> None:
    """Offer none of the agents of a deployment that refuses the caller."""
    several.refuses[BOBS] = 403
    rows = _for(_person("carol"))
    assert [row["mention"] for row in rows] == ["@planner", "@researcher"]
    # Each deployment of another account once.
    assert sorted(deployment for deployment, _ in several.asked) == sorted(
        [BOBS, DEPLOYMENT, ORGS]
    )
    # Remembered a minute: asked again, nothing is asked of ai-agents.
    _for(_person("carol"))
    assert len(several.asked) == 3


def test_ai_agents_unanswered_answers_no_list_rather_than_a_wrong_one(
    several: Opener,
) -> None:
    """Refuse a list ai-agents could not check."""
    several.refuses[ORGS] = 502
    with pytest.raises(NotLetIn) as refused:
        _for(_person("carol"))
    assert refused.value.status == 503


def test_the_machine_mentions_every_agent_and_a_visitor_none(several: Opener) -> None:
    """Offer the machine every agent, a visitor none."""
    assert len(_for(LOCAL)) == 4
    assert _for(Caller(kind="visitor", uid="v")) == []
    assert several.asked == []


def test_the_answer_is_capped(several: Opener, monkeypatch: pytest.MonkeyPatch) -> None:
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
    several: Opener,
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
    several: Opener, monkeypatch: pytest.MonkeyPatch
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
    # Read from memory: ai-agents is asked of the runtime's deployments alone.
    assert sorted(deployment for deployment, _ in several.asked) == [BOBS, ORGS]
    # Capped with the rest; a visitor mentions none of them.
    monkeypatch.setattr(module, "MENTIONABLE_ROWS", 3)
    assert [row["mention"] for row in _for(LOCAL)] == [
        "@claude-code",
        "@critic",
        "@planner",
    ]
    assert _for(Caller(kind="visitor", uid="v")) == []
