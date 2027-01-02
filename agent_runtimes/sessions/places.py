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
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional

from agent_runtimes.sessions.addresses import LOCAL, parse_address
from agent_runtimes.sessions.agents import local_store
from agent_runtimes.sessions.refused import SessionsRefused

if TYPE_CHECKING:
    # Loaded where a local place is made: a runtime's place does without
    # the capability, and Pydantic AI with it.
    from agent_runtimes.sessions.capability import SessionsCapability

#: Said of a pause or a resume asked of a session in this machine's files.
NOTHING_RUNS_HERE = (
    "Session {} is in this machine's files, where nothing runs it: "
    "`--server <url>` names the local runtime that does."
)


class Place:
    """An agent's sessions, somewhere: the operations the CLI and a transfer need."""

    agent_uid: str
    where: str
    """``local`` (this machine's files) or ``cloud`` (a runtime on Datalayer)."""

    async def list(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def get(self, session_uid: str) -> Dict[str, Any]:
        raise NotImplementedError

    async def open(
        self, *, name: str = "", scope: str = "", mode: str = ""
    ) -> Dict[str, Any]:
        """Open a session, in ``mode`` (``team`` unsaid), fixed for its life."""
        raise NotImplementedError

    async def rename(self, session_uid: str, name: str) -> Dict[str, Any]:
        raise NotImplementedError

    async def delete(self, session_uid: str) -> Dict[str, Any]:
        """Delete a session for good; its export answered."""
        raise NotImplementedError

    async def fork(
        self,
        session_uid: str,
        *,
        at: Optional[int] = None,
        name: str = "",
        mode: str = "",
    ) -> Dict[str, Any]:
        """Fork a session, into ``mode`` (its source's unsaid)."""
        raise NotImplementedError

    async def export(self, session_uid: str) -> Dict[str, Any]:
        raise NotImplementedError

    async def import_(
        self, session_uid: str, exported: Mapping[str, Any], *, replace: bool = False
    ) -> Dict[str, Any]:
        raise NotImplementedError

    async def pause(self, session_uid: str) -> Dict[str, Any]:
        """Pause one session on the runtime that runs it: the runtime and its
        other sessions run on.
        """
        raise NotImplementedError

    async def resume(self, session_uid: str) -> Dict[str, Any]:
        """Resume a paused session on the runtime that holds it: its
        conversation given back.
        """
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
        from agent_runtimes.sessions.capability import SessionsCapability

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

    async def open(
        self, *, name: str = "", scope: str = "", mode: str = ""
    ) -> Dict[str, Any]:
        return (
            await self.sessions.open(
                scope=scope or self.scope, name=name, mode=mode or None
            )
        ).as_dict()

    async def rename(self, session_uid: str, name: str) -> Dict[str, Any]:
        return (await self.sessions.rename(session_uid, name)).as_dict()

    async def delete(self, session_uid: str) -> Dict[str, Any]:
        return await self.sessions.delete(session_uid)

    async def fork(
        self,
        session_uid: str,
        *,
        at: Optional[int] = None,
        name: str = "",
        mode: str = "",
    ) -> Dict[str, Any]:
        return (
            await self.sessions.fork(session_uid, at=at, name=name, mode=mode or None)
        ).as_dict()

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

    async def pause(self, session_uid: str) -> Dict[str, Any]:
        raise SessionsRefused(
            409, NOTHING_RUNS_HERE.format(self.address_of(session_uid))
        )

    async def resume(self, session_uid: str) -> Dict[str, Any]:
        raise SessionsRefused(
            409, NOTHING_RUNS_HERE.format(self.address_of(session_uid))
        )


@dataclass
class RuntimePlace(Place):
    """An agent's sessions on a runtime, through its routes with a token."""

    base: str
    """The runtime's address (``https://…`` or ``http://127.0.0.1:…``)."""
    agent_uid: str
    headers: Dict[str, str] = field(default_factory=dict, repr=False)
    where: str = "cloud"
    client: Any = None
    """An ``httpx`` client standing in for the network (a test)."""
    deployment_uid: str = ""
    """The deployment its agent serves, when the caller knows it: the runtime
    says it to its owner alone, and somebody it is shared with learns it where
    they learn its address (`agents.hosted.at_address`)."""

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

    async def list(self, *, everyone: bool = False) -> List[Dict[str, Any]]:
        """The caller's sessions of the agent; ``everyone``: every person's,
        for the agent's owner alone (``?everyone=true``, 403 for anybody
        else), each with whose it is (``owner_uid``), ``yours`` and ``joinable``.
        """
        params = {"everyone": "true"} if everyone else None
        return list((await self._ask("GET", "", params=params)).get("sessions") or [])

    async def get(self, session_uid: str) -> Dict[str, Any]:
        return dict(await self._ask("GET", f"/{session_uid}"))

    async def messages(self, session_uid: str) -> Dict[str, Any]:
        """A session's conversation as AG-UI messages (``GET …/{s}/messages``):
        each of the person's with its ``author`` (``{kind, uid, name,
        handle}``); another person's, for the agent's owner, with whose it is
        (``owner_uid``) and ``joinable``.
        """
        return dict(await self._ask("GET", f"/{session_uid}/messages"))

    async def presence(self, session_uid: str) -> Dict[str, Any]:
        """Who is in a session now, and from where (``GET …/{s}/presence``,
        `sessions.presence`): ``{address, held, connected, people}``, each
        person with their role and channels.
        """
        return dict(await self._ask("GET", f"/{session_uid}/presence"))

    async def _read(self, path: str) -> Any:
        """GET a route of the runtime (``path`` from its address): the
        response, whatever its status.
        """
        import httpx

        url = f"{self.base.rstrip('/')}{path}"
        try:
            if self.client is not None:
                return self.client.request("GET", url, headers=dict(self.headers))
            async with httpx.AsyncClient(timeout=60.0) as http:
                return await http.request("GET", url, headers=dict(self.headers))
        except httpx.HTTPError as error:
            raise SessionsRefused(
                503, f"The runtime at {self.base} did not answer: {error}"
            ) from None

    async def serves(self) -> Dict[str, Any]:
        """What the agent serves on its runtime, for a session opened on
        it: ``{deployment_uid}`` when it runs a deployment (an always-on
        one's runtime: a session there is the deployment's, and says so),
        ``{}`` when it runs none, or one that is not the caller's. Asked of the runtime: its agents for this
        one's id, then ``…/agents/agents/{id}/deployment``, which its owner
        reads.

        Raises
        ------
        SessionsRefused
            When the runtime cannot say (it does not answer, or IAM does not).
        """
        if self.deployment_uid:
            return {"deployment_uid": self.deployment_uid}
        listed = await self._read("/api/v1/runtime-agents")
        agents = (
            (listed.json() or {}).get("agents") or []
            if listed.status_code < 300
            else []
        )
        agent_id = next(
            (
                str(agent.get("id") or "")
                for agent in agents
                if isinstance(agent, Mapping)
                and str(agent.get("agent_uid") or "").upper() == self.agent_uid.upper()
            ),
            "",
        )
        if not agent_id:
            # Not listed: the runtime's own routes say what is wrong, if anything.
            return {}
        answered = await self._read(f"/api/v1/agents/agents/{agent_id}/deployment")
        if answered.status_code in (403, 404):
            # No deployment served here (the route answers its owner alone,
            # and one nobody owns is refused to everybody), or not this
            # caller's: nothing is named, and the runtime's own session
            # route refuses what is not theirs to open.
            return {}
        if answered.status_code >= 300:
            try:
                detail = answered.json().get("detail")
            except ValueError:
                detail = answered.text[:300]
            raise SessionsRefused(answered.status_code, str(detail or ""))
        deployment = str((answered.json() or {}).get("deployment_uid") or "")
        return {"deployment_uid": deployment} if deployment else {}

    async def _stream(self, path: str, body: Mapping[str, Any], timeout: float) -> str:
        """POST to a route that streams AG-UI events; the whole stream, as text."""
        import httpx

        request = {
            "headers": {**self.headers, "Accept": "text/event-stream"},
            "json": dict(body),
        }
        try:
            if self.client is not None:
                response = self.client.request("POST", f"{self.url}{path}", **request)
            else:
                async with httpx.AsyncClient(timeout=timeout) as http:
                    response = await http.request(
                        "POST", f"{self.url}{path}", **request
                    )
        except httpx.ReadTimeout:
            if not body.get("goes_on"):
                raise SessionsRefused(
                    503, f"The runtime at {self.base} did not answer: ReadTimeout"
                ) from None
            raise SessionsRefused(
                504,
                f"The agent did not finish within {int(timeout)} s. Its turn goes on: what it "
                "says is kept in the session (`agent sessions show`), and a call it "
                "holds waits in `agent approvals ls`.",
            ) from None
        except httpx.HTTPError as error:
            raise SessionsRefused(
                503,
                f"The runtime at {self.base} did not answer: {str(error) or type(error).__name__}",
            ) from None
        if response.status_code >= 300:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = None
            raise SessionsRefused(
                response.status_code, str(detail or response.text[:300])
            )
        return response.text

    @staticmethod
    def _custom_said(text: str, name: str) -> Optional[Dict[str, Any]]:
        """What the stream's first ``CUSTOM`` event named ``name`` says, or None."""
        import json

        for block in text.split("\n\n"):
            data = "".join(
                line[len("data:") :].strip()
                for line in block.splitlines()
                if line.startswith("data:")
            )
            if data:
                event = json.loads(data)
                if event.get("type") == "CUSTOM" and event.get("name") == name:
                    return dict(event.get("value") or {})
        return None

    @classmethod
    def _session_said(cls, text: str) -> Optional[Dict[str, Any]]:
        """What the stream's ``agent.session`` event says the session is, or None."""
        return cls._custom_said(text, "agent.session")

    async def open(
        self, *, name: str = "", scope: str = "", mode: str = ""
    ) -> Dict[str, Any]:
        # The opening streams: its first event says what the session is.
        said = self._session_said(
            await self._stream(
                "",
                {
                    "name": name,
                    **({"mode": mode} if mode else {}),
                    **await self.serves(),
                },
                120.0,
            )
        )
        if said is None:
            raise SessionsRefused(
                502, "The runtime opened the session but did not say it."
            )
        return said

    async def say(
        self,
        text: str,
        *,
        session_uid: str = "",
        name: str = "",
        new_uid: str = "",
        timeout: float = 600.0,
    ) -> Dict[str, Any]:
        """One turn of the agent: ``text`` as the next message of the session
        ``session_uid`` (``POST …/sessions/{session_uid}/messages``), or, with
        no session named, as the opener of a new one (``POST …/sessions``, a
        session of the deployment its agent serves when it serves one), under
        the ULID ``new_uid`` when the caller chose one: it knows the address
        before the turn ends. A
        named session the runtime does not hold but its store keeps — one a
        resumed runtime could not open again by itself, one paused, one
        transferred — is resumed first (``POST …/sessions/{session_uid}/resume``).

        Answers ``{address, session_uid, status, answer, failure_cause}``:
        ``status`` is ``completed``, ``waiting`` (the agent asked something
        and nobody is there to answer), ``refused`` (a person, a rule, or
        nobody answering in time refused what it was about to do) or
        ``failed``, said in ``failure_cause`` and kept in the session;
        ``answer`` is what the agent said. And, when the turn went without
        servers its agent reaches in each person's name because the caller has
        not let it act in theirs (`acting.ACTING_REQUIRED_EVENT`), ``goes_without``: those servers.
        And ``for_others`` when the message named only other agents: the
        session's own agent was not run, and ``answer`` is empty.
        """
        from agent_teams.mentions.contract import FOR_OTHERS_EVENT

        from agent_runtimes.agents.acting import ACTING_REQUIRED_EVENT
        from agent_runtimes.agents.deployments import session_result

        # One line posted by a command: its turn goes on when this request
        # is closed before it ends (`LiveSession.turn_goes_on`).
        posted = {"text": text, "goes_on": True}
        if session_uid:
            try:
                streamed = await self._stream(
                    f"/{session_uid}/messages", posted, timeout
                )
            except SessionsRefused as refused:
                if refused.status != 404:
                    raise
                # Not held by this runtime: one its store keeps (paused here,
                # transferred, one a resumed runtime could not open again) is held
                # again by its resume, then takes the line; one it does not keep is
                # refused there.
                await self._stream(f"/{session_uid}/resume", {}, timeout)
                streamed = await self._stream(
                    f"/{session_uid}/messages", posted, timeout
                )
        else:
            # A session of the deployment the agent serves, when it serves one.
            streamed = await self._stream(
                "",
                {
                    "opener": text,
                    "goes_on": True,
                    **({"name": name} if name else {}),
                    **({"session_uid": new_uid} if new_uid else {}),
                    **await self.serves(),
                },
                timeout,
            )
        said_uid, result = session_result(streamed.splitlines())
        without = [
            str(server)
            for server in (
                self._custom_said(streamed, ACTING_REQUIRED_EVENT) or {}
            ).get("servers")
            or []
        ]
        # The message was for other agents alone: the session's own was not run.
        for_others = self._custom_said(streamed, FOR_OTHERS_EVENT) is not None
        uid = session_uid or said_uid
        if not uid:
            raise SessionsRefused(
                502, "The runtime answered the turn but named no session."
            )
        return {
            "address": self.address_of(uid),
            "session_uid": uid,
            "status": str(result.get("status") or ""),
            "answer": str((result.get("output") or {}).get("text") or ""),
            "failure_cause": str(result.get("failure_cause") or ""),
            **({"goes_without": without} if without else {}),
            **({"for_others": True} if for_others else {}),
        }

    async def rename(self, session_uid: str, name: str) -> Dict[str, Any]:
        return dict(await self._ask("PUT", f"/{session_uid}", json={"name": name}))

    async def pause(self, session_uid: str) -> Dict[str, Any]:
        """``POST …/{s}/stop``: what runs in it is cancelled, its conversation
        given to its agent's memory when it has one (``remembered``), and it
        is ``paused`` on the runtime and at the Operator. The runtime, and
        every other session on it, run on. An open session the runtime does
        not hold but its store keeps — let go of while idle, imported by
        itself — is held again first (``…/{s}/resume``), as `say` does. One its store keeps paused is refused as a held one is (409):
        never resumed to be paused again.
        """
        try:
            return dict(await self._ask("POST", f"/{session_uid}/stop"))
        except SessionsRefused as refused:
            if refused.status != 404:
                raise
        # Not held: what its store keeps of it (404 for none of the caller's).
        if str((await self.get(session_uid)).get("state") or "") == "paused":
            raise SessionsRefused(409, f"Session {session_uid} is paused already.")
        await self._stream(f"/{session_uid}/resume", {}, 120.0)
        return dict(await self._ask("POST", f"/{session_uid}/stop"))

    async def resume(self, session_uid: str) -> Dict[str, Any]:
        """``POST …/{s}/resume`` (a stream, read whole), then the session as
        the runtime answers it, ``open``, with its conversation's turns
        (``replayed``: the person's messages the resume gave back).
        """
        import json

        streamed = await self._stream(f"/{session_uid}/resume", {}, 120.0)
        replayed = 0
        for block in streamed.split("\n\n"):
            data = "".join(
                line[len("data:") :].strip()
                for line in block.splitlines()
                if line.startswith("data:")
            )
            if not data:
                continue
            event = json.loads(data)
            if event.get("type") == "MESSAGES_SNAPSHOT":
                replayed = sum(
                    1
                    for message in event.get("messages") or []
                    if message.get("role") == "user"
                )
        return {**await self.get(session_uid), "replayed": replayed}

    async def delete(self, session_uid: str) -> Dict[str, Any]:
        return dict(await self._ask("DELETE", f"/{session_uid}"))

    async def fork(
        self,
        session_uid: str,
        *,
        at: Optional[int] = None,
        name: str = "",
        mode: str = "",
    ) -> Dict[str, Any]:
        return dict(
            await self._ask(
                "POST",
                f"/{session_uid}/fork",
                json={"at": at, "name": name, **({"mode": mode} if mode else {})},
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
                    404,
                    f"Session {address} is not a session of agent {place.agent_uid}.",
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
