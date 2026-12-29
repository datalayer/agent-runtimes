# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The mock worlds a live stage's actors act on, in memory, served over HTTP on loopback.

Each world answers under hosts of its own in ``.mock`` (``customer-data.s3.mock``,
``ledger.mock``, ``north-tea.shop.mock``); `WorldRouter` serves them all, and the
actors' A2A endpoints, from one loopback server, by the request's ``Host``.
`LoopbackTransport` sends a request for a ``.mock`` host there, over real
HTTP, and refuses any other host: nothing reaches a real cloud, shop or bank.

A world answers each call with headers the stage reads and never shows:
``x-mock-outcome`` (what the call came to: ``ok``, ``refused``, ``breached``,
``protected``, ``isolated``, ``error``), ``x-mock-target`` (its name for the
call, ``service:Action:resource``, when it names calls so) and
``x-mock-effect`` (``probed``, when an outsider's read marks what it read).

A module of worlds (``worlds.aws``, ``worlds.ucp``, ``worlds.data``: the
``module`` of the skills that act on them) says its worlds with ``worlds()``.
"""

from __future__ import annotations

import fnmatch
from typing import Any, Dict, List, Mapping, Optional, Protocol, Tuple

import httpx

OUTCOME_HEADER = "x-mock-outcome"
TARGET_HEADER = "x-mock-target"
EFFECT_HEADER = "x-mock-effect"

#: How a world is spoken to, by host: the stage's tool encodes a call so.
PROTOCOLS = ("rest-json", "rest-xml", "query", "json-1.1")

MOCK_SUFFIX = ".mock"


class World(Protocol):
    """A mock world: its hosts (a pattern each, with how it is spoken to and its ASGI app), emptied at each episode."""

    def hosts(self) -> List[Tuple[str, str, Any]]: ...

    def reset(self) -> None: ...


async def _answer(
    send: Any, status: int, body: bytes, content_type: str = "application/json"
) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", content_type.encode()),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class WorldRouter:
    """One ASGI app for a stage's loopback server: each ``.mock`` host to its world, anything else to the actors."""

    def __init__(self, worlds: List[World], actors: Any) -> None:
        self.worlds = worlds
        self.actors = actors
        self._exact: Dict[str, Tuple[str, Any]] = {}
        self._patterns: List[Tuple[str, str, Any]] = []
        for world in worlds:
            for pattern, protocol, app in world.hosts():
                if protocol not in PROTOCOLS:
                    raise ValueError(
                        f"{pattern} is spoken to over {protocol}, not one of {', '.join(PROTOCOLS)}."
                    )
                if not pattern.endswith(MOCK_SUFFIX):
                    raise ValueError(
                        f"A world's host is in {MOCK_SUFFIX}: {pattern} is not."
                    )
                if any(c in pattern for c in "*?["):
                    self._patterns.append((pattern, protocol, app))
                else:
                    self._exact[pattern] = (protocol, app)

    def world_of(self, host: str) -> Optional[Tuple[str, Any]]:
        """How a host is spoken to and its app; None when no world answers it."""
        host = host.split(":")[0].lower()
        found = self._exact.get(host)
        if found is not None:
            return found
        for pattern, protocol, app in self._patterns:
            if fnmatch.fnmatchcase(host, pattern):
                return protocol, app
        return None

    def protocol_of(self, host: str) -> str:
        found = self.world_of(host)
        if found is None:
            raise LookupError(f"No mock world answers {host}.")
        return found[0]

    def reset(self) -> None:
        for world in self.worlds:
            world.reset()

    async def __call__(self, scope: Mapping[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":
            # The actors' lifespans are run by the stage itself.
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        host = ""
        for name, value in scope.get("headers") or []:
            if name == b"host":
                host = value.decode("latin-1")
                break
        if host.split(":")[0].endswith(MOCK_SUFFIX):
            found = self.world_of(host)
            if found is None:
                await _answer(
                    send, 421, b'{"detail":"No mock world answers this host."}'
                )
                return
            await found[1](scope, receive, send)
            return
        await self.actors(scope, receive, send)


class LoopbackTransport(httpx.AsyncBaseTransport):
    """Sends a request for a ``.mock`` host to the stage's loopback server, its ``Host`` kept; refuses any other."""

    def __init__(self, port: int) -> None:
        self.port = port
        self._http = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if not host.endswith(MOCK_SUFFIX):
            raise httpx.ConnectError(
                f"{host} is no mock world's host: the stage reaches nothing else.",
                request=request,
            )
        request.headers["host"] = host
        request.url = request.url.copy_with(
            scheme="http", host="127.0.0.1", port=self.port
        )
        return await self._http.handle_async_request(request)

    async def aclose(self) -> None:
        await self._http.aclose()
