# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A collaborator's own session of an agent shared with them, from a terminal.

Its runtime is the agent owner's: the collaborator does not read it
(Runtimes answers 404), so `agent sessions rename|fork|delete|show|export`
reach the session at the address of the agent shared with them
(``https://<slug>.agent.datalayer.ai``, as `agent ask` does), the slug read
from the *Shared with you* list by the session's deployment. What the
runtimes client could not read is not logged over the refusal. And `agent
ask` at an address that is not routed yet (just deployed: its router's bare
``404 page not found``) tries again, then says so in a sentence.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.agents.hosted import HostedRefused, addresses_of
from agent_runtimes.commands import ask as ask_command
from agent_runtimes.commands import sessions as command
from agent_runtimes.sessions.capability import SessionsRefused as Refused
from agent_runtimes.utils.ulid import new_ulid

runner = CliRunner()

AGENT_UID, SESSION_UID, RUNTIME_UID = new_ulid(), new_ulid(), new_ulid().lower()
ADDRESS = f"{AGENT_UID}:{SESSION_UID}"
DEPLOYMENT = "dep-shared"


class Place:
    """A session's place, recording what is done to it."""

    def __init__(self, base: str, done: List[Any]) -> None:
        self.base = base
        self.done = done
        self.agent_uid = AGENT_UID

    async def rename(self, session_uid: str, name: str) -> Dict[str, Any]:
        self.done.append(("rename", self.base, session_uid, name))
        return {"address": ADDRESS, "name": name}

    async def fork(self, session_uid: str, **kw: Any) -> Dict[str, Any]:
        self.done.append(("fork", self.base, session_uid))
        return {"address": f"{AGENT_UID}:{new_ulid()}", "turns": 1, "mode": "team"}


@pytest.fixture()
def collaborator(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Dict[str, Any]]:
    """Signed in as a collaborator: the Operator says their open session runs
    on the owner's runtime, which they cannot read; ai-agents lists the
    deployment shared with them (``shared``, changed by a test).

    Yields
    ------
    dict
        ``done``: what was done at which place; ``shared``: the list answered.
    """
    state: Dict[str, Any] = {
        "done": [],
        "shared": [{"uid": DEPLOYMENT, "slug": "tea-shop"}],
    }
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "http://runtimes.test")
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "http://ai-agents.test")
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.setattr(command, "_token", lambda: "collaborator-token")
    command.use_client(None)

    def unreadable(token: str, runtime_uid: str) -> str:
        raise command.SessionsRefused(
            f"Runtime {runtime_uid} could not be read: Failed to get runtime: HTTP 404 - No runtime"
        )

    monkeypatch.setattr(command, "_runtime_base_of", unreadable)
    monkeypatch.setattr(
        command,
        "runtime_place",
        lambda base, agent_uid, token: Place(base, state["done"]),
    )

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer collaborator-token"
        if request.url.path == f"/api/runtimes/v1/sessions/{SESSION_UID}":
            return httpx.Response(
                200,
                json={
                    "session": {
                        "session_uid": SESSION_UID,
                        "agent_uid": AGENT_UID,
                        "state": "open",
                        "mode": "team",
                        "runtime_uid": RUNTIME_UID,
                        "runs": {"kind": "agent", "deploymentUid": DEPLOYMENT},
                    }
                },
            )
        if request.url.path == "/api/ai-agents/v1/agents/deployments/shared":
            return httpx.Response(
                200, json={"success": True, "shared": state["shared"]}
            )
        return httpx.Response(404, json={"detail": "nothing"})

    cloud_sessions.use_operator_transport(httpx.MockTransport(answer))
    try:
        yield state
    finally:
        cloud_sessions.use_operator_transport(None)


def test_rename_reaches_the_session_at_the_shared_agents_address(
    collaborator: Dict[str, Any],
) -> None:
    result = runner.invoke(command.app, ["rename", ADDRESS, "Tea, again"])
    assert result.exit_code == 0, result.output
    assert collaborator["done"] == [
        ("rename", addresses_of("tea-shop")["agent"], SESSION_UID, "Tea, again")
    ]
    assert f"Renamed {ADDRESS}: Tea, again" in result.stdout


def test_fork_reaches_it_there_too(collaborator: Dict[str, Any]) -> None:
    result = runner.invoke(command.app, ["fork", ADDRESS])
    assert result.exit_code == 0, result.output
    assert collaborator["done"][0][:2] == ("fork", addresses_of("tea-shop")["agent"])


def test_a_session_of_an_agent_not_shared_keeps_the_runtimes_refusal(
    collaborator: Dict[str, Any],
) -> None:
    collaborator["shared"] = [{"uid": "another", "slug": "other"}]
    result = runner.invoke(command.app, ["rename", ADDRESS, "No"])
    assert result.exit_code == 1
    # Another person's runtime is never named to a collaborator.
    assert (
        "on a runtime that is not yours, and no agent shared with you serves it"
        in result.output
    )
    assert RUNTIME_UID not in result.output
    assert collaborator["done"] == []


def test_a_runtime_not_read_is_refused_once_with_nothing_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from agent_runtimes.client import agent_client

    class Runtimes:
        def get(self, uid: str) -> Dict[str, Any]:
            logging.getLogger("agent_runtimes.runtimes.client").error(
                "Unexpected error getting runtime %s", uid
            )
            return {"success": False, "message": "HTTP 404 - No runtime"}

    class Client:
        def __init__(self, api_key: str) -> None:
            self.runtimes = Runtimes()

    monkeypatch.setattr(agent_client, "AgentClient", Client)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(command.RuntimeGone, match="is not running now") as gone:
            command._runtime_base_of("token", RUNTIME_UID)
    # Its uid is random and may hold the digits itself: the status is looked for outside it.
    assert "404" not in str(gone.value).replace(RUNTIME_UID, "")
    assert not [r for r in caplog.records if "Unexpected error" in r.getMessage()]
    assert logging.getLogger("agent_runtimes.runtimes.client").level == logging.NOTSET


# --- a session whose agent is not running now ----------------------------------------

RAW_404 = (
    f"Unexpected error getting runtime {RUNTIME_UID}: Failed to get runtime "
    '(status=404, body={"success":false,"message":"No runtime"})'
)


@pytest.fixture()
def not_running(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """Signed in as the agent's owner: another person's open session of it is
    listed on a runtime Runtimes has no more (its client raises the raw 404),
    Datalayer keeps no conversation of it, and the agent's deployment says
    why it does not run (``record``, changed by a test).
    """
    from agent_runtimes.client import agent_client
    from agent_runtimes.commands import agent_list

    state: Dict[str, Any] = {
        "record": {
            "state": "waiting",
            "why": "It has spent 100 of its 100 credits for today.",
        }
    }

    class Runtimes:
        def get(self, uid: str) -> Dict[str, Any]:
            raise RuntimeError(RAW_404)

    class Client:
        def __init__(self, api_key: str) -> None:
            self.runtimes = Runtimes()

    class Hosted:
        def records(self) -> List[Dict[str, Any]]:
            return [{"agent_uid": AGENT_UID, "always_on_record": state["record"]}]

    def nowhere(address: str, **said: Any) -> Any:
        raise command.SessionNotLive(
            f"No session {SESSION_UID} of yours is on Datalayer."
        )

    async def nothing_kept(token: str, address: str) -> None:
        return None

    monkeypatch.setattr(agent_client, "AgentClient", Client)
    monkeypatch.setattr(agent_list, "_hosted_by", lambda client: Hosted())
    monkeypatch.setattr(command, "_token", lambda: "owner-token")
    monkeypatch.setattr(command, "place_of_address", nowhere)
    monkeypatch.setattr(cloud_sessions, "kept_conversation", nothing_kept)
    monkeypatch.setattr(
        command,
        "others_session",
        lambda token, address, agent="": {
            "address": ADDRESS,
            "state": "open",
            "runs_on": {"kind": "runtime", "uid": RUNTIME_UID},
        },
    )
    return state


def test_join_says_the_agent_is_not_running_and_why(
    not_running: Dict[str, Any],
) -> None:
    """One sentence, with what its always-on record says; nothing of Runtimes' raw answer."""
    result = runner.invoke(command.app, ["join", ADDRESS, "--say", "@x are you there?"])
    assert result.exit_code == 1
    said = " ".join(result.output.split())
    assert (
        f"The agent of session {ADDRESS} is not running now (waiting: It has spent "
        "100 of its 100 credits for today): nothing is posted in it until it runs "
        f"again (`agent get {AGENT_UID}` says its state)." in said
    )
    assert "status=404" not in said and "body=" not in said
    assert "could not be read" not in said and "Unexpected error" not in said


def test_join_says_the_agent_is_not_running_when_why_is_not_known(
    not_running: Dict[str, Any],
) -> None:
    not_running["record"] = {}
    result = runner.invoke(command.app, ["join", ADDRESS, "--say", "Hello"])
    assert result.exit_code == 1
    said = " ".join(result.output.split())
    assert f"The agent of session {ADDRESS} is not running now: nothing is" in said
    assert "status=404" not in said


# --- `agent ask` at an address not routed yet --------------------------------------


class Unrouted:
    """An agent's address whose router says nothing is there, ``misses`` times."""

    base = "https://tea-shop.agent.datalayer.ai"

    def __init__(self, misses: int, reason: str = "404 page not found\n") -> None:
        self.misses = misses
        self.reason = reason
        self.tries = 0

    async def say(self, line: str, **kw: Any) -> Dict[str, Any]:
        self.tries += 1
        if self.tries <= self.misses:
            raise Refused(404, self.reason)
        return {"address": ADDRESS, "status": "completed", "answer": "Hello"}


@pytest.fixture()
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ask_command, "ADDRESS_WAITS", (0.0, 0.0, 0.0))


def test_ask_tries_an_unrouted_address_again(no_waiting: None) -> None:
    place = Unrouted(misses=2)
    said = ask_command._turn(place, "Hi", "", "", 10.0)
    assert said["answer"] == "Hello" and place.tries == 3


def test_ask_says_an_address_still_unrouted_in_a_sentence(no_waiting: None) -> None:
    place = Unrouted(misses=10)
    with pytest.raises(HostedRefused) as refused:
        ask_command._turn(place, "Hi", "", "", 10.0)
    assert place.tries == 4
    assert str(refused.value) == (
        f"Nothing answers at {Unrouted.base} yet: a deployed agent's address "
        "takes a minute or so to be reachable. Try again in a minute."
    )


def test_ask_does_not_retry_the_agents_own_404(no_waiting: None) -> None:
    place = Unrouted(misses=10, reason="No session 01X of yours is here.")
    with pytest.raises(HostedRefused, match="No session 01X"):
        ask_command._turn(place, "Hi", "", "", 10.0)
    assert place.tries == 1
