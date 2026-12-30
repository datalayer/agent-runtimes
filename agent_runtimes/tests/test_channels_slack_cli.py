# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your agents in Slack from a terminal: `agent channels slack …`.

ai-agents, Datalayer's Slack service and Slack are stubbed behind one httpx
transport. The CLI lists installations with the agents taken down flagged,
ships an agent through Datalayer's app (or prints its install link), connects
an app you bring with its secrets read from the environment and never said,
sets a channel's rule, uninstalls, and proves an agent answers by posting as
you and reading its thread — refusing before posting what Datalayer would
refuse.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import channels as command

runner = CliRunner()

AI = "http://ai-agents.test"
LIVE, OTHER, GONE = (
    "01KLIVE0000000000000000000",
    "01KOTHER000000000000000000",
    "0b1f-old-uuid",
)
TEAM, APP = "T0ACME", "A0CAEM4AV19"
SIGNING = "a" * 32
BOT_TOKEN = "xoxb-" + "1" * 30
USER_TOKEN = "xoxp-" + "2" * 30


def _deployment(uid: str, name: str, running: bool = True) -> Dict[str, Any]:
    return {
        "uid": uid,
        "agentspec_name": name,
        "state": "live",
        "always_on": True,
        "always_on_record": {"state": "running" if running else "stopped"},
    }


def _host(**over: Any) -> Dict[str, Any]:
    return {
        "uid": "host-acme",
        "kind": "slack",
        "provider": "datalayer",
        "custom_app_id": "",
        "name": "Acme",
        "state": "active",
        "external_id": f"{APP}:-:{TEAM}",
        "deployments": [GONE],
        "default_deployment": GONE,
        "anywhere": GONE,
        "channels": [{"id": "C0OFF00000", "state": "deny"}],
        "paused": False,
        "delivery": {
            "url": "https://slack.datalayer.run/datalayer/deliveries/host-acme"
        },
        "bound_at": "2026-10-20T10:00:00Z",
        "missing": [GONE],
        **over,
    }


@pytest.fixture()
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    state: Dict[str, Any] = {
        "hosts": [_host()],
        "deployments": [
            _deployment(LIVE, "Desk"),
            _deployment(OTHER, "Ledger", running=False),
        ],
        "asked": [],
        "replies": [],
    }

    def handle(request: httpx.Request) -> httpx.Response:
        url, method = str(request.url), request.method
        body = (
            json.loads(request.content)
            if request.content
            and request.headers.get("content-type", "").startswith("application/json")
            else {}
        )
        state["asked"].append((method, url, body))
        if url == f"{AI}/api/ai-agents/v1/agents/hosts" and method == "GET":
            return httpx.Response(200, json={"success": True, "hosts": state["hosts"]})
        if url == f"{AI}/api/ai-agents/v1/agents/deployments":
            return httpx.Response(
                200, json={"success": True, "deployments": state["deployments"]}
            )
        if url == f"{AI}/api/ai-agents/v1/agents/hosts" and method == "POST":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "host": {"uid": "host-new", "state": "pending"},
                    "bind_code": "dlhc_x y",
                },
            )
        if url.startswith(f"{AI}/api/ai-agents/v1/agents/hosts/") and method == "PATCH":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "host": {**state["hosts"][0], **body, "missing": []},
                },
            )
        if (
            url.startswith(f"{AI}/api/ai-agents/v1/agents/hosts/")
            and method == "DELETE"
        ):
            return httpx.Response(200, json={"success": True, "links": 2})
        if url == "https://slack.datalayer.run/slack/apps/install":
            return httpx.Response(
                200,
                json={
                    "connected": True,
                    "name": "Acme",
                    "request_url": f"https://slack.datalayer.run/slack/apps/{APP}/events",
                    "bot_events": ["app_mention"],
                },
            )
        if url.startswith("https://slack.com/api/"):
            method_name = url.rsplit("/", 1)[1]
            if method_name == "auth.test":
                return httpx.Response(200, json={"ok": True, "team_id": TEAM})
            if method_name == "users.list":
                return httpx.Response(
                    200,
                    json={
                        "ok": True,
                        "members": [
                            {
                                "id": "U0BOT",
                                "is_bot": True,
                                "profile": {"api_app_id": APP},
                            }
                        ],
                    },
                )
            if method_name == "chat.postMessage":
                return httpx.Response(200, json={"ok": True, "ts": "1.0"})
            if method_name == "conversations.replies":
                return httpx.Response(
                    200,
                    json={
                        "ok": True,
                        "messages": [{"ts": "1.0", "user": "U0ME"}, *state["replies"]],
                    },
                )
        return httpx.Response(404, json={"detail": f"unstubbed {method} {url}"})

    command.use_transport(httpx.MockTransport(handle))
    monkeypatch.setattr(command, "_datalayer", lambda: command.Datalayer(AI, "token"))
    monkeypatch.setattr(command.time, "sleep", lambda seconds: None)
    for env in (
        command.SIGNING_SECRET_ENV,
        command.BOT_TOKEN_ENV,
        command.USER_TOKEN_ENV,
        command.SLACK_URL_ENV,
    ):
        monkeypatch.delenv(env, raising=False)
    yield state
    command.use_transport(None)


def _run(*args: str) -> Any:
    return runner.invoke(command.app, ["slack", *args])


def _sent(world: Dict[str, Any], method: str) -> List[Dict[str, Any]]:
    return [
        body
        for asked, url, body in world["asked"]
        if asked == method and "/agents/hosts" in url
    ]


def test_ls_says_the_workspace_the_app_and_flags_an_agent_taken_down(world):
    said = _run("ls")
    assert said.exit_code == 0, said.output
    lines = [" ".join(line.split()) for line in said.output.splitlines()]
    assert "● Acme active" in lines and f"workspace {TEAM}" in lines
    assert f"app Datalayer's app {APP}" in lines
    assert any(
        line.startswith("deliveries pushed to https://slack.datalayer.run")
        for line in lines
    )
    assert f"✗ {GONE}" in " ".join(lines) and "taken down" in said.output
    assert "turned off in C0OFF00000" in lines
    assert "\x1b[" not in said.output


def test_install_ships_through_datalayer_s_app_and_leaves_what_was_taken_down(world):
    said = _run("install", LIVE, "--anywhere")
    assert said.exit_code == 0, said.output
    assert "Shipped: Desk answers in any channel" in said.output
    assert _sent(world, "PATCH") == [
        {
            "deployments": [LIVE],
            "default_deployment": LIVE,
            "anywhere": LIVE,
            "channels": [{"id": "C0OFF00000", "state": "deny", "deployment": ""}],
        }
    ]


def test_install_to_one_channel_binds_it_and_says_to_invite_the_bot(world):
    said = _run("install", LIVE, "--channel", "C0GENERAL1")
    assert said.exit_code == 0, said.output
    change = _sent(world, "PATCH")[0]
    assert {"id": "C0GENERAL1", "state": "allow", "deployment": LIVE} in change[
        "channels"
    ] and change["anywhere"] == ""
    assert "Invite @Datalayer to C0GENERAL1" in said.output


def test_install_with_no_workspace_yet_prints_the_one_use_install_link(world):
    world["hosts"] = []
    said = _run("install", LIVE, "--anywhere")
    assert said.exit_code == 0, said.output
    assert (
        "https://slack.datalayer.run/slack/install?datalayer_bind=dlhc_x%20y"
        in said.output
    )
    assert _sent(world, "POST")[0]["provider"] == "datalayer"


def test_install_refuses_what_it_cannot_ship_before_asking(world):
    assert "not one of your deployments" in _run("install", "nope", "--anywhere").output
    assert "Say where it answers" in _run("install", LIVE).output
    assert (
        "is a Slack channel's id"
        in _run("install", LIVE, "--channel", "general").output
    )
    assert _sent(world, "PATCH") == []


def test_your_own_app_s_secrets_come_from_the_environment_and_are_never_said(
    world, monkeypatch
):
    monkeypatch.setenv(command.SIGNING_SECRET_ENV, SIGNING)
    monkeypatch.setenv(command.BOT_TOKEN_ENV, BOT_TOKEN)
    said = _run("install", LIVE, "--own-app", APP)
    assert said.exit_code == 0, said.output
    assert (
        f"Request URL (Event Subscriptions and Interactivity): https://slack.datalayer.run/slack/apps/{APP}/events"
        in said.output
    )
    assert SIGNING not in said.output and BOT_TOKEN not in said.output
    posted = [
        body
        for method, url, body in world["asked"]
        if url.endswith("/slack/apps/install")
    ]
    assert posted == [
        {
            "bind_code": "dlhc_x y",
            "app_id": APP,
            "signing_secret": SIGNING,
            "bot_token": BOT_TOKEN,
        }
    ]
    assert (
        _sent(world, "POST")[0]["provider"] == "custom"
        and _sent(world, "POST")[0]["anywhere"] == LIVE
    )


def test_a_channel_rule_and_an_uninstall(world):
    world["hosts"] = [
        _host(deployments=[LIVE], default_deployment=LIVE, anywhere=LIVE, missing=[])
    ]
    assert _run("channel", "Acme", "C0GENERAL1", "--off").exit_code == 0
    assert _sent(world, "PATCH")[-1] == {
        "channels": [
            {"id": "C0OFF00000", "state": "deny", "deployment": ""},
            {"id": "C0GENERAL1", "state": "deny", "deployment": ""},
        ]
    }
    assert "last agent there" in _run("uninstall", TEAM, "--agent", LIVE).output
    said = _run("uninstall", "host-acme", "--yes")
    assert said.exit_code == 0 and "2 links ended" in said.output


def test_post_refuses_before_posting_when_the_agent_there_was_taken_down(
    world, monkeypatch
):
    monkeypatch.setenv(command.USER_TOKEN_ENV, USER_TOKEN)
    said = _run("post", "hello", "--channel", "C0GENERAL1")
    assert said.exit_code == 1 and f"({GONE}) was taken down" in said.output
    assert not [url for _, url, _ in world["asked"] if url.endswith("chat.postMessage")]


def test_post_asks_as_you_and_prints_the_answer_once_it_stops_changing(
    world, monkeypatch
):
    monkeypatch.setenv(command.USER_TOKEN_ENV, USER_TOKEN)
    world["hosts"] = [
        _host(deployments=[LIVE], default_deployment=LIVE, anywhere=LIVE, missing=[])
    ]
    world["replies"] = [{"ts": "1.1", "user": "U0BOT", "text": "Hello from Desk."}]
    said = _run("post", "hello", "--channel", "C0GENERAL1")
    assert said.exit_code == 0, said.output
    assert "Hello from Desk." in said.output
    posted = [
        body for _, url, body in world["asked"] if url.endswith("chat.postMessage")
    ]
    assert len(posted) == 1


def test_post_says_an_agent_not_running_and_a_missing_token(world, monkeypatch):
    assert "SLACK_USER_TOKEN" in _run("post", "hello", "--direct").output
    monkeypatch.setenv(command.USER_TOKEN_ENV, USER_TOKEN)
    world["hosts"] = [
        _host(deployments=[OTHER], default_deployment=OTHER, anywhere="", missing=[])
    ]
    assert "is not running" in _run("post", "hello", "--direct").output


def test_the_change_that_ships_keeps_the_rules_of_the_agents_that_stay():
    host = _host(
        deployments=[OTHER, GONE],
        default_deployment=OTHER,
        channels=[
            {"id": "C0A0000000", "state": "allow", "deployment": OTHER},
            {"id": "C0B0000000", "state": "allow", "deployment": GONE},
        ],
    )
    change = command.shipped(host, LIVE, channel="C0C0000000")
    assert (
        change["deployments"] == [OTHER, LIVE]
        and change["default_deployment"] == OTHER
        and change["anywhere"] == ""
    )
    assert [rule["id"] for rule in change["channels"]] == ["C0A0000000", "C0C0000000"]
