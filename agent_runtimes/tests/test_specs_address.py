# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent specs address <slug>`: whether an address is free, as ai-agents says it.

Read only (`GET /api/ai-agents/v1/agents/deployments/slugs/{slug}`): one
sentence, exit 0 when free and 1 when not, so a script (a roll's check) can
use it.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agents.deployments import Deployments, DeployRefused

PREFIX = "/api/ai-agents/v1/agents/deployments/slugs/"

ANSWERS: dict[str, dict[str, Any]] = {
    "protocols": {
        "success": True,
        "available": False,
        "taken": True,
        "problem": "“protocols” is the address of a page of the Apps: choose another.",
    },
    "Desk Two": {
        "success": True,
        "available": False,
        "taken": False,
        "problem": "An address is lower-case letters, digits and hyphens, at most 63.",
    },
}


def _handle(request: httpx.Request) -> httpx.Response:
    assert request.method == "GET"
    assert request.headers["Authorization"] == "Bearer t"
    path = request.url.path
    if not path.startswith(PREFIX):
        return httpx.Response(404, json={"detail": "Not Found"})
    slug = httpx.URL(request.url).path.removeprefix(PREFIX)
    if slug == "down":
        return httpx.Response(503, json={"detail": "Solr did not answer."})
    return httpx.Response(
        200,
        json=ANSWERS.get(
            slug, {"success": True, "available": True, "taken": False, "problem": ""}
        ),
    )


def _deployments() -> Deployments:
    client = httpx.Client(
        transport=httpx.MockTransport(_handle),
        headers={"Authorization": "Bearer t"},
    )
    return Deployments("http://spacer", "t", client=client, ai_agents_url="http://ai")


def test_an_address_is_asked_of_ai_agents_and_said_as_it_answers():
    deployments = _deployments()
    assert deployments.address("protocols") == {
        "slug": "protocols",
        "available": False,
        "taken": True,
        "problem": "“protocols” is the address of a page of the Apps: choose another.",
    }
    assert deployments.address("desk-01")["available"] is True
    malformed = deployments.address("Desk Two")
    assert (malformed["available"], malformed["taken"]) == (False, False)
    with pytest.raises(DeployRefused, match="could not be read: Solr did not answer"):
        deployments.address("down")


@pytest.fixture
def cli(monkeypatch):
    from agent_runtimes.agent import launch
    from agent_runtimes.commands.agentspecs import app

    client = SimpleNamespace(
        urls=SimpleNamespace(spacer_url="http://spacer", ai_agents_url="http://ai")
    )
    monkeypatch.setattr(launch, "make_client", lambda: (client, "t"))
    real = httpx.Client

    def mocked(**kwargs: Any) -> httpx.Client:
        return real(transport=httpx.MockTransport(_handle), **kwargs)

    monkeypatch.setattr(httpx, "Client", mocked)

    def run(*args: str):
        return CliRunner().invoke(app, ["address", *args])

    return run


def test_a_free_address_says_so_and_exits_0(cli):
    result = cli("desk-01")
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "“desk-01” is free."


def test_a_taken_address_says_the_servers_sentence_and_exits_1(cli):
    result = cli("protocols")
    assert result.exit_code == 1
    assert (
        result.output.strip()
        == "“protocols” is the address of a page of the Apps: choose another."
    )


def test_json_prints_the_answer_whole(cli):
    result = cli("protocols", "--json")
    assert result.exit_code == 1
    assert json.loads(result.output)["taken"] is True
    free = cli("desk-01", "--json")
    assert free.exit_code == 0
    assert json.loads(free.output) == {
        "slug": "desk-01",
        "available": True,
        "taken": False,
        "problem": "",
    }


def test_ai_agents_not_answering_is_refused_and_exits_1(cli):
    result = cli("down")
    assert result.exit_code == 1
    assert "Solr did not answer." in result.output


def test_signed_out_is_said_and_exits_1(monkeypatch):
    from agent_runtimes.agent import launch
    from agent_runtimes.agent.launch import NotSignedIn
    from agent_runtimes.commands.agentspecs import app

    def signed_out():
        raise NotSignedIn("No Datalayer credentials were found.")

    monkeypatch.setattr(launch, "make_client", signed_out)
    result = CliRunner().invoke(app, ["address", "desk-01"])
    assert result.exit_code == 1
    assert "datalayer sign in" in result.output


def test_ai_agents_not_answering_under_json_is_the_answer_with_its_sentence(cli):
    result = cli("down", "--json")
    assert result.exit_code == 1
    said = json.loads(result.output)
    assert (said["slug"], said["available"], said["taken"]) == ("down", False, False)
    assert said["problem"] == (
        "Whether the address is free could not be read: Solr did not answer."
    )


def test_signed_out_under_json_is_the_answer_with_the_sign_in(monkeypatch):
    from agent_runtimes.agent import launch
    from agent_runtimes.agent.launch import NotSignedIn
    from agent_runtimes.commands.agentspecs import app

    def signed_out():
        raise NotSignedIn("No Datalayer credentials were found.")

    monkeypatch.setattr(launch, "make_client", signed_out)
    result = CliRunner().invoke(app, ["address", "desk-01", "--json"])
    assert result.exit_code == 1
    assert json.loads(result.output) == {
        "slug": "desk-01",
        "available": False,
        "taken": False,
        "problem": "No Datalayer credentials were found. Sign in with `datalayer sign in`.",
    }
