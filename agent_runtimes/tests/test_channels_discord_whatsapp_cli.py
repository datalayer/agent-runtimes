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
import stat
from pathlib import Path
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
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Dict[str, Any]]:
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
        if url == "https://whatsapp.datalayer.run/whatsapp/install":
            return httpx.Response(
                200,
                json={
                    "connected": True,
                    "name": "Acme Pharmacy",
                    "callback_url": "https://whatsapp.datalayer.run/whatsapp/apps/999/events",
                    "fields": ["messages", "account_update"],
                },
            )
        return httpx.Response(404, json={"detail": f"unstubbed {method} {url}"})

    command.use_transport(httpx.MockTransport(handle))
    monkeypatch.setattr(command, "_datalayer", lambda: command.Datalayer(AI, "token"))
    for env in (
        command.DISCORD_BOT_TOKEN_ENV,
        command.META_APP_SECRET_ENV,
        command.WHATSAPP_TOKEN_ENV,
        command.WHATSAPP_PIN_ENV,
        command.WHATSAPP_VERIFY_TOKEN_ENV,
        command.DISCORD_URL_ENV,
        command.WHATSAPP_URL_ENV,
    ):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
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
        "✗ Installing an agent in Discord takes a Discord application of your own:"
        f" `agent channels discord setup {LIVE}` does it step by step; or run"
        ' `agent channels discord app create --name "My agent"`, then'
        f" `agent channels discord install {LIVE} --own-app <app-id>"
        " --public-key <public-key> --channel <channel-id>`."
        " An agent installed before, through an application Datalayer shared,"
        " is installed again through yours."
    )
    said = _run("whatsapp", "install", LIVE, "--group", GROUP)
    assert said.exit_code == 1
    assert said.output.strip() == (
        "✗ Installing an agent on WhatsApp takes a Meta app of your own:"
        f" `agent channels whatsapp setup {LIVE}` does it step by step; or run"
        ' `agent channels whatsapp app create --name "My agent"`, then'
        f" `agent channels whatsapp install {LIVE} --own-app <app-id>"
        " --support <how to reach you> --privacy https://…`."
        " A number connected before, through an app Datalayer shared,"
        " is installed again through yours."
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
    assert steps == [
        " 1  Create the Discord application",
        " 2  Copy its Application ID and its Public Key",
        " 3  Make it private",
        " 4  Make its bot token",
        " 5  Add its bot to your server",
        " 6  Copy the channel's id",
        " 7  Ship an agent through it",
        " 8  Set its Interactions Endpoint URL",
    ]
    # What `setup` says of Discord's console, in the same words.
    assert 'name it Desk (Discord may ask "Are you human?").' in said.output
    assert (
        "https://discord.com/developers/applications/<app-id>/installation , set"
        " Install Link to None and save; then open"
        " https://discord.com/developers/applications/<app-id>/bot , turn Public Bot"
        " off and save. In that order: Discord refuses the second before the first"
        ' ("Private application cannot have a default authorization link").'
    ) in said.output
    assert (
        "in Discord, turn on Developer Mode (User Settings, Advanced), then"
        " right-click the channel and choose Copy Channel ID."
    ) in said.output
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
    assert len(steps) == 7 and steps[5] == " 6  Ship an agent through it"
    assert "read -rs WHATSAPP_VERIFY_TOKEN && export WHATSAPP_VERIFY_TOKEN" in (
        said.output
    )
    assert (
        "Wait for Meta to verify the display name: the install refuses a number"
        " whose name Meta has not verified."
    ) in said.output
    assert "8 to 256 printable characters, with no space, given" in said.output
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


def test_whatsapp_install_connects_then_says_the_webhook_to_save(
    world, monkeypatch, tmp_path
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
    # The address is no longer asked before the install, and its key is no option.
    assert _run(*common, "--webhook-key", KEY).exit_code == 2
    assert world["asked"] == []
    monkeypatch.setenv(command.META_APP_SECRET_ENV, META_SECRET)
    monkeypatch.setenv(command.WHATSAPP_TOKEN_ENV, META_TOKEN)
    said = _run(*common, "--group", GROUP)
    assert said.exit_code == 0, said.output
    posted = [
        body for _, url, body in world["asked"] if url.endswith("/whatsapp/install")
    ]
    assert not [url for _, url, _ in world["asked"] if url.endswith("/webhook")]
    # No verify token of yours: one is made, kept in a file only you read, never said.
    kept = tmp_path / ".datalayer" / "whatsapp" / "999.json"
    made = json.loads(kept.read_text())["verify_token"]
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert command.WHATSAPP_VERIFY_TOKEN.match(made) and made not in said.output
    assert posted == [
        {
            "bind_code": "dlhc_bind",
            "verify_token": made,
            "app_id": "999",
            "app_secret": META_SECRET,
            "token": META_TOKEN,
            "support": "help@acme.test",
            "privacy": "https://acme.test/privacy",
        }
    ]
    assert META_SECRET not in said.output and META_TOKEN not in said.output
    lines = said.output.splitlines()
    assert lines[0] == "● Connected  Desk  999  on Acme Pharmacy"
    assert lines[1:5] == [
        f"  answers in      its 1:1 chats and the group {GROUP}",
        "  callback URL    https://whatsapp.datalayer.run/whatsapp/apps/999/events",
        "  webhook fields  messages, account_update",
        f"  verify token    kept in {kept} (only you read it; it is not printed)",
    ]
    assert [line for line in lines if line[:2].strip().isdigit()] == [
        " 1  Save its webhook",
        " 2  Subscribe its webhook fields",
        " 3  Link your Datalayer account, from your phone",
        " 4  Ask it",
    ]
    assert (
        _sent(world, "POST")[0]["provider"] == "custom"
        and _sent(world, "POST")[0]["anywhere"] == ""
    )
    assert _sent(world, "PATCH")[0] == {
        "channels": [{"id": GROUP, "state": "allow", "deployment": LIVE}]
    }
    # Run again: the token kept is the one sent. A token of yours is sent as it is.
    assert _run(*common).exit_code == 0
    monkeypatch.setenv(command.WHATSAPP_VERIFY_TOKEN_ENV, "my-own-verify-token")
    said = _run(*common)
    assert "the one you gave in WHATSAPP_VERIFY_TOKEN" in said.output
    assert "my-own-verify-token" not in said.output
    sent = [
        body["verify_token"]
        for _, url, body in world["asked"]
        if url.endswith("/whatsapp/install")
    ]
    assert sent == [made, made, "my-own-verify-token"]
    monkeypatch.setenv(command.WHATSAPP_VERIFY_TOKEN_ENV, "a b")
    assert "with no space" in _run(*common).output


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
