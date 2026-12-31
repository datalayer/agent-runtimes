# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The runner of a native agent signs in to the Datalayer MCP server with its machine's key.

The runner (``agent sessions attach --drive …``) answers a session's messages
with nobody at the keyboard. It reaches the team tools as a **machine**
(the MCP extension ``io.modelcontextprotocol/oauth-client-credentials``), with
the key made on its sponsor's machine and approved once by its sponsor for
the session:

1. **The key** is the machine's own, in a file only its person reads
   (`agent_teams.mentions.invites.machine_key`). Nothing here reads, sends or
   logs its private half: it signs, and that is all.
2. **A token from the identity service.** ``client_credentials`` with a
   ``client_assertion`` signed with the key (``EdDSA``, the public key as
   ``jwk`` in its header): ``iss`` and ``sub`` are ``runner:<agent uid>``, the
   agent its sponsor's invite stands for; ``aud`` is the identity service's
   issuer. The request names the one ``session`` the runner was started for,
   one ``resource`` (the MCP server) and the two team scopes, and carries a
   DPoP proof (RFC 9449) by the same key: the token is bound to it, and a
   copy is useless without the key. The identity service asks ai-agents, at
   each sign-in, whether the key is still approved, the invite still stands
   and the sponsor still writes in the session.
3. **Kept and renewed by the key alone.** The token lasts five minutes and
   has no refresh token. It is kept in memory and asked again
   :data:`~agent_runtimes.mcp.auth.agent_key.RENEW_BEFORE_SECONDS` before its
   end, by the first call that needs it: one sign-in per five minutes,
   whatever the number of calls.
4. **Each MCP call** carries the token and a new proof of the key for that
   request (`RunnerKeyAuth`): one local signature, and no call to anybody. A
   ``401`` drops the token held and the request is sent once more with a new
   one.

`RunnerSignIn.sign_ins` counts the tokens asked, for whoever measures it.

@module agent_runtimes.mcp.auth.runner_key
"""

from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any, AsyncGenerator, Callable, Generator, Optional

import httpx

from agent_runtimes.mcp.auth.agent_key import (
    ASSERTION_LIFETIME_SECONDS,
    OAUTH_PATH,
    RENEW_BEFORE_SECONDS,
    TEAM_SCOPES,
    TIMEOUT_SECONDS,
    _said,
)
from agent_runtimes.mcp.auth.machine import CLIENT_ASSERTION_TYPE, MachineAuthError
from agent_runtimes.mcp.auth.tokens import OAuthToken

__all__ = ["CLIENT_PREFIX", "RunnerKeyAuth", "RunnerSignIn"]

#: How a runner names itself as an OAuth client: by the agent its invite stands for.
CLIENT_PREFIX = "runner:"

_DPOP_HEADER = "DPoP"
_DPOP_TYP = "dpop+jwt"
_ASSERTION_TYP = "JWT"


class RunnerSignIn:
    """
    The token source of one runner for the Datalayer MCP server.

    Parameters
    ----------
    agent_uid : str
        The native agent the runner starts, as its sponsor's invite names it.
    session : str
        The one session the runner was started for, ``<agent>:<session>``.
    key : Any
        The machine's key (`agent_teams.mentions.proofs.MachineKey`).
    iam_url : str
        The identity service's address.
    resource : str
        The MCP server the token is for, without its query.
    transport : Any
        A transport standing in for the network (a test); None for httpx's own.
    clock : Callable[[], float]
        The time, in epoch seconds.
    """

    def __init__(
        self,
        *,
        agent_uid: str,
        session: str,
        key: Any,
        iam_url: str,
        resource: str,
        transport: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        agent = (agent_uid or "").strip()
        issuer = (iam_url or "").strip().rstrip("/")
        if not agent or not issuer or not (resource or "").strip() or key is None:
            raise MachineAuthError(
                "A runner signs in with its agent's uid and its machine's key, at the "
                "identity service, for the MCP server: one is missing."
            )
        self.client_id = f"{CLIENT_PREFIX}{agent}"
        self.session = (session or "").strip().upper()
        self.issuer = f"{issuer}{OAUTH_PATH}"
        self.token_endpoint = f"{self.issuer}/token"
        self.resource = resource.strip().split("?", 1)[0].rstrip("/")
        self._key = key
        self._transport = transport
        self._clock = clock
        self._token: Optional[OAuthToken] = None
        self._lock: Optional[asyncio.Lock] = None
        #: How many tokens were asked of the identity service.
        self.sign_ins = 0

    @property
    def jkt(self) -> str:
        """
        The thumbprint of the machine's key: what a log may say of it.

        Returns
        -------
        str
            The RFC 7638 thumbprint.
        """
        return str(self._key.jkt)

    def _fresh(self, now: float) -> Optional[OAuthToken]:
        held = self._token
        if held is None or held.is_expired(now=now, margin=RENEW_BEFORE_SECONDS):
            return None
        return held

    async def token(self) -> OAuthToken:
        """
        Answer the runner's token: the one held, or a new one 60 seconds before its end.

        Of several calls that find none, one signs in and the others wait for it.

        Returns
        -------
        OAuthToken
            The token, with no refresh token.

        Raises
        ------
        MachineAuthError
            When the identity service refuses or cannot be reached, in a
            sentence that carries no key, assertion or token.
        """
        held = self._fresh(self._clock())
        if held is not None:
            return held
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            held = self._fresh(self._clock())
            if held is not None:
                return held
            self._token = await self._signed_in()
            return self._token

    def forget(self) -> None:
        """Drop the token held, so that the next call signs in again: what a ``401`` asks for."""
        self._token = None

    def _assertion(self, now: float) -> str:
        issued = int(now)
        claims = {
            "iss": self.client_id,
            "sub": self.client_id,
            "aud": self.issuer,
            "iat": issued,
            "exp": issued + ASSERTION_LIFETIME_SECONDS,
            "jti": secrets.token_urlsafe(24),
        }
        return str(self._key.sign(claims, typ=_ASSERTION_TYP))

    def _token_request_proof(self, now: float) -> str:
        claims = {
            "htm": "POST",
            "htu": self.token_endpoint,
            "iat": int(now),
            "jti": secrets.token_urlsafe(16),
        }
        return str(self._key.sign(claims, typ=_DPOP_TYP))

    async def _signed_in(self) -> OAuthToken:
        now = self._clock()
        body = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_assertion_type": CLIENT_ASSERTION_TYPE,
            "client_assertion": self._assertion(now),
            "resource": self.resource,
            "scope": TEAM_SCOPES,
            # The one session this runner was started for: a key approved for
            # several is given the token of this one.
            "session": self.session,
        }
        headers = {
            _DPOP_HEADER: self._token_request_proof(now),
            "Accept": "application/json",
        }
        self.sign_ins += 1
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
        payload = payload if isinstance(payload, dict) else {}
        if response.status_code != 200:
            raise MachineAuthError(
                f"{self.client_id} was refused a token for the MCP server "
                f"({response.status_code}): {_said(payload)}"
            )
        access = payload.get("access_token")
        expires_in = payload.get("expires_in")
        if not isinstance(access, str) or not access or not expires_in:
            raise MachineAuthError(
                "The identity service answered no token, or one that says no end."
            )
        if str(payload.get("token_type") or "").lower() != "dpop":
            # A runner works for hours with nobody there: a token a copy of
            # which would do without the key is not used.
            raise MachineAuthError(
                "The identity service answered a token that is not bound to this "
                "machine's key: a runner uses none."
            )
        return OAuthToken(
            access_token=access,
            token_type="DPoP",
            # No refresh token is kept, whatever was sent: the key signs in again.
            refresh_token=None,
            expires_at=self._clock() + float(expires_in),
            scope=str(payload.get("scope") or ""),
            client_id=self.client_id,
            token_endpoint=self.token_endpoint,
        )

    async def headers(self, method: str, url: str) -> dict[str, str]:
        """
        Say what one request to the MCP server carries.

        Parameters
        ----------
        method : str
            The request's method.
        url : str
            The request's URL.

        Returns
        -------
        dict[str, str]
            The token, and a new proof of the key for that request.
        """
        from agent_teams.mentions.proofs import http_proof  # noqa: PLC0415

        held = await self.token()
        return {
            "Authorization": f"DPoP {held.access_token}",
            _DPOP_HEADER: str(
                http_proof(
                    self._key,
                    method=method,
                    url=url,
                    token=held.access_token,
                    now=self._clock(),
                )
            ),
        }

    def __repr__(self) -> str:
        return (
            f"RunnerSignIn(client_id={self.client_id!r}, jkt={self.jkt!r}, "
            f"token={'held' if self._token else 'none'})"
        )


class RunnerKeyAuth(httpx.Auth):
    """
    The authentication of an MCP client's requests as the runner.

    Each request is given the runner's token and a new proof of the key for
    that method and URL. A ``401`` drops the token held and the request is
    sent once more with a new one.

    Parameters
    ----------
    sign_in : RunnerSignIn
        The runner's token source.
    """

    def __init__(self, sign_in: RunnerSignIn) -> None:
        self._sign_in = sign_in

    def sync_auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response, None]:
        """
        Refuse a blocking client: a sign-in is awaited.

        Parameters
        ----------
        request : httpx.Request
            The request.

        Raises
        ------
        RuntimeError
            Always.
        """
        raise RuntimeError("A runner signs in on an async client.")

    async def async_auth_flow(
        self, request: httpx.Request
    ) -> AsyncGenerator[httpx.Request, httpx.Response]:
        """
        Sign the request as the runner, and once more with a new token after a ``401``.

        Parameters
        ----------
        request : httpx.Request
            The request.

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

    async def _signed(self, request: Any) -> None:
        for name, value in (
            await self._sign_in.headers(request.method, str(request.url))
        ).items():
            request.headers[name] = value
