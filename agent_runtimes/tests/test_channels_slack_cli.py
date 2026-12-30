# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your agents in Slack from a terminal: `agent channels slack …`.

ai-agents, Datalayer's Slack service and Slack are stubbed behind one httpx
transport. The CLI lists installations with the agents taken down flagged,
ships an agent through the Slack app a person brings, its secrets read from
the environment and never said, refuses an install that names no such app
before asking anything, creates that app at Slack from a manifest (or says
each step left to a person),
sets a channel's rule, uninstalls, and proves an agent answers by posting as
you and reading its thread — refusing before posting what Datalayer would
refuse.
"""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any, Dict, Iterator, List
from urllib.parse import parse_qs, parse_qsl, urlsplit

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
CONFIG_TOKEN = "xoxe.xoxp-1-" + "3" * 40
NEW_APP = "A0NEWAPP001"
CLIENT_SECRET = "c" * 32
VERIFICATION = "v" * 24
NAME = "Datalayer Exercise"
SECRETS = (CONFIG_TOKEN, CLIENT_SECRET, VERIFICATION, SIGNING, BOT_TOKEN)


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
        "provider": "custom",
        "custom_app_id": APP,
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
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Dict[str, Any]]:
    state: Dict[str, Any] = {
        "hosts": [_host()],
        "deployments": [
            _deployment(LIVE, "Desk"),
            _deployment(OTHER, "Ledger", running=False),
        ],
        "asked": [],
        "replies": [],
        "manifests": [],
        "refuses": {},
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
            if method_name.startswith("apps.manifest."):
                form = dict(parse_qsl(request.content.decode()))
                state["manifests"].append(
                    (
                        method_name,
                        form.get("app_id", ""),
                        json.loads(form["manifest"]) if "manifest" in form else None,
                        request.headers.get("authorization", ""),
                    )
                )
                if method_name in state["refuses"]:
                    return httpx.Response(200, json=state["refuses"][method_name])
                if method_name == "apps.manifest.create":
                    return httpx.Response(
                        200,
                        json={
                            "ok": True,
                            "app_id": NEW_APP,
                            "credentials": {
                                "client_id": "111.222",
                                "client_secret": CLIENT_SECRET,
                                "verification_token": VERIFICATION,
                                "signing_secret": SIGNING,
                            },
                            "oauth_authorize_url": "https://slack.com/oauth/v2/authorize?client_id=111.222",
                        },
                    )
                return httpx.Response(200, json={"ok": True, "app_id": NEW_APP})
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
        command.CONFIG_TOKEN_ENV,
    ):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    yield state
    command.use_transport(None)


def _run(*args: str, input: str = "") -> Any:
    return runner.invoke(command.app, ["slack", *args], input=input or None)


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
    assert f"app your app {APP}" in lines
    assert any(
        line.startswith("deliveries pushed to https://slack.datalayer.run")
        for line in lines
    )
    assert f"✗ {GONE}" in " ".join(lines) and "taken down" in said.output
    assert "turned off in C0OFF00000" in lines
    assert "\x1b[" not in said.output


def test_install_without_an_app_of_your_own_is_refused_before_any_call(world):
    said = _run("install", LIVE, "--channel", "C0GENERAL1")
    assert said.exit_code == 1
    assert said.output.strip() == (
        "✗ Installing an agent in Slack takes a Slack app of your own:"
        f" `agent channels slack setup {LIVE}` does it step by step; or run"
        ' `agent channels slack app create --name "My agent"`, then'
        f" `agent channels slack install {LIVE} --own-app <app-id> --channel C…`."
    )
    assert world["asked"] == []
    # Nothing ships through an app of Datalayer's: an installation is not named.
    assert _run("install", LIVE, "--anywhere", "--workspace", "Acme").exit_code == 2
    assert world["asked"] == []


def test_install_refuses_what_it_cannot_ship_before_asking(world, monkeypatch):
    monkeypatch.setenv(command.SIGNING_SECRET_ENV, SIGNING)
    monkeypatch.setenv(command.BOT_TOKEN_ENV, BOT_TOKEN)
    own = ("--own-app", APP)
    assert (
        "is a Slack channel's id"
        in _run("install", LIVE, *own, "--channel", "general").output
    )
    assert (
        "not both"
        in _run("install", LIVE, *own, "--channel", "C0GENERAL1", "--anywhere").output
    )
    assert "is your Slack app's id" in _run("install", LIVE, "--own-app", "nope").output
    assert world["asked"] == []
    assert "not one of your deployments" in _run("install", "nope", *own).output
    assert _sent(world, "POST") == [] and _sent(world, "PATCH") == []


def test_ls_with_no_installation_says_the_two_commands(world):
    world["hosts"] = []
    said = _run("ls")
    assert said.exit_code == 0, said.output
    assert 'agent channels slack app create --name "My agent"' in said.output
    assert "agent channels slack install AGENT --own-app <app-id>" in said.output


def test_your_own_app_s_secrets_come_from_the_environment_and_are_never_said(
    world, monkeypatch
):
    monkeypatch.setenv(command.SIGNING_SECRET_ENV, SIGNING)
    monkeypatch.setenv(command.BOT_TOKEN_ENV, BOT_TOKEN)
    said = _run("install", LIVE, "--own-app", APP, "--anywhere")
    assert said.exit_code == 0, said.output
    lines = said.output.splitlines()
    assert lines[0] == f"● Connected  Desk  {APP}  in Acme"
    assert lines[1:4] == [
        "  answers in   any channel your app is invited to",
        f"  request URL  https://slack.datalayer.run/slack/apps/{APP}/events",
        "  bot events   app_mention",
    ]
    assert "Left to you" in lines
    steps = _steps(said.output)
    assert [step.splitlines()[0] for step in steps] == [
        " 1  Verify its Request URL",
        " 2  Invite it to a channel, in Slack",
        " 3  Link your Datalayer account, in Slack",
        " 4  Ask it, in that channel",
    ]
    assert steps[0].splitlines()[1].strip() == (
        f"open https://api.slack.com/apps/{APP}/event-subscriptions ; the Request URL"
        f" is https://slack.datalayer.run/slack/apps/{APP}/events (paste it there if it"
        " is not) and Slack says Verified. If Slack says the URL did not respond,"
        " press Retry. Then Save Changes."
    )
    assert steps[2].splitlines()[1].strip() == (
        "mention @<your app's name> in that channel (the first mention posts a link"
        " that connects your Datalayer account: it works once, for ten minutes)."
    )
    assert "\x1b[" not in said.output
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


# --- `agent channels slack app …`: a Slack app of your own, made from a manifest ----------


def _kept(home: Path) -> Path:
    return home / ".datalayer" / "slack" / f"{NEW_APP}.json"


def test_app_create_makes_the_app_keeps_its_secrets_and_says_what_is_left(
    world, monkeypatch, tmp_path
):
    monkeypatch.setenv(command.CONFIG_TOKEN_ENV, CONFIG_TOKEN)
    said = _run("app", "create", "--name", NAME)
    assert said.exit_code == 0, said.output
    # One request per step, each with the configuration token: checked whole, created
    # without what names its id, then given its events under its own Request URL.
    assert [(method, app) for method, app, _, _ in world["manifests"]] == [
        ("apps.manifest.validate", ""),
        ("apps.manifest.create", ""),
        ("apps.manifest.update", NEW_APP),
    ]
    assert {bearer for _, _, _, bearer in world["manifests"]} == {
        f"Bearer {CONFIG_TOKEN}"
    }
    created, updated = world["manifests"][1][2], world["manifests"][2][2]
    assert created["display_information"]["name"] == NAME
    assert created["features"]["bot_user"]["display_name"] == NAME
    assert "agent_view" in created["features"]
    assert "assistant_view" not in created["features"]
    assert created["oauth_config"]["scopes"]["bot"] == list(command.OWN_APP_SCOPES)
    assert "event_subscriptions" not in created["settings"]
    assert "interactivity" not in created["settings"]
    assert created["settings"]["token_rotation_enabled"] is False
    events = f"https://slack.datalayer.run/slack/apps/{NEW_APP}/events"
    assert updated["settings"]["event_subscriptions"] == {
        "request_url": events,
        "bot_events": list(command.OWN_APP_EVENTS),
    }
    assert updated["settings"]["interactivity"] == {
        "is_enabled": True,
        "request_url": events,
    }
    # The secrets: in a file only its owner reads, never said.
    kept = _kept(tmp_path)
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert stat.S_IMODE(kept.parent.stat().st_mode) == 0o700
    record = json.loads(kept.read_text())
    assert record["app_id"] == NEW_APP and record["name"] == NAME
    assert record["signing_secret"] == SIGNING
    assert record["client_secret"] == CLIENT_SECRET
    assert not [secret for secret in SECRETS if secret in said.output]
    # What a person still does, numbered, each with its address or its command.
    lines = said.output.splitlines()
    assert lines[0] == f"● Slack app created  {NAME}  {NEW_APP}"
    assert str(kept) in lines[1]
    steps = _steps(said.output)
    assert len(steps) == 5
    assert steps[2].splitlines()[0] == " 3  Ship an agent through it"
    assert f"https://api.slack.com/apps/{NEW_APP}/install-on-team" in steps[0]
    assert f"https://api.slack.com/apps/{NEW_APP}/oauth" in steps[1]
    assert "read -rs SLACK_BOT_TOKEN && export SLACK_BOT_TOKEN" in steps[1]
    assert (
        f"agent channels slack install <deployment-uid> --own-app {NEW_APP} --channel C…"
        in steps[2]
    )
    assert f"https://api.slack.com/apps/{NEW_APP}/event-subscriptions" in steps[3]
    assert f"https://slack.datalayer.run/slack/apps/{NEW_APP}/events" in steps[3]
    assert "If Slack says the URL did not respond, press Retry." in steps[3]
    assert "once the agent is shipped, the step before." in steps[3]
    assert f"/invite @{NAME}" in steps[4]


def _steps(output: str) -> list[str]:
    """The numbered steps of an output, each with the lines under it."""
    steps: list[str] = []
    for line in output.splitlines():
        if line[:2].strip().isdigit() and line[2:4] == "  ":
            assert int(line[:2]) == len(steps) + 1
            steps.append(line)
        elif steps and line.startswith("    "):
            steps[-1] += "\n" + line
    return steps


def test_app_create_without_a_token_creates_nothing_and_says_every_step(world):
    said = _run("app", "create", "--name", NAME)
    assert said.exit_code == 1
    assert world["manifests"] == []
    lines = said.output.splitlines()
    numbered = _steps(said.output)
    assert len(numbered) == 8
    assert lines[0] == f"○ Nothing was created  The Slack app {NAME}, step by step"
    assert "https://api.slack.com/apps" in numbered[0]
    assert "Your App Configuration Tokens" in numbered[0]
    assert "read -rs SLACK_CONFIG_TOKEN && export SLACK_CONFIG_TOKEN" in numbered[1]
    assert f'agent channels slack app create --name "{NAME}"' in numbered[2]
    assert "--own-app <app-id>" in numbered[5]
    assert f'app create --name "{NAME}" --manual' in said.output
    assert "✗ SLACK_CONFIG_TOKEN is not set: no app was created." in lines


def test_app_create_manual_prints_the_manifest_and_the_browser_steps(world):
    said = _run("app", "create", "--name", NAME, "--manual")
    assert said.exit_code == 0, said.output
    assert world["manifests"] == [] and world["asked"] == []
    link = next(
        word
        for word in said.output.split()
        if word.startswith("https://api.slack.com/apps?new_app=1")
    )
    carried = json.loads(parse_qs(urlsplit(link).query)["manifest_json"][0])
    assert carried["display_information"]["name"] == NAME
    assert "event_subscriptions" not in carried["settings"]
    assert f'agent channels slack app manifest --name "{NAME}" --app <app-id>' in (
        said.output
    )
    assert "Signing Secret" in said.output and "read -rs SLACK_SIGNING_SECRET" in (
        said.output
    )
    printed = json.loads(said.output[said.output.index("\n{\n") :])
    assert printed == carried


def test_app_manifest_prints_the_manifest_of_an_app_with_its_request_url(world):
    said = _run("app", "manifest", "--name", NAME, "--app", NEW_APP)
    assert said.exit_code == 0, said.output
    manifest = json.loads(said.output)
    assert manifest["settings"]["event_subscriptions"]["request_url"] == (
        f"https://slack.datalayer.run/slack/apps/{NEW_APP}/events"
    )
    assert world["asked"] == []


def test_app_create_from_a_manifest_file_of_yours(world, monkeypatch, tmp_path):
    monkeypatch.setenv(command.CONFIG_TOKEN_ENV, CONFIG_TOKEN)
    mine = tmp_path / "mine.json"
    mine.write_text(
        json.dumps(
            {
                "display_information": {"name": "ignored"},
                "features": {"bot_user": {"display_name": "ignored"}},
                "oauth_config": {"scopes": {"bot": ["chat:write"]}},
                "settings": {"socket_mode_enabled": False},
            }
        )
    )
    said = _run("app", "create", "--name", NAME, "--manifest", str(mine))
    assert said.exit_code == 0, said.output
    # Nothing in it names the app's id: created whole, in one request after the check.
    assert [method for method, _, _, _ in world["manifests"]] == [
        "apps.manifest.validate",
        "apps.manifest.create",
    ]
    created = world["manifests"][1][2]
    assert created["display_information"]["name"] == NAME
    assert created["oauth_config"]["scopes"]["bot"] == ["chat:write"]
    mine.write_text("not json")
    refused = _run("app", "create", "--name", "Another", "--manifest", str(mine))
    assert refused.exit_code == 1 and "is not a JSON manifest" in refused.output


def test_app_create_refusals_are_one_sentence_and_say_no_secret(
    world, monkeypatch, tmp_path
):
    assert "35 characters" in _run("app", "create", "--name", "x" * 36).output
    monkeypatch.setenv(command.CONFIG_TOKEN_ENV, "xoxb-not-a-configuration-token")
    said = _run("app", "create", "--name", NAME)
    assert said.exit_code == 1 and world["manifests"] == []
    assert "is not a Slack configuration token" in said.output
    assert "xoxb-not-a-configuration-token" not in said.output

    monkeypatch.setenv(command.CONFIG_TOKEN_ENV, CONFIG_TOKEN)
    world["refuses"] = {
        "apps.manifest.validate": {
            "ok": False,
            "error": "invalid_manifest",
            "errors": [
                {
                    "message": "Event Subscription requires either Request URL or Socket Mode Enabled",
                    "pointer": "/settings/event_subscriptions",
                }
            ],
        }
    }
    said = _run("app", "create", "--name", NAME)
    assert said.exit_code == 1
    assert [method for method, _, _, _ in world["manifests"]] == [
        "apps.manifest.validate"
    ]
    assert (
        "Slack refused apps.manifest.validate: invalid_manifest"
        " (Event Subscription requires either Request URL or Socket Mode Enabled"
        " at /settings/event_subscriptions)." in said.output
    )

    world["manifests"].clear()
    world["refuses"] = {"apps.manifest.create": {"ok": False, "error": "token_expired"}}
    said = _run("app", "create", "--name", NAME)
    assert said.exit_code == 1 and not _kept(tmp_path).exists()
    assert "create a new one at https://api.slack.com/apps" in said.output

    # Created, then its events refused: the app and its secrets are kept, and said.
    world["manifests"].clear()
    world["refuses"] = {"apps.manifest.update": {"ok": False, "error": "ratelimited"}}
    said = _run("app", "create", "--name", NAME)
    assert said.exit_code == 1 and _kept(tmp_path).exists()
    assert f"The app {NEW_APP} was created" in said.output
    assert "ratelimited" in said.output
    assert not [secret for secret in SECRETS if secret in said.output]

    # A second app of the same name is not made here.
    world["manifests"].clear()
    world["refuses"] = {}
    said = _run("app", "create", "--name", NAME)
    assert said.exit_code == 1 and world["manifests"] == []
    assert f"({NEW_APP})" in said.output and "app delete" in said.output


def test_install_reads_the_signing_secret_app_create_kept(world, monkeypatch):
    monkeypatch.setenv(command.CONFIG_TOKEN_ENV, CONFIG_TOKEN)
    assert _run("app", "create", "--name", NAME).exit_code == 0
    monkeypatch.setenv(command.BOT_TOKEN_ENV, BOT_TOKEN)
    said = _run("install", LIVE, "--own-app", NEW_APP, "--channel", "C0GENERAL1")
    assert said.exit_code == 0, said.output
    posted = [
        body for _, url, body in world["asked"] if url.endswith("/slack/apps/install")
    ]
    assert posted[0]["signing_secret"] == SIGNING and posted[0]["app_id"] == NEW_APP
    # The app is invited and asked by the name `app create` kept of it.
    assert "  answers in   C0GENERAL1" in said.output.splitlines()
    assert f"/invite @{NAME}" in said.output
    assert f"@{NAME} what can you do?" in said.output
    assert SIGNING not in said.output


def test_app_delete_deletes_at_slack_and_forgets_its_secrets(
    world, monkeypatch, tmp_path
):
    assert "SLACK_CONFIG_TOKEN" in _run("app", "delete", NEW_APP, "--yes").output
    monkeypatch.setenv(command.CONFIG_TOKEN_ENV, CONFIG_TOKEN)
    assert _run("app", "create", "--name", NAME).exit_code == 0
    world["manifests"].clear()
    assert _run("app", "delete", "nope", "--yes").exit_code == 1
    assert _run("app", "delete", NEW_APP, input="n\n").exit_code == 1
    assert world["manifests"] == [] and _kept(tmp_path).exists()
    said = _run("app", "delete", NEW_APP, "--yes")
    assert said.exit_code == 0, said.output
    assert [(method, app) for method, app, _, _ in world["manifests"]] == [
        ("apps.manifest.delete", NEW_APP)
    ]
    assert not _kept(tmp_path).exists()
    assert f"Deleted: the Slack app {NEW_APP}" in said.output


def test_app_help_names_its_commands_whatever_the_colours(world):
    said = runner.invoke(
        command.app, ["slack", "app", "--help"], env={"NO_COLOR": "1", "TERM": "dumb"}
    )
    assert said.exit_code == 0
    for word in ("create", "manifest", "delete"):
        assert word in said.output
