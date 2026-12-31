# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A cloud agent's sessions read from a terminal: `agent sessions ls --cloud
--agent <ULID>` lists that agent's alone, and `agent sessions show <address>
--cloud` reads the session from the runtime the Operator says runs it,
reached at its own address with the person's token (no relay, no attach).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions as command
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.sessions.places import RuntimePlace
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
from agent_runtimes.utils.ulid import new_ulid

runner = CliRunner()

RUNTIME_UID = new_ulid()


class Signed:
    """The runtime's test client, signing every call as Ada."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        headers = {**as_("ada"), **(kwargs.pop("headers", None) or {})}
        return self.client.request(method, url, headers=headers, **kwargs)


def _session(
    session_uid: str, agent_uid: str, state: str, **more: Any
) -> Dict[str, Any]:
    return {
        "session_uid": session_uid,
        "agent_uid": agent_uid,
        "state": state,
        "mode": more.pop("mode", "team"),
        "name": more.pop("name", ""),
        "turns": more.pop("turns", 1),
        "runs": {"kind": "agent", "agentSpecId": "notes-assistant"},
        "last_activity_at": 1794470400,
        **more,
    }


@pytest.fixture()
def signed_in(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[List[str]]:
    asked: List[str] = []
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "http://runtimes.test")
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.setattr(command, "_token", lambda: "the-token")
    command.use_client(None)
    try:
        yield asked
    finally:
        cloud_sessions.use_operator_transport(None)


def test_ls_cloud_lists_one_agents_sessions_by_its_ulid(signed_in: List[str]) -> None:
    first, second = new_ulid(), new_ulid()
    agent_a, agent_b = new_ulid(), new_ulid()

    def operator(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer the-token"
        signed_in.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "sessions": [
                    _session(
                        first, agent_a, "open", runtime_uid=RUNTIME_UID, name="Tea"
                    ),
                    _session(second, agent_b, "paused", name="Coffee"),
                ]
            },
        )

    cloud_sessions.use_operator_transport(httpx.MockTransport(operator))
    result = runner.invoke(
        command.app, ["ls", "--cloud", "--agent", agent_a.lower(), "--json"]
    )
    assert result.exit_code == 0, result.output
    assert signed_in == ["/api/runtimes/v1/sessions"]
    [listed] = json.loads(result.stdout)["sessions"]
    assert (
        listed["address"],
        listed["agent_uid"],
        listed["state"],
        listed["name"],
    ) == (
        f"{agent_a}:{first}",
        agent_a,
        "open",
        "Tea",
    )
    assert listed["runs_on"] == {"kind": "runtime", "uid": RUNTIME_UID}
    everything = runner.invoke(command.app, ["ls", "--cloud", "--json"])
    assert {s["address"] for s in json.loads(everything.stdout)["sessions"]} == {
        f"{agent_a}:{first}",
        f"{agent_b}:{second}",
    }


def test_show_cloud_reads_the_session_from_the_runtime_that_runs_it(
    signed_in: List[str],
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    session_uid = uid("cloud-shown")
    events_of(
        remote.post(
            S(),
            headers=as_("ada"),
            json={
                "agentspec_uid": "app-1",
                "version": 3,
                "opener": "Hello",
                "session_uid": session_uid,
            },
        )
    )
    agent_uid = agent_uid_of("notes-assistant")
    address = f"{agent_uid}:{session_uid}"

    def operator(request: httpx.Request) -> httpx.Response:
        signed_in.append(request.url.path)
        assert request.url.path == f"/api/runtimes/v1/sessions/{session_uid}"
        return httpx.Response(
            200,
            json={
                "session": _session(
                    session_uid, agent_uid, "open", runtime_uid=RUNTIME_UID
                )
            },
        )

    cloud_sessions.use_operator_transport(httpx.MockTransport(operator))
    reached: List[tuple] = []

    def runtime_base_of(token: str, runtime_uid: str) -> str:
        reached.append((token, runtime_uid))
        return "http://runtime.test"

    def runtime_place(server: str, agent: str, token: str = "") -> Any:
        assert (server, agent, token) == ("http://runtime.test", agent_uid, "the-token")
        return RuntimePlace(
            base="", agent_uid=agent, client=Signed(remote), where="cloud"
        )

    monkeypatch.setattr(command, "_runtime_base_of", runtime_base_of)
    monkeypatch.setattr(command, "runtime_place", runtime_place)

    result = runner.invoke(command.app, ["show", address, "--cloud"])
    assert result.exit_code == 0, result.output
    assert reached == [("the-token", RUNTIME_UID)]
    assert f"address    {address}" in result.stdout
    assert "state      open" in result.stdout and "turns      1" in result.stdout
    as_json = runner.invoke(command.app, ["show", address, "--cloud", "--json"])
    assert json.loads(as_json.stdout)["address"] == address


def test_show_of_a_paused_cloud_session_reads_it_as_kept_and_says_how_to_resume(
    signed_in: List[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent_uid, session_uid = new_ulid(), new_ulid()

    def not_running(token: str, runtime_uid: str) -> str:
        # Its runtime, the person's own, paused with it: no address.
        raise command.RuntimeNotRunning(
            f"Runtime {runtime_uid} has no address while it is paused."
        )

    monkeypatch.setattr(command, "_runtime_base_of", not_running)

    def operator(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "session": _session(
                    session_uid,
                    agent_uid,
                    "paused",
                    runtime_uid=RUNTIME_UID,
                    name="Remember 4711",
                    turns=2,
                )
            },
        )

    cloud_sessions.use_operator_transport(httpx.MockTransport(operator))
    address = f"{agent_uid}:{session_uid}"
    # Reading it starts nothing and asks no runtime: the Operator's record of it, and how to resume it.
    result = runner.invoke(command.app, ["show", address, "--cloud"])
    assert result.exit_code == 0, result.output
    assert f"address    {address}" in result.output
    assert "state      paused" in result.output and "Remember 4711" in result.output
    assert f"resume     agent runtimes resume {RUNTIME_UID} --wait" in result.output
    shown = json.loads(
        runner.invoke(command.app, ["show", address, "--cloud", "--json"]).output
    )
    assert (shown["address"], shown["state"], shown["turns"], shown["locality"]) == (
        address,
        "paused",
        2,
        "cloud",
    )
    assert shown["resume"] == f"agent runtimes resume {RUNTIME_UID} --wait"
    # Acting on it is still refused until its runtime is resumed.
    with pytest.raises(command.SessionsRefused, match="is paused on Datalayer"):
        command.place_of_address(address, token="the-token", cloud=True)
    nothing = runner.invoke(command.app, ["show"])
    assert nothing.exit_code == 1 and "Name the session" in nothing.output


def test_say_goes_on_with_a_session_the_runtime_keeps_but_no_longer_holds(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """After the Operator resumes a runtime, its sessions are in the store, not
    held: the next line resumes the session first, then is its next turn."""
    import asyncio

    from agent_runtimes.agents import sessions as held

    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    place = RuntimePlace(
        base="http://testserver",
        agent_uid=agent_uid_of("notes-assistant"),
        client=Signed(remote),
    )
    first = asyncio.run(place.say("Remember 4711."))
    assert first["status"] == "completed", first
    held.forget_sessions()
    assert held.session_of(first["session_uid"]) is None

    again = asyncio.run(place.say("And again.", session_uid=first["session_uid"]))

    assert again["status"] == "completed", again
    assert again["address"] == first["address"]
    assert held.session_of(first["session_uid"]) is not None
