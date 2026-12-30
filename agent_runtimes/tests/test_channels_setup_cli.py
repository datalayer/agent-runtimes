# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""One agent on one channel, step by step: `agent channels slack|discord|whatsapp setup`.

ai-agents, Datalayer's three channel services and Slack are stubbed behind one
httpx transport: nothing is ever asked of the network. `setup` takes a person
from nothing to an agent that answers: it creates the Slack app (Discord and
Meta let no program do it: it says each thing to do in their console), asks
each id with echo and each secret without, ships the agent as `install` does,
then reads the installation. What is known and not secret is kept in a file
only its owner reads, so a second run continues where the first stopped.
"""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any, Dict, Iterator, List, Sequence

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import channels as command

runner = CliRunner()

AI = "http://ai-agents.test"
LIVE, OTHER = "01KLIVE0000000000000000000", "01KOTHER000000000000000000"
# Slack.
SLACK_APP, SLACK_CHANNEL = "A0NEWAPP001", "C0GENERAL1"
SIGNING = "a" * 32
BOT_TOKEN = "xoxb-" + "1" * 30
CONFIG_TOKEN = "xoxe.xoxp-1-" + "3" * 40
CLIENT_SECRET = "c" * 32
VERIFICATION = "v" * 24
# Discord.
DISCORD_APP, GUILD, CHANNEL = (
    "123456789012345678",
    "223456789012345678",
    "323456789012345678",
)
PUBLIC_KEY = "ab" * 32
DISCORD_TOKEN = "M" * 70
# WhatsApp.
META_APP, WABA, PHONE, GROUP = "999", "1111", "2222", "Gr0upId123456"
META_SECRET = "s" * 32
META_TOKEN = "EAAG" + "x" * 40
VERIFY = "k" * 24
SUPPORT, PRIVACY = "help@acme.test", "https://acme.test/privacy"

SECRETS = (
    SIGNING,
    BOT_TOKEN,
    CONFIG_TOKEN,
    CLIENT_SECRET,
    VERIFICATION,
    DISCORD_TOKEN,
    META_SECRET,
    META_TOKEN,
    VERIFY,
)
SECRET_ENVS = (
    command.CONFIG_TOKEN_ENV,
    command.SIGNING_SECRET_ENV,
    command.BOT_TOKEN_ENV,
    command.DISCORD_BOT_TOKEN_ENV,
    command.META_APP_SECRET_ENV,
    command.WHATSAPP_TOKEN_ENV,
    command.WHATSAPP_PIN_ENV,
    command.WHATSAPP_VERIFY_TOKEN_ENV,
)
SERVICES = {
    "slack": "https://slack.datalayer.run/slack/apps/install",
    "discord": "https://discord.datalayer.run/discord/apps/install",
    "whatsapp": "https://whatsapp.datalayer.run/whatsapp/install",
}
ENTER = ""


def _deployment(uid: str, name: str, running: bool = True) -> Dict[str, Any]:
    return {
        "uid": uid,
        "agentspec_name": name,
        "state": "live",
        "always_on": True,
        "always_on_record": {"state": "running" if running else "stopped"},
    }


@pytest.fixture()
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Dict[str, Any]]:
    """The platform and the providers, stubbed, and a person at a terminal.

    Yields
    ------
    dict
        What was asked (``asked``), the installations ai-agents lists
        (``hosts``), and what to refuse (``refuses``: a Slack method's answer,
        or a service's name for a 502).
    """
    state: Dict[str, Any] = {
        "hosts": [],
        "deployments": [_deployment(LIVE, "Desk"), _deployment(OTHER, "Ledger")],
        "asked": [],
        "refuses": {},
        "connects": "active",
    }

    def connected(kind: str, app_id: str, external: str, name: str) -> None:
        registered = state["registered"]
        rules = state.get("rules") or []
        state["hosts"].append(
            {
                "uid": "host-new",
                "kind": kind,
                "provider": "custom",
                "custom_app_id": app_id,
                "name": name,
                "state": state["connects"],
                "external_id": external,
                "deployments": registered["deployments"],
                "default_deployment": registered["deployments"][0],
                "anywhere": registered["anywhere"],
                "channels": rules,
                "paused": False,
                "missing": [],
                "bound_at": "2026-10-20T10:00:00Z",
            }
        )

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
            state["registered"] = body
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "host": {"uid": "host-new", "state": "pending"},
                    "bind_code": "dlhc_bind",
                },
            )
        if url.startswith(f"{AI}/api/ai-agents/v1/agents/hosts/") and method == "PATCH":
            state["rules"] = body.get("channels") or []
            return httpx.Response(
                200, json={"success": True, "host": {"uid": "host-new", **body}}
            )
        for kind, service in SERVICES.items():
            if url != service:
                continue
            if kind in state["refuses"]:
                return httpx.Response(502, json={"detail": state["refuses"][kind]})
            if kind == "slack":
                connected("slack", body["app_id"], f"{body['app_id']}:-:T0ACME", "Acme")
                return httpx.Response(
                    200,
                    json={
                        "connected": True,
                        "name": "Acme",
                        "request_url": f"https://slack.datalayer.run/slack/apps/{body['app_id']}/events",
                        "bot_events": ["app_mention"],
                    },
                )
            if kind == "discord":
                connected(
                    "discord",
                    body["application_id"],
                    f"{body['application_id']}:{GUILD}",
                    "Acme",
                )
                return httpx.Response(
                    200,
                    json={
                        "connected": True,
                        "name": "Acme",
                        "interactions_url": f"https://discord.datalayer.run/discord/interactions/{DISCORD_APP}",
                    },
                )
            connected("whatsapp", body["app_id"], f"{WABA}:{PHONE}", "Acme Pharmacy")
            return httpx.Response(
                200,
                json={
                    "connected": True,
                    "name": "Acme Pharmacy",
                    "callback_url": f"https://whatsapp.datalayer.run/whatsapp/apps/{META_APP}/events",
                    "fields": ["messages", "account_update"],
                },
            )
        if url.startswith("https://slack.com/api/apps.manifest."):
            method_name = url.rsplit("/", 1)[1]
            if method_name in state["refuses"]:
                return httpx.Response(200, json=state["refuses"][method_name])
            if method_name == "apps.manifest.create":
                return httpx.Response(
                    200,
                    json={
                        "ok": True,
                        "app_id": SLACK_APP,
                        "credentials": {
                            "client_id": "111.222",
                            "client_secret": CLIENT_SECRET,
                            "verification_token": VERIFICATION,
                            "signing_secret": SIGNING,
                        },
                    },
                )
            return httpx.Response(200, json={"ok": True, "app_id": SLACK_APP})
        return httpx.Response(404, json={"detail": f"unstubbed {method} {url}"})

    command.use_transport(httpx.MockTransport(handle))
    monkeypatch.setattr(command, "_datalayer", lambda: command.Datalayer(AI, "token"))
    monkeypatch.setattr(command, "_interactive", lambda: True)
    for env in (
        *SECRET_ENVS,
        command.SLACK_URL_ENV,
        command.DISCORD_URL_ENV,
        command.WHATSAPP_URL_ENV,
    ):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    yield state
    command.use_transport(None)


def _run(*args: str, answers: Sequence[str] = ()) -> Any:
    """Run a command, a person typing each answer at its question, in order."""
    return runner.invoke(
        command.app, list(args), input="".join(f"{one}\n" for one in answers)
    )


def _calls(world: Dict[str, Any], *ending: str) -> List[Any]:
    return [
        (method, url, body)
        for method, url, body in world["asked"]
        if url.endswith(ending)
    ]


def _state(home: Path, kind: str, agent: str = LIVE) -> Path:
    return home / ".datalayer" / "channels" / f"{kind}-{agent}.json"


SLACK_ANSWERS = [CONFIG_TOKEN, ENTER, BOT_TOKEN, SLACK_CHANNEL, ENTER, ENTER]
DISCORD_ANSWERS = [
    DISCORD_APP,
    PUBLIC_KEY,
    ENTER,
    DISCORD_TOKEN,
    ENTER,
    CHANNEL,
    ENTER,
]
WHATSAPP_ANSWERS = [META_APP, ENTER, META_TOKEN, META_SECRET, SUPPORT, PRIVACY, ENTER]


def _no_secret(said: Any) -> None:
    for secret in SECRETS:
        assert secret not in said.output


# --- the whole flow, per channel ------------------------------------------------------


def test_slack_from_nothing_to_an_agent_that_answers(world, tmp_path):
    said = _run("slack", "setup", LIVE, answers=SLACK_ANSWERS)
    assert said.exit_code == 0, said.output
    _no_secret(said)
    numbered = [line for line in said.output.splitlines() if line[:2].strip().isdigit()]
    assert [line.split()[0] for line in numbered[:8]] == [str(n) for n in range(1, 9)]
    assert "Continuing at step" not in said.output
    # The app is named as the agent, created once, and its pages are the app's own.
    created = _calls(world, "apps.manifest.create")
    assert len(created) == 1
    page = f"https://api.slack.com/apps/{SLACK_APP}"
    for address in (
        f"{page}/install-on-team",
        f"{page}/oauth",
        f"{page}/event-subscriptions",
        f"https://slack.datalayer.run/slack/apps/{SLACK_APP}/events",
    ):
        assert address in said.output
    assert "press Retry" in said.output
    assert "/invite @Desk" in said.output
    # One install: the signing secret the creation kept, the bot token typed.
    installs = _calls(world, "/slack/apps/install")
    assert [body for _, _, body in installs] == [
        {
            "bind_code": "dlhc_bind",
            "app_id": SLACK_APP,
            "signing_secret": SIGNING,
            "bot_token": BOT_TOKEN,
        }
    ]
    assert world["registered"]["deployments"] == [LIVE]
    assert world["registered"]["name"] == "Desk"
    assert world["rules"] == [
        {"id": SLACK_CHANNEL, "state": "allow", "deployment": LIVE}
    ]
    # It ends on the installation, read once, and on what to try.
    assert "● Acme  active" in said.output
    assert "@Desk what can you do?" in said.output
    assert "works once, for ten minutes" in said.output
    assert (
        f'agent channels slack say "Hello from Desk" --channel {SLACK_CHANNEL}'
        f" --agent {LIVE}" in said.output
    )
    # No read is made twice.
    assert len(_calls(world, "/agents/deployments")) == 1
    assert len([one for one in _calls(world, "/agents/hosts") if one[0] == "GET"]) == 1
    assert "\x1b[" not in said.output


def test_discord_from_nothing_to_an_agent_that_answers(world):
    said = _run("discord", "setup", LIVE, answers=DISCORD_ANSWERS)
    assert said.exit_code == 0, said.output
    _no_secret(said)
    numbered = [line for line in said.output.splitlines() if line[:2].strip().isdigit()]
    assert [line.split()[0] for line in numbered[:9]] == [str(n) for n in range(1, 10)]
    apps = "https://discord.com/developers/applications"
    assert f"{apps} , choose New Application and name it Desk" in said.output
    assert "Are you human?" in said.output
    # Install Link first, then Public Bot: Discord refuses the other order.
    assert said.output.index("Install Link to None") < said.output.index(
        "Public Bot off"
    )
    assert "Private application cannot have a default authorization link" in (
        said.output
    )
    assert f"client_id={DISCORD_APP}&" in said.output
    assert "Copy Channel ID" in said.output and "Developer Mode" in said.output
    assert f"{apps}/{DISCORD_APP}/information" in said.output
    assert (
        f"https://discord.datalayer.run/discord/interactions/{DISCORD_APP}"
        in said.output
    )
    installs = _calls(world, "/discord/apps/install")
    assert [body for _, _, body in installs] == [
        {
            "bind_code": "dlhc_bind",
            "application_id": DISCORD_APP,
            "public_key": PUBLIC_KEY,
            "bot_token": DISCORD_TOKEN,
        }
    ]
    assert world["rules"] == [{"id": CHANNEL, "state": "allow", "deployment": LIVE}]
    assert "● Acme  active" in said.output
    assert (
        f'agent channels discord say "Hello from Desk" --channel {CHANNEL}'
        f" --agent {LIVE}" in said.output
    )
    assert len(_calls(world, "/agents/deployments")) == 1
    assert len([one for one in _calls(world, "/agents/hosts") if one[0] == "GET"]) == 1


def test_whatsapp_installs_first_then_says_the_webhook_to_save(world, tmp_path):
    said = _run("whatsapp", "setup", LIVE, answers=WHATSAPP_ANSWERS)
    assert said.exit_code == 0, said.output
    _no_secret(said)
    numbered = [line for line in said.output.splitlines() if line[:2].strip().isdigit()]
    assert [line.split()[0] for line in numbered[:9]] == [str(n) for n in range(1, 10)]
    assert "https://developers.facebook.com/apps/creation/" in said.output
    # A number with no verified name is refused: said before the install.
    assert said.output.index("has not verified") < said.output.index(
        "Ship the agent through the app"
    )
    installs = _calls(world, "/whatsapp/install")
    assert len(installs) == 1
    body = installs[0][2]
    kept = tmp_path / ".datalayer" / "whatsapp" / f"{META_APP}.json"
    made = json.loads(kept.read_text())["verify_token"]
    assert body == {
        "bind_code": "dlhc_bind",
        "verify_token": made,
        "app_id": META_APP,
        "app_secret": META_SECRET,
        "token": META_TOKEN,
        "support": SUPPORT,
        "privacy": PRIVACY,
    }
    assert made not in said.output
    # The webhook is saved at Meta after the install, which gives its address.
    after = said.output[said.output.index("Ship the agent through the app") :]
    assert (
        f"https://whatsapp.datalayer.run/whatsapp/apps/{META_APP}/events" in after
        and str(kept) in after
        and "messages, account_update" in after
    )
    assert "● Acme Pharmacy  active" in said.output
    assert "write link to Acme Pharmacy" in said.output
    assert (
        f'agent channels whatsapp say "Hello from Desk" --to <your WhatsApp id> --agent {LIVE}'
        in said.output
    )
    # The group is never asked: any group of the number, unless --group names one.
    assert world["registered"]["anywhere"] == LIVE and "rules" not in world


# --- secrets, ids, flags ----------------------------------------------------------------


def test_secrets_of_the_environment_are_not_asked(world, monkeypatch):
    monkeypatch.setenv(command.CONFIG_TOKEN_ENV, CONFIG_TOKEN)
    monkeypatch.setenv(command.BOT_TOKEN_ENV, BOT_TOKEN)
    said = _run("slack", "setup", LIVE, answers=[ENTER, SLACK_CHANNEL, ENTER, ENTER])
    assert said.exit_code == 0, said.output
    _no_secret(said)
    assert "read from SLACK_CONFIG_TOKEN" in said.output
    assert "read from SLACK_BOT_TOKEN" in said.output
    assert _calls(world, "/slack/apps/install")[0][2]["bot_token"] == BOT_TOKEN
    monkeypatch.setenv(command.DISCORD_BOT_TOKEN_ENV, DISCORD_TOKEN)
    answers = [one for one in DISCORD_ANSWERS if one != DISCORD_TOKEN]
    said = _run("discord", "setup", LIVE, answers=answers)
    assert said.exit_code == 0, said.output
    assert _calls(world, "/discord/apps/install")[0][2]["bot_token"] == DISCORD_TOKEN
    # A secret of the environment with the wrong shape is refused, not asked.
    monkeypatch.setenv(command.DISCORD_BOT_TOKEN_ENV, "short")
    world["asked"].clear()
    said = _run("discord", "setup", OTHER, answers=DISCORD_ANSWERS)
    assert said.exit_code == 1
    assert said.output.strip() == "✗ DISCORD_BOT_TOKEN is not a Discord bot token."
    assert world["asked"] == []


def test_a_wrong_shape_is_asked_again_and_nothing_is_called(world):
    answers = [
        "nope",
        DISCORD_APP,
        "not-a-key",
        PUBLIC_KEY,
        ENTER,
        "short",
        DISCORD_TOKEN,
        ENTER,
        "#general",
    ]
    said = _run("discord", "setup", LIVE, answers=answers)
    # The answers ran out at the channel's id: stopped as Ctrl-C stops it.
    assert said.exit_code == 130, said.output
    assert "'nope' is not your Discord application's id (digits)." in said.output
    assert "Public Key (64 hex characters" in said.output
    assert "That is not a Discord bot token" in said.output
    assert "'#general' is not a Discord channel's id" in said.output
    _no_secret(said)
    # The one read of the agent's name, before anything is asked; nothing else.
    assert [(method, url.rsplit("/", 1)[1]) for method, url, _ in world["asked"]] == [
        ("GET", "deployments")
    ]


def test_flags_answer_their_question(world):
    said = _run(
        "discord",
        "setup",
        LIVE,
        "--name",
        "Front Desk",
        "--own-app",
        DISCORD_APP,
        "--channel",
        CHANNEL,
        answers=[PUBLIC_KEY, ENTER, DISCORD_TOKEN, ENTER, ENTER],
    )
    assert said.exit_code == 0, said.output
    assert "New Application" not in said.output
    assert "@Front Desk" in said.output
    assert world["rules"] == [{"id": CHANNEL, "state": "allow", "deployment": LIVE}]
    # A flag of the wrong shape is refused before anything is asked or called.
    world["asked"].clear()
    for flags, why in (
        (("--own-app", "nope"), "is your Discord application's id"),
        (("--channel", "general"), "a Discord channel's id"),
    ):
        said = _run("discord", "setup", OTHER, *flags)
        assert said.exit_code == 1 and why in said.output
    said = _run("slack", "setup", "../../etc/passwd")
    assert said.exit_code == 1 and "deployment uid" in said.output
    said = _run("slack", "setup", "nope")
    assert said.exit_code == 1 and "not one of your deployments" in said.output
    assert [url.rsplit("/", 1)[1] for _, url, _ in world["asked"]] == ["deployments"]
    # A flag that contradicts what the setup was begun with is refused.
    said = _run("discord", "setup", LIVE, "--own-app", "923456789012345678")
    assert said.exit_code == 1
    assert f"was begun with {DISCORD_APP}" in said.output and "--restart" in said.output


def test_whatsapp_flags_and_group(world):
    said = _run(
        "whatsapp",
        "setup",
        LIVE,
        "--own-app",
        META_APP,
        "--group",
        GROUP,
        "--support",
        SUPPORT,
        "--privacy",
        PRIVACY,
        "--phone-number-id",
        PHONE,
        answers=[ENTER, META_TOKEN, META_SECRET, ENTER],
    )
    assert said.exit_code == 0, said.output
    body = _calls(world, "/whatsapp/install")[0][2]
    assert body["phone_number_id"] == PHONE and body["support"] == SUPPORT
    assert world["rules"] == [{"id": GROUP, "state": "allow", "deployment": LIVE}]
    assert f"--group {GROUP}" in said.output
    said = _run("whatsapp", "setup", OTHER, "--privacy", "acme.test")
    assert said.exit_code == 1 and "https://" in said.output


# --- continuing, starting over, what is kept ------------------------------------------------


def test_a_second_run_continues_where_the_first_stopped(world, tmp_path):
    # Stopped at the bot token (the answers run out as Ctrl-C would).
    said = _run("slack", "setup", LIVE, answers=SLACK_ANSWERS[:2])
    assert said.exit_code == 130, said.output
    assert (
        f"Stopped at step 3: `agent channels slack setup {LIVE}` continues at step 3."
        in said.output
    )
    kept = json.loads(_state(tmp_path, "slack").read_text())
    assert kept["app_id"] == SLACK_APP and kept["name"] == "Desk"
    assert kept["done"] == ["app", "workspace"]
    world["asked"].clear()
    said = _run("slack", "setup", LIVE, answers=SLACK_ANSWERS[2:])
    assert said.exit_code == 0, said.output
    assert "Continuing at step 3" in said.output
    assert "Create the Slack app" not in said.output
    # Nothing done is done again: no app created, the agent's name not read again.
    assert _calls(world, "apps.manifest.create") == []
    assert _calls(world, "/agents/deployments") == []
    assert len(_calls(world, "/slack/apps/install")) == 1
    # Done, a run more reads the installation again and says what to try.
    world["asked"].clear()
    said = _run("slack", "setup", LIVE)
    assert said.exit_code == 0, said.output
    assert "Continuing at step 8" in said.output and "● Acme  active" in said.output
    assert [(method, url.rsplit("/", 1)[1]) for method, url, _ in world["asked"]] == [
        ("GET", "hosts")
    ]


def test_a_secret_is_asked_again_by_the_run_that_installs(world, tmp_path):
    # Stopped at the channel's id: the bot token was given, and is kept nowhere.
    said = _run("discord", "setup", LIVE, answers=DISCORD_ANSWERS[:5])
    assert said.exit_code == 130, said.output
    assert "Stopped at step 6" in said.output and "continues at step 4." in said.output
    assert DISCORD_TOKEN not in _state(tmp_path, "discord").read_text()
    said = _run("discord", "setup", LIVE, answers=[DISCORD_TOKEN, CHANNEL, ENTER])
    assert said.exit_code == 0, said.output
    assert "Continuing at step 4" in said.output
    assert "Add its bot to your server" not in said.output
    assert _calls(world, "/discord/apps/install")[0][2]["bot_token"] == DISCORD_TOKEN


def test_restart_forgets_what_was_kept(world, tmp_path):
    said = _run("discord", "setup", LIVE, answers=DISCORD_ANSWERS[:3])
    assert said.exit_code == 130
    assert json.loads(_state(tmp_path, "discord").read_text())["app_id"] == DISCORD_APP
    said = _run("discord", "setup", LIVE, "--restart", answers=[])
    assert said.exit_code == 130
    assert "Continuing at step" not in said.output and "New Application" in said.output
    assert "app_id" not in json.loads(_state(tmp_path, "discord").read_text())


@pytest.mark.parametrize(
    "kind,answers",
    [
        ("slack", SLACK_ANSWERS),
        ("discord", DISCORD_ANSWERS),
        ("whatsapp", WHATSAPP_ANSWERS),
    ],
)
def test_the_kept_file_holds_no_secret_and_only_its_owner_reads_it(
    world, tmp_path, monkeypatch, kind, answers
):
    monkeypatch.setenv(command.WHATSAPP_VERIFY_TOKEN_ENV, VERIFY)
    monkeypatch.setenv(command.WHATSAPP_PIN_ENV, "654321")
    said = _run(kind, "setup", LIVE, answers=answers)
    assert said.exit_code == 0, said.output
    path = _state(tmp_path, kind)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    text = path.read_text()
    for secret in (*SECRETS, "654321", "dlhc_bind"):
        assert secret not in text
    kept = json.loads(text)
    assert set(kept) <= set(command.SETUP_KEPT)
    assert not any("secret" in key or "token" in key for key in kept)
    assert kept["channel"] == kind and kept["agent"] == LIVE
    assert kept["agent_name"] == "Desk" and kept["name"] == "Desk"


# --- not a terminal, Ctrl-C, failures -----------------------------------------------------------


@pytest.mark.parametrize(
    "kind,count,read",
    [
        ("slack", 8, "/invite @<app name>"),
        ("discord", 9, "client_id=<app-id>&"),
        ("whatsapp", 9, "https://developers.facebook.com/apps/creation/"),
    ],
)
def test_not_a_terminal_refuses_and_prints_the_steps(
    world, monkeypatch, tmp_path, kind, count, read
):
    monkeypatch.setattr(command, "_interactive", lambda: False)
    said = _run(kind, "setup", LIVE, answers=["never read"])
    assert said.exit_code == 2, said.output
    lines = said.output.splitlines()
    assert lines[0] == (
        f"✗ `agent channels {kind} setup` asks its questions in a terminal:"
        " run it in one. Its steps:"
    )
    numbered = [line for line in lines if line[:2].strip().isdigit()]
    assert [line.split()[0] for line in numbered] == [
        str(n) for n in range(1, count + 1)
    ]
    assert read in said.output
    assert f"agent channels {kind} install {LIVE} --own-app <app-id>" in said.output
    # Nothing is asked of anybody, and nothing is kept.
    assert world["asked"] == [] and not _state(tmp_path, kind).exists()
    assert "\x1b[" not in said.output


def test_a_provider_s_refusal_is_one_sentence_and_keeps_what_is_known(world, tmp_path):
    world["refuses"]["apps.manifest.create"] = {"ok": False, "error": "invalid_name"}
    said = _run("slack", "setup", LIVE, answers=SLACK_ANSWERS)
    assert said.exit_code == 1
    refusal = [line for line in said.output.splitlines() if line.startswith("✗")]
    assert refusal == [
        "✗ Slack refused apps.manifest.create: invalid_name:"
        f" run `agent channels slack setup {LIVE}` again, it continues at step 1."
    ]
    _no_secret(said)
    kept = json.loads(_state(tmp_path, "slack").read_text())
    assert kept["done"] == [] and kept["name"] == "Desk"
    # Slack answers again: the next run continues, and creates the app once.
    del world["refuses"]["apps.manifest.create"]
    world["asked"].clear()
    said = _run("slack", "setup", LIVE, answers=SLACK_ANSWERS)
    assert said.exit_code == 0, said.output
    assert len(_calls(world, "apps.manifest.create")) == 1


def test_an_app_created_without_its_events_is_kept_not_created_again(world, tmp_path):
    world["refuses"]["apps.manifest.update"] = {"ok": False, "error": "internal_error"}
    said = _run("slack", "setup", LIVE, answers=SLACK_ANSWERS)
    assert said.exit_code == 1
    assert f"The app {SLACK_APP} was created" in said.output
    assert "it continues at step 2" in said.output
    kept = json.loads(_state(tmp_path, "slack").read_text())
    assert kept["app_id"] == SLACK_APP and kept["done"] == ["app"]


def test_a_service_s_refusal_keeps_the_steps_done(world, tmp_path):
    world["refuses"]["discord"] = "The bot is in no server."
    said = _run("discord", "setup", LIVE, answers=DISCORD_ANSWERS)
    assert said.exit_code == 1
    refusal = [line for line in said.output.splitlines() if line.startswith("✗")]
    assert refusal == [
        "✗ The bot is in no server:"
        f" run `agent channels discord setup {LIVE}` again, it continues at step 4."
    ]
    kept = json.loads(_state(tmp_path, "discord").read_text())
    assert kept["done"] == ["app", "public-key", "private", "server", "place"]
    assert kept["place"] == CHANNEL and kept["public_key"] == PUBLIC_KEY
    # The next run asks the token alone (it is kept nowhere), then installs.
    del world["refuses"]["discord"]
    said = _run("discord", "setup", LIVE, answers=[DISCORD_TOKEN, ENTER])
    assert said.exit_code == 0, said.output
    assert "Continuing at step 4" in said.output


def test_an_installation_that_is_not_active_is_said(world):
    world["connects"] = "pending"
    said = _run("discord", "setup", LIVE, answers=DISCORD_ANSWERS)
    assert said.exit_code == 1
    assert f"The installation of your app {DISCORD_APP} is pending, not active" in (
        said.output
    )
    assert "it continues at step 9" in said.output


def test_a_blank_answer_is_asked_again_and_never_kept(world, tmp_path):
    # A channel's id of spaces would put the agent in every channel.
    answers = DISCORD_ANSWERS[:5] + ["   ", CHANNEL, ENTER]
    said = _run("discord", "setup", LIVE, answers=answers)
    assert said.exit_code == 0, said.output
    assert "The channel's id is needed: nothing was typed." in said.output
    assert world["rules"] == [{"id": CHANNEL, "state": "allow", "deployment": LIVE}]
    # A way to reach a human of spaces is no way.
    answers = WHATSAPP_ANSWERS[:4] + ["  ", SUPPORT] + WHATSAPP_ANSWERS[5:]
    said = _run("whatsapp", "setup", LIVE, answers=answers)
    assert said.exit_code == 0, said.output
    assert "A way to reach a human of yours is needed" in said.output
    assert json.loads(_state(tmp_path, "whatsapp").read_text())["support"] == SUPPORT


def test_what_is_kept_is_replaced_whole_never_cut(world, tmp_path, monkeypatch):
    said = _run("discord", "setup", LIVE, answers=DISCORD_ANSWERS[:3])
    assert said.exit_code == 130
    path = _state(tmp_path, "discord")
    before = path.read_text()

    def stopped(*_: Any, **__: Any) -> str:
        raise KeyboardInterrupt

    # Stopped while the record is written: the file is what it was, with no leftover.
    monkeypatch.setattr(command.json, "dumps", stopped)
    with pytest.raises(KeyboardInterrupt):
        command._keep(path, {"done": []})
    monkeypatch.undo()
    assert path.read_text() == before
    assert [one.name for one in path.parent.iterdir()] == [path.name]


def test_a_setup_done_whose_agent_no_longer_answers_is_said(world):
    said = _run("discord", "setup", LIVE, answers=DISCORD_ANSWERS)
    assert said.exit_code == 0, said.output
    host = world["hosts"][0]
    # The channel was given to another agent since.
    host["channels"] = [{"id": CHANNEL, "state": "allow", "deployment": OTHER}]
    said = _run("discord", "setup", LIVE)
    assert said.exit_code == 1
    assert f"The agent no longer answers in {CHANNEL}" in said.output
    # The deployment is one the installation can no longer run.
    host["channels"] = [{"id": CHANNEL, "state": "allow", "deployment": LIVE}]
    host["missing"] = [LIVE]
    said = _run("discord", "setup", LIVE)
    assert said.exit_code == 1
    assert f"The deployment {LIVE} is no longer one the installation can run" in (
        said.output
    )


def test_restart_after_setup_created_the_slack_app_keeps_what_is_known(world, tmp_path):
    said = _run("slack", "setup", LIVE, answers=SLACK_ANSWERS[:2])
    assert said.exit_code == 130
    before = _state(tmp_path, "slack").read_text()
    said = _run("slack", "setup", LIVE, "--restart")
    assert said.exit_code == 1
    assert f"This setup created the Slack app {SLACK_APP} already" in said.output
    assert f"agent channels slack app delete {SLACK_APP}" in said.output
    assert _state(tmp_path, "slack").read_text() == before
    # The same command without it continues.
    said = _run("slack", "setup", LIVE, answers=SLACK_ANSWERS[2:])
    assert said.exit_code == 0, said.output


def test_restart_passes_over_a_file_that_cannot_be_read(world, tmp_path):
    path = _state(tmp_path, "discord")
    path.parent.mkdir(parents=True)
    path.write_text("{")
    said = _run("discord", "setup", LIVE)
    assert said.exit_code == 1 and "--restart` starts over" in said.output
    said = _run("discord", "setup", LIVE, "--restart", answers=[])
    assert said.exit_code == 130 and "New Application" in said.output


# --- the very install -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,shipped,flags,answers,envs",
    [
        (
            "slack",
            "_slack_shipped",
            ("--own-app", SLACK_APP, "--channel", SLACK_CHANNEL),
            [ENTER, ENTER, ENTER],
            {
                command.SIGNING_SECRET_ENV: SIGNING,
                command.BOT_TOKEN_ENV: BOT_TOKEN,
            },
        ),
        (
            "discord",
            "_discord_shipped",
            ("--own-app", DISCORD_APP, "--channel", CHANNEL),
            [PUBLIC_KEY, ENTER, ENTER, ENTER],
            {command.DISCORD_BOT_TOKEN_ENV: DISCORD_TOKEN},
        ),
        (
            "whatsapp",
            "_whatsapp_shipped",
            ("--own-app", META_APP, "--support", SUPPORT, "--privacy", PRIVACY),
            [ENTER, ENTER],
            {
                command.META_APP_SECRET_ENV: META_SECRET,
                command.WHATSAPP_TOKEN_ENV: META_TOKEN,
                command.WHATSAPP_VERIFY_TOKEN_ENV: VERIFY,
            },
        ),
    ],
)
def test_setup_installs_once_with_what_install_is_given(
    world, monkeypatch, kind, shipped, flags, answers, envs
):
    for env, value in envs.items():
        monkeypatch.setenv(env, value)
    real = getattr(command, shipped)
    given: List[Any] = []

    def spied(datalayer: Any, *args: Any, **named: Any) -> Any:
        given.append((args, named))
        return real(datalayer, *args, **named)

    monkeypatch.setattr(command, shipped, spied)
    public = ("--public-key", PUBLIC_KEY) if kind == "discord" else ()
    said = _run(kind, "install", LIVE, *flags, *public)
    assert said.exit_code == 0, said.output
    plain = [
        (method, url, body) for method, url, body in world["asked"] if method != "GET"
    ]
    world["asked"].clear()
    world["hosts"].clear()
    said = _run(kind, "setup", LIVE, *flags, answers=answers)
    assert said.exit_code == 0, said.output
    # Called once by each, with the very same arguments; the same requests leave.
    assert len(given) == 2 and given[0] == given[1]
    assert [one for one in world["asked"] if one[0] != "GET"] == plain


def test_install_and_app_create_name_setup(world):
    said = _run("slack", "install", LIVE, "--channel", SLACK_CHANNEL)
    assert said.exit_code == 1
    assert f"`agent channels slack setup {LIVE}` does it step by step" in said.output
    assert world["asked"] == []
    for kind in ("discord", "whatsapp"):
        said = _run(kind, "app", "create", "--name", "Desk")
        assert said.exit_code == 0
        assert f"agent channels {kind} setup <deployment-uid>" in said.output
    said = _run("slack", "ls")
    assert "agent channels slack setup <deployment-uid>" in said.output


def _words(output: str) -> str:
    """An output's words, whatever the width its help was drawn at."""
    return " ".join(output.replace("│", " ").split())


def _plain(*args: str) -> str:
    """A help as it is drawn with no style: a terminal of CI's styles each word."""
    return runner.invoke(
        command.app, list(args), env={"NO_COLOR": "1", "TERM": "dumb"}
    ).output


def test_setup_is_listed_first_and_says_what_own_app_spares(world):
    for kind, spared in (
        ("slack", "A Slack app that exists already (its id): none is created."),
        (
            "discord",
            "A Discord application that exists already (its id): its id is not asked.",
        ),
        ("whatsapp", "A Meta app that exists already (its id): its id is not asked."),
    ):
        listed = _plain(kind, "--help")
        names = [
            line.replace("│", " ").split()[0]
            for line in listed.split("Commands", 1)[1].splitlines()[1:]
            if line.replace("│", " ").split()
        ]
        assert names[0] == "setup", listed
        assert {"ls", "install", "app"} <= set(names)
        assert spared in _words(_plain(kind, "setup", "--help"))
    assert world["asked"] == []


def test_app_create_and_install_say_what_setup_says(world):
    # One sentence for each lesson of a console, said by `setup` and by hand alike.
    said = _run("discord", "setup", LIVE, answers=DISCORD_ANSWERS).output
    by_hand = _run("discord", "app", "create", "--name", "Desk").output
    for lesson in (
        'name it Desk (Discord may ask "Are you human?").',
        '("Private application cannot have a default authorization link").',
        command.DISCORD_CHANNEL_ID_SAID,
    ):
        assert lesson in said and lesson in by_hand
    by_hand = _run("whatsapp", "app", "create", "--name", "Desk").output
    assert command.WHATSAPP_NUMBER_SAID.partition(": ")[2] in by_hand
    assert f"{command.VERIFY_TOKEN_SHAPE}, given" in by_hand
