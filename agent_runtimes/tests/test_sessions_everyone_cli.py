# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The agent's owner, from a terminal: `agent sessions ls --everyone`,
`messages`, `join`, and a paused or ended session read as Datalayer keeps it.

On a runtime (``--server``, here its test client): every person's sessions
of the agent for its owner alone (``?everyone=true``; anybody else is said
the server's 403 plainly), a session's messages each with its author, and
the owner's post in another person's session, stamped as theirs. On
Datalayer (ai-agents, stubbed): everyone's listing, the ended ones, and the
kept conversation of a paused or ended session, read by `messages`, `show`
and `export`, its authors from each request's ``metadata.author``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator, List, cast

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions as command
from agent_runtimes.routes import agentspecs
from agent_runtimes.routes.agentspecs import NOT_THE_AGENTS_OWNER
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    S,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_joins import (  # noqa: F401 - fixtures
    NamingVerifier,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    _keep,
    _open,
    owned,
)
from agent_runtimes.utils.ulid import new_ulid

runner = CliRunner()


class SignedAs:
    """The runtime's test client, signing every call as one person."""

    def __init__(self, client: TestClient, person: str) -> None:
        self.client = client
        self.person = person

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        headers = {**as_(self.person), **(kwargs.pop("headers", None) or {})}
        return self.client.request(method, url, headers=headers, **kwargs)


@pytest.fixture()
def at_runtime(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Any]:
    """The verbs act on the owned runtime, as the person ``sign(person)`` names.

    Yields
    ------
    Any
        ``sign(person)``: what the next commands are signed as.
    """
    monkeypatch.setattr(agentspecs, "VERIFIER", NamingVerifier())
    monkeypatch.setattr(command, "_token", lambda: "")

    def sign(person: str) -> None:
        command.use_client(lambda base: SignedAs(remote, person))

    sign("ada")
    try:
        yield sign
    finally:
        command.use_client(None)


def test_the_owner_lists_everyones_sessions_with_whose_and_joinable(
    at_runtime: Any,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "cli-ada", "ada")
    _open(remote, "cli-bob", "bob")
    _keep("cli-carol", "carol")
    agent = agent_uid_of("notes-assistant")
    result = runner.invoke(
        command.app, ["ls", "--everyone", "--agent", agent, "--json"]
    )
    assert result.exit_code == 0, result.output
    rows = {row["address"]: row for row in json.loads(result.stdout)["sessions"]}
    said = {
        name: (
            rows[f"{agent}:{uid(name)}"]["owner_uid"],
            rows[f"{agent}:{uid(name)}"]["yours"],
            rows[f"{agent}:{uid(name)}"]["joinable"],
        )
        for name in ("cli-ada", "cli-bob", "cli-carol")
    }
    assert said == {
        "cli-ada": ("ada", True, False),
        "cli-bob": ("bob", False, True),
        "cli-carol": ("carol", False, True),
    }
    table = runner.invoke(command.app, ["ls", "--everyone", "--agent", agent])
    assert table.exit_code == 0, table.output
    assert "| Address" in table.stdout and "Whose" in table.stdout
    bob_line = next(
        line for line in table.stdout.splitlines() if uid("cli-bob") in line
    )
    assert "| bob " in bob_line and "| yes " in bob_line


def test_anybody_but_the_owner_is_said_the_servers_refusal_plainly(
    at_runtime: Any,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "cli-bob", "bob")
    at_runtime("carol")
    agent = agent_uid_of("notes-assistant")
    result = runner.invoke(command.app, ["ls", "--everyone", "--agent", agent])
    assert result.exit_code == 1
    assert NOT_THE_AGENTS_OWNER in result.output
    assert f"`agent sessions ls --agent {agent}` lists yours." in result.output


def test_everyone_needs_the_agent_named(at_runtime: Any) -> None:
    result = runner.invoke(command.app, ["ls", "--everyone"])
    assert result.exit_code == 1
    assert "name it with --agent" in result.output


def test_messages_prints_each_turn_with_its_authors_name_and_uid(
    at_runtime: Any,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "cli-bob", "bob")
    address = f"{agent_uid_of('notes-assistant')}:{uid('cli-bob')}"
    result = runner.invoke(command.app, ["messages", address])
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == f"{address}  open  bob's  joinable"
    assert "🐢 Bob Smith (bob): Hello from bob" in lines
    assert any(line.startswith("agent: ") for line in lines)
    as_json = json.loads(
        runner.invoke(command.app, ["messages", address, "--json"]).stdout
    )
    assert as_json["owner_uid"] == "bob" and as_json["joinable"] is True
    assert as_json["turns"][0]["author"]["uid"] == "bob"


def test_the_owner_joins_and_posts_as_themselves(
    at_runtime: Any,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "cli-bob", "bob")
    address = f"{agent_uid_of('notes-assistant')}:{uid('cli-bob')}"
    result = runner.invoke(command.app, ["join", address, "--say", "Ada joins in"])
    assert result.exit_code == 0, result.output
    assert "🐢 Bob Smith (bob): Hello from bob" in result.stdout
    assert any(line.startswith("agent: ") for line in result.stdout.splitlines()[2:])
    thread = remote.get(f"{S()}/{uid('cli-bob')}/messages", headers=as_("bob")).json()
    users = [m for m in thread["messages"] if m["role"] == "user"]
    assert [m["author"]["uid"] for m in users] == ["bob", "ada"]
    # Read again, Ada's message is said as hers.
    again = runner.invoke(command.app, ["messages", address])
    assert "🦊 Ada Lovelace (ada): Ada joins in" in again.stdout


def test_join_is_refused_to_anybody_but_the_owner(
    at_runtime: Any,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "cli-bob", "bob")
    at_runtime("carol")
    address = f"{agent_uid_of('notes-assistant')}:{uid('cli-bob')}"
    result = runner.invoke(command.app, ["join", address, "--say", "Hi"])
    assert result.exit_code == 1
    assert "Hi" not in [
        m.get("content")
        for m in remote.get(
            f"{S()}/{uid('cli-bob')}/messages", headers=as_("bob")
        ).json()["messages"]
    ]


# --- on Datalayer: ai-agents keeps what no runtime holds ---------------------------


AGENT_UID = new_ulid()
SESSION_UID = new_ulid()
ADDRESS = f"{AGENT_UID}:{SESSION_UID}"
OWNED_AGENT = new_ulid()
SHARED_UID = new_ulid()


def _request(text: str, author: Any) -> Dict[str, Any]:
    return {
        "kind": "request",
        "parts": [{"part_kind": "user-prompt", "content": text}],
        "metadata": {"author": author} if author is not None else {},
    }


def _response(text: str) -> Dict[str, Any]:
    return {"kind": "response", "parts": [{"part_kind": "text", "content": text}]}


BOB = {"kind": "person", "uid": "bob", "name": "Bob Smith", "handle": "bob"}
ADA = {"kind": "person", "uid": "ada", "name": "Ada Lovelace", "handle": "ada"}

KEPT = {
    "success": True,
    "address": ADDRESS,
    "agent_uid": AGENT_UID,
    "session_uid": SESSION_UID,
    "details": {"title": "Tea", "opened_at": "2026-12-20T10:00:00Z"},
    "messages": [
        _request("I sell tea.", BOB),
        _response("Noted."),
        _request("Ada here.", ADA),
        _response("Hello Ada."),
        _request("Before authors.", None),
    ],
    "usage": {"input_tokens": 10, "output_tokens": 4, "requests": 2},
    "kind": "ended",
    "agent_spec_id": "notes-assistant",
    "title": "Tea",
    "turns": 3,
    "at": "2026-12-21T09:00:00Z",
    "why": "its runtime was deleted (deleted)",
    "owner_uid": "bob",
    "joinable": True,
}


@pytest.fixture()
def on_datalayer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[List[httpx.Request]]:
    """Signed in, with Runtimes and ai-agents stubbed: the Operator holds no
    session of the caller's; ai-agents keeps `KEPT`, and lists everyone's of
    `OWNED_AGENT` to its owner.

    Yields
    ------
    list of httpx.Request
        What was asked.
    """
    asked: List[httpx.Request] = []
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "http://runtimes.test")
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "http://ai-agents.test")
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.setattr(command, "_token", lambda: "the-token")
    monkeypatch.setattr(
        command,
        "_owned_agents",
        lambda token: [{"uid": OWNED_AGENT, "name": "tea-shop", "access": "owner"}],
    )
    command.use_client(None)

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        path = request.url.path
        if path.startswith("/api/runtimes/v1/sessions/"):
            return httpx.Response(404, json={"detail": "No such session."})
        if path == f"/api/ai-agents/v1/agents/sessions/{ADDRESS}/conversation":
            return httpx.Response(200, json=KEPT)
        if path.endswith("/conversation"):
            return httpx.Response(404, json={"detail": "None kept."})
        if path == "/api/ai-agents/v1/agents/sessions":
            params = request.url.params
            if params.get("everyone") == "true":
                if params.get("agentspec_uid") != OWNED_AGENT:
                    return httpx.Response(
                        403,
                        json={
                            "detail": "Only the agent's owner sees everyone's sessions of it: you see your own."
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "sessions": [
                            {
                                "uid": SESSION_UID,
                                "address": ADDRESS,
                                "agent_uid": AGENT_UID,
                                "state": "ended",
                                "title": "Tea",
                                "turns": 3,
                                "owner_uid": "bob",
                                "yours": False,
                                "joinable": True,
                            }
                        ]
                    },
                )
            if params.get("shared") == "only":
                return httpx.Response(
                    200,
                    json={
                        "sessions": [
                            {
                                "uid": SHARED_UID,
                                "address": f"{AGENT_UID}:{SHARED_UID}",
                                "agent_uid": AGENT_UID,
                                "state": "open",
                                "title": "Stock",
                                "turns": 2,
                                "owner_uid": "bob",
                                "yours": False,
                                "joinable": True,
                                "shared": True,
                                "shared_by_uid": "carol",
                            }
                        ]
                    },
                )
            if params.get("state") == "ended":
                return httpx.Response(
                    200,
                    json={
                        "sessions": [
                            {
                                "uid": SESSION_UID,
                                "address": ADDRESS,
                                "agent_uid": AGENT_UID,
                                "session_uid": SESSION_UID,
                                "state": "ended",
                                "agent_spec_id": "notes-assistant",
                                "agentspec_uid": OWNED_AGENT,
                                "title": "Tea",
                                "turns": 3,
                                "ended_at": "2026-12-21T09:00:00Z",
                                "why": "its runtime was deleted (deleted)",
                            }
                        ]
                    },
                )
        return httpx.Response(500, json={"detail": f"unexpected {path}"})

    cloud_sessions.use_operator_transport(httpx.MockTransport(answer))
    try:
        yield asked
    finally:
        cloud_sessions.use_operator_transport(None)


def test_everyones_sessions_on_datalayer_by_the_agents_name(
    on_datalayer: List[httpx.Request],
) -> None:
    result = runner.invoke(
        command.app, ["ls", "--everyone", "--agent", "tea-shop", "--json"]
    )
    assert result.exit_code == 0, result.output
    [row] = json.loads(result.stdout)["sessions"]
    assert (row["address"], row["owner_uid"], row["state"], row["joinable"]) == (
        ADDRESS,
        "bob",
        "ended",
        False,
    )
    [listing] = [r for r in on_datalayer if r.url.params.get("everyone")]
    assert listing.url.params["agentspec_uid"] == OWNED_AGENT
    assert listing.headers["authorization"] == "Bearer the-token"


def test_everyones_sessions_of_an_agent_not_yours_are_refused_plainly(
    on_datalayer: List[httpx.Request],
) -> None:
    other = new_ulid()
    result = runner.invoke(command.app, ["ls", "--everyone", "--agent", other])
    assert result.exit_code == 1
    assert (
        "Only the agent's owner sees everyone's sessions of it: you see your own."
        in result.output
    )


def test_ls_shared_lists_what_others_shared_with_you_and_who_shared_it(
    on_datalayer: List[httpx.Request],
) -> None:
    result = runner.invoke(command.app, ["ls", "--shared", "--json"])
    assert result.exit_code == 0, result.output
    [row] = json.loads(result.stdout)["sessions"]
    assert (
        row["address"],
        row["owner_uid"],
        row["yours"],
        row["joinable"],
        row["shared"],
        row["shared_by_uid"],
    ) == (f"{AGENT_UID}:{SHARED_UID}", "bob", False, True, True, "carol")
    [listing] = [r for r in on_datalayer if r.url.params.get("shared")]
    assert listing.headers["authorization"] == "Bearer the-token"
    table = runner.invoke(command.app, ["ls", "--shared", "--agent", AGENT_UID])
    assert table.exit_code == 0, table.output
    assert "Shared by" in table.stdout
    line = next(row for row in table.stdout.splitlines() if SHARED_UID in row)
    assert "| bob " in line and "| carol " in line and "| yes " in line
    assert on_datalayer[-1].url.params["agent_uid"] == AGENT_UID
    both = runner.invoke(command.app, ["ls", "--shared", "--everyone"])
    assert both.exit_code == 1 and "say one" in both.output


def test_ls_ended_lists_your_ended_sessions(
    on_datalayer: List[httpx.Request],
) -> None:
    result = runner.invoke(command.app, ["ls", "--ended", "--json"])
    assert result.exit_code == 0, result.output
    [row] = json.loads(result.stdout)["sessions"]
    assert (row["address"], row["state"], row["turns"]) == (ADDRESS, "ended", 3)
    table = runner.invoke(command.app, ["ls", "--ended"])
    assert "ended, cloud" in table.stdout and "Tea" in table.stdout


def test_messages_of_an_ended_session_read_as_kept_with_authors(
    on_datalayer: List[httpx.Request],
) -> None:
    result = runner.invoke(command.app, ["messages", ADDRESS])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        f"{ADDRESS}  ended  bob's  read only",
        "Bob Smith (bob): I sell tea.",
        "agent: Noted.",
        "Ada Lovelace (ada): Ada here.",
        "agent: Hello Ada.",
        "(author unsaid): Before authors.",
    ]


def test_show_of_an_ended_session_reads_it_as_kept(
    on_datalayer: List[httpx.Request],
) -> None:
    result = runner.invoke(command.app, ["show", ADDRESS])
    assert result.exit_code == 0, result.output
    out = result.stdout
    assert f"address    {ADDRESS}" in out
    assert "state      ended" in out and "turns      3" in out
    assert "whose      bob  read only" in out
    assert "why        its runtime was deleted (deleted)" in out


def test_export_of_an_ended_session_writes_the_kept_conversation(
    on_datalayer: List[httpx.Request], tmp_path: Path
) -> None:
    out = tmp_path / "tea.session.json"
    result = runner.invoke(command.app, ["export", ADDRESS, "--to", str(out)])
    assert result.exit_code == 0, result.output
    written = json.loads(out.read_text())
    assert "success" not in written
    assert written["messages"][0]["metadata"]["author"]["uid"] == "bob"
    assert f"Exported {ADDRESS}: 5 messages" in result.stdout


def test_join_of_an_ended_session_reads_it_and_refuses_to_post(
    on_datalayer: List[httpx.Request],
) -> None:
    result = runner.invoke(command.app, ["join", ADDRESS, "--say", "Hello?"])
    assert result.exit_code == 1
    assert "Bob Smith (bob): I sell tea." in result.stdout
    assert "it is read, not joined" in result.output


def test_a_session_found_nowhere_keeps_the_first_refusal(
    on_datalayer: List[httpx.Request],
) -> None:
    nowhere = f"{new_ulid()}:{new_ulid()}"
    result = runner.invoke(command.app, ["messages", nowhere])
    assert result.exit_code == 1
    assert "is on Datalayer" in result.output


def test_said_turns_reads_ag_ui_and_export_alike() -> None:
    ag_ui = [
        {"role": "user", "content": "Hi", "author": BOB},
        {"role": "assistant", "content": ""},
        {"role": "tool", "content": "x"},
        {"role": "assistant", "content": "Hello"},
    ]
    assert command.said_turns(ag_ui) == [
        {"role": "user", "author": BOB, "text": "Hi"},
        {"role": "assistant", "author": None, "text": "Hello"},
    ]
    assert [
        t["text"] for t in command.said_turns(cast(List[Any], KEPT["messages"]))
    ] == [
        "I sell tea.",
        "Noted.",
        "Ada here.",
        "Hello Ada.",
        "Before authors.",
    ]
