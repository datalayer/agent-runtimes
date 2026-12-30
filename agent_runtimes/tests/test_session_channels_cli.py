# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session's channels from a terminal: `agent sessions channels`.

ai-agents (stubbed) keeps which place is part of which session and says where
the session's agent is installed. The CLI lists a session's channels, lists
the installations to choose from, declares a Slack channel or a Discord
channel (the agent's owner alone) by the workspace or the server somebody
names and the channel's id, and removes one; every refusal of ai-agents is
said as it is, and the command exits 1 on it.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions as command
from agent_runtimes.utils.ulid import new_ulid

runner = CliRunner()

AGENT_UID, SESSION_UID = new_ulid(), new_ulid()
ADDRESS = f"{AGENT_UID}:{SESSION_UID}"
CHANNELS = f"/api/ai-agents/v1/agents/sessions/{ADDRESS}/channels"

INSTALLATIONS = [
    {
        "uid": "host-acme",
        "kind": "slack",
        "name": "Acme",
        "external_id": "A1:-:T0ACME",
        "provider": "datalayer",
    },
    {
        "uid": "host-labs",
        "kind": "slack",
        "name": "Labs",
        "external_id": "A1:-:T0LABS",
        "provider": "datalayer",
    },
    {
        "uid": "host-guild",
        "kind": "discord",
        "name": "Acme Guild",
        "external_id": "123456789012345678:223456789012345678",
        "provider": "datalayer",
    },
]
KINDS = {
    "slack": {"kind": "slack", "label": "Slack", "place": "channel", "sigil": "#"},
    "discord": {
        "kind": "discord",
        "label": "Discord",
        "place": "channel",
        "sigil": "#",
    },
}
DISCORD_CHANNEL = "323456789012345678"
TAKEN = "This Slack channel is part of another session already: remove it there first."
NOT_YOURS = "Only the agent's owner says which channels its sessions are part of."


@pytest.fixture()
def platform(monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    state: Dict[str, Any] = {
        "asked": [],
        "channels": [],
        "may_change": True,
        "refuse": None,
    }

    def answer(request: httpx.Request) -> httpx.Response:
        state["asked"].append(request)
        assert request.headers["authorization"] == "Bearer bob-token"
        path = request.url.path
        if not path.startswith(CHANNELS):
            return httpx.Response(404, json={"detail": f"No session is at {path}."})
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "address": ADDRESS,
                    "channels": state["channels"],
                    "may_change": state["may_change"],
                    "kinds": list(KINDS.values()),
                    "installations": INSTALLATIONS if state["may_change"] else [],
                },
            )
        if state["refuse"]:
            status, detail = state["refuse"]
            return httpx.Response(status, json={"detail": detail})
        kind = path.rsplit("/", 1)[1]
        assert path == f"{CHANNELS}/{kind}" and kind in KINDS
        others = [one for one in state["channels"] if one["kind"] != kind]
        if request.method == "PUT":
            said = json.loads(request.content)
            declared = {
                **KINDS[kind],
                "host_uid": said["host_uid"],
                "place_id": said["place_id"],
                "place_name": said["name"],
                "address": ADDRESS,
                "declared_by_uid": "bob-uid",
            }
            # One channel of each kind: another of the same kind replaces it.
            state["channels"] = [*others, declared]
            return httpx.Response(200, json={"success": True, "channel": declared})
        assert request.method == "DELETE"
        removed, state["channels"] = len(state["channels"]) - len(others), others
        return httpx.Response(200, json={"success": True, "removed": removed})

    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "http://ai-agents.test")
    monkeypatch.setattr(command, "_token", lambda: "bob-token")
    cloud_sessions.use_operator_transport(httpx.MockTransport(answer))
    try:
        yield state
    finally:
        cloud_sessions.use_operator_transport(None)


def _channels(*arguments: str) -> Any:
    return runner.invoke(command.app, ["channels", *arguments])


def _methods(state: Dict[str, Any]) -> List[str]:
    return [request.method for request in state["asked"]]


def test_a_session_with_no_channel_says_so_and_lists_where_its_agent_is_installed(
    platform: Dict[str, Any],
) -> None:
    listed = _channels(ADDRESS)
    assert listed.exit_code == 0, listed.output
    assert f"Session {ADDRESS} is part of no channel." in listed.stdout

    installed = _channels(ADDRESS, "--installations")
    assert "slack Acme (host-acme)" in installed.stdout
    assert "slack Labs (host-labs)" in installed.stdout

    said = json.loads(_channels("ls", ADDRESS, "--installations", "--json").stdout)
    assert said == {
        "address": ADDRESS,
        "channels": [],
        "may_change": True,
        "installations": INSTALLATIONS,
    }
    assert _methods(platform) == ["GET", "GET", "GET"]


def test_add_declares_a_slack_channel_of_the_workspace_named_and_ls_shows_it(
    platform: Dict[str, Any],
) -> None:
    added = _channels(
        "add",
        ADDRESS,
        "--slack",
        "acme",
        "--channel",
        "C0123ABCD",
        "--name",
        "#general",
    )
    assert added.exit_code == 0, added.output
    assert (
        f"Session {ADDRESS} is now part of Slack channel #general (C0123ABCD), of slack Acme (host-acme)."
        in added.stdout.replace("\n", " ")
    )
    put = platform["asked"][-1]
    assert put.method == "PUT" and put.url.path == f"{CHANNELS}/slack"
    assert json.loads(put.content) == {
        "host_uid": "host-acme",
        "place_id": "C0123ABCD",
        "name": "general",
    }
    assert "Slack channel #general (C0123ABCD)" in _channels(ADDRESS).stdout

    # A workspace is named by its Slack team id or its installation uid too.
    by_team = _channels(
        "add", ADDRESS, "--slack", "T0LABS", "--channel", "G0PRIVATE", "--json"
    )
    assert json.loads(by_team.stdout)["channel"]["host_uid"] == "host-labs"
    by_uid = _channels("add", ADDRESS, "--slack", "host-acme", "-c", "C0123ABCD")
    assert by_uid.exit_code == 0


def test_add_refuses_what_is_no_channel_id_and_a_workspace_the_agent_is_not_in(
    platform: Dict[str, Any],
) -> None:
    named = _channels("add", ADDRESS, "--slack", "acme", "--channel", "#general")
    assert named.exit_code == 1
    assert "--channel is the Slack channel's id" in named.output
    elsewhere = _channels("add", ADDRESS, "--slack", "other", "--channel", "C0123ABCD")
    assert elsewhere.exit_code == 1
    assert "not installed in a slack workspace named 'other'" in elsewhere.output
    assert "slack Acme (host-acme)" in elsewhere.output
    # Nothing was declared.
    assert "PUT" not in _methods(platform)


def test_add_declares_a_discord_channel_of_the_server_named_beside_the_slack_one(
    platform: Dict[str, Any],
) -> None:
    _channels("add", ADDRESS, "--slack", "acme", "-c", "C0123ABCD", "--name", "general")
    added = _channels(
        "add",
        ADDRESS,
        "--discord",
        "Acme Guild",
        "--channel",
        DISCORD_CHANNEL,
        "-n",
        "ops",
    )
    assert added.exit_code == 0, added.output
    assert (
        f"Session {ADDRESS} is now part of Discord channel #ops ({DISCORD_CHANNEL}), "
        "of discord Acme Guild (host-guild)." in added.stdout.replace("\n", " ")
    )
    put = platform["asked"][-1]
    assert put.method == "PUT" and put.url.path == f"{CHANNELS}/discord"
    assert json.loads(put.content) == {
        "host_uid": "host-guild",
        "place_id": DISCORD_CHANNEL,
        "name": "ops",
    }
    # A server is named by its Discord id or its installation uid too.
    for server in ("223456789012345678", "host-guild"):
        again = _channels("add", ADDRESS, "--discord", server, "-c", DISCORD_CHANNEL)
        assert again.exit_code == 0, again.output
    listed = _channels(ADDRESS).stdout
    assert "Slack channel #general (C0123ABCD)" in listed
    assert f"Discord channel {DISCORD_CHANNEL}" in listed
    # Removed by its kind: the Slack channel stays.
    removed = _channels("rm", ADDRESS, "discord")
    assert removed.exit_code == 0, removed.output
    assert platform["asked"][-1].url.path == f"{CHANNELS}/discord"
    assert [one["kind"] for one in platform["channels"]] == ["slack"]


def test_add_takes_exactly_one_of_slack_and_discord_and_each_kinds_own_id(
    platform: Dict[str, Any],
) -> None:
    for arguments in (
        ("--channel", "C0123ABCD"),
        ("--slack", "acme", "--discord", "Acme Guild", "--channel", "C0123ABCD"),
    ):
        refused = _channels("add", ADDRESS, *arguments)
        assert refused.exit_code == 1
        assert "exactly one of --slack WORKSPACE and --discord SERVER" in refused.output
    slack_id = _channels("add", ADDRESS, "--discord", "Acme Guild", "-c", "C0123ABCD")
    assert slack_id.exit_code == 1
    assert "--channel is the Discord channel's id (digits)" in slack_id.output
    short = _channels("add", ADDRESS, "--discord", "Acme Guild", "-c", "12345678901234")
    assert short.exit_code == 1
    discord_id = _channels("add", ADDRESS, "--slack", "acme", "-c", DISCORD_CHANNEL)
    assert discord_id.exit_code == 1
    assert "--channel is the Slack channel's id" in discord_id.output
    elsewhere = _channels("add", ADDRESS, "--discord", "other", "-c", DISCORD_CHANNEL)
    assert elsewhere.exit_code == 1
    assert "not installed in a discord server named 'other'" in elsewhere.output
    assert "discord Acme Guild (host-guild)" in elsewhere.output
    assert "PUT" not in _methods(platform)


def test_somebody_who_is_not_the_agents_owner_lists_and_declares_nothing(
    platform: Dict[str, Any],
) -> None:
    platform["may_change"] = False
    assert _channels(ADDRESS).exit_code == 0
    installed = _channels(ADDRESS, "--installations")
    assert "host-acme" not in installed.stdout
    refused = _channels("add", ADDRESS, "--slack", "acme", "--channel", "C0123ABCD")
    assert refused.exit_code == 1
    assert "Only the agent's owner links a channel" in refused.output
    assert "PUT" not in _methods(platform)


def test_the_refusal_of_datalayer_is_said_as_it_is(platform: Dict[str, Any]) -> None:
    platform["refuse"] = (409, TAKEN)
    taken = _channels("add", ADDRESS, "--slack", "acme", "--channel", "C0123ABCD")
    assert taken.exit_code == 1 and TAKEN in taken.output.replace("\n", " ")

    platform["refuse"] = None
    assert (
        _channels("add", ADDRESS, "--slack", "acme", "-c", "C0123ABCD").exit_code == 0
    )
    platform["refuse"] = (403, NOT_YOURS)
    denied = _channels("rm", ADDRESS, "slack")
    assert denied.exit_code == 1 and NOT_YOURS in denied.output.replace("\n", " ")
    assert platform["channels"]


def test_rm_removes_the_channel_by_its_kind_its_id_or_its_name(
    platform: Dict[str, Any],
) -> None:
    for named in ("slack", "C0123ABCD", "#general"):
        _channels(
            "add", ADDRESS, "--slack", "acme", "-c", "C0123ABCD", "--name", "general"
        )
        removed = _channels("rm", ADDRESS, named)
        assert removed.exit_code == 0, removed.output
        assert (
            f"Session {ADDRESS} is no longer part of Slack channel #general (C0123ABCD)."
            in removed.stdout.replace("\n", " ")
        )
        assert platform["asked"][-1].method == "DELETE"
        assert platform["channels"] == []
    missing = _channels("rm", ADDRESS, "slack")
    assert missing.exit_code == 1
    assert "is part of no channel named 'slack'" in missing.output
    _channels("add", ADDRESS, "--slack", "acme", "-c", "C0123ABCD")
    said = json.loads(_channels("rm", ADDRESS, "slack", "--json").stdout)
    assert said["removed"]["place_id"] == "C0123ABCD"


def test_signed_out_nothing_is_asked(
    platform: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(command, "_token", lambda: "")
    refused = _channels(ADDRESS)
    assert refused.exit_code == 1
    assert "datalayer sign in" in refused.output
    assert platform["asked"] == []


def test_a_message_from_a_channel_is_said_by_its_author_and_place() -> None:
    author = {
        "kind": "channel",
        "uid": "channel:abc",
        "name": "Ann",
        "channel": {
            "kind": "slack",
            "label": "Slack",
            "place": "channel",
            "name": "general",
            "sigil": "#",
        },
    }
    assert command.author_said(author) == "Ann in Slack channel #general"
