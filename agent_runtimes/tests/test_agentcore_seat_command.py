# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent agentcore seat|seats|unseat`: an agent on AWS AgentCore launched through Datalayer.

Datalayer (IAM's memberships and ai-agents' launch route) is a stand-in:
nothing here reaches the platform or AWS.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Dict, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import launch
from agent_runtimes.commands import agentcore

ORGANIZATION = "01M8P53TTBQCWPW690WYN6S5K1"
SEAT = {
    "uid": "dep-9",
    "name": "Seat",
    "agent_spec_id": "blank",
    "as_seat": True,
    "state": "live",
}


class Datalayer:
    """IAM's memberships and ai-agents' agents on AgentCore."""

    def __init__(self) -> None:
        self.requests: List[httpx.Request] = []
        self.refuses = ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/api/iam/v1/memberships":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "profile": {"uid": "user-ada", "handle_s": "ada"},
                    "memberships": [
                        {"type": "organization", "uid": ORGANIZATION, "handle": "acme"},
                        {
                            "type": "team",
                            "uid": "team-1",
                            "handle": "research",
                            "organization_uid": ORGANIZATION,
                        },
                    ],
                },
            )
        if self.refuses:
            return httpx.Response(409, json={"detail": self.refuses})
        if request.method == "POST":
            return httpx.Response(200, json={"success": True, "agent": SEAT})
        if request.method == "DELETE":
            return httpx.Response(200, json={"success": True})
        return httpx.Response(200, json={"success": True, "agents": [SEAT]})


@pytest.fixture
def datalayer(monkeypatch: pytest.MonkeyPatch) -> Datalayer:
    fake = Datalayer()
    urls = SimpleNamespace(
        ai_agents_url="https://ai-agents.example/", iam_url="https://iam.example"
    )

    def make_client() -> tuple[Any, str]:
        return SimpleNamespace(urls=urls), "sign-in-of-ada"

    made = httpx.Client

    def client(**settings: Any) -> httpx.Client:
        return made(transport=httpx.MockTransport(fake), **settings)

    monkeypatch.setattr(launch, "make_client", make_client)
    monkeypatch.setattr(httpx, "Client", client)
    return fake


def _run(*args: str) -> Any:
    return CliRunner().invoke(agentcore.app, list(args))


def test_a_seat_is_launched_through_datalayer_run_as_an_organization(
    datalayer: Datalayer,
) -> None:
    result = _run("seat", "blank", "--run-as", "@acme", "--name", "Seat")
    assert result.exit_code == 0, result.output
    assert "Seat" in result.output and "answers A2A" in result.output
    assert "Mention it in a session of yours" in result.output
    launched = datalayer.requests[-1]
    assert launched.method == "POST"
    assert (
        str(launched.url)
        == "https://ai-agents.example/api/ai-agents/v1/agents/agentcore/agents"
    )
    assert json.loads(launched.content) == {
        "agent_spec_id": "blank",
        "organization_uid": ORGANIZATION,
        "name": "Seat",
        "as_seat": True,
    }
    assert launched.headers["authorization"] == "Bearer sign-in-of-ada"
    # The sign-in is said nowhere.
    assert "sign-in-of-ada" not in result.output


def test_a_seat_is_printed_as_json(datalayer: Datalayer) -> None:
    result = _run("seat", "blank", "--run-as", "acme", "--json")
    assert result.exit_code == 0, result.output
    printed: Dict[str, Any] = json.loads(result.output)
    assert printed == SEAT


@pytest.mark.parametrize(
    ("run_as", "sentence"),
    [
        ("@me", "the AWS account of an organization"),
        ("@research", "the AWS account of an organization"),
        ("@nobody", "nobody"),
    ],
)
def test_a_seat_runs_as_an_organization_of_yours_and_nothing_else(
    datalayer: Datalayer, run_as: str, sentence: str
) -> None:
    result = _run("seat", "blank", "--run-as", run_as)
    assert result.exit_code == 1
    assert sentence in result.output
    assert all(request.method == "GET" for request in datalayer.requests)


def test_a_refused_launch_is_said_in_datalayers_sentence(datalayer: Datalayer) -> None:
    datalayer.refuses = "Acme is not connected to AWS."
    result = _run("seat", "blank", "--run-as", "acme")
    assert result.exit_code == 1
    assert (
        "blank was not launched on AWS AgentCore: Acme is not connected to AWS."
        in result.output
    )


def test_signed_out_nothing_is_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    def make_client() -> tuple[Any, str]:
        raise launch.NotSignedIn("No Datalayer credentials were found.")

    monkeypatch.setattr(launch, "make_client", make_client)
    result = _run("seats")
    assert result.exit_code == 1
    assert "Sign in to Datalayer" in result.output


def test_the_seats_are_listed_and_one_is_taken_down(datalayer: Datalayer) -> None:
    listed = _run("seats")
    assert listed.exit_code == 0, listed.output
    assert "Seat" in listed.output and "dep-9" in listed.output
    as_json = _run("seats", "--json")
    assert json.loads(as_json.output) == [SEAT]
    gone = _run("unseat", "dep-9")
    assert gone.exit_code == 0, gone.output
    assert "dep-9 is taken down." in gone.output
    taken_down = datalayer.requests[-1]
    assert taken_down.method == "DELETE"
    assert taken_down.url.path == "/api/ai-agents/v1/agents/agentcore/agents/dep-9"
