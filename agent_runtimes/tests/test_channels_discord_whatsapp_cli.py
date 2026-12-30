# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your agents in Discord and on WhatsApp from a terminal: `agent channels discord|whatsapp …`.

ai-agents and Datalayer's Discord and WhatsApp services are stubbed behind one
httpx transport. The verbs Slack has are the same here, made once for every
platform: ls says where each agent answers in each platform's words, install
connects the Discord application or the Meta app a person brings, its secrets
read from the environment and never said, and refuses before asking anything
when no such app is named; `app create` says each step a person does at
Discord or at Meta, which let no program create an app; a channel's (a
group's) rule and an uninstall.
`post` posts nothing on either — neither platform lets a program write as a
person — and says who would answer and the exact message to send, refusing
what Datalayer would refuse.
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
APP, GUILD, CHANNEL = "123456789012345678", "223456789012345678", "323456789012345678"
PUBLIC_KEY = "ab" * 32
DISCORD_TOKEN = "M" * 70
WABA, PHONE, GROUP = "1111", "2222", "Gr0upId123456"
META_SECRET = "s" * 32
META_TOKEN = "EAAG" + "x" * 40
KEY = "k" * 24


def _deployment(uid: str, name: str, running: bool = True) -> Dict[str, Any]:
    return {
        "uid": uid,
        "agentspec_name": name,
        "state": "live",
        "always_on": True,
        "always_on_record": {"state": "running" if running else "stopped"},
    }


def _discord(**over: Any) -> Dict[str, Any]:
    return {
        "uid": "host-guild",
        "kind": "discord",
        "provider": "custom",
        "custom_app_id": APP,
        "name": "Acme",
        "state": "active",
        "external_id": f"{APP}:{GUILD}",
        "deployments": [LIVE],
        "default_deployment": LIVE,
        "anywhere": LIVE,
        "channels": [],
        "paused": False,
        "missing": [],
        **over,
    }


def _whatsapp(**over: Any) -> Dict[str, Any]:
    return {
        "uid": "host-number",
        "kind": "whatsapp",
        "provider": "custom",
        "custom_app_id": "999",
        "name": "Acme Pharmacy",
        "state": "active",
        "external_id": f"{WABA}:{PHONE}",
        "deployments": [LIVE],
        "default_deployment": LIVE,
        "anywhere": "",
        "channels": [{"id": GROUP, "state": "allow", "deployment": LIVE}],
        "paused": False,
        "missing": [],
        **over,
    }


@pytest.fixture()
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    state: Dict[str, Any] = {
        "hosts": [_discord(), _whatsapp()],
        "deployments": [
            _deployment(LIVE, "Desk"),
            _deployment(OTHER, "Ledger", running=False),
        ],
        "asked": [],
    }

    def handle(request: httpx.Request) -> httpx.Response:
        url, method = str(request.url), request.method
        body = json.loads(request.content) if request.content else {}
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
                    "bind_code": "dlhc_bind",
                },
            )
        if url.startswith(f"{AI}/api/ai-agents/v1/agents/hosts/") and method == "PATCH":
            return httpx.Response(
                200, json={"success": True, "host": {**state["hosts"][0], **body}}
            )
        if (
            url.startswith(f"{AI}/api/ai-agents/v1/agents/hosts/")
            and method == "DELETE"
        ):
            return httpx.Response(200, json={"success": True, "links": 3})
        if url == "https://discord.datalayer.run/discord/apps/install":
            return httpx.Response(
                200,
                json={
                    "connected": True,
                    "name": "Acme",
                    "interactions_url": f"https://discord.datalayer.run/discord/interactions/{APP}",
                },
            )
        if url == "https://whatsapp.datalayer.run/whatsapp/install/webhook":
            return httpx.Response(
                200,
                json={
                    "key": KEY,
                    "callback_url": f"https://whatsapp.datalayer.run/whatsapp/webhook/{KEY}",
                    "verify_token": "vt",
                    "fields": ["messages"],
                },
            )
        if url == "https://whatsapp.datalayer.run/whatsapp/install":
            return httpx.Response(
                200, json={"connected": True, "name": "Acme Pharmacy"}
            )
        return httpx.Response(404, json={"detail": f"unstubbed {method} {url}"})

    command.use_transport(httpx.MockTransport(handle))
    monkeypatch.setattr(command, "_datalayer", lambda: command.Datalayer(AI, "token"))
    for env in (
        command.DISCORD_BOT_TOKEN_ENV,
        command.META_APP_SECRET_ENV,
        command.WHATSAPP_TOKEN_ENV,
        command.WHATSAPP_PIN_ENV,
        command.DISCORD_URL_ENV,
        command.WHATSAPP_URL_ENV,
    ):
        monkeypatch.delenv(env, raising=False)
    yield state
    command.use_transport(None)


def _run(*args: str) -> Any:
    return runner.invoke(command.app, list(args))


def _sent(world: Dict[str, Any], method: str) -> List[Dict[str, Any]]:
    return [
        body
        for asked, url, body in world["asked"]
        if asked == method and "/agents/hosts" in url
    ]


def test_each_platform_lists_its_own_installations_in_its_own_words(world):
    said = _run("discord", "ls")
    assert said.exit_code == 0, said.output
    assert "● Acme  active" in said.output and f"server        {GUILD}" in said.output
    assert f"your app {APP}" in said.output
    assert (
        "answers in any channel of the server the bot reads" in said.output
        and "Pharmacy" not in said.output
    )
    said = _run("whatsapp", "ls")
    assert "● Acme Pharmacy  active" in said.output and PHONE in said.output
    assert "your app 999" in said.output
    assert f"answers in the group {GROUP} · default in 1:1 chats" in said.output


def test_install_without_an_app_of_your_own_is_refused_before_any_call(world):
    said = _run("discord", "install", LIVE, "--channel", CHANNEL)
    assert said.exit_code == 1
    assert said.output.strip() == (
        "✗ Installing an agent in Discord takes a Discord application of your own: run"
        ' `agent channels discord app create --name "My agent"`, then'
        f" `agent channels discord install {LIVE} --own-app <app-id>"
        " --public-key <public-key> --channel <channel-id>`."
    )
    said = _run("whatsapp", "install", LIVE, "--group", GROUP)
    assert said.exit_code == 1
    assert said.output.strip() == (
        "✗ Installing an agent on WhatsApp takes a Meta app of your own: run"
        ' `agent channels whatsapp app create --name "My agent"`, then'
        f" `agent channels whatsapp install {LIVE} --own-app <app-id>"
        " --support <how to reach you> --privacy https://…`."
    )
    assert world["asked"] == []


def test_install_refuses_what_it_cannot_ship_before_asking(world):
    own = ("--own-app", APP, "--public-key", PUBLIC_KEY)
    assert (
        "is a Discord channel's id"
        in _run("discord", "install", LIVE, *own, "--channel", "general").output
    )
    assert "Public Key" in _run("discord", "install", LIVE, "--own-app", APP).output
    assert (
        "is your Discord application's id"
        in _run("discord", "install", LIVE, "--own-app", "nope").output
    )
    assert (
        "Say --support" in _run("whatsapp", "install", LIVE, "--own-app", "999").output
    )
    assert (
        "https:// address"
        in _run(
            "whatsapp",
            "install",
            LIVE,
            "--own-app",
            "999",
            "--support",
            "help@acme.test",
        ).output
    )
    # The option a Meta app was named with is gone.
    assert _run("whatsapp", "install", LIVE, "--app-id", "999").exit_code == 2
    assert world["asked"] == []


def test_app_create_says_each_step_and_asks_nothing(world):
    said = _run("discord", "app", "create", "--name", "Desk")
    assert said.exit_code == 0, said.output
    lines = said.output.splitlines()
    assert lines[0] == (
        "By hand, in a browser, for the Discord application Desk"
        "  (Discord lets no program create an application)"
    )
    steps = [line for line in lines if line[:2].strip().isdigit()]
    assert len(steps) == 6 and steps[0] == " 1  Create the application"
    assert "https://discord.com/developers/applications" in said.output
    assert "read -rs DISCORD_BOT_TOKEN && export DISCORD_BOT_TOKEN" in said.output
    assert "client_id=<app-id>" in said.output
    assert (
        "agent channels discord install <deployment-uid> --own-app <app-id>"
        " --public-key <public-key> --channel <channel-id>" in said.output
    )
    said = _run("whatsapp", "app", "create", "--name", "Desk")
    assert said.exit_code == 0, said.output
    lines = said.output.splitlines()
    assert lines[0] == (
        "By hand, in a browser, for the Meta app Desk"
        "  (Meta lets no program create an app)"
    )
    steps = [line for line in lines if line[:2].strip().isdigit()]
    assert len(steps) == 6 and steps[4] == " 5  Ship an agent through it"
    assert "https://developers.facebook.com/apps/creation/" in said.output
    assert "read -rs WHATSAPP_TOKEN && export WHATSAPP_TOKEN" in said.output
    assert "read -rs META_APP_SECRET && export META_APP_SECRET" in said.output
    assert (
        "agent channels whatsapp install <deployment-uid> --own-app <app-id>"
        " --support <how to reach you> --privacy https://…" in said.output
    )
    assert _run("discord", "app", "create", "--name", " ").exit_code == 1
    assert world["asked"] == []
    assert "\x1b[" not in said.output


def test_ls_with_no_installation_says_the_two_commands(world):
    world["hosts"] = []
    said = _run("discord", "ls")
    assert said.exit_code == 0, said.output
    assert 'agent channels discord app create --name "My agent"' in said.output
    assert "agent channels discord install AGENT --own-app <app-id>" in said.output


def test_your_own_discord_application_s_token_comes_from_the_environment_and_is_never_said(
    world, monkeypatch
):
    assert (
        "DISCORD_BOT_TOKEN"
        in _run(
            "discord", "install", LIVE, "--own-app", APP, "--public-key", PUBLIC_KEY
        ).output
    )
    monkeypatch.setenv(command.DISCORD_BOT_TOKEN_ENV, DISCORD_TOKEN)
    said = _run(
        "discord",
        "install",
        LIVE,
        "--own-app",
        APP,
        "--public-key",
        PUBLIC_KEY,
        "--server",
        GUILD,
    )
    assert said.exit_code == 0, said.output
    lines = said.output.splitlines()
    assert f"● Connected  Desk  {APP}  in Acme" in lines
    assert (
        f"  interactions URL  https://discord.datalayer.run/discord/interactions/{APP}"
        in lines
    )
    assert " 1  Set its Interactions Endpoint URL" in lines
    assert f"https://discord.com/developers/applications/{APP}/information" in (
        said.output
    )
    assert "/datalayer link" in said.output
    assert f"client_id={APP}" in said.output and DISCORD_TOKEN not in said.output
    posted = [
        body for _, url, body in world["asked"] if url.endswith("/discord/apps/install")
    ]
    assert posted == [
        {
            "bind_code": "dlhc_bind",
            "application_id": APP,
            "public_key": PUBLIC_KEY,
            "bot_token": DISCORD_TOKEN,
            "guild_id": GUILD,
        }
    ]
    assert _sent(world, "POST")[-1]["custom_app_id"] == APP


def test_whatsapp_install_prints_the_webhook_then_connects_with_the_key(
    world, monkeypatch
):
    common = (
        "whatsapp",
        "install",
        LIVE,
        "--own-app",
        "999",
        "--support",
        "help@acme.test",
        "--privacy",
        "https://acme.test/privacy",
    )
    said = _run(*common)
    assert said.exit_code == 0, said.output
    assert (
        f"Callback URL: https://whatsapp.datalayer.run/whatsapp/webhook/{KEY}"
        in said.output
    )
    assert f"--webhook-key {KEY}" in said.output and _sent(world, "POST") == []
    monkeypatch.setenv(command.META_APP_SECRET_ENV, META_SECRET)
    monkeypatch.setenv(command.WHATSAPP_TOKEN_ENV, META_TOKEN)
    said = _run(*common, "--webhook-key", KEY, "--group", GROUP)
    assert said.exit_code == 0, said.output
    lines = said.output.splitlines()
    assert lines[0] == "● Connected  Desk  999  on Acme Pharmacy"
    assert lines[1] == f"  answers in  its 1:1 chats and the group {GROUP}"
    assert " 1  Link your Datalayer account, from your phone" in lines
    assert META_SECRET not in said.output and META_TOKEN not in said.output
    posted = [
        body for _, url, body in world["asked"] if url.endswith("/whatsapp/install")
    ]
    assert (
        posted[0]["webhook_key"] == KEY
        and posted[0]["app_secret"] == META_SECRET
        and "pin" not in posted[0]
    )
    assert (
        _sent(world, "POST")[0]["provider"] == "custom"
        and _sent(world, "POST")[0]["anywhere"] == ""
    )
    assert _sent(world, "PATCH")[0] == {
        "channels": [{"id": GROUP, "state": "allow", "deployment": LIVE}]
    }


def test_a_group_rule_pause_and_uninstall_on_whatsapp(world):
    said = _run("whatsapp", "group", "Acme Pharmacy", GROUP, "--off")
    assert said.exit_code == 0, said.output
    assert _sent(world, "PATCH")[-1] == {
        "channels": [{"id": GROUP, "state": "deny", "deployment": ""}]
    }
    assert _run("whatsapp", "pause", PHONE).exit_code == 0 and _sent(world, "PATCH")[
        -1
    ] == {"paused": True}
    said = _run("whatsapp", "uninstall", "host-number", "--yes")
    assert said.exit_code == 0 and "3 links ended" in said.output


def test_post_posts_nothing_and_says_the_exact_message_to_send(world):
    said = _run("discord", "post", "What can you do?", "--channel", CHANNEL)
    assert said.exit_code == 0, said.output
    assert (
        "nothing was posted" in said.output
        and "@<your bot> What can you do?" in said.output
    )
    said = _run("whatsapp", "post", "Hello", "--group", GROUP)
    assert said.exit_code == 0, said.output
    assert "Acme Pharmacy Hello" in said.output
    assert not [one for one in world["asked"] if one[0] == "POST"]


def test_post_refuses_what_datalayer_would_refuse(world):
    world["hosts"] = [
        _discord(anywhere="", channels=[{"id": CHANNEL, "state": "deny"}]),
        _whatsapp(default_deployment=OTHER),
    ]
    said = _run("discord", "post", "hi", "--channel", CHANNEL)
    assert said.exit_code == 1 and f"turned off in {CHANNEL}" in said.output
    assert (
        "No agent was shipped"
        in _run("discord", "post", "hi", "--channel", "423456789012345678").output
    )
    assert "is not running" in _run("whatsapp", "post", "hi", "--direct").output
