# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who may call an agent's addresses is its deployment's, as it says now.

Someone removed from *People I invite* loses access at once, not when the
runtime restarts. A runtime launched for a deployment
reads its record from ai-agents again when a request comes and the last read is
``POLICY_READ_SECONDS`` old (one read at a time), for every way in at its four
addresses. Somebody removed is refused on their next request after that window, their
sign-ins at the company end once, and a conversation they stream ends. When ai-agents
does not answer, a private deployment answers from its last read for
``POLICY_GRACE_SECONDS``, then admits its owner alone; a public one stays open.

A member of a team or an organization it is shared with is let in at that share's level,
asked of ai-agents (which asks IAM) for each caller; not answered, they are refused.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient
from personal_agent_protocol.company import ApiCall

from agent_runtimes.addresses.access import (
    POLICY_GRACE_SECONDS,
    POLICY_READ_SECONDS,
    AddressAccess,
    AddressPolicy,
    AddressRecordUnread,
    DeploymentPolicy,
    either_token,
)
from agent_runtimes.addresses.accounts import DatalayerAccounts
from agent_runtimes.addresses.addressed import AddressedAgent
from agent_runtimes.addresses.browser_sign_in import COOKIE
from agent_runtimes.addresses.operations import OperationError
from agent_runtimes.addresses.web import web_app
from agent_runtimes.tests.test_addresses import (
    APP,
    AT_ITS_HOST,
    COMPANY,
    HELLO,
    Answers,
    _company_agent,
    _IssuedHere,
    _uid_of,
    _with_an_approved_operation,
    addressed,
)

ACCEPT = {**AT_ITS_HOST, "Accept": "application/json, text/event-stream"}


class _Deployment:
    """The ai-agents record of a deployment, as its runtime reads it, and the clock."""

    def __init__(self, visibility: str = "private", allowed: tuple = ("friend",)):
        self.record: Dict[str, Any] = {
            "uid": "deployment-1",
            "visibility": visibility,
            "owner": {"uid": "owner"},
            "allowed": [{"uid": uid, "level": "execute"} for uid in allowed],
            "groups": [],
            "mcp_clients": False,
        }
        #: What ai-agents says each member of those groups may do, and who it was asked about.
        self.members: Dict[str, str] = {}
        self.asked: List[str] = []
        self.unread = False
        self.reads: List[str] = []
        self.now = 0.0
        self.down = False

    async def read(self, slug: str) -> Dict[str, Any]:
        self.reads.append(slug)
        if self.down:
            raise AddressRecordUnread("ai-agents did not answer")
        return dict(self.record)

    async def read_caller(self, slug: str, uid: str) -> Optional[str]:
        self.asked.append(uid)
        if self.down or self.unread:
            raise AddressRecordUnread("ai-agents did not answer")
        return self.members.get(uid)

    def share(self, *groups: str, **members: str) -> "_Deployment":
        self.record["groups"], self.members = list(groups), members
        return self

    def clock(self) -> float:
        return self.now

    def source(self) -> DeploymentPolicy:
        return DeploymentPolicy(
            "shop",
            self.record,
            read=self.read,
            read_caller=self.read_caller,
            clock=self.clock,
        )

    def allow(self, *uids: str) -> None:
        self.record["allowed"] = [{"uid": uid, "level": "execute"} for uid in uids]

    def later(self, seconds: float = POLICY_READ_SECONDS) -> None:
        self.now += seconds


def _deployed(agent: AddressedAgent, deployment: _Deployment) -> AddressedAgent:
    """``agent``, its access check its deployment's (as ``addressed_in_runtime`` makes it)."""
    old = agent.access
    agent.access = AddressAccess(
        source=deployment.source(),
        key_checker=old.key_checker,
        token_checker=old.token_checker,
    )
    return agent


def _app_agent(deployment: _Deployment) -> AddressedAgent:
    return _deployed(
        addressed(Answers(), APP, key_checker=_uid_of, token_checker=_uid_of),
        deployment,
    )


def _company(deployment: _Deployment, spec: Dict[str, Any] = COMPANY) -> Any:
    """A company deployed, a personal agent's token taken at its addresses
    (``servers.company_of``).
    """
    from agent_runtimes.addresses.servers import pap_token_checker

    agent = _deployed(
        _company_agent(AddressPolicy("public"), spec, _IssuedHere()), deployment
    )
    agent.access.token_checker = either_token(_uid_of, pap_token_checker(agent))
    return agent


# --- somebody removed is refused on their next request, every way in ------------------


@pytest.mark.parametrize(
    "way_in",
    [
        {"X-API-Key": "key-friend"},
        {"Authorization": "Bearer key-friend"},
        {"Authorization": "Bearer the-default"},
        {"cookie": f"{COOKIE}=key-friend"},
    ],
    ids=["API key", "Datalayer token", "personal agent's token", "browser cookie"],
)
def test_somebody_removed_is_refused_on_their_next_request_after_the_window(
    way_in: Dict[str, str],
) -> None:
    deployment = _Deployment()
    agent = _company(deployment)
    with TestClient(web_app(agent)) as client:
        assert client.get("/api/agent", headers=way_in).status_code == 200
        deployment.allow()
        # Within the window it is taken as read: at most POLICY_READ_SECONDS.
        deployment.later(POLICY_READ_SECONDS / 2)
        assert client.get("/api/agent", headers=way_in).status_code == 200
        deployment.later(POLICY_READ_SECONDS / 2)
        refused = client.get("/api/agent", headers=way_in)
        assert refused.status_code == 403
        assert client.get("/api/agent", headers={"X-API-Key": "key-owner"}).is_success


@pytest.mark.parametrize(
    "way_in",
    [
        {"X-API-Key": "key-friend"},
        {"Authorization": "Bearer key-friend"},
        {"Authorization": "Bearer for-the-mcp-server"},
        {"Authorization": "Bearer another-clients"},
    ],
    ids=[
        "API key",
        "Datalayer token",
        "personal agent's token",
        "other MCP client's token",
    ],
)
def test_somebody_removed_is_refused_at_the_companys_mcp_server(
    way_in: Dict[str, str],
) -> None:
    from agent_runtimes.addresses.mcp import mcp_app

    deployment = _Deployment()
    agent = _company(deployment)
    agent.mcp_clients = True
    with TestClient(mcp_app(agent)) as client:
        assert client.post("/mcp", json=HELLO, headers={**ACCEPT, **way_in}).is_success
        deployment.allow()
        deployment.later()
        refused = client.post("/mcp", json=HELLO, headers={**ACCEPT, **way_in})
        assert refused.status_code == 403


@pytest.mark.asyncio
async def test_another_mcp_client_of_somebody_removed_is_refused_its_tools() -> None:
    from agent_runtimes.addresses.mcp import mcp_client_caller

    deployment = _Deployment()
    agent = _company(deployment)
    agent.mcp_clients = True
    theirs = {"Authorization": "Bearer another-clients"}
    assert (await mcp_client_caller(agent, theirs)).uid == "friend"  # type: ignore[union-attr]
    deployment.allow()
    deployment.later()
    with pytest.raises(OperationError) as refused:
        await mcp_client_caller(agent, theirs)
    assert refused.value.status == 403


@pytest.mark.asyncio
async def test_a_personal_agent_of_somebody_removed_is_proposed_nothing() -> None:
    from agent_runtimes.poppy.company import ApprovedOperationsApi

    deployment = _Deployment()
    api = ApprovedOperationsApi(_company(deployment, _with_an_approved_operation()))
    call = ApiCall(
        method="POST",
        path="/quote",
        query={},
        body={"items": [1]},
        account_id="friend",
        scopes=("orders:read",),
        client_id="https://atlas.example/agent",
    )
    assert (await api.handle(call)).operation is not None
    deployment.allow()
    deployment.later()
    assert (await api.handle(call)).status == 403


# --- added, turned private --------------------------------------------------------------


@pytest.mark.asyncio
async def test_somebody_added_is_admitted_after_the_window() -> None:
    deployment = _Deployment()
    access = _app_agent(deployment).access
    with pytest.raises(OperationError) as refused:
        await access.admit({"X-API-Key": "key-other"})
    assert refused.value.status == 403
    deployment.allow("friend", "other")
    deployment.later()
    assert (await access.admit({"X-API-Key": "key-other"})).uid == "other"


def test_a_public_deployment_turned_private_refuses_anybody_unnamed() -> None:
    deployment = _Deployment("public")
    agent = _app_agent(deployment)
    with TestClient(web_app(agent)) as client:
        assert client.get("/api/agent").json()["visibility"] == "public"
        deployment.record["visibility"] = "private"
        deployment.later()
        assert client.get("/api/agent").status_code == 401
        mine = client.get("/api/agent", headers={"X-API-Key": "key-owner"})
        assert mine.json()["visibility"] == "private"


# --- ai-agents does not answer ----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_private_deployment_answers_from_its_last_read_within_the_grace() -> (
    None
):
    deployment = _Deployment()
    access = _app_agent(deployment).access
    deployment.down = True
    deployment.later(POLICY_GRACE_SECONDS)
    assert (await access.admit({"X-API-Key": "key-friend"})).uid == "friend"
    assert len(deployment.reads) == 1


@pytest.mark.asyncio
async def test_after_the_grace_a_private_deployment_admits_its_owner_alone() -> None:
    deployment = _Deployment()
    access = _app_agent(deployment).access
    deployment.down = True
    deployment.later(POLICY_GRACE_SECONDS + 1)
    with pytest.raises(OperationError) as refused:
        await access.admit({"X-API-Key": "key-friend"})
    assert refused.value.status == 403
    assert (await access.admit({"X-API-Key": "key-owner"})).uid == "owner"
    # ai-agents answers again: the people allowed are let in again.
    deployment.down = False
    deployment.later()
    assert (await access.admit({"X-API-Key": "key-friend"})).uid == "friend"


@pytest.mark.asyncio
async def test_a_public_deployment_stays_open_while_ai_agents_does_not_answer() -> None:
    deployment = _Deployment("public")
    access = _app_agent(deployment).access
    deployment.down = True
    deployment.later(POLICY_GRACE_SECONDS * 10)
    assert (await access.admit({})).kind == "anonymous"


@pytest.mark.asyncio
async def test_an_outage_ends_no_sign_in() -> None:
    """The fallback refuses at the addresses; it is no removal."""
    deployment = _Deployment()
    access = _app_agent(deployment).access
    deployment.down = True
    deployment.later(POLICY_GRACE_SECONDS + 1)
    assert await DatalayerAccounts(access).signed_out_before("friend") is None


# --- a removed person's sign-ins and streams end ---------------------------------------


class _Service:
    """The SDK's company service, as far as ending sign-ins goes."""

    def __init__(self, sign_ins: List[tuple[str, str]]) -> None:
        self.sign_ins = list(sign_ins)
        self.disconnected: List[tuple[str, str]] = []

    async def open_work(self) -> Any:
        from types import SimpleNamespace

        return SimpleNamespace(sign_ins=tuple(self.sign_ins))

    async def disconnect(self, client_id: str, account_id: str) -> int:
        self.disconnected.append((client_id, account_id))
        self.sign_ins.remove((client_id, account_id))
        return 1


@pytest.mark.asyncio
async def test_a_removed_persons_sign_ins_are_ended_once() -> None:
    from types import SimpleNamespace

    from agent_runtimes.addresses.servers import CompanyAsDeployed

    deployment = _Deployment()
    agent = _company(deployment)
    service = _Service(
        [
            ("https://atlas.example/agent", "friend"),
            ("mcpc_Yx2b7Qd_Kp8mR3vT1nWc4A", "friend"),
            ("https://atlas.example/agent", "owner"),
        ]
    )
    agent.company = SimpleNamespace(service=service)
    deployed = CompanyAsDeployed(agent, "agent-1")
    deployment.later()
    await deployed.current()
    assert service.disconnected == []
    deployment.allow()
    deployment.later()
    await deployed.current()
    assert service.disconnected == [
        ("https://atlas.example/agent", "friend"),
        ("mcpc_Yx2b7Qd_Kp8mR3vT1nWc4A", "friend"),
    ]
    # Read again, unchanged: nothing more is ended.
    deployment.later()
    await deployed.current()
    assert len(service.disconnected) == 2 and len(deployment.reads) == 3


@pytest.mark.asyncio
async def test_the_sdk_is_told_a_removed_persons_sign_ins_are_over() -> None:
    deployment = _Deployment()
    accounts = DatalayerAccounts(_app_agent(deployment).access)
    assert await accounts.signed_out_before("friend") is None
    deployment.allow()
    deployment.later()
    assert await accounts.signed_out_before("friend") is not None
    assert await accounts.signed_out_before("owner") is None


def test_a_conversation_streamed_by_somebody_removed_ends_at_its_next_event() -> None:
    """At its agent host, over A2A: the stream closes, nothing more of it is sent."""
    from starlette.applications import Starlette
    from starlette.responses import StreamingResponse
    from starlette.routing import Route

    from agent_runtimes.addresses.agent_host import AgentHost

    deployment = _Deployment()
    agent = _app_agent(deployment)

    async def events() -> Any:
        for event in (b"one\n", b"two\n", b"three\n"):
            yield event
            # Its owner removes them while the stream is open.
            deployment.allow()
            deployment.later()

    async def a2a(_: Any) -> StreamingResponse:
        return StreamingResponse(events(), media_type="text/event-stream")

    main = Starlette(routes=[Route("/{rest:path}", a2a, methods=["POST"])])
    client = TestClient(AgentHost(main, agent, "shop-agent"))
    headers = {"host": "shop.agent.datalayer.ai", "X-API-Key": "key-friend"}
    with client.stream("POST", "/a2a/", headers=headers, json={}) as streamed:
        assert streamed.status_code == 200
        assert b"".join(streamed.iter_bytes()) == b"one\n"
    assert client.post("/a2a/", headers=headers, json={}).status_code == 403


# --- the one reader of the record -------------------------------------------------------


@pytest.mark.asyncio
async def test_reads_are_one_at_a_time_and_at_most_one_a_window() -> None:
    deployment = _Deployment()
    gate = asyncio.Event()
    reads: List[str] = []

    async def slow(slug: str) -> Dict[str, Any]:
        reads.append(slug)
        await gate.wait()
        return dict(deployment.record)

    source = DeploymentPolicy(
        "shop",
        deployment.record,
        read=slow,
        read_caller=deployment.read_caller,
        clock=deployment.clock,
    )
    access = AddressAccess(source=source)
    deployment.later()
    waiting = [asyncio.create_task(access.current_policy()) for _ in range(5)]
    await asyncio.sleep(0)
    gate.set()
    await asyncio.gather(*waiting)
    assert reads == ["shop"]
    deployment.later(POLICY_READ_SECONDS - 1)
    await access.current_policy()
    assert reads == ["shop"]
    deployment.later(1)
    await access.current_policy()
    assert reads == ["shop", "shop"]


@pytest.mark.asyncio
async def test_a_failed_read_is_not_asked_again_within_the_window() -> None:
    deployment = _Deployment()
    access = _app_agent(deployment).access
    deployment.down = True
    deployment.later()
    await access.current_policy()
    await access.current_policy()
    assert len(deployment.reads) == 1


@pytest.mark.asyncio
async def test_the_mcp_clients_switch_follows_the_same_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.addresses import servers

    built: List[bool] = []

    def build(addressed_agent: AddressedAgent, agent_id: str) -> Any:
        built.append(addressed_agent.mcp_clients)
        return f"company-{len(built)}"

    monkeypatch.setattr(servers, "build_company_of", build)
    deployment = _Deployment()
    agent = _company(deployment)
    agent.company = "company-0"
    deployed = servers.CompanyAsDeployed(agent, "agent-1")
    deployment.record["mcp_clients"] = True
    # Taken as read within the window: nothing is asked.
    assert await deployed.current() == "company-0" and deployment.reads == []
    deployment.later()
    assert await deployed.current() == "company-1"
    assert (agent.mcp_clients, built, deployment.reads) == (True, [True], ["shop"])
    # Unchanged: read again, not built again.
    deployment.later()
    assert await deployed.current() == "company-1" and built == [True]
    # Not read: it answers as it did.
    deployment.down = True
    deployment.later()
    assert await deployed.current() == "company-1" and agent.mcp_clients is True
    # Turned off: built again without it.
    deployment.down = False
    deployment.record["mcp_clients"] = False
    deployment.later()
    assert await deployed.current() == "company-2"
    assert (agent.mcp_clients, built) == (False, [True, False])


@pytest.mark.asyncio
async def test_an_agent_served_without_a_deployment_keeps_its_configuration() -> None:
    policy = AddressPolicy("private", owner_uid="owner")
    access = AddressAccess(policy, key_checker=_uid_of)
    assert access.source is None
    assert await access.current_policy() is policy
    assert await DatalayerAccounts(access).signed_out_before("friend") is None
    with pytest.raises(ValueError):
        AddressAccess(policy, source=_Deployment().source())


# --- a team and an organization it is shared with ---------------------------------------


def _agent_host(deployment: _Deployment) -> TestClient:
    """The agent host it has: the page, the session API and ``/a2a/`` behind one door."""
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route

    from agent_runtimes.addresses.agent_host import AgentHost

    async def behind(_: Any) -> PlainTextResponse:
        return PlainTextResponse("inside")

    main = Starlette(routes=[Route("/{rest:path}", behind, methods=["GET", "POST"])])
    return TestClient(AgentHost(main, _app_agent(deployment), "shop-agent"))


def _called(client: TestClient, path: str, uid: str) -> int:
    headers = {"host": "shop.agent.datalayer.ai", "X-API-Key": f"key-{uid}"}
    return client.post(path, headers=headers, json={}).status_code


SESSIONS = "/api/v1/agents/shop-agent/sessions"


@pytest.mark.parametrize("group", ["team-1", "org-1"])
@pytest.mark.parametrize("path", ["/page", SESSIONS, "/a2a/"])
def test_a_member_of_what_it_is_shared_with_is_let_in_at_its_agent_host(
    group: str, path: str
) -> None:
    deployment = _Deployment(allowed=()).share(group, friend="execute")
    client = _agent_host(deployment)
    assert _called(client, path, "friend") == 200
    # Somebody of another team: ai-agents says they may do nothing.
    assert _called(client, path, "other") == 403
    assert _called(client, path, "owner") == 200
    assert deployment.asked == ["friend", "other"]


@pytest.mark.parametrize("path", ["/page", SESSIONS, "/a2a/"])
def test_a_former_member_is_refused_after_the_window(path: str) -> None:
    deployment = _Deployment(allowed=()).share("team-1", friend="execute")
    client = _agent_host(deployment)
    assert _called(client, path, "friend") == 200
    deployment.members.clear()
    deployment.later(POLICY_READ_SECONDS / 2)
    assert _called(client, path, "friend") == 200
    deployment.later(POLICY_READ_SECONDS / 2)
    assert _called(client, path, "friend") == 403


def test_a_team_it_is_no_longer_shared_with_is_refused() -> None:
    deployment = _Deployment(allowed=()).share("team-1", friend="execute")
    client = _agent_host(deployment)
    assert _called(client, "/page", "friend") == 200
    deployment.share()
    deployment.later()
    assert _called(client, "/page", "friend") == 403


@pytest.mark.parametrize("named", [True, False], ids=["by name", "by team"])
def test_a_view_only_share_opens_the_page_and_asks_nothing(named: bool) -> None:
    from agent_runtimes.addresses.mcp import mcp_app

    deployment = _Deployment(allowed=())
    if named:
        deployment.record["allowed"] = [{"uid": "friend", "level": "view"}]
    else:
        deployment.share("team-1", friend="view")
    client = _agent_host(deployment)
    assert _called(client, "/page", "friend") == 200
    assert _called(client, "/a2a/", "friend") == 403
    access = _app_agent(deployment).access
    with pytest.raises(OperationError) as refused:
        asyncio.run(access.admit({"X-API-Key": "key-friend"}))
    assert (refused.value.status, refused.value.detail) == (
        403,
        "Its owner lets you see it, not talk to it.",
    )
    agent = _company(deployment)
    agent.mcp_clients = True
    with TestClient(mcp_app(agent)) as mcp:
        headers = {**ACCEPT, "Authorization": "Bearer key-friend"}
        assert mcp.post("/mcp", json=HELLO, headers=headers).status_code == 403


def test_a_member_named_at_view_talks_with_their_teams_level() -> None:
    deployment = _Deployment(allowed=()).share("team-1", friend="execute")
    deployment.record["allowed"] = [{"uid": "friend", "level": "view"}]
    assert _called(_agent_host(deployment), "/a2a/", "friend") == 200


def test_a_member_is_let_in_at_the_companys_mcp_server() -> None:
    from agent_runtimes.addresses.mcp import mcp_app

    deployment = _Deployment(allowed=()).share("team-1", friend="execute")
    agent = _company(deployment)
    agent.mcp_clients = True
    with TestClient(mcp_app(agent)) as client:
        for token in ("key-friend", "for-the-mcp-server", "another-clients"):
            headers = {**ACCEPT, "Authorization": f"Bearer {token}"}
            assert client.post("/mcp", json=HELLO, headers=headers).is_success, token
        deployment.members.clear()
        deployment.later()
        for token in ("key-friend", "for-the-mcp-server", "another-clients"):
            headers = {**ACCEPT, "Authorization": f"Bearer {token}"}
            assert client.post("/mcp", json=HELLO, headers=headers).status_code == 403


def test_memberships_not_read_lets_no_member_in_and_everybody_named() -> None:
    deployment = _Deployment().share("team-1", other="execute")
    deployment.unread = True
    client = _agent_host(deployment)
    assert _called(client, "/page", "other") == 503
    assert _called(client, "/a2a/", "other") == 503
    assert _called(client, "/page", "friend") == 200
    assert _called(client, "/page", "owner") == 200
    # Not remembered: they are let in as soon as it is answered.
    deployment.unread = False
    assert _called(client, "/page", "other") == 200


def test_ai_agents_down_lets_no_member_in_past_the_window() -> None:
    deployment = _Deployment(allowed=()).share("team-1", friend="execute")
    client = _agent_host(deployment)
    assert _called(client, "/page", "friend") == 200
    deployment.down = True
    deployment.later()
    assert _called(client, "/page", "friend") == 503
    deployment.later(POLICY_GRACE_SECONDS + 1)
    assert _called(client, "/page", "friend") == 403
    assert _called(client, "/page", "owner") == 200


@pytest.mark.asyncio
async def test_a_members_sign_ins_end_when_they_leave_and_not_in_an_outage() -> None:
    from types import SimpleNamespace

    from agent_runtimes.addresses.servers import CompanyAsDeployed

    deployment = _Deployment(allowed=("other",)).share("team-1", friend="execute")
    agent = _company(deployment)
    accounts = DatalayerAccounts(agent.access)
    client_id = "https://atlas.example/agent"
    service = _Service([(client_id, "friend"), (client_id, "other")])
    agent.company = SimpleNamespace(service=service)
    deployed = CompanyAsDeployed(agent, "agent-1")
    # Somebody named is removed: theirs end, the member's do not.
    deployment.allow()
    deployment.later()
    await deployed.current()
    assert service.disconnected == [(client_id, "other")]
    assert await accounts.signed_out_before("friend") is None
    deployment.unread = True
    deployment.later()
    assert await accounts.signed_out_before("friend") is None
    deployment.unread = False
    deployment.members.clear()
    assert await accounts.signed_out_before("friend") is not None
    # The team is no longer shared with: the member's sign-ins end with it.
    deployment.share()
    deployment.later()
    await deployed.current()
    assert service.disconnected[-1] == (client_id, "friend")


@pytest.mark.asyncio
async def test_what_a_caller_may_do_is_asked_of_ai_agents_with_the_runtimes_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.addresses import access

    asked: List[tuple[str, str]] = []
    said: Dict[str, Any] = {"success": True, "level": "execute"}

    async def address_asked(slug: str, path: str = "") -> tuple[str, Dict[str, Any]]:
        asked.append((slug, path))
        return "deployment-1", said

    monkeypatch.setattr(access, "_address_asked", address_asked)
    assert await access.read_caller_level("shop", "a/b") == "execute"
    assert asked == [("shop", "/callers/a%2Fb")]
    said["level"] = ""
    assert await access.read_caller_level("shop", "friend") is None
    said.pop("level")
    with pytest.raises(AddressRecordUnread):
        await access.read_caller_level("shop", "friend")
