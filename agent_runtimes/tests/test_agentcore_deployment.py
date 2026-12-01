# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An AgentCore runtime that runs a deployment: its agent, its sessions recorded.

The server in process, started as AgentCore starts it for a deployment
(``AGENT_RUNTIMES_TARGET=agentcore``, ``AGENTCORE_DEPLOYMENT_UID``): the
deployment's agent made at the first invocation from what ai-agents answers
(`deployment_runtime_payload`), each invocation run through the agent's session
routes, the session recorded under the deployment where it runs
(``{kind: agentcore, arn}``), and resumed from its record on a new microVM —
the person's earlier turns in context, whether they talk in AG-UI runs or in
``{"prompt"}``s.
"""

import os
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agentcore import contract
from agent_runtimes.agentcore.contract import SESSION_HEADER
from agent_runtimes.agentcore.exchange import PlatformTokens
from agent_runtimes.agentcore.session_ids import session_uid_to_agentcore
from agent_runtimes.agents import opening, plugins, principal, sessions
from agent_runtimes.routes import agentspecs as routes
from agent_runtimes.tests.test_app_sessions import (
    ASSISTANT,
    Runtime,
    Verifier,
    _lets_everybody_in,
    answer_of,
    events_of,
)

#: The secrets the assistant's agent (crawler) declares.
DECLARED = ("TAVILY_API_KEY", "GITHUB_TOKEN")

ARN = "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/chat_check-Ab12Cd34Ef"
DEPLOYMENT = "dep-ac-1"
UID = "0123456789abcdef0123456789abcdef"
SID = session_uid_to_agentcore(UID)


class Exchange:
    """IAM's exchange: each inbound token is the person it names."""

    async def tokens_for(self, bearer: str) -> PlatformTokens:
        return PlatformTokens(platform=bearer, inference="inf", expires_at=1e12)


@pytest.fixture()
def deployed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Tuple[Runtime, List[Dict[str, Any]]]]:
    from reactor import PluginPlatform

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AGENT_RUNTIMES_TARGET", "agentcore")
    monkeypatch.setenv("AGENT_SPEC_ID", "crawler")
    monkeypatch.setenv("AGENTCORE_DEPLOYMENT_UID", DEPLOYMENT)
    monkeypatch.setenv("AGENTCORE_RUNTIME_ARN", ARN)
    monkeypatch.setenv("AGENT_RUNTIMES_SESSION_STORE", "record")
    monkeypatch.setattr(plugins, "PLATFORM", PluginPlatform())
    monkeypatch.setattr(routes, "VERIFIER", Verifier())
    monkeypatch.setattr(contract, "runtime_exchange", lambda: Exchange())
    opening.use_opener(_lets_everybody_in)
    read: List[Optional[str]] = []

    async def from_ai_agents(
        deployment: str, version: Optional[int], bearer: Optional[str]
    ) -> Dict[str, Any]:
        read.append(bearer)
        assert (deployment, version) == (DEPLOYMENT, None)
        return {
            "spec": ASSISTANT,
            "code": None,
            "version": 4,
            "agentspec_uid": "app-1",
            "organization_uid": "org-1",
        }

    async def principal_of(deployment: str, bearer: str) -> Dict[str, Any]:
        return {
            "access_token": "p-token",
            "expires_in": 3600,
            "principal_uid": "principal-7",
        }

    monkeypatch.setattr(principal, "_read_from_ai_agents", from_ai_agents)
    principal.use_asker(principal_of)
    principal.forget_principal_token(DEPLOYMENT)
    runtime = Runtime()
    made: List[Dict[str, Any]] = []

    async def make(server: Any, payload: Dict[str, Any], bearer: str) -> None:
        made.append({**payload, "bearer": bearer})
        runtime.make(
            payload["name"], payload["agentspec"], payload["agentspec_instance"]
        )

    contract.use_deployment_maker(make)
    contract.forget_deployment_agent()
    contract.forget_held()

    # The person's secrets at IAM: what the assistant's agent declares.
    async def from_iam(bearer: str) -> Dict[str, str]:
        return {"TAVILY_API_KEY": "tvly-test", "GITHUB_TOKEN": "ghp-test"}

    from agent_runtimes.agentcore import secrets as agent_secrets
    from agent_runtimes.guardrails.declared_secrets import forget_given

    for name in DECLARED:
        monkeypatch.delenv(name, raising=False)
    agent_secrets.use_secrets_reader(from_iam)

    async def reader(uid: str, bearer: str) -> List[Dict[str, Any]]:
        return [
            {
                **entry,
                "agentspec_uid": body["agentspec_uid"],
                "session_uid": body["session_uid"],
                "opened_by": body.get("opened_by"),
            }
            for body in runtime.records
            for entry in body["entries"]
            if body["session_uid"] == uid
        ]

    sessions.use_record_reader(reader)
    yield runtime, made
    agent_secrets.use_secrets_reader(None)
    forget_given(DECLARED)
    for name in DECLARED:
        os.environ.pop(name, None)
    from agent_runtimes.agents.record import keep_agent_recorder
    from agent_runtimes.routes import agents
    from agent_runtimes.routes.agui import unregister_agui_agent

    for agent_id in list(runtime.models):
        unregister_agui_agent(agent_id)
        agents._agentspecs.pop(agent_id, None)
        keep_agent_recorder(agent_id, None)
    sessions.forget_sessions()
    sessions.use_record_reader(None)
    principal.use_asker(None)
    principal.forget_principal_token(DEPLOYMENT)
    opening.use_opener(None)
    contract.use_deployment_maker(None)
    contract.forget_deployment_agent()
    contract.forget_held()


@pytest.fixture()
def agentcore(deployed: Any) -> Iterator[TestClient]:
    from agent_runtimes.app import create_app

    # AgentCore's data plane, not the pod.
    with TestClient(create_app(), client=("169.254.0.9", 40000)) as client:
        yield client


def as_(person: str) -> Dict[str, str]:
    return {SESSION_HEADER: SID, "Authorization": f"Bearer {person}"}


def run_of(*said: Tuple[str, str]) -> Dict[str, Any]:
    """An AG-UI run as the Studio sends it through ai-agents: the whole conversation."""
    return {
        "threadId": UID,
        "runId": f"run-{len(said)}",
        "state": {},
        "messages": [
            {"id": f"m-{i}", "role": role, "content": text}
            for i, (role, text) in enumerate(said)
        ],
        "tools": [],
        "context": [],
        "forwardedProps": {},
    }


def test_the_deployments_agent_is_made_at_the_first_invocation_and_its_session_recorded(
    deployed: Any, agentcore: TestClient
) -> None:
    runtime, made = deployed
    # Health and the contract answer while a deployment is served.
    assert agentcore.get("/ping").json()["status"] == "Healthy"
    first = events_of(
        agentcore.post("/invocations", headers=as_("ada"), json=run_of(("user", "One")))
    )
    assert answer_of(first).startswith("Heard 1: One")
    # Made once, as the keeper makes an always-on deployment's, with the caller's token.
    [payload] = made
    assert payload["bearer"] == "ada"
    assert payload["name"] == "notes-assistant"
    assert payload["agentspec_instance"] == {
        "agentspec_uid": "app-1",
        "deployment_uid": DEPLOYMENT,
        "version": 4,
        "organization_uid": "org-1",
    }
    assert "on AWS AgentCore" in payload["description"]
    second = events_of(
        agentcore.post(
            "/invocations",
            headers=as_("ada"),
            json=run_of(
                ("user", "One"), ("assistant", answer_of(first)), ("user", "Two")
            ),
        )
    )
    assert answer_of(second) == "Heard 2: Two"
    # A loop turn on the same session: a prompt, after the AG-UI runs.
    third = agentcore.post("/invocations", headers=as_("ada"), json={"prompt": "Three"})
    assert third.json() == {"response": "Heard 3: Three", "status": "success"}
    assert len(made) == 1
    # Recorded under the deployment, opened by the person, where it runs.
    bodies = [b for b in runtime.records if b["session_uid"] == UID]
    assert {b["deployment_uid"] for b in bodies} == {DEPLOYMENT}
    assert {b["opened_by"] for b in bodies} == {"ada"}
    [opened] = runtime.entries("session")
    assert opened["payload"]["runs_on"] == {"kind": "agentcore", "arn": ARN}
    # Its opening names its agent: what lists it as the person's session.
    assert opened["payload"]["agent"] == "notes-assistant"
    assert [e["payload"]["asked"] for e in runtime.entries("turn")][-1] == "Three"
    ends = [e["payload"] for e in runtime.entries("output")]
    assert ends and all(e["invocation"]["target"] == "agentcore" for e in ends)


def test_a_session_is_resumed_from_its_record_on_a_new_microvm(
    deployed: Any, agentcore: TestClient
) -> None:
    runtime, made = deployed
    for text in ("Remember PELICAN", "And this"):
        said = agentcore.post("/invocations", headers=as_("ada"), json={"prompt": text})
        assert said.json()["status"] == "success"
    # A new microVM: nothing of the session or the agent held in this process.
    sessions.forget_sessions()
    contract.forget_held()
    contract.forget_deployment_agent()
    fourth = agentcore.post("/invocations", headers=as_("ada"), json={"prompt": "Four"})
    assert fourth.json() == {"response": "Heard 3: Four", "status": "success"}
    model = runtime.models["notes-assistant"]
    assert model.prompts[-1] == "Four"
    # The record says it resumed, where it runs now.
    resumed = [e for e in runtime.entries("session") if e["payload"].get("resumed")]
    assert len(resumed) == 1
    assert resumed[0]["payload"]["runs_on"] == {"kind": "agentcore", "arn": ARN}
    assert resumed[0]["payload"]["state"] == "open"
    assert resumed[0]["payload"]["agent"] == "notes-assistant"


def test_another_person_is_not_given_a_recorded_session(
    deployed: Any, agentcore: TestClient
) -> None:
    said = agentcore.post("/invocations", headers=as_("ada"), json={"prompt": "Mine"})
    assert said.json()["status"] == "success"
    sessions.forget_sessions()
    contract.forget_held()
    # Not told the session exists: run as a session of their own, nothing of ada's in it.
    other = agentcore.post("/invocations", headers=as_("bob"), json={"prompt": "Mine?"})
    assert other.json() == {"response": "Heard 1: Mine?", "status": "success"}


def test_a_deployments_runtime_is_invoked_with_a_token(
    deployed: Any, agentcore: TestClient
) -> None:
    refused = agentcore.post(
        "/invocations", headers={SESSION_HEADER: SID}, json={"prompt": "Hi"}
    )
    assert refused.status_code == 401
    assert f"runs deployment {DEPLOYMENT}" in refused.json()["detail"]


def test_a_deployments_runtime_refuses_to_keep_sessions_in_its_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A microVM's files go with it: the record store, or the runtime does not start."""
    import asyncio

    from fastapi import FastAPI

    monkeypatch.setenv("AGENT_SPEC_ID", "crawler")
    monkeypatch.setenv("AGENTCORE_DEPLOYMENT_UID", DEPLOYMENT)
    monkeypatch.setenv("AGENT_RUNTIMES_SESSION_STORE", "file")
    with pytest.raises(RuntimeError) as refused:
        asyncio.run(contract.configure_at_start(FastAPI(), "/api/v1"))
    assert "DATALAYER_AI_AGENTS_URL" in str(refused.value)


# --- the secrets the agent needs, read at IAM as the caller ------------------------------

NEEDS_A_SECRET = {
    **ASSISTANT,
    "id": "scout",
    "name": "Scout",
    # Its github skill requires GITHUB_TOKEN (Tavily, which web-researcher names,
    # is optional since agentspecs 0.1.24: it would start without it).
    "extends": "skills-agent:0.0.1",
}

STARTS_WITHOUT_TAVILY = {
    **ASSISTANT,
    "id": "searcher",
    "name": "Searcher",
    "extends": "web-researcher:0.0.1",
}


def test_the_declared_secrets_are_read_as_the_caller_and_held_by_the_process(
    monkeypatch: pytest.MonkeyPatch, deployed: Any, agentcore: TestClient
) -> None:
    from agent_runtimes.agentcore import secrets
    from agent_runtimes.guardrails.declared_secrets import forget_given, given_names

    runtime, made = deployed
    asked: List[str] = []
    held: Dict[str, str] = {"OTHER_SECRET": "not-declared"}

    async def from_iam(bearer: str) -> Dict[str, str]:
        asked.append(bearer)
        return dict(held)

    async def needs_github(
        deployment: str, version: Optional[int], bearer: Optional[str]
    ) -> Dict[str, Any]:
        return {
            "spec": NEEDS_A_SECRET,
            "code": None,
            "version": 1,
            "agentspec_uid": "app-2",
        }

    monkeypatch.setattr(principal, "_read_from_ai_agents", needs_github)
    monkeypatch.delenv("OTHER_SECRET", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    secrets.use_secrets_reader(from_iam)
    try:
        # Missing: the invocation is refused in a sentence, and no agent is made.
        refused = agentcore.post(
            "/invocations", headers=as_("ada"), json={"prompt": "Hi"}
        )
        assert refused.status_code == 422
        assert "the skill github needs GITHUB_TOKEN" in refused.json()["detail"]
        assert made == [] and asked == ["ada"]
        # Present: given to this process, and nothing it did not declare.
        held["GITHUB_TOKEN"] = "ghp-test"
        answered = agentcore.post(
            "/invocations", headers=as_("ada"), json={"prompt": "Hi"}
        )
        assert answered.json() == {"response": "Heard 1: Hi", "status": "success"}
        assert os.environ["GITHUB_TOKEN"] == "ghp-test"
        assert "OTHER_SECRET" not in os.environ
        assert "GITHUB_TOKEN" in given_names()
        assert len(made) == 1 and asked == ["ada", "ada"]
    finally:
        secrets.use_secrets_reader(None)
        forget_given(["GITHUB_TOKEN"])


def test_an_agent_whose_tavily_is_optional_starts_without_the_key(
    monkeypatch: pytest.MonkeyPatch, deployed: Any, agentcore: TestClient
) -> None:
    """web-researcher names Tavily optional (agentspecs 0.1.24): without the key it is
    not refused, and no key is given to the process."""
    from agent_runtimes.agentcore import secrets

    runtime, made = deployed

    async def from_iam(bearer: str) -> Dict[str, str]:
        return {}

    async def searcher(
        deployment: str, version: Optional[int], bearer: Optional[str]
    ) -> Dict[str, Any]:
        return {
            "spec": STARTS_WITHOUT_TAVILY,
            "code": None,
            "version": 1,
            "agentspec_uid": "app-4",
        }

    monkeypatch.setattr(principal, "_read_from_ai_agents", searcher)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    secrets.use_secrets_reader(from_iam)
    try:
        answered = agentcore.post(
            "/invocations", headers=as_("ada"), json={"prompt": "Hi"}
        )
        assert answered.status_code == 200, answered.text
        assert len(made) == 1
        assert "TAVILY_API_KEY" not in os.environ
    finally:
        secrets.use_secrets_reader(None)


def test_an_agent_that_declares_no_secret_asks_iam_for_none(
    monkeypatch: pytest.MonkeyPatch, deployed: Any, agentcore: TestClient
) -> None:
    from agent_runtimes.agentcore import secrets

    async def never(bearer: str) -> Dict[str, str]:
        raise AssertionError("IAM is asked for no secret")

    async def plain_chat(
        deployment: str, version: Optional[int], bearer: Optional[str]
    ) -> Dict[str, Any]:
        spec = {**ASSISTANT, "id": "chat", "extends": "world-clock:0.0.1"}
        return {"spec": spec, "code": None, "version": 1, "agentspec_uid": "app-3"}

    monkeypatch.setattr(principal, "_read_from_ai_agents", plain_chat)
    secrets.use_secrets_reader(never)
    try:
        said = agentcore.post("/invocations", headers=as_("ada"), json={"prompt": "Hi"})
        assert said.json()["status"] == "success"
    finally:
        secrets.use_secrets_reader(None)


def _principal_of_ada() -> None:
    """The deployment's principal token says its owner is ada, as IAM signs it."""
    import base64
    import json

    def part(value: Dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    token = f"{part({'alg': 'none'})}.{part({'account_uid': 'ada', 'sub': 'principal-7'})}.sig"

    async def principal_of(deployment: str, bearer: str) -> Dict[str, Any]:
        return {
            "access_token": token,
            "expires_in": 3600,
            "principal_uid": "principal-7",
        }

    principal.use_asker(principal_of)
    principal.forget_principal_token(DEPLOYMENT)


#: What the scheduler's tick says woke the session, relayed by ai-agents.
TICK = {
    "kind": "schedule",
    "schedule_uid": "sch-1",
    "run_uid": "run-1",
    "planned_at": "2026-11-12T15:30:00Z",
    "position": 0,
    "cron": "0 7 * * *",
}


def test_a_scheduled_turn_records_what_woke_its_session(
    deployed: Any, agentcore: TestClient
) -> None:
    runtime, _ = deployed
    _principal_of_ada()
    said = agentcore.post(
        "/invocations",
        headers=as_("ada"),
        json={"prompt": "Scan the account", "threadId": UID, "woken_by": TICK},
    )
    assert said.json()["status"] == "success"
    # Asked as said, without what woke it in the run.
    assert runtime.models["notes-assistant"].prompts[-1] == "Scan the account"
    [opened] = runtime.entries("session")
    assert opened["payload"]["woken_by"] == TICK
    assert "woken by its schedule" in opened["summary"]


def test_only_its_owner_says_what_woke_a_session(
    deployed: Any, agentcore: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime, _ = deployed
    _principal_of_ada()

    async def administers(owner: str, bearer: str) -> bool:
        return False

    monkeypatch.setattr(principal, "administers", administers)
    said = agentcore.post(
        "/invocations",
        headers=as_("bob"),
        json={"prompt": "Scan the account", "woken_by": TICK},
    )
    assert said.status_code == 403
    assert not [e for e in runtime.entries("session") if e["payload"].get("woken_by")]


def test_what_woke_a_session_is_an_object(deployed: Any, agentcore: TestClient) -> None:
    said = agentcore.post(
        "/invocations",
        headers=as_("ada"),
        json={"prompt": "Scan the account", "woken_by": "schedule"},
    )
    assert said.status_code == 400
    assert "woken_by" in said.json()["detail"]
