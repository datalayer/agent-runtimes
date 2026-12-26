# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The client's Agents (`/api/runtimes/v1/agents`) and `agent ls`.

`AgentClient.create_agent` makes an Agent with its launch choices,
`list_agents` reads them by phase, `get_agent` and `delete_agent` one; a
refusal is raised with the server's sentence (`AgentRefusedError`). `agent
list` prints uid, name, phase, engine and who each is billed to.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from typer.testing import CliRunner

from agent_runtimes.client import agent_client as module
from agent_runtimes.client.agent_client import AgentClient, AgentRefusedError

RUNTIMES_URL = "https://run1.example.test"
AGENTS_URL = f"{RUNTIMES_URL}/api/runtimes/v1/agents"

AGENT = {
    "uid": "01KAGENT",
    "name": "Crawler",
    "phase": "draft",
    "access": "owner",
    "always_on": False,
    "launch": {
        "billing_entity": {"type": "user", "uid": "01KME", "handle": "eric"},
        "max_credits": 12.0,
        "engine": {"name": "datalayer", "organization_uid": None},
        "mounts": {"home_folder": False, "volume_uids": []},
    },
}


class _Response:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class _Calls(list):
    """The requests sent; ``answers`` what each is answered, in turn."""

    answers: List[_Response]


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> _Calls:
    sent = _Calls()
    sent.answers = []

    def request(method: str, url: str, **kwargs: Any) -> _Response:
        sent.append({"method": method, "url": url, **kwargs})
        return sent.answers.pop(0)

    monkeypatch.setattr(module.requests, "request", request)
    for name in (
        "DATALAYER_ACCOUNT_UID",
        "DATALAYER_BILLING_ENTITY_UID",
        "DATALAYER_ACCOUNT_HANDLE",
    ):
        monkeypatch.delenv(name, raising=False)
    return sent


def a_client() -> AgentClient:
    client = AgentClient.__new__(AgentClient)
    client._urls = SimpleNamespace(runtimes_url=RUNTIMES_URL, iam_url=RUNTIMES_URL)
    client._external_token = None
    client._get_api_key = lambda: "the-token"
    client.get_profile = lambda: SimpleNamespace(uid="01KME", handle_s="eric")
    return client


def test_create_agent_sends_its_launch_choices_and_answers_the_agent(
    calls: _Calls,
) -> None:
    calls.answers.append(_Response(201, {"success": True, "agent": AGENT}))
    made = a_client().create_agent(
        made_by="catalogue",
        name="Crawler",
        description="Crawls.",
        tags=["web"],
        spec={"id": "crawler", "name": "Crawler"},
        max_credits=12.0,
    )
    assert made == AGENT
    [sent] = calls
    assert (sent["method"], sent["url"]) == ("POST", AGENTS_URL)
    assert sent["headers"]["Authorization"] == "Bearer the-token"
    assert sent["json"] == {
        "made_by": "catalogue",
        "name": "Crawler",
        "description": "Crawls.",
        "tags": ["web"],
        "launch": {
            "billing_entity": {"type": "user", "uid": "01KME", "handle": "eric"},
            "max_credits": 12.0,
            "engine": {"name": "datalayer"},
            "mounts": {"home_folder": False, "volume_uids": []},
        },
        "definition": {"spec": {"id": "crawler", "name": "Crawler"}},
    }


def test_the_account_the_cli_bills_is_the_agent_s_billing_entity(
    calls: _Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = a_client()
    monkeypatch.setenv("DATALAYER_ACCOUNT_UID", "01KME")
    assert client.billing_entity() == {"type": "user", "uid": "01KME", "handle": "eric"}
    monkeypatch.setenv("DATALAYER_ACCOUNT_UID", "01KORG")
    monkeypatch.setenv("DATALAYER_ACCOUNT_HANDLE", "acme")
    assert client.billing_entity() == {
        "type": "organization",
        "uid": "01KORG",
        "handle": "acme",
    }
    calls.answers.append(_Response(201, {"success": True, "agent": AGENT}))
    client.create_agent(
        made_by="spec",
        name="Mine",
        spec={"id": "mine"},
        max_credits=1.0,
        engine="agentcore",
        engine_organization_uid="01KORG",
    )
    launch = calls[0]["json"]["launch"]
    assert launch["billing_entity"]["uid"] == "01KORG"
    assert launch["engine"] == {"name": "agentcore", "organization_uid": "01KORG"}


def test_a_refused_agent_is_raised_with_the_server_s_sentence(calls: _Calls) -> None:
    calls.answers.append(
        _Response(409, {"detail": "You hold 5 drafts, the most you may."})
    )
    with pytest.raises(AgentRefusedError) as refused:
        a_client().create_agent(
            made_by="catalogue", name="Crawler", spec={}, max_credits=1.0
        )
    assert refused.value.status == 409
    assert refused.value.reason == "You hold 5 drafts, the most you may."
    calls.answers.append(_Response(502, ValueError("not JSON")))
    with pytest.raises(AgentRefusedError, match="HTTP 502"):
        a_client().list_agents()


def test_list_get_and_delete(calls: _Calls) -> None:
    client = a_client()
    calls.answers.append(_Response(200, {"success": True, "agents": [AGENT]}))
    assert client.list_agents(phase="draft") == [AGENT]
    assert (calls[0]["method"], calls[0]["url"], calls[0]["params"]) == (
        "GET",
        AGENTS_URL,
        {"phase": "draft"},
    )
    calls.answers.append(_Response(200, {"success": True, "agents": []}))
    assert client.list_agents() == [] and calls[1]["params"] is None
    with pytest.raises(ValueError, match="draft, running, paused, failed"):
        client.list_agents(phase="kept")
    calls.answers.append(_Response(200, {"success": True, "agent": AGENT}))
    assert client.get_agent("01KAGENT") == AGENT
    assert calls[2]["url"] == f"{AGENTS_URL}/01KAGENT"
    calls.answers.append(_Response(200, {"success": True}))
    client.delete_agent("01KAGENT")
    assert (calls[3]["method"], calls[3]["url"]) == ("DELETE", f"{AGENTS_URL}/01KAGENT")


# --- agent ls --------------------------------------------------------------------------------


class _Lister:
    def __init__(self, agents: List[Dict[str, Any]], refuse: str = "") -> None:
        self.agents = agents
        self.refuse = refuse
        self.asked: List[Any] = []

    def list_agents(self, phase: Any = None) -> List[Dict[str, Any]]:
        self.asked.append(phase)
        if self.refuse:
            raise AgentRefusedError(503, self.refuse)
        return self.agents


@pytest.fixture
def lister(monkeypatch: pytest.MonkeyPatch) -> Any:
    from agent_runtimes.commands import agent_list, runtimes

    # Where they are deployed: `test_hosted_agents`.
    monkeypatch.setattr(agent_list, "_where_and_who", lambda *_: ({}, None))

    def use(fake: _Lister) -> Any:
        runtimes.use_clients(datalayer=fake)
        return fake

    yield use
    runtimes.use_clients()


def _invoke(*args: str) -> Any:
    import typer

    from agent_runtimes.commands.agent_list import list_agents_command

    app = typer.Typer()
    app.command()(list_agents_command)
    return CliRunner().invoke(app, list(args))


def test_agent_list_prints_uid_name_phase_engine_and_who_it_runs_for(
    lister: Any,
) -> None:
    fake = lister(_Lister([AGENT]))
    result = _invoke("--phase", "draft")
    assert result.exit_code == 0, result.output
    assert fake.asked == ["draft"]
    lines = result.stdout.splitlines()
    assert lines[0].split("|")[1:-1] == [
        " UID      ",
        " Name    ",
        " Phase ",
        " Engine    ",
        " Runs for    ",
        " Address ",
        " Shared with ",
    ]
    assert "| 01KAGENT | Crawler | draft | datalayer | eric (user) |" in result.stdout
    assert lines[2].rstrip(" |").endswith("private")
    as_json = _invoke("--json")
    assert '"billed_to": "eric (user)"' in as_json.stdout and fake.asked[-1] is None


def test_agent_ls_lists_only_your_own(lister: Any) -> None:
    shared = {**AGENT, "uid": "01KSHARED", "name": "Shared", "access": "view"}
    demo = {
        **AGENT,
        "uid": "01KDEMO",
        "name": "Accountant demo",
        "access": "view",
        "always_on": True,
    }
    lister(_Lister([AGENT, shared, demo]))
    result = _invoke()
    assert result.exit_code == 0, result.output
    assert "01KAGENT" in result.stdout
    assert "01KSHARED" not in result.stdout and "01KDEMO" not in result.stdout


def test_agent_ls_is_ls_not_list() -> None:
    from agent_runtimes.__main__ import app

    names = {command.name for command in app.registered_commands}
    assert "ls" in names and "list" not in names


def test_agent_list_refusals_are_sentences(lister: Any) -> None:
    lister(_Lister([]))
    assert _invoke("--phase", "draft").stdout.strip() == "No agent of yours is draft."
    wrong = _invoke("--phase", "kept")
    assert wrong.exit_code == 1 and "draft, running, paused, failed" in wrong.output
    assert _invoke("--phase", "stopped").exit_code == 1
    lister(_Lister([], refuse="The Operator does not answer."))
    down = _invoke()
    assert down.exit_code == 1
    assert (
        "Your agents could not be listed: The Operator does not answer." in down.output
    )
