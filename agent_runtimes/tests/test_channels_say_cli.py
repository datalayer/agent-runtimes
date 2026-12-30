# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Post as the agent from a terminal: `agent channels slack|discord|whatsapp say …`.

ai-agents is one httpx transport. `say` posts AS THE AGENT, by its owner's
hand (`POST …/agents/hosts/{host}/posts`): one read of the installations,
one post. It names the installation as its sibling commands do, implies the
agent when the installation has one, and says ai-agents' refusal in a sentence.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import channels as command

runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})

AI = "http://ai-agents.test"
HOSTS = f"{AI}/api/ai-agents/v1/agents/hosts"
LIVE, OTHER = "01KLIVE0000000000000000000", "01KOTHER000000000000000000"
SLACK_CHANNEL, DISCORD_CHANNEL, GROUP = (
    "C0123456789",
    "323456789012345678",
    "Gr0upId123456",
)


def _host(
    uid: str, kind: str, name: str, external_id: str, **over: Any
) -> Dict[str, Any]:
    return {
        "uid": uid,
        "kind": kind,
        "provider": "datalayer",
        "name": name,
        "state": "active",
        "external_id": external_id,
        "deployments": [LIVE],
        "anywhere": LIVE,
        "channels": [],
        "paused": False,
        "missing": [],
        **over,
    }


@pytest.fixture()
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    state: Dict[str, Any] = {
        "hosts": [
            _host("host-slack", "slack", "Acme", "A0APP:E0:T0ACME"),
            _host(
                "host-guild", "discord", "Acme", "123456789012345678:223456789012345678"
            ),
            _host("host-number", "whatsapp", "Acme Pharmacy", "1111:2222"),
        ],
        "asked": [],
        "refuse": None,
    }

    def handle(request: httpx.Request) -> httpx.Response:
        url, method = str(request.url), request.method
        body = json.loads(request.content) if request.content else {}
        state["asked"].append((method, url, body, dict(request.headers)))
        if url == HOSTS and method == "GET":
            return httpx.Response(200, json={"success": True, "hosts": state["hosts"]})
        if url.startswith(f"{HOSTS}/") and url.endswith("/posts") and method == "POST":
            if state["refuse"] is not None:
                return state["refuse"]
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "post": {
                        "uid": "01KPOST",
                        "kind": "slack",
                        "host_uid": url.split("/")[-2],
                        "place": {
                            "kind": body["place_kind"],
                            "id": body["place_id"],
                            "name": "",
                        },
                        "id": "1700000000.000100",
                        "agent": "Desk",
                        "at": "2030-01-01T00:00:00Z",
                        "duplicate": False,
                    },
                },
            )
        return httpx.Response(404, json={"detail": f"unstubbed {method} {url}"})

    command.use_transport(httpx.MockTransport(handle))
    monkeypatch.setattr(command, "_datalayer", lambda: command.Datalayer(AI, "token"))
    yield state
    command.use_transport(None)


def _run(*args: str) -> Any:
    return runner.invoke(command.app, list(args))


def _posts(world: Dict[str, Any]) -> List[Any]:
    return [(url, body) for method, url, body, _ in world["asked"] if method == "POST"]


def test_say_posts_as_the_agent_in_a_slack_channel_and_says_so(world):
    said = _run(
        "slack",
        "say",
        "The close is done.",
        "--channel",
        SLACK_CHANNEL,
        "--agent",
        LIVE,
    )
    assert said.exit_code == 0, said.output
    assert said.output.strip() == (
        f"Posted as Desk (the agent, not you) in channel {SLACK_CHANNEL} of Acme: "
        "message 1700000000.000100."
    )
    assert _posts(world) == [
        (
            f"{HOSTS}/host-slack/posts",
            {
                "deployment_uid": LIVE,
                "place_id": SLACK_CHANNEL,
                "place_kind": "channel",
                "text": "The close is done.",
                "mass_mentions": False,
                "key": _posts(world)[0][1]["key"],
            },
        )
    ]
    # One read of the installations and one post, with the person's token.
    assert [method for method, *_ in world["asked"]] == ["GET", "POST"]
    assert world["asked"][1][3]["authorization"] == "Bearer token"


def test_the_help_says_it_posts_as_the_agent_and_post_asks_as_you(world):
    said = _run("discord", "say", "--help")
    assert "AS THE AGENT, not as you" in said.output
    assert "--channel" in said.output and "--server" in said.output
    assert "--to" not in said.output
    assert "--group" in _run("whatsapp", "say", "--help").output
    assert "--to" in _run("whatsapp", "say", "--help").output
    listed = _run("slack", "--help").output
    assert "Post a message as the agent (not as you)" in listed


def test_the_agent_is_implied_by_an_installation_of_one_and_named_among_several(world):
    said = _run("discord", "say", "Hello", "-c", DISCORD_CHANNEL, "--json")
    assert said.exit_code == 0, said.output
    assert json.loads(said.output)["post"]["id"] == "1700000000.000100"
    assert _posts(world)[0][1]["deployment_uid"] == LIVE
    world["hosts"][1]["deployments"] = [LIVE, OTHER]
    said = _run("discord", "say", "Hello", "-c", DISCORD_CHANNEL)
    assert said.exit_code == 1
    assert "has 2 agents: say which one speaks with --agent" in said.output
    said = _run(
        "discord", "say", "Hello", "-c", DISCORD_CHANNEL, "-a", OTHER, "-s", "Acme"
    )
    assert said.exit_code == 0, said.output
    assert _posts(world)[-1][1]["deployment_uid"] == OTHER


def test_whatsapp_says_in_a_group_or_to_a_person_and_everyone_only_when_asked(world):
    said = _run("whatsapp", "say", "Ready.", "--group", GROUP)
    assert said.exit_code == 0, said.output
    assert f"in group {GROUP} of Acme Pharmacy" in said.output
    said = _run("whatsapp", "say", "Ready.", "--to", "32470000000", "--notify-everyone")
    assert said.exit_code == 0, said.output
    assert "in the chat of 32470000000 of Acme Pharmacy" in said.output
    group, person = (body for _, body in _posts(world))
    assert (group["place_kind"], group["mass_mentions"]) == ("channel", False)
    assert (person["place_id"], person["place_kind"], person["mass_mentions"]) == (
        "32470000000",
        "direct",
        True,
    )


def test_what_cannot_be_said_is_refused_before_anything_is_posted(world):
    for args, why in (
        (("slack", "say", "Hi"), "Say --channel ID."),
        (
            ("slack", "say", "Hi", "--channel", "general"),
            "--channel is a Slack channel's id",
        ),
        (
            ("slack", "say", "Hi", "--channel", SLACK_CHANNEL, "--to", "324"),
            "on WhatsApp only",
        ),
        (("whatsapp", "say", "Hi"), "Say --group ID or --to PERSON."),
        (
            ("whatsapp", "say", "Hi", "--group", GROUP, "--to", "324"),
            "Say --group ID or --to PERSON.",
        ),
        (("whatsapp", "say", "Hi", "--to", "ann"), "--to is the person's WhatsApp id"),
        (("slack", "say", " ", "--channel", SLACK_CHANNEL), "There is nothing to say."),
        (
            ("slack", "say", "Hi", "--channel", SLACK_CHANNEL, "--agent", OTHER),
            f"{OTHER} is not installed in Acme",
        ),
        (
            ("slack", "say", "Hi", "--channel", SLACK_CHANNEL, "--workspace", "Nope"),
            "No Slack installation of yours is named 'Nope'",
        ),
    ):
        said = _run(*args)
        assert said.exit_code == 1, args
        assert why in said.output, said.output
    assert _posts(world) == []


def test_a_refusal_of_datalayer_is_its_sentence_with_the_seconds_to_wait(world):
    world["refuse"] = httpx.Response(
        409, json={"detail": "The bot is not in that channel: invite it first."}
    )
    said = _run("slack", "say", "Hi", "--channel", SLACK_CHANNEL)
    assert said.exit_code == 1
    assert "✗ The bot is not in that channel: invite it first." in said.output
    world["refuse"] = httpx.Response(
        429,
        json={"detail": "This agent posted 60 times this hour."},
        headers={"Retry-After": "90"},
    )
    said = _run("slack", "say", "Hi", "--channel", SLACK_CHANNEL)
    assert (
        "This agent posted 60 times this hour: try again in 90 seconds." in said.output
    )
    # Posted once each: the command does not try again.
    assert len(_posts(world)) == 2


def test_each_run_posts_under_a_key_of_its_own_and_a_key_given_posts_once(world):
    for _ in range(2):
        assert _run("slack", "say", "Hi", "--channel", SLACK_CHANNEL).exit_code == 0
    first, second = (body["key"] for _, body in _posts(world))
    assert command.POST_KEY.match(first) and command.POST_KEY.match(second)
    assert first != second
    # A script that may run twice says its own: sent as given, both times.
    for _ in range(2):
        said = _run(
            "slack", "say", "Hi", "--channel", SLACK_CHANNEL, "--key", "close-2030-01"
        )
        assert said.exit_code == 0, said.output
    assert [body["key"] for _, body in _posts(world)[2:]] == ["close-2030-01"] * 2
    said = _run("slack", "say", "Hi", "--channel", SLACK_CHANNEL, "--key", "short")
    assert said.exit_code == 1
    assert "--key is 8 to 128 letters, digits, - or _" in said.output
    assert len(_posts(world)) == 4


def test_a_post_that_got_no_answer_says_the_key_to_run_it_again_with(world):
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"success": True, "hosts": world["hosts"]})
        world["asked"].append(("POST", str(request.url), json.loads(request.content)))
        raise httpx.ReadTimeout("no answer", request=request)

    command.use_transport(httpx.MockTransport(handle))
    said = _run("slack", "say", "Hi", "--channel", SLACK_CHANNEL)
    assert said.exit_code == 1
    key = world["asked"][-1][2]["key"]
    assert (
        f"It may or may not have been posted: run it again with --key {key}, "
        "which posts it once." in " ".join(said.output.split())
    )
