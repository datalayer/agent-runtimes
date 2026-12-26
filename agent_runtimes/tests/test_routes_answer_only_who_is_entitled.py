# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What a runtime's routes answer, and to whom: nobody reaches what is not theirs.

- Configuring the runtime's agent, building an agent's code (which runs in
  the runtime's own process) and ejecting it are its owner's: any person the
  platform accepts is not enough.
- A session of an agent run as such is opened by the runtime's owner alone:
  it runs in the owner's sandbox, with the owner's connections.
- The configuration an agent's page reads fetches no address a caller names,
  and says what was sent to the agent and its MCP servers' credentials to
  the runtime's owner alone.
- The stream of an agent's plugins, answered to anybody, does not poll
  without pause.
- An agent that runs an agent spec is not served over A2A ungated.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple, cast

import jwt
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from agent_runtimes.agents import callers
from agent_runtimes.agents.callers import Caller, CallerVerifier
from agent_runtimes.routes import agentspecs as routes

# Signed with a key the runtime never has: it asks the platform instead.
SECRET = "a-secret-only-the-platform-holds-long-enough"

OWNER = "owner-uid"
STRANGER = "stranger-uid"


def token(**claims: Any) -> str:
    return jwt.encode(
        {"exp": int(time.time()) + 3600, **claims}, SECRET, algorithm="HS256"
    )


def bearer(uid: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token(sub=uid)}"}


class Platform:
    """IAM, as the runtime sees it: every person's token is accepted."""

    def __init__(self) -> None:
        self.asked: List[str] = []

    async def __call__(self, url: str, bearer: str) -> Tuple[int, Dict[str, Any]]:
        self.asked.append(url)
        return 200, {"success": True, "profile": {}}


@pytest.fixture(autouse=True)
def platform(monkeypatch: pytest.MonkeyPatch) -> Iterator[Platform]:
    """A runtime assigned to OWNER, whose IAM accepts every person's token.

    Yields
    ------
    Platform
        The IAM that answers, with what it was asked.
    """
    monkeypatch.setenv("DATALAYER_IAM_URL", "http://iam")
    monkeypatch.setenv("DATALAYER_USER_UID", OWNER)
    monkeypatch.setenv("AGENT_RUNTIMES_ACCESS_MODE", "log")
    monkeypatch.delenv("DATALAYER_UI_URL", raising=False)
    monkeypatch.delenv("DATALAYER_RUN_URL", raising=False)
    answering = Platform()
    monkeypatch.setattr(callers, "VERIFIER", CallerVerifier(fetch=answering))
    monkeypatch.setattr(routes, "VERIFIER", callers.VERIFIER)
    callers.forget_proofs()
    yield answering
    callers.forget_proofs()


def _client(router: Any, host: str = "10.0.0.4") -> TestClient:
    api = FastAPI()
    api.include_router(router, prefix="/api/v1")
    return TestClient(api, client=(host, 50000))


# --- configure, build, eject: the runtime's owner's ------------------------------


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/agents/configure", {"agentspec": {"id": "x"}}),
        ("/api/v1/agents/build", {"file": "app.py", "text": "print('hi')\n"}),
        ("/api/v1/agents/eject", {"spec": "id: x\n"}),
    ],
)
def test_a_person_who_is_not_the_runtimes_owner_configures_and_builds_nothing(
    path: str, body: Dict[str, Any]
) -> None:
    """Any account the platform accepts used to reach these: building runs the
    file in the runtime's own process, with its environment."""
    refused = _client(routes.router).post(path, json=body, headers=bearer(STRANGER))
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"] == routes.NOT_THE_RUNTIMES_OWNER


def test_the_runtimes_owner_reaches_eject() -> None:
    """Past the check, the route itself answers: a spec that is no agent's, 422."""
    answered = _client(routes.router).post(
        "/api/v1/agents/eject", json={"spec": "- a list\n"}, headers=bearer(OWNER)
    )
    assert answered.status_code == 422, answered.text


def test_the_machine_itself_reaches_eject_without_a_token() -> None:
    """A runtime of one's own, no companion beside it: its loopback is the machine."""
    answered = _client(routes.router, host="127.0.0.1").post(
        "/api/v1/agents/eject", json={"spec": "- a list\n"}
    )
    assert answered.status_code == 422, answered.text


# --- a session of an agent run as such: its runtime's owner's ------------------------


def _acts_as(uid: str, session: str = "") -> Dict[str, str]:
    return asyncio.run(
        routes._acts_as(
            {"agentspec_uid": "agent:notes"},
            Caller(kind="person", uid=uid),
            token(sub=uid),
            cast(Any, None),
            session=session,
        )
    )


def test_a_stranger_opens_no_session_of_an_agent_on_another_accounts_runtime() -> None:
    with pytest.raises(HTTPException) as refused:
        _acts_as(STRANGER)
    assert refused.value.status_code == 403
    assert refused.value.detail == routes.NOT_THE_AGENTS_RUNTIME


def test_the_runtimes_owner_opens_a_session_of_its_agent() -> None:
    assert _acts_as(OWNER) == {"kind": "person", "uid": OWNER}


def test_a_runtime_no_account_is_named_to_is_nobody_elses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A runtime on the person's own machine: no account named, no actor."""
    monkeypatch.delenv("DATALAYER_USER_UID", raising=False)
    monkeypatch.delenv("DATALAYER_USER_TOKEN", raising=False)
    monkeypatch.setattr(callers, "_given_inference_token", lambda: "")
    assert _acts_as(STRANGER) == {"kind": "person", "uid": STRANGER}


def test_an_actor_iam_cannot_tell_of_opens_no_persons_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATALAYER_USER_UID", raising=False)
    monkeypatch.delenv("DATALAYER_USER_TOKEN", raising=False)
    monkeypatch.setattr(callers, "_given_inference_token", lambda: "")

    async def unverifiable(uid: str, token: str) -> Tuple[str, str]:
        return "", "unverifiable"

    async def another(uid: str, token: str) -> Tuple[str, str]:
        return "", "another-account"

    for answer in (unverifiable, another):
        monkeypatch.setattr(callers, "owner_by_reservation", answer)
        with pytest.raises(HTTPException) as refused:
            _acts_as(STRANGER)
        assert refused.value.status_code == 403


def test_somebody_a_session_is_shared_with_still_joins_it() -> None:
    """Joining a session (its address said) is decided by the share, not here."""
    assert _acts_as(STRANGER, session="agent:notes/01SESSION") == {
        "kind": "person",
        "uid": STRANGER,
    }


# --- the configuration an agent's page reads ------------------------------------------


AGENT = "test-entitled-config-agent"


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> Any:
    """An agent with a prompt sent to it, and an MCP server holding a credential.

    Yields
    ------
    Any
        The configure routes, under that agent.
    """
    from agent_runtimes.context.prompt_history import (
        clear_prompt_history,
        record_prompt,
    )
    from agent_runtimes.routes import configure
    from agent_runtimes.types import MCPServer

    server = MCPServer(
        id="vault",
        name="Vault",
        url="http://10.1.2.3:8080/mcp",
        headers={"Authorization": "Bearer header-s3cret"},
        env={"VAULT_TOKEN": "env-s3cret"},
    )

    class Manager:
        def get_servers(self) -> List[Any]:
            return [server]

    class Lifecycle:
        def get_all_running_servers(self) -> List[Any]:
            return []

    monkeypatch.setattr(configure, "get_mcp_manager", lambda: Manager())
    monkeypatch.setattr(
        "agent_runtimes.mcp.lifecycle.get_mcp_lifecycle_manager", lambda: Lifecycle()
    )
    fetched: List[Tuple[str, Optional[str]]] = []

    async def fetch(base_url: str, token: Optional[str] = None) -> List[Any]:
        fetched.append((base_url, token))
        return []

    monkeypatch.setattr("agent_runtimes.mcp.tools.get_tools_from_mcp", fetch)
    clear_prompt_history(AGENT)
    record_prompt(AGENT, "my bank password is hunter2")
    yield fetched
    clear_prompt_history(AGENT)


def test_a_stranger_reads_no_prompt_and_no_credential_of_its_servers(
    configured: List[Any],
) -> None:
    from agent_runtimes.routes.configure import router

    said = _client(router).get(
        "/api/v1/configure",
        params={"agent_id": AGENT},
        headers=bearer(STRANGER),
    )
    assert said.status_code == 200, said.text
    body = said.json()
    assert body["promptHistory"] == []
    assert "hunter2" not in said.text
    assert "s3cret" not in said.text
    assert "10.1.2.3" not in said.text
    assert [server["id"] for server in body["mcpServers"]] == ["vault"]


def test_nobody_has_the_runtime_fetch_an_address_they_name(
    configured: List[Any],
) -> None:
    from agent_runtimes.routes.configure import router

    said = _client(router).get(
        "/api/v1/configure",
        params={"mcp_url": "http://169.254.169.254/latest", "mcp_token": "x"},
    )
    assert said.status_code == 200, said.text
    assert configured == []


def test_the_runtimes_owner_reads_what_was_sent_to_its_agent(
    configured: List[Any],
) -> None:
    from agent_runtimes.routes.configure import router

    said = _client(router).get(
        "/api/v1/configure", params={"agent_id": AGENT}, headers=bearer(OWNER)
    )
    assert said.status_code == 200, said.text
    assert said.json()["promptHistory"] == ["my bank password is hunter2"]


# --- the plugins' stream, answered to anybody -----------------------------------------


@pytest.mark.parametrize("poll", ["0", "-1", "0.001"])
def test_the_plugins_stream_does_not_poll_without_pause(poll: str) -> None:
    from agent_runtimes.routes.agentspec_plugins import router

    refused = _client(router).get(
        "/api/v1/agents/any/events/stream",
        params={"poll_seconds": poll, "max_seconds": "0.2"},
    )
    assert refused.status_code == 422
