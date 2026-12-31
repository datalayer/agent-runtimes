# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent sessions …`: one command per verb against a fake runtime —
the real session routes in process, the command's client the test's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from agent_runtimes.commands import sessions as command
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

runner = CliRunner()


class Signed:
    """The test client, signing every call as Ada — what a token does on Datalayer."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        headers = {**as_("ada"), **(kwargs.pop("headers", None) or {})}
        return self.client.request(method, url, headers=headers, **kwargs)


@pytest.fixture()
def fake(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Runtime]:
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.setattr(command, "_token", lambda: "")
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    command.use_client(lambda server: Signed(remote))
    try:
        yield runtime
    finally:
        command.use_client(None)


def _open(
    client: TestClient, session_uid: str, opener: str = "Refactor the billing module"
) -> str:
    events_of(
        client.post(
            S(),
            headers=as_("ada"),
            json={
                "agentspec_uid": "app-1",
                "version": 3,
                "opener": opener,
                "session_uid": session_uid,
            },
        )
    )
    return f"{agent_uid_of('notes-assistant')}:{session_uid}"


def test_ls_and_show(fake: Runtime, remote: TestClient) -> None:  # noqa: F811 - the fixture
    first = _open(remote, uid("session-k001"))
    remote.post(f"{S()}/{uid('session-k001')}/stop", headers=as_("ada"))
    _open(remote, uid("session-k002"), opener="Two")
    # A runtime is asked: the agent named by its ULID.
    result = runner.invoke(
        command.app, ["ls", "--agent", agent_uid_of("notes-assistant")]
    )
    assert result.exit_code == 0, result.output
    # Piped, a markdown table: the header, its separator, one line a session.
    rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in result.output.strip().splitlines()
        if line.startswith("|")
    ]
    assert rows[0] == [
        "#",
        "Agent",
        "Agent UID",
        "Session UID",
        "State",
        "Mode",
        "Turns",
        "Age",
        "Name",
    ]
    assert set("".join(rows[1])) <= set("-:")
    # The agent's ULID and the session's, each whole in its column.
    by_uid = {row[3]: row for row in rows[2:]}
    assert {row[2] for row in rows[2:]} == {agent_uid_of("notes-assistant")}
    assert by_uid[uid("session-k001")][4] == "paused, local"
    assert by_uid[uid("session-k001")][5] == "team"
    assert by_uid[uid("session-k001")][6] == "1"
    assert by_uid[uid("session-k001")][8] == "Refactor the billing module"
    assert by_uid[uid("session-k002")][4] == "open, local"
    assert by_uid[uid("session-k002")][8] == "Two"
    listed = runner.invoke(
        command.app, ["ls", "--agent", agent_uid_of("notes-assistant"), "--json"]
    )
    assert {one["address"] for one in json.loads(listed.output)["sessions"]} == {
        first,
        f"{agent_uid_of('notes-assistant')}:{uid('session-k002')}",
    }
    unnamed = runner.invoke(command.app, ["ls"])
    assert (
        unnamed.exit_code == 1
        and "With --server, name the agent: --agent <ulid|agentspec>." in unnamed.output
    )
    shown = runner.invoke(command.app, ["show", first])
    assert shown.exit_code == 0, shown.output
    assert f"address    {first}" in shown.output
    assert "state      paused" in shown.output
    assert "name       Refactor the billing module" in shown.output
    assert "turns      1" in shown.output
    nowhere = runner.invoke(
        command.app,
        ["show", f"{agent_uid_of('notes-assistant')}:{uid('session-none')}"],
    )
    assert nowhere.exit_code == 1
    assert runner.invoke(command.app, ["show", "session-none"]).exit_code == 1


def test_new_rename_fork_export_delete_import(
    fake: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
    tmp_path: Path,
) -> None:
    agent = agent_uid_of("notes-assistant")
    address = _open(remote, uid("session-k010"))
    opened = runner.invoke(command.app, ["new", agent, "--name", "Fresh"])
    assert opened.exit_code == 0, opened.output
    assert f"Opened {agent}:" in opened.output
    assert "Go on with it: agent --connect " in opened.output
    renamed = runner.invoke(command.app, ["rename", address, "Billing"])
    assert renamed.exit_code == 0, renamed.output
    assert f"Renamed {address}: Billing" in renamed.output
    forked = runner.invoke(command.app, ["fork", address, "--name", "Before"])
    assert forked.exit_code == 0, forked.output
    fork_address = forked.output.split("Forked as ")[1].split(" ")[0]
    assert fork_address.startswith(f"{agent}:") and fork_address != address
    assert f"Go on from it: agent --connect {fork_address}" in forked.output
    out = tmp_path / "billing.session.json"
    exported = runner.invoke(command.app, ["export", address, "--to", str(out)])
    assert exported.exit_code == 0, exported.output
    assert f"Exported {address}: " in exported.output and f"→ {out}." in exported.output
    kept = json.loads(out.read_text())
    assert (kept["address"], kept["session_uid"]) == (address, uid("session-k010"))
    deleted = runner.invoke(command.app, ["rm", address, "--yes"])
    assert deleted.exit_code == 0, deleted.output
    assert f"Deleted {address}: nothing of it is kept." in deleted.output
    assert (
        remote.get(f"{S()}/{uid('session-k010')}", headers=as_("ada")).status_code
        == 404
    )
    imported = runner.invoke(command.app, ["import", agent, str(out)])
    assert imported.exit_code == 0, imported.output
    assert f"Imported as {address} (" in imported.output
    assert f"Go on with it: agent --connect {address}" in imported.output
    assert (
        remote.get(f"{S()}/{uid('session-k010')}", headers=as_("ada")).json()["name"]
        == "Billing"
    )
    missing = runner.invoke(command.app, ["import", agent, str(tmp_path / "nope.json")])
    assert missing.exit_code == 1 and "There is no file" in missing.output
    unnamed = tmp_path / "unnamed.json"
    unnamed.write_text(json.dumps({"messages": []}))
    refused = runner.invoke(command.app, ["import", agent, str(unnamed)])
    assert (
        refused.exit_code == 1
        and "is not a session's export: it names no session_uid." in refused.output
    )
    every = runner.invoke(command.app, ["rm", "--yes"])
    assert (
        every.exit_code == 1
        and "`--yes` deletes one session, never all." in every.output
    )


def test_new_and_fork_say_the_mode_and_every_listing_shows_it(
    fake: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    agent = agent_uid_of("notes-assistant")
    plain = runner.invoke(command.app, ["new", agent, "--name", "Plain"])
    assert plain.exit_code == 0, plain.output
    assert "team mode). Go on with it: agent --connect " in plain.output
    shared = runner.invoke(
        command.app, ["new", agent, "--name", "Shared", "--mode", "session"]
    )
    assert shared.exit_code == 0, shared.output
    assert "session mode). Go on with it: agent --connect " in shared.output
    address = shared.output.split("Opened ")[1].split(" ")[0]
    # A word that is no mode is refused before anything is asked of the runtime.
    wrong = runner.invoke(command.app, ["new", agent, "--mode", "solo"])
    assert wrong.exit_code == 1
    assert "A session's mode is team or session, not 'solo'" in wrong.output
    # The listing, piped: a Mode column after the state.
    listed = runner.invoke(command.app, ["ls", "--agent", agent])
    rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in listed.output.strip().splitlines()
        if line.startswith("|")
    ]
    mode = rows[0].index("Mode")
    assert rows[0][mode - 1] == "State"
    assert {row[rows[0].index("Name")]: row[mode] for row in rows[2:]} == {
        "Plain": "team",
        "Shared": "session",
    }
    as_json = runner.invoke(command.app, ["ls", "--agent", agent, "--json"])
    assert {
        one["name"]: one["mode"] for one in json.loads(as_json.output)["sessions"]
    } == {"Plain": "team", "Shared": "session"}
    shown = runner.invoke(command.app, ["show", address])
    assert "mode       session" in shown.output
    # A fork takes its source's mode, or the one said: the other mode.
    same = runner.invoke(command.app, ["fork", address])
    assert same.exit_code == 0, same.output
    assert "(session mode, " in same.output
    other = runner.invoke(command.app, ["fork", address, "--mode", "team"])
    assert other.exit_code == 0, other.output
    assert "(team mode, " in other.output
    assert runner.invoke(command.app, ["fork", address, "--mode", "x"]).exit_code == 1
    # The source keeps its mode; nothing renames it into another.
    assert "mode       session" in runner.invoke(command.app, ["show", address]).output
    changed = remote.put(
        f"{S()}/{address.rpartition(':')[2]}",
        headers=as_("ada"),
        json={"name": "Shared", "mode": "team"},
    )
    assert changed.status_code == 422 and "fixed for its life" in changed.text


def test_a_deployed_agent_no_runtime_runs_is_refused_with_what_starts_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`agent sessions new <agent>` for an agent of yours that is deployed
    and that no runtime runs: paused, always-on and not running, or not
    always-on, each said with the command that starts it. Your deployments
    are read once, only when the agent was not found running."""
    from agent_runtimes.client import agent_client

    uid = "01M8TC4K0Q6V0Z3S7F6YQ4W1AH"
    reads: list[str] = []
    deployments: list[dict[str, Any]] = []

    class Runtimes:
        def list(self) -> dict[str, Any]:
            return {"runtimes": []}

    class Client:
        def __init__(self, **_: Any) -> None:
            self.runtimes = Runtimes()

    def deployments_of(token: str, agent_uid: str) -> list[dict[str, Any]]:
        reads.append(agent_uid)
        return deployments

    monkeypatch.setattr(agent_client, "AgentClient", Client)
    monkeypatch.setattr(command, "_token", lambda: "the-token")
    monkeypatch.setattr(command, "_deployments_of", deployments_of)

    def refused() -> str:
        result = runner.invoke(command.app, ["new", uid.lower()])
        assert result.exit_code == 1
        return " ".join(result.output.split())

    # Not deployed: as before, the runtimes are named.
    assert "`agent runtimes resume <uid> --wait` runs a paused one" in refused()
    deployments.append({"agent_uid": uid, "state": "live"})
    said = refused()
    assert f"Agent {uid} is deployed and not always-on: no runtime runs it now." in said
    assert f"`agent specs deploy {uid} --always-on`" in said
    assert "agent runtimes resume" not in said
    deployments[0] = {
        "agent_uid": uid,
        "state": "live",
        "always_on_record": {"state": "waiting", "why": "It has spent 50 of 50."},
    }
    said = refused()
    assert (
        f"Agent {uid} is always-on and does not run now (waiting: It has spent" in said
    )
    assert f"`agent get {uid}`" in said
    deployments[0] = {"agent_uid": uid, "state": "paused"}
    assert (
        f"is deployed and paused: `agent specs deploy {uid}` resumes it." in refused()
    )
    assert reads == [uid] * 4
    # Signed out, nothing is read.
    assert command.deployed_not_running("", uid) == "" and len(reads) == 4
