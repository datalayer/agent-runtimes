# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent the platform runs signs in to the Datalayer MCP server with a key of its own.

The team tools of the Datalayer MCP server are an agent's own acts: a
message it sends is the agent's, never a person's. So the runtime of an
agent the platform runs reaches them as a **machine**, with no person's
token (the MCP extension ``io.modelcontextprotocol/oauth-client-credentials``):

1. **A key made at start.** An Ed25519 key pair, made in this process's
   memory the first time it is needed (`AgentKey`) and kept there alone: it is
   written to no file, put in no variable of the environment (which a harness
   or a kernel would inherit), answered by no route, and never logged. A new
   process makes a new key.
2. **Registered with ai-agents.** The public half is sent once to ai-agents
   (``PUT /api/ai-agents/v1/machines/agents/{agent uid}/key``), with the proof
   the platform minted this runtime at its launch
   (`principal.runtime_proof_header`). ai-agents keeps its thumbprint for the
   agent the platform's own objects say this runtime runs.
3. **A token from the identity service.** ``client_credentials`` with a
   ``client_assertion`` signed with the key (``EdDSA``, the public key as
   ``jwk`` in its header): ``iss`` and ``sub`` are ``agent:<agent uid>``,
   ``aud`` the identity service's issuer (``<IAM>/api/iam/v1/oauth``), a life
   of :data:`ASSERTION_LIFETIME_SECONDS`, a ``jti`` used once. It asks for
   one ``resource``, the MCP server, and the two team scopes. The request
   carries a DPoP proof (RFC 9449) by the same key, so the token is bound to
   it: copied, it is useless without the key.
4. **Kept and renewed.** The token lasts five minutes and has no refresh
   token. It is kept in memory and asked again
   :data:`RENEW_BEFORE_SECONDS` before its end, by the first call that needs
   it: one sign-in per five minutes per agent, whatever the number of calls.
5. **Each MCP call** carries the token and, for a bound token, a new DPoP
   proof for that request (`AgentKeyAuth`): one local signature, and no call
   to anybody.

The runtime its owner runs an Agent on with no deployment holds a proof that
names the runtime and the Agent (`principal.give_agent_proof`): it registers
its key with ``deployment_uid`` empty, and signs in the same way. A runtime
that holds no proof has no agent of the platform's to sign in as:
`sign_in_of_this_runtime` answers ``None`` there.

@module agent_runtimes.mcp.auth.agent_key
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any, AsyncGenerator, Awaitable, Callable, Generator, Optional
from urllib.parse import quote

import httpx

from agent_runtimes.mcp.auth.machine import CLIENT_ASSERTION_TYPE, MachineAuthError
from agent_runtimes.mcp.auth.tokens import OAuthToken

logger = logging.getLogger(__name__)

__all__ = [
    "ASSERTION_LIFETIME_SECONDS",
    "RENEW_BEFORE_SECONDS",
    "TEAM_SCOPES",
    "AgentKey",
    "AgentKeyAuth",
    "AgentSignIn",
    "forget_sign_in",
    "sign_in_of_this_runtime",
    "unregister_key",
    "warm_up",
]

#: How long an assertion lives: the most the identity service takes.
ASSERTION_LIFETIME_SECONDS = 300

#: How long before its end a token is asked again.
RENEW_BEFORE_SECONDS = 60

#: What an agent's token is for: reading the sessions it is a member of, and writing in them.
TEAM_SCOPES = "teams:read teams:message"

#: How a platform agent names itself as an OAuth client.
CLIENT_PREFIX = "agent:"

#: Where the identity service's OAuth endpoints are, under its address: its issuer.
OAUTH_PATH = "/api/iam/v1/oauth"

#: Where ai-agents keeps an agent's key, under its address.
KEY_PATH = "/api/ai-agents/v1/machines/agents/{agent_uid}/key"

#: How long the identity service and ai-agents are given to answer.
TIMEOUT_SECONDS = 10.0

#: How long ai-agents is given to forget a key as the runtime stops.
UNREGISTER_SECONDS = 5.0

_DPOP_HEADER = "DPoP"
_DPOP_TYP = "dpop+jwt"
_ASSERTION_TYP = "JWT"


class AgentKey:
    """The key pair an agent's runtime signs in with, in this process's memory alone.

    A thin holder of `agent_teams.mentions.proofs.MachineKey`, made with
    ``generate`` and never with a file: nothing here reads or writes the
    private half, and its representation says the thumbprint only.
    """

    __slots__ = ("_key",)

    def __init__(self) -> None:
        from agent_teams.mentions.proofs import MachineKey  # noqa: PLC0415

        self._key = MachineKey.generate()

    @property
    def jwk(self) -> dict[str, str]:
        """The public half, as a JWK."""
        return dict(self._key.jwk)

    @property
    def jkt(self) -> str:
        """The thumbprint of the public half (RFC 7638)."""
        return str(self._key.jkt)

    def assertion(self, *, client_id: str, audience: str, now: float) -> str:
        """The client assertion of one token request (RFC 7523): signed, good once, for five minutes at most."""
        issued = int(now)
        claims = {
            "iss": client_id,
            "sub": client_id,
            "aud": audience,
            "iat": issued,
            "exp": issued + ASSERTION_LIFETIME_SECONDS,
            "jti": secrets.token_urlsafe(24),
        }
        return str(self._key.sign(claims, typ=_ASSERTION_TYP))

    def token_request_proof(self, *, url: str, now: float) -> str:
        """The DPoP proof of the token request (RFC 9449 §4.2): it accompanies no token yet."""
        claims = {
            "htm": "POST",
            "htu": url.split("?", 1)[0],
            "iat": int(now),
            "jti": secrets.token_urlsafe(16),
        }
        return str(self._key.sign(claims, typ=_DPOP_TYP))

    def request_proof(self, *, method: str, url: str, token: str, now: float) -> str:
        """The DPoP proof of one request that presents ``token``: good once, for a minute."""
        from agent_teams.mentions.proofs import http_proof  # noqa: PLC0415

        return str(http_proof(self._key, method=method, url=url, token=token, now=now))

    def __repr__(self) -> str:
        return f"AgentKey(jkt={self.jkt!r})"

    def __reduce__(self) -> Any:
        raise TypeError("An agent's key stays in the process that made it.")


Register = Callable[[dict[str, str]], Awaitable[None]]


class AgentSignIn:
    """The token source of one agent's runtime for the Datalayer MCP server.

    Parameters
    ----------
    agent_uid : str
        The agent this runtime runs, as the platform names it.
    iam_url : str
        The identity service's address.
    resource : str
        The MCP server the token is for, without its query.
    register : Register
        How the public half of the key is registered with ai-agents: given
        the JWK, it raises `MachineAuthError` in a sentence when it is not kept.
    transport : Any
        A transport standing in for the network (a test); ``None`` for httpx's own.
    clock : Callable[[], float]
        The time, in epoch seconds.
    """

    def __init__(
        self,
        *,
        agent_uid: str,
        iam_url: str,
        resource: str,
        register: Register,
        transport: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        agent = (agent_uid or "").strip()
        issuer = (iam_url or "").strip().rstrip("/")
        if not agent or not issuer or not (resource or "").strip():
            raise MachineAuthError(
                "An agent signs in with its uid, at the identity service, for the MCP server: one is missing."
            )
        self.agent_uid = agent
        self.client_id = f"{CLIENT_PREFIX}{agent}"
        self.issuer = f"{issuer}{OAUTH_PATH}"
        self.token_endpoint = f"{self.issuer}/token"
        self.resource = resource.strip().split("?", 1)[0].rstrip("/")
        self._key = AgentKey()
        self._register = register
        self._registered = False
        self._transport = transport
        self._clock = clock
        self._token: Optional[OAuthToken] = None
        self._lock = asyncio.Lock()

    @property
    def registered(self) -> bool:
        """Whether ai-agents keeps this process's key."""
        return self._registered

    @property
    def jkt(self) -> str:
        """The thumbprint of this runtime's key: what a log may say of it."""
        return self._key.jkt

    def _fresh(self, now: float) -> Optional[OAuthToken]:
        held = self._token
        if held is None or held.is_expired(now=now, margin=RENEW_BEFORE_SECONDS):
            return None
        return held

    async def token(self) -> OAuthToken:
        """The agent's token for the MCP server: the one held, or a new one :data:`RENEW_BEFORE_SECONDS` before its end.

        Of several calls that find none, one signs in and the others wait for it.

        Raises
        ------
        MachineAuthError
            When the key is not registered or the identity service refuses,
            in a sentence that carries no key, assertion or token.
        """
        held = self._fresh(self._clock())
        if held is not None:
            return held
        async with self._lock:
            held = self._fresh(self._clock())
            if held is not None:
                return held
            self._token = await self._signed_in()
            return self._token

    def forget(self) -> None:
        """Drop the token held, so that the next call signs in again: what a ``401`` asks for."""
        self._token = None

    async def _ensure_registered(self) -> None:
        if self._registered:
            return
        await self._register(self._key.jwk)
        self._registered = True
        logger.info(
            "This runtime registered its key %s as %s.", self.jkt, self.client_id
        )

    async def _signed_in(self) -> OAuthToken:
        await self._ensure_registered()
        status, payload = await self._ask()
        if status == 401 and payload.get("error") == "invalid_client":
            # ai-agents knows the key no more (it forgot it with a runtime that
            # was said to stop): registered again, and asked once more.
            self._registered = False
            await self._ensure_registered()
            status, payload = await self._ask()
        if status != 200:
            raise MachineAuthError(
                f"{self.client_id} was refused a token for the MCP server ({status}): "
                f"{_said(payload)}"
            )
        access = payload.get("access_token")
        expires_in = payload.get("expires_in")
        if not isinstance(access, str) or not access or not expires_in:
            raise MachineAuthError(
                "The identity service answered no token, or one that says no end."
            )
        return OAuthToken(
            access_token=access,
            token_type=str(payload.get("token_type") or "Bearer"),
            # No refresh token is kept, whatever was sent: the key signs in again.
            refresh_token=None,
            expires_at=self._clock() + float(expires_in),
            scope=str(payload.get("scope") or ""),
            client_id=self.client_id,
            token_endpoint=self.token_endpoint,
        )

    async def _ask(self) -> tuple[int, dict[str, Any]]:
        now = self._clock()
        body = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_assertion_type": CLIENT_ASSERTION_TYPE,
            "client_assertion": self._key.assertion(
                client_id=self.client_id, audience=self.issuer, now=now
            ),
            "resource": self.resource,
            "scope": TEAM_SCOPES,
        }
        headers = {
            _DPOP_HEADER: self._key.token_request_proof(
                url=self.token_endpoint, now=now
            ),
            "Accept": "application/json",
        }
        try:
            async with httpx.AsyncClient(
                timeout=TIMEOUT_SECONDS, transport=self._transport
            ) as client:
                response = await client.post(
                    self.token_endpoint, data=body, headers=headers
                )
        except httpx.HTTPError as error:
            raise MachineAuthError(
                f"The identity service could not be reached to sign {self.client_id} in "
                f"({type(error).__name__})."
            ) from None
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        return response.status_code, payload if isinstance(payload, dict) else {}

    async def headers(self, method: str, url: str) -> dict[str, str]:
        """What one request to the MCP server carries: the token, and for a bound token the proof of the key for that request."""
        held = await self.token()
        if held.token_type.lower() != "dpop":
            return {"Authorization": f"Bearer {held.access_token}"}
        return {
            "Authorization": f"DPoP {held.access_token}",
            _DPOP_HEADER: self._key.request_proof(
                method=method, url=url, token=held.access_token, now=self._clock()
            ),
        }

    def __repr__(self) -> str:
        return (
            f"AgentSignIn(client_id={self.client_id!r}, jkt={self.jkt!r}, "
            f"token={'held' if self._token else 'none'})"
        )


def _said(payload: dict[str, Any]) -> str:
    """What the identity service said of a refusal: its error and its sentence, on one line."""
    error = str(payload.get("error") or "no reason said")
    description = " ".join(str(payload.get("error_description") or "").split())
    return f"{error}: {description}"[:300] if description else error[:300]


class AgentKeyAuth(httpx.Auth):
    """The authentication of an MCP client's requests as the agent itself.

    Given to the ``httpx.AsyncClient`` of the toolset that reaches the team
    tools: each request is given the agent's token and, for a bound token, a
    new proof of the key for that method and URL. A ``401`` drops the token
    held and the request is sent once more with a new one.

    Parameters
    ----------
    sign_in : AgentSignIn
        The token source of this runtime's agent.
    """

    def __init__(self, sign_in: AgentSignIn) -> None:
        self._sign_in = sign_in

    def sync_auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response, None]:
        """Refuse a blocking client: a sign-in is awaited."""
        raise RuntimeError("An agent signs in on an async client.")

    async def async_auth_flow(
        self, request: httpx.Request
    ) -> AsyncGenerator[httpx.Request, httpx.Response]:
        """
        Sign the request as the agent, and once more with a new token when it is answered ``401``.

        Yields
        ------
        httpx.Request
            The request signed, then signed again after a ``401``.
        """
        await self._signed(request)
        response = yield request
        if response.status_code != 401:
            return
        self._sign_in.forget()
        await self._signed(request)
        yield request

    async def _signed(self, request: httpx.Request) -> None:
        for name, value in (
            await self._sign_in.headers(request.method, str(request.url))
        ).items():
            request.headers[name] = value


#: This process's sign-in, made the first time it is asked for: one key per process.
_SIGN_IN: dict[str, AgentSignIn] = {}


def _register_with_ai_agents(agent_uid: str, deployment_uid: str) -> Register:
    """How this runtime registers its key: with ai-agents, as it knew it when it was given its
    proof. ``deployment_uid`` is empty for an Agent its owner runs with no deployment.
    """

    async def register(jwk: dict[str, str]) -> None:
        from agent_runtimes.agents.principal import (  # noqa: PLC0415
            launched_ai_agents_url,
            runtime_proof_header,
        )

        base = launched_ai_agents_url()
        proof = runtime_proof_header(base) if base else {}
        if not proof:
            raise MachineAuthError(
                "This runtime holds no proof of its launch: its key is registered with it."
            )
        url = base + KEY_PATH.format(agent_uid=quote(agent_uid, safe=""))
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
                response = await client.put(
                    url,
                    json={"deployment_uid": deployment_uid, "jwk": jwk},
                    headers=proof,
                )
        except httpx.HTTPError as error:
            raise MachineAuthError(
                f"ai-agents could not be reached to register this runtime's key ({type(error).__name__})."
            ) from None
        if response.status_code != 200:
            try:
                detail = " ".join(str(response.json().get("detail") or "").split())
            except (ValueError, AttributeError):
                detail = ""
            raise MachineAuthError(
                f"ai-agents did not keep this runtime's key ({response.status_code}): "
                f"{detail[:300] or 'no reason said'}"
            )

    return register


def sign_in_of_this_runtime() -> Optional[AgentSignIn]:
    """The sign-in of the agent this runtime runs, or ``None`` on a runtime that runs none of the platform's.

    Made once per process, with a new key: the runtime of an Agent
    (``DATALAYER_AGENT_UID``, else the Agent its proof names:
    `managed_policies.agent_of_runtime`) that holds the proof of its launch,
    for a deployment or for the Agent its owner runs on it with none. Any
    other runtime (a person's own, a machine's: no proof is minted for it,
    so it has nothing to register a key with) has no agent to sign in as.
    """
    from agent_runtimes.agents.principal import (  # noqa: PLC0415
        holds_a_runtime_proof,
        launched_for,
    )
    from agent_runtimes.guardrails.managed_policies import (  # noqa: PLC0415
        agent_of_runtime,
    )

    agent_uid, deployment_uid = agent_of_runtime(), launched_for()
    if not agent_uid or not holds_a_runtime_proof():
        return None
    held = _SIGN_IN.get(agent_uid)
    if held is None:
        from datalayer_core.utils.urls import DatalayerURLs  # noqa: PLC0415

        from agent_runtimes.mcp.datalayer_gateway import gateway_url  # noqa: PLC0415

        held = AgentSignIn(
            agent_uid=agent_uid,
            iam_url=DatalayerURLs.from_environment().iam_url or "",
            resource=gateway_url(),
            register=_register_with_ai_agents(agent_uid, deployment_uid),
        )
        _SIGN_IN.clear()
        _SIGN_IN[agent_uid] = held
    return held


#: The sign-in under way since this runtime was given its proof, kept so that it is not collected.
_WARMING: set[asyncio.Task[None]] = set()


def warm_up() -> None:
    """Make this runtime's key, register it and sign in now, off the caller's path.

    Called as the runtime is given the proof of its launch, so that the
    agent's first team call finds a token held. Nothing is awaited here: a
    sign-in that fails is one warning, and the first call that needs the
    token signs in again and says why not. Nothing happens on a runtime
    that runs no agent of the platform's, or outside an event loop.
    """
    try:
        sign_in = sign_in_of_this_runtime()
        loop = asyncio.get_running_loop()
    except (RuntimeError, MachineAuthError):
        return
    if sign_in is None:
        return

    async def signed_in() -> None:
        try:
            await sign_in.token()
        except MachineAuthError as error:
            logger.warning(
                "This runtime's agent is not signed in to the MCP server yet: %s", error
            )

    task = loop.create_task(signed_in())
    _WARMING.add(task)
    task.add_done_callback(_WARMING.discard)


async def unregister_key() -> bool:
    """Ask ai-agents to forget this runtime's key, as the runtime stops.

    One ``DELETE`` with the runtime's proof, the deployment it was launched
    for in the query and none for an Agent run with no deployment. Only a
    key this process registered is forgotten; nothing is raised, and nothing
    is asked on a runtime that registered none.

    Returns
    -------
    bool
        True once ai-agents forgot it.
    """
    from agent_runtimes.agents.principal import (  # noqa: PLC0415
        launched_ai_agents_url,
        launched_for,
        runtime_proof_header,
    )

    held = next(iter(_SIGN_IN.values()), None)
    base = launched_ai_agents_url()
    proof = runtime_proof_header(base) if base else {}
    if held is None or not held.registered or not proof:
        return False
    deployment_uid = launched_for()
    try:
        async with httpx.AsyncClient(timeout=UNREGISTER_SECONDS) as client:
            response = await client.delete(
                base + KEY_PATH.format(agent_uid=quote(held.agent_uid, safe="")),
                params={"deployment_uid": deployment_uid} if deployment_uid else None,
                headers=proof,
            )
    except httpx.HTTPError as error:
        logger.warning(
            "This runtime's key was not forgotten by ai-agents (%s).",
            type(error).__name__,
        )
        return False
    return response.status_code == 200


def forget_sign_in() -> None:
    """Forget this process's sign-in and its key (a test)."""
    _SIGN_IN.clear()
