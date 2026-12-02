# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Where an agent's sessions are acted on from outside a runtime: a place.

Two places, one shape (`Place`): the **local agent's files** on this machine
(`LocalPlace`, the agent's `SessionsCapability` over its folder, no runtime
needed — what ``agent sessions`` acts on for a local address) and **a
runtime's routes** (`RuntimePlace`, ``/api/v1/agents/{agent_uid}/sessions``
over HTTP with a token — a runtime on Datalayer, or one on this machine
while it runs). The CLI, the REPL and a transfer act through a place and
never mind which.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from agent_runtimes.sessions.addresses import LOCAL, parse_address
from agent_runtimes.sessions.agents import local_store
from agent_runtimes.sessions.capability import SessionsCapability, SessionsRefused


class Place:
    """An agent's sessions, somewhere: the operations the CLI and a transfer need."""

    agent_uid: str
    where: str
    """``local`` (this machine's files) or ``cloud`` (a runtime on Datalayer)."""

    async def list(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get(self, session_uid: str) -> Dict[str, Any]:
        raise NotImplementedError

    async def open(self, *, title: str = "", scope: str = "") -> Dict[str, Any]:
        raise NotImplementedError

    async def rename(self, session_uid: str, title: str) -> Dict[str, Any]:
        raise NotImplementedError

    async def delete(self, session_uid: str) -> Dict[str, Any]:
        """Delete a session for good; its export answered."""
        raise NotImplementedError

    async def fork(
        self, session_uid: str, *, at: Optional[int] = None, title: str = ""
    ) -> Dict[str, Any]:
        raise NotImplementedError

    async def export(self, session_uid: str) -> Dict[str, Any]:
        raise NotImplementedError

    async def import_(
        self, session_uid: str, exported: Mapping[str, Any], *, replace: bool = False
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def address_of(self, session_uid: str) -> str:
        return f"{self.agent_uid}:{session_uid}"


@dataclass
class LocalPlace(Place):
    """A local agent's sessions, in its files on this machine: acted on in
    this process, with no runtime (``agent sessions`` on a local address).
    """

    agent_uid: str
    agent_spec_id: str = ""
    scope: str = "local"
    """Whose the sessions opened here are: the machine's one person."""
    where: str = LOCAL
    sessions: SessionsCapability = field(init=False)

    def __post_init__(self) -> None:
        self.sessions = SessionsCapability(
            self.agent_uid,
            store=local_store(self.agent_uid),
            locality=LOCAL,
            agent_spec_id=self.agent_spec_id,
        )
        self.agent_uid = self.sessions.agent_uid

    async def list(self) -> List[Dict[str, Any]]:
        return [one.as_dict() for one in await self.sessions.list()]

    async def get(self, session_uid: str) -> Dict[str, Any]:
        return (await self.sessions.get(session_uid)).as_dict()

    async def open(self, *, title: str = "", scope: str = "") -> Dict[str, Any]:
        return (
            await self.sessions.open(scope=scope or self.scope, title=title)
        ).as_dict()

    async def rename(self, session_uid: str, title: str) -> Dict[str, Any]:
        return (await self.sessions.rename(session_uid, title)).as_dict()

    async def delete(self, session_uid: str) -> Dict[str, Any]:
        return await self.sessions.delete(session_uid)

    async def fork(
        self, session_uid: str, *, at: Optional[int] = None, title: str = ""
    ) -> Dict[str, Any]:
        return (await self.sessions.fork(session_uid, at=at, title=title)).as_dict()

    async def export(self, session_uid: str) -> Dict[str, Any]:
        return await self.sessions.export(session_uid)

    async def import_(
        self, session_uid: str, exported: Mapping[str, Any], *, replace: bool = False
    ) -> Dict[str, Any]:
        return (
            await self.sessions.import_(
                {**exported, "session_uid": session_uid}, replace=replace
            )
        ).as_dict()


@dataclass
class RuntimePlace(Place):
    """An agent's sessions on a runtime, through its routes with a token."""

    base: str
    """The runtime's address (``https://…`` or ``http://127.0.0.1:…``)."""
    agent_uid: str
    headers: Dict[str, str] = field(default_factory=dict)
    where: str = "cloud"
    client: Any = None
    """An ``httpx`` client standing in for the network (a test)."""

    @property
    def url(self) -> str:
        return f"{self.base.rstrip('/')}/api/v1/agents/{self.agent_uid}/sessions"

    async def _ask(self, method: str, path: str, **kwargs: Any) -> Any:
        import httpx

        request = {"headers": {**self.headers, **kwargs.pop("headers", {})}, **kwargs}
        try:
            if self.client is not None:
                response = self.client.request(method, f"{self.url}{path}", **request)
            else:
                async with httpx.AsyncClient(timeout=120.0) as http:
                    response = await http.request(
                        method, f"{self.url}{path}", **request
                    )
        except httpx.HTTPError as error:
            raise SessionsRefused(
                503, f"The runtime at {self.base} did not answer: {error}"
            ) from None
        if response.status_code >= 300:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = response.text
            raise SessionsRefused(
                response.status_code,
                str(detail or f"The runtime answered {response.status_code}."),
            )
        return response.json() if response.content else {}

    async def list(self) -> List[Dict[str, Any]]:
        return list((await self._ask("GET", "")).get("sessions") or [])

    async def get(self, session_uid: str) -> Dict[str, Any]:
        return dict(await self._ask("GET", f"/{session_uid}"))

    async def open(self, *, title: str = "", scope: str = "") -> Dict[str, Any]:
        # The opening streams: its first event says what the session is.
        import json

        import httpx

        request = {"headers": self.headers, "json": {"title": title}}
        if self.client is not None:
            response = self.client.request("POST", self.url, **request)
            text = response.text
            status = response.status_code
        else:
            async with httpx.AsyncClient(timeout=120.0) as http:
                response = await http.request("POST", self.url, **request)
                text, status = response.text, response.status_code
        if status >= 300:
            raise SessionsRefused(status, text[:300])
        for block in text.split("\n\n"):
            data = "".join(
                line[len("data:") :].strip()
                for line in block.splitlines()
                if line.startswith("data:")
            )
            if data:
                event = json.loads(data)
                if event.get("type") == "CUSTOM" and event.get("name") == "agent.session":
                    return dict(event.get("value") or {})
        raise SessionsRefused(502, "The runtime opened the session but did not say it.")

    async def rename(self, session_uid: str, title: str) -> Dict[str, Any]:
        return dict(await self._ask("PUT", f"/{session_uid}", json={"title": title}))

    async def delete(self, session_uid: str) -> Dict[str, Any]:
        return dict(await self._ask("DELETE", f"/{session_uid}"))

    async def fork(
        self, session_uid: str, *, at: Optional[int] = None, title: str = ""
    ) -> Dict[str, Any]:
        return dict(
            await self._ask(
                "POST", f"/{session_uid}/fork", json={"at": at, "title": title}
            )
        )

    async def export(self, session_uid: str) -> Dict[str, Any]:
        return dict(await self._ask("GET", f"/{session_uid}/conversation"))

    async def import_(
        self, session_uid: str, exported: Mapping[str, Any], *, replace: bool = False
    ) -> Dict[str, Any]:
        return dict(
            await self._ask(
                "PUT",
                f"/{session_uid}/conversation",
                json={**exported, "session_uid": session_uid},
                params={"replace": "true"} if replace else None,
            )
        )


def session_uid_of(address_or_uid: str, place: Place) -> str:
    """The session uid an address names, when the address is ``place``'s agent's;
    a bare uid is taken as one of its sessions.

    Raises
    ------
    SessionsRefused
        For another agent's address (404) or something that is no address (422).
    """
    from agent_runtimes.sessions.addresses import NotAnAddress, ulid_of

    given = str(address_or_uid or "").strip()
    try:
        if ":" in given:
            address = parse_address(given)
            if address.agent_uid != place.agent_uid.upper():
                raise SessionsRefused(
                    404, f"Session {address} is not a session of agent {place.agent_uid}."
                )
            return address.session_uid
        return ulid_of(given, "A session's uid")
    except NotAnAddress as wrong:
        raise SessionsRefused(422, str(wrong)) from None


__all__ = [
    "LocalPlace",
    "Place",
    "RuntimePlace",
    "parse_address",
    "session_uid_of",
]
