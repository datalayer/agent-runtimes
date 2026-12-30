# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A machine's own agents, not deployed, are mentioned and run on this runtime
(`sessions.mentioned`): offered to the machine and its person beside ai-agents' list,
never on a runtime serving a deployment, and a mention of one runs its turn
here, beside S's turn, its answer posted once S's turn is over.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from agent_teams.mentions import mentionable as module
from agent_teams.mentions import relay
from agent_teams.mentions.contract import Mentionable
from agent_teams.mentions.mentionable import mentionable_for

from agent_runtimes.agents.callers import LOCAL, Caller
from agent_runtimes.context.identities import set_request_user_jwt
from agent_runtimes.sessions import mentioned as here
from agent_runtimes.utils.ulid import new_ulid

OWN = "01JS0AGENT0000000000000000"
SCOUT = "01JSC0UT000000000000000000"
CRITIC = "01JCR1T1C00000000000000000"


class Live:
    """S, a session of the machine's notes assistant."""

    def __init__(self) -> None:
        self.agent_id = "notes-assistant"
        self.agent_uid = OWN
        self.uid = new_ulid()
        self.address = f"{OWN}:{self.uid}"
        self.agent_name = "Notes Assistant"
        self.instance: Dict[str, Any] = {}
        self.state = "open"
        self.messages: List[Any] = []
        self.said: List[Dict[str, Any]] = []
        self.ops: List[Any] = []
        self._task = None
        self._chat_runs: Dict[str, Any] = {}

    def show_op(self, op: Any) -> None:
        self.ops.append(op)

    def said_ids(self) -> set:
        return {m["id"] for m in self.said}

    def _said_by_person(self, text: str) -> None:
        from agent_runtimes.sessions.authors import posting

        said = posting()
        self.said.append(
            {
                "id": f"m{len(self.said) + 1}",
                "content": text,
                "author": said.author if said else None,
            }
        )

    async def _sync(self) -> None:
        await asyncio.sleep(0)

    def tell_said(self, before: set, author: Any) -> None:
        return None


@pytest.fixture()
def machine(monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    """
    A runtime of Ada's machine holding S's agent and a Scout never deployed.

    Yields
    ------
    dict
        What the machine holds.
    """
    held: Dict[str, Any] = {"hosted": False}
    stored = {
        OWN: ("notes-assistant", {"name": "Notes Assistant"}),
        SCOUT: ("scout", {"name": "Scout", "agentspec": {"emoji": "🔭"}}),
    }
    monkeypatch.setattr(here, "_hosted", lambda: held["hosted"])
    monkeypatch.setattr(here, "_undeployed", lambda: dict(stored))
    monkeypatch.setattr(
        "agent_runtimes.agents.callers.runtime_owner_uid", lambda: "ada"
    )

    async def ai_agents(address: str, bearer: str) -> List[Mentionable]:
        return [
            {
                "agent_uid": CRITIC,
                "name": "Critic",
                "mention": "@critic",
                "emoji": "",
                "runs_as": {"kind": "user", "handle": "zoe"},
                "same_account": False,
            }
        ]

    module.use_lister(ai_agents)
    yield held
    module.use_lister(None)
    here.forget()
    relay.forget()


def _for(caller: Caller) -> List[Mentionable]:
    async def asked() -> List[Mentionable]:
        set_request_user_jwt(caller.uid or "the-machines-person")
        return list(await mentionable_for(Live(), caller))

    return asyncio.run(asyncio.wait_for(asked(), 10))


def test_the_machine_and_its_person_mention_its_own_agents(
    machine: Dict[str, Any],
) -> None:
    for caller in (LOCAL, Caller(kind="person", uid="ada", handle="ada")):
        rows = {row["mention"]: row for row in _for(caller)}
        assert set(rows) == {"@critic", "@scout"}
        scout = rows["@scout"]
        assert scout["agent_uid"] == SCOUT and scout["reach"] == "runtime"
        assert scout["emoji"] == "🔭"
        # S's agent runs as the runtime's person too: the same account.
        assert scout["same_account"] is True
    # Anybody else is offered ai-agents' list only.
    bob = _for(Caller(kind="person", uid="bob", handle="bob"))
    assert [row["mention"] for row in bob] == ["@critic"]


def test_none_is_offered_on_a_hosted_runtime_or_twice(
    machine: Dict[str, Any],
) -> None:
    machine["hosted"] = True
    assert [row["mention"] for row in _for(LOCAL)] == ["@critic"]
    machine["hosted"] = False
    listed = here.agents_here(Live(), LOCAL, {SCOUT})
    assert listed == []


def test_a_mention_of_one_runs_here_beside_s_turn(
    machine: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: List[Tuple[str, str]] = []
    handed: List[Any] = []
    working: List[Any] = []

    async def run_turn(
        mentioned: Mentionable, caller: Any, quoted: str, bearer: str, live: Any
    ) -> Tuple[str, str]:
        ran.append((mentioned["agent_uid"], quoted))
        return "Scouted.", f"{SCOUT}:{new_ulid()}"

    async def hand_off(address: str, body: Dict[str, Any], bearer: str) -> Any:
        handed.append(body["mentions"])
        for agent_uid in body["mentions"]:
            yield {"event": "answered", "agent_uid": agent_uid, "text": "Fine."}

    async def mentionable(live: Any, caller: Any) -> List[Mentionable]:
        return list(await mentionable_for(live, caller))

    monkeypatch.setattr(here, "_run_turn", run_turn)
    relay.use(
        mentionable_for=mentionable,
        hand_off=hand_off,
        tell_working=lambda live, w, uid="": working.append(w),
    )

    async def run() -> None:
        set_request_user_jwt("ada")
        live = Live()
        turn_over = asyncio.Event()
        turn = asyncio.get_running_loop().create_task(turn_over.wait())
        relayed = asyncio.get_running_loop().create_task(
            relay._relayed(live, "@scout @critic look", LOCAL, "m0", "ada", turn)
        )
        while not ran:
            await asyncio.sleep(0.01)
        # Run at once, beside S's turn; posted only once it is over.
        assert live.said == []
        turn_over.set()
        await relayed
        authors = sorted(m["author"]["uid"] for m in live.said)
        assert authors == sorted([SCOUT, CRITIC])
        # Only the agent elsewhere is handed to ai-agents.
        assert handed == [[CRITIC]]

    asyncio.run(asyncio.wait_for(run(), 10))
    assert ran and ran[0][0] == SCOUT
