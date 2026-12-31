# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent the platform runs signs in to the Datalayer MCP server with its runtime's key.

The key is made in memory, registered once with ai-agents, and signs the
assertion of each sign-in: one every five minutes at most, renewed a minute
before the token ends. Each MCP call carries the token and a proof of the
key. Nothing of the key, an assertion or a token reaches a file or a log.
"""

from __future__ import annotations

import asyncio
import base64
import builtins
import logging
import os
import pickle
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from agent_teams.mentions import proofs

from agent_runtimes.agents import principal
from agent_runtimes.guardrails import managed_policies
from agent_runtimes.mcp import datalayer_gateway
from agent_runtimes.mcp.auth import agent_key
from agent_runtimes.mcp.auth.machine import CLIENT_ASSERTION_TYPE, MachineAuthError

AGENT = "01M8P53TTBQCWPW690WYN6S5HM"
IAM = "https://iam.test"
ISSUER = f"{IAM}/api/iam/v1/oauth"
TOKEN_ENDPOINT = f"{ISSUER}/token"
MCP = "https://mcp.test/mcp"


class Platform:
    """The identity service and ai-agents, in memory: what each was sent, and what it answers."""

    def __init__(self) -> None:
        self.now = 1_800_000_000.0
        self.registered: list[dict[str, str]] = []
        self.requests: list[httpx.Request] = []
        self.token_type = "DPoP"
        self.refuse: list[tuple[int, dict[str, str]]] = []
        self.issued: list[str] = []
        self.delay = 0.0

    def clock(self) -> float:
        return self.now

    async def register(self, jwk: dict[str, str]) -> None:
        self.registered.append(dict(jwk))

    async def answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.refuse:
            status, body = self.refuse.pop(0)
            return httpx.Response(status, json=body)
        token = f"token-{len(self.issued) + 1}-" + "t" * 40
        self.issued.append(token)
        return httpx.Response(
            200,
            json={
                "access_token": token,
                "token_type": self.token_type,
                "expires_in": 300,
                "scope": agent_key.TEAM_SCOPES,
                "refresh_token": "never-kept",
            },
        )

    def sign_in(self) -> agent_key.AgentSignIn:
        return agent_key.AgentSignIn(
            agent_uid=AGENT,
            iam_url=IAM + "/",
            resource=MCP + "?only=teams",
            register=self.register,
            transport=httpx.MockTransport(self.answer),
            clock=self.clock,
        )

    def form(self, index: int = -1) -> dict[str, str]:
        sent = parse_qs(self.requests[index].content.decode())
        return {name: values[0] for name, values in sent.items()}


@pytest.fixture
def platform() -> Platform:
    return Platform()


def _verified(token: str, **options: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """A JWS that carries its own key: its header and its claims, the signature checked with that key."""
    header = jwt.get_unverified_header(token)
    key = jwt.PyJWK.from_dict(header["jwk"]).key
    claims = jwt.decode(
        token,
        key,
        algorithms=["EdDSA"],
        options={
            "verify_aud": False,
            "verify_exp": False,
            "verify_iat": False,
            **options,
        },
    )
    return header, claims


# --- the assertion ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_assertion_names_the_agent_the_issuer_and_five_minutes(
    platform: Platform,
) -> None:
    sign_in = platform.sign_in()
    await sign_in.token()
    sent = platform.form()
    assert sent["grant_type"] == "client_credentials"
    assert sent["client_assertion_type"] == CLIENT_ASSERTION_TYPE
    assert sent["client_id"] == f"agent:{AGENT}"
    # One resource, the MCP server without its query, and the two team scopes.
    assert sent["resource"] == MCP and sent["scope"] == "teams:read teams:message"
    assert "client_secret" not in sent
    assert str(platform.requests[-1].url) == TOKEN_ENDPOINT
    header, claims = _verified(sent["client_assertion"])
    assert header["alg"] == "EdDSA"
    assert header["jwk"] == {"kty": "OKP", "crv": "Ed25519", "x": header["jwk"]["x"]}
    assert proofs.thumbprint(header["jwk"]) == sign_in.jkt
    assert claims["iss"] == claims["sub"] == f"agent:{AGENT}"
    assert claims["aud"] == ISSUER
    assert claims["iat"] == int(platform.now)
    assert 0 < claims["exp"] - claims["iat"] <= 300
    assert isinstance(claims["jti"], str) and len(claims["jti"]) >= 16
    assert set(claims) == {"iss", "sub", "aud", "iat", "exp", "jti"}


@pytest.mark.asyncio
async def test_each_assertion_is_used_once(platform: Platform) -> None:
    sign_in = platform.sign_in()
    await sign_in.token()
    sign_in.forget()
    await sign_in.token()
    first, second = (
        _verified(platform.form(index)["client_assertion"])[1] for index in (0, 1)
    )
    assert first["jti"] != second["jti"]


@pytest.mark.asyncio
async def test_the_token_request_carries_a_proof_of_the_same_key(
    platform: Platform,
) -> None:
    sign_in = platform.sign_in()
    await sign_in.token()
    header, claims = _verified(platform.requests[-1].headers["DPoP"])
    assert (
        header["typ"] == "dpop+jwt" and proofs.thumbprint(header["jwk"]) == sign_in.jkt
    )
    assert claims["htm"] == "POST" and claims["htu"] == TOKEN_ENDPOINT
    assert claims["iat"] == int(platform.now) and claims["jti"]
    assert "ath" not in claims


def test_a_sign_in_names_its_agent_the_identity_service_and_the_server(
    platform: Platform,
) -> None:
    asked: dict[str, Any] = {
        "agent_uid": AGENT,
        "iam_url": IAM,
        "resource": MCP,
        "register": platform.register,
    }
    for missing in ({"agent_uid": ""}, {"iam_url": " "}, {"resource": ""}):
        with pytest.raises(MachineAuthError):
            agent_key.AgentSignIn(**{**asked, **missing})


# --- kept, and renewed a minute before its end -------------------------------------------------


@pytest.mark.asyncio
async def test_one_sign_in_serves_every_call_until_a_minute_before_the_end(
    platform: Platform,
) -> None:
    sign_in = platform.sign_in()
    first = await sign_in.token()
    for _ in range(50):
        assert await sign_in.token() is first
    assert len(platform.requests) == 1 and len(platform.registered) == 1
    assert first.expires_at == platform.now + 300 and first.refresh_token is None
    # A minute and a second before its end: still the one held.
    platform.now += 300 - agent_key.RENEW_BEFORE_SECONDS - 1
    assert await sign_in.token() is first
    # A minute before its end: asked again, with the key registered once.
    platform.now += 1
    renewed = await sign_in.token()
    assert renewed is not first and renewed.access_token == platform.issued[1]
    assert len(platform.requests) == 2 and len(platform.registered) == 1
    assert await sign_in.token() is renewed


@pytest.mark.asyncio
async def test_calls_that_arrive_together_sign_in_once(platform: Platform) -> None:
    platform.delay = 0.02
    sign_in = platform.sign_in()
    tokens = await asyncio.gather(*(sign_in.token() for _ in range(20)))
    assert len({token.access_token for token in tokens}) == 1
    assert len(platform.requests) == 1 and len(platform.registered) == 1


@pytest.mark.asyncio
async def test_a_key_ai_agents_forgot_is_registered_again_once(
    platform: Platform,
) -> None:
    sign_in = platform.sign_in()
    platform.refuse = [
        (
            401,
            {
                "error": "invalid_client",
                "error_description": "This key is no machine's.",
            },
        )
    ]
    token = await sign_in.token()
    assert token.access_token == platform.issued[0]
    assert (
        len(platform.registered) == 2
        and platform.registered[0] == platform.registered[1]
    )
    # Refused again: said, with no third request.
    sign_in.forget()
    platform.refuse = [
        (401, {"error": "invalid_client"}),
        (401, {"error": "invalid_client", "error_description": "Still no."}),
    ]
    before = len(platform.requests)
    with pytest.raises(MachineAuthError) as refused:
        await sign_in.token()
    assert len(platform.requests) == before + 2
    assert "invalid_client: Still no." in str(
        refused.value
    ) and f"agent:{AGENT}" in str(refused.value)


@pytest.mark.asyncio
async def test_a_refusal_says_why_and_carries_nothing_signed(
    platform: Platform,
) -> None:
    sign_in = platform.sign_in()
    platform.refuse = [
        (
            403,
            {
                "error": "unauthorized_client",
                "error_description": "The account is suspended.",
            },
        )
    ]
    with pytest.raises(MachineAuthError) as refused:
        await sign_in.token()
    said = str(refused.value)
    assert "unauthorized_client: The account is suspended." in said
    assert platform.form()["client_assertion"] not in said
    assert platform.requests[-1].headers["DPoP"] not in said
    # Nothing is held of a refusal: the next call signs in.
    assert (await sign_in.token()).access_token == platform.issued[0]


@pytest.mark.asyncio
async def test_a_key_that_is_not_registered_signs_nothing(platform: Platform) -> None:
    async def refused(jwk: dict[str, str]) -> None:
        raise MachineAuthError(
            "ai-agents did not keep this runtime's key (403): not its agent"
        )

    sign_in = platform.sign_in()
    sign_in._register = refused
    with pytest.raises(MachineAuthError, match="not its agent"):
        await sign_in.token()
    assert platform.requests == []


@pytest.mark.asyncio
async def test_an_answer_with_no_token_or_no_end_is_refused(platform: Platform) -> None:
    async def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"access_token": "t" * 40})

    sign_in = platform.sign_in()
    sign_in._transport = httpx.MockTransport(answer)
    with pytest.raises(MachineAuthError):
        await sign_in.token()


# --- each MCP call ---------------------------------------------------------------------------


def _mcp(
    platform: Platform, sign_in: agent_key.AgentSignIn, statuses: list[int]
) -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    calls: list[httpx.Request] = []

    async def server(request: httpx.Request) -> httpx.Response:
        # As it was sent: a call made once more is the same request, signed again.
        calls.append(
            httpx.Request(request.method, request.url, headers=request.headers)
        )
        return httpx.Response(statuses.pop(0) if statuses else 200, json={})

    return httpx.AsyncClient(
        auth=agent_key.AgentKeyAuth(sign_in), transport=httpx.MockTransport(server)
    ), calls


@pytest.mark.asyncio
async def test_each_call_carries_the_token_and_a_new_proof_of_the_key(
    platform: Platform,
) -> None:
    sign_in = platform.sign_in()
    client, calls = _mcp(platform, sign_in, [])
    url = MCP + "?only=teams"
    async with client:
        await client.post(url, json={"method": "tools/list"})
        await client.post(url, json={"method": "tools/call"})
    token = platform.issued[0]
    seen = proofs.ReplaySet()
    for call in calls:
        assert call.headers["Authorization"] == f"DPoP {token}"
        proof = proofs.verify_http_proof(
            call.headers["DPoP"],
            method="POST",
            url=url,
            token=token,
            jkt=sign_in.jkt,
            now=platform.now,
        )
        assert not seen.seen(proof.replay_key)
    # Nothing was asked of anybody for the second call: one sign-in, two local signatures.
    assert len(platform.requests) == 1 and len(calls) == 2


@pytest.mark.asyncio
async def test_a_token_that_is_not_bound_is_sent_as_a_bearer_with_no_proof(
    platform: Platform,
) -> None:
    platform.token_type = "Bearer"
    sign_in = platform.sign_in()
    client, calls = _mcp(platform, sign_in, [])
    async with client:
        await client.post(MCP, json={})
    assert calls[0].headers["Authorization"] == f"Bearer {platform.issued[0]}"
    assert "DPoP" not in calls[0].headers


@pytest.mark.asyncio
async def test_a_refused_token_is_dropped_and_the_call_made_once_more(
    platform: Platform,
) -> None:
    sign_in = platform.sign_in()
    client, calls = _mcp(platform, sign_in, [401])
    async with client:
        answered = await client.post(MCP, json={})
    assert answered.status_code == 200
    assert [call.headers["Authorization"] for call in calls] == [
        f"DPoP {token}" for token in platform.issued
    ]
    assert (
        len(platform.issued) == 2
        and calls[0].headers["DPoP"] != calls[1].headers["DPoP"]
    )
    # Refused twice: answered as it is, with no third call.
    client, calls = _mcp(platform, sign_in, [401, 401])
    async with client:
        assert (await client.post(MCP, json={})).status_code == 401
    assert len(calls) == 2


def test_a_blocking_client_is_refused(platform: Platform) -> None:
    with (
        pytest.raises(RuntimeError),
        httpx.Client(auth=agent_key.AgentKeyAuth(platform.sign_in())) as client,
    ):
        client.get(MCP)


# --- the key never touches the disk or a log -----------------------------------------------------


@pytest.mark.asyncio
async def test_the_key_never_touches_the_disk_or_a_log(
    platform: Platform, monkeypatch: Any, tmp_path: Any, caplog: Any
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    written: list[str] = []
    real_open, real_os_open = builtins.open, os.open

    def spied_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if any(flag in mode for flag in "wax+"):
            written.append(str(file))
        return real_open(file, mode, *args, **kwargs)

    def spied_os_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            written.append(str(path))
        return real_os_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spied_open)
    monkeypatch.setattr(os, "open", spied_os_open)
    environment = dict(os.environ)
    with caplog.at_level(logging.DEBUG):
        sign_in = platform.sign_in()
        client, calls = _mcp(platform, sign_in, [401])
        async with client:
            await client.post(MCP, json={})
        platform.refuse = [
            (401, {"error": "invalid_client"}),
            (400, {"error": "invalid_dpop_proof", "error_description": "No."}),
        ]
        sign_in.forget()
        with pytest.raises(MachineAuthError) as refused:
            await sign_in.token()
    assert written == [] and list(tmp_path.iterdir()) == []
    seed = sign_in._key._key.seed()
    secrets_of_it = [
        seed.hex(),
        base64.urlsafe_b64encode(seed).rstrip(b"=").decode(),
        base64.b64encode(seed).decode(),
        *platform.issued,
        *(
            platform.form(index)["client_assertion"]
            for index in range(len(platform.requests))
        ),
        *(request.headers["DPoP"] for request in platform.requests),
        *(call.headers["DPoP"] for call in calls),
    ]
    shown = (
        caplog.text
        + repr(sign_in)
        + repr(sign_in._key)
        + str(refused.value)
        + repr(agent_key.AgentKeyAuth(sign_in).__dict__)
    )
    for secret in secrets_of_it:
        assert secret not in shown
    # What a log does say of the key is its thumbprint.
    assert sign_in.jkt in caplog.text
    # Nor the environment, which a harness or a kernel would inherit.
    assert dict(os.environ) == environment
    assert not any(
        secret in value for value in os.environ.values() for secret in secrets_of_it
    )
    # The public half alone was registered.
    assert all(
        sent == sign_in._key.jwk and "d" not in sent for sent in platform.registered
    )
    with pytest.raises(TypeError):
        pickle.dumps(sign_in._key)


def test_a_new_process_makes_a_new_key(platform: Platform) -> None:
    assert platform.sign_in().jkt != platform.sign_in().jkt


# --- this runtime's sign-in, and the toolset that uses it ---------------------------------------


@pytest.fixture
def runtime(monkeypatch: Any) -> Any:
    """
    Make a runtime launched for a deployment, running an agent of the platform's.

    Yields
    ------
    None
        While the test runs; the sign-in is forgotten after it.
    """
    monkeypatch.setenv(managed_policies.AGENT_UID_VARIABLE, AGENT)
    monkeypatch.setenv("DATALAYER_IAM_URL", IAM)
    monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", MCP)
    monkeypatch.setitem(principal._PROOF, "token", "the-proof")
    monkeypatch.setitem(principal._PROOF, "deployment_uid", "01DEPLOYMENT")
    monkeypatch.setitem(principal._PROOF, "ai_agents_url", "https://ai-agents.test")
    agent_key.forget_sign_in()
    yield
    agent_key.forget_sign_in()


def test_a_runtime_that_runs_no_agent_of_the_platforms_signs_in_as_nobody(
    monkeypatch: Any,
) -> None:
    agent_key.forget_sign_in()
    monkeypatch.delenv(managed_policies.AGENT_UID_VARIABLE, raising=False)
    assert agent_key.sign_in_of_this_runtime() is None
    # An agent's uid and no proof of a launch: nothing to register a key with.
    monkeypatch.setenv(managed_policies.AGENT_UID_VARIABLE, AGENT)
    monkeypatch.setattr(principal, "_PROOF", {})
    assert agent_key.sign_in_of_this_runtime() is None
    assert datalayer_gateway.team_toolset() is None
    agent_key.warm_up()


def test_a_runtime_holds_one_sign_in_for_its_agent(runtime: Any) -> None:
    sign_in = agent_key.sign_in_of_this_runtime()
    assert sign_in is not None and sign_in is agent_key.sign_in_of_this_runtime()
    assert sign_in.client_id == f"agent:{AGENT}"
    assert sign_in.issuer == ISSUER and sign_in.resource == MCP


@pytest.mark.asyncio
async def test_the_key_is_registered_with_the_runtimes_proof_at_the_ai_agents_it_knew(
    runtime: Any, monkeypatch: Any
) -> None:
    sent: list[httpx.Request] = []

    async def ai_agents(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(
            200 if len(sent) == 1 else 403,
            json={"success": True, "detail": "This runtime does not run that agent."},
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        agent_key.httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(ai_agents)),
    )
    register = agent_key._register_with_ai_agents(AGENT, "01DEPLOYMENT")
    key = agent_key.AgentKey()
    await register(key.jwk)
    request = sent[0]
    assert request.method == "PUT"
    assert (
        str(request.url)
        == f"https://ai-agents.test/api/ai-agents/v1/machines/agents/{AGENT}/key"
    )
    assert (
        request.headers[principal.RUNTIME_PROOF_HEADER] == "the-proof"
        and "Authorization" not in request.headers
    )
    import json

    assert json.loads(request.content) == {
        "deployment_uid": "01DEPLOYMENT",
        "jwk": key.jwk,
    }
    with pytest.raises(MachineAuthError, match="does not run that agent") as refused:
        await register(key.jwk)
    assert "the-proof" not in str(refused.value)
    # Without its proof, nothing is sent.
    monkeypatch.setitem(principal._PROOF, "token", "")
    with pytest.raises(MachineAuthError):
        await register(key.jwk)
    assert len(sent) == 2


def _gateway_clients(monkeypatch: Any) -> list[dict[str, Any]]:
    made: list[dict[str, Any]] = []

    def client(**kwargs: Any) -> httpx.AsyncClient:
        made.append(kwargs)
        return httpx.AsyncClient(headers=kwargs.get("headers"), auth=kwargs.get("auth"))

    monkeypatch.setattr(datalayer_gateway, "tracing_client", client)
    return made


def _url(toolset: Any) -> str:
    return str(toolset.client.transport.url)


def test_the_team_tools_are_reached_as_the_agent_and_never_with_a_persons_token(
    runtime: Any, monkeypatch: Any
) -> None:
    made = _gateway_clients(monkeypatch)
    chart = SimpleNamespace(id="chart")
    toolsets = datalayer_gateway.toolsets_for_the_run(
        [chart, SimpleNamespace(id="datalayer")],
        "persons-token",
        conversation="conversation-1",
    )
    assert toolsets[0] is chart and [str(toolset.id) for toolset in toolsets[1:]] == [
        "datalayer",
        "datalayer-teams",
    ]
    # With the person's token: every tool of the gateway but the team tools.
    assert _url(toolsets[1]) == f"{MCP}?without=teams"
    assert (
        made[0]["headers"]["Authorization"] == "Bearer persons-token"
        and "auth" not in made[0]
    )
    # The team tools alone, signed in with the runtime's key: no token of anybody's in its headers.
    assert _url(toolsets[2]) == f"{MCP}?only=teams"
    assert "Authorization" not in made[1]["headers"]
    assert isinstance(made[1]["auth"], agent_key.AgentKeyAuth)
    assert made[1]["auth"]._sign_in is agent_key.sign_in_of_this_runtime()


def test_a_toolset_of_the_gateway_chosen_by_its_address_keeps_its_address(
    runtime: Any, monkeypatch: Any
) -> None:
    _gateway_clients(monkeypatch)
    toolsets = datalayer_gateway.toolsets_for_the_run(
        [SimpleNamespace(id="earthdata")], "persons-token"
    )
    assert _url(toolsets[0]) == f"{MCP}?only=earthdata"


def test_a_runtime_with_no_agent_of_the_platforms_reaches_no_team_tool(
    monkeypatch: Any,
) -> None:
    agent_key.forget_sign_in()
    monkeypatch.delenv(managed_policies.AGENT_UID_VARIABLE, raising=False)
    monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", MCP)
    _gateway_clients(monkeypatch)
    toolsets = datalayer_gateway.toolsets_for_the_run(
        [SimpleNamespace(id="datalayer")], "persons-token"
    )
    assert [str(toolset.id) for toolset in toolsets] == ["datalayer"]
    assert _url(toolsets[0]) == f"{MCP}?without=teams"


def test_an_agent_not_given_the_gateway_is_not_given_the_team_tools(
    runtime: Any, monkeypatch: Any
) -> None:
    _gateway_clients(monkeypatch)
    chart = SimpleNamespace(id="chart")
    assert datalayer_gateway.toolsets_for_the_run([chart], "persons-token") == [chart]


@pytest.mark.asyncio
async def test_a_runtime_given_its_proof_signs_its_agent_in_off_the_call(
    runtime: Any, monkeypatch: Any, caplog: Any
) -> None:
    asked: list[str] = []

    async def token(self: Any) -> Any:
        asked.append(self.client_id)
        raise MachineAuthError("the identity service could not be reached")

    monkeypatch.setattr(agent_key.AgentSignIn, "token", token)
    with caplog.at_level(logging.WARNING):
        agent_key.warm_up()
        assert asked == []
        await asyncio.sleep(0.01)
    assert (
        asked == [f"agent:{AGENT}"]
        and "not signed in to the MCP server yet" in caplog.text
    )
    assert not agent_key._WARMING
