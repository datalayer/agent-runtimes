# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""This runtime as the host of a team's mentions (`agent_teams.mentions.host.Host`).

agent-teams decides who may be named in a session, routes a mention to the
agent it names, quotes it, and posts its answer back; it holds no session.
This runtime does, and says here what agent-teams asks of it: who a caller
is and what they may run, the session's messages, its ui socket, its turns
run once, the runtime's own agents never deployed (`sessions.mentioned`),
the coding agents attached to a session (`sessions.attached`), and a
mention's turn opened by the session API's own path.

agent-teams finds it through the entry point
``agent_teams.mentions.host`` this distribution declares (`host`), the first
time a mention needs it. Nothing is imported here until it is asked: each
answer imports the plumbing it reads.
"""

from __future__ import annotations

from typing import (
    Any,
    AsyncIterator,
    ContextManager,
    Dict,
    List,
    Mapping,
    Optional,
    Set,
)

__all__ = ["RuntimeHost", "host"]


class RuntimeHost:
    """What this runtime answers agent-teams, each from its own plumbing."""

    @property
    def said_key(self) -> str:
        """The key of a ui socket op's body holding a message said in a session."""
        from ..agents.sessions import SAID_KEY

        return SAID_KEY

    @property
    def turn_event(self) -> str:
        """The AG-UI custom event that says which turn a stream is."""
        from ..agents.external_turns import TURN_EVENT

        return TURN_EVENT

    @property
    def listen_refused(self) -> type:
        """What the session's listener raises when it is refused."""
        from .said import SaidRefused

        return SaidRefused

    @property
    def turns(self) -> Any:
        """The turns run once each (`agents.external_turns`)."""
        from ..agents import external_turns

        return external_turns

    def redact(self, text: str) -> str:
        """Say a text, every credential in it withheld."""
        from ..guardrails.credentials import redact

        return redact(text)

    def new_id(self) -> str:
        """Make the id of a message."""
        from ..agents.sessions import _new_id

        return _new_id()

    def runs_mentions(self, caller: Any) -> bool:
        """Whether what this caller posts runs the agents it names: a person only."""
        from .authors import author_of, runs_mentions

        return runs_mentions(author_of(caller))

    def bearer_of(self, caller: Any) -> str:
        """
        Say the token a poster is asked about at ai-agents with.

        Parameters
        ----------
        caller : Caller
            The poster.

        Returns
        -------
        str
            A person's own token of the request; for the machine itself, the
            token of the person the runtime is theirs (``DATALAYER_USER_TOKEN``);
            ``""`` for nobody's.
        """
        import os

        from ..context.identities import get_request_user_jwt

        if getattr(caller, "kind", "") == "local":
            return (
                get_request_user_jwt() or os.environ.get("DATALAYER_USER_TOKEN") or ""
            ).strip()
        return (get_request_user_jwt() or "").strip()

    def context_of(self, live: Any) -> List[Dict[str, Any]]:
        """Say the session's latest messages, ``{role, content, author}``, oldest first."""
        from .mentioned import context_of

        return context_of(live)

    def posting_as(self, author: Mapping[str, Any]) -> ContextManager[None]:
        """Stamp what is kept inside the block with ``author``."""
        from .authors import posting_as

        return posting_as(dict(author))

    def tell_working(self, live: Any, working: Optional[Any], *, uid: str = "") -> None:
        """Tell the session an agent is at work on a mention; ``None`` with its ``uid`` ends it."""
        from .presence import tell_working

        tell_working(live, working, uid=uid)

    def listen(
        self, base: str, token: str, session_uid: str, **how: Any
    ) -> AsyncIterator[Dict[str, Any]]:
        """Read a session's ui socket from a terminal: each op's body as it comes."""
        from .said import listen

        return listen(base, token, session_uid, **how)

    def agents_here(self, live: Any, caller: Any, listed: Set[str]) -> List[Any]:
        """Say the runtime's own agents its owner may mention, none of ``listed``."""
        from .mentioned import agents_here

        return agents_here(live, caller, listed)

    def is_served_here(self, agent_uid: str) -> bool:
        """Whether a mention of this agent runs its turn on this runtime."""
        from .mentioned import is_served_here

        return is_served_here(agent_uid)

    def one_here(
        self,
        live: Any,
        mentioned: Any,
        text: str,
        caller: Any,
        message_uid: str,
        bearer: str,
        asked_in: Any = None,
    ) -> Any:
        """Run the turn of an agent of this runtime and post its answer, or say why not."""
        from .mentioned import one_here

        return one_here(live, mentioned, text, caller, message_uid, bearer, asked_in)

    def attached_mentionables(self, live: Any) -> List[Any]:
        """Say the attached agents connected to the session, from its ledger."""
        from .attached import mentionables

        return mentionables(live)

    def attached_reached(self, live: Any) -> Set[str]:
        """Say the uids (upper case) of the attached agents that reached the session."""
        from .attached import LEDGER

        return {
            uid.upper()
            for uid, entry in LEDGER.get(str(live.uid), {}).items()
            if entry.reached()
        }

    def offline_mentions(self, live: Any) -> Set[str]:
        """Say the names attached agents of the session are known by that answer nothing now."""
        from .attached import offline_mentions

        return offline_mentions(live)

    def deliver_attached(self, live: Any, mention: Any) -> bool:
        """Hand a mention to an attached agent; ``False`` when it cannot take it."""
        from .attached import deliver_attached

        return deliver_attached(live, mention)

    def card_app(self, agent_uid: str) -> Any:
        """Say the agent as its card names it; the session API's refusal when it has none."""
        from ..agents.sessions import SessionRefused, session_app
        from ..routes.agentspecs import _agent_of, _refused

        agent_id, _ = _agent_of(agent_uid)
        try:
            app, _ = session_app(agent_id)
        except SessionRefused as refused:
            raise _refused(refused) from None
        return app

    async def mention_turn(
        self,
        agent_uid: str,
        request: Any,
        said: Any,
        text: str,
        context_id: str,
        event_id: str,
    ) -> Any:
        """
        Run a mention's turn as its poster, by the session API's own path.

        The session ``context_id`` names is continued
        (`routes.agentspecs.message_turn`), else a new one is opened under
        the session the agent was named in (`routes.agentspecs.open_session`,
        ``runs_on: {kind: session, address: S}``): the agent's level lets the
        poster in or refuses, and nothing is relayed from that session.

        Parameters
        ----------
        agent_uid : str
            The agent named.
        request : Request
            The A2A request, carrying the poster's own token.
        said : MentionMetadata
            The mention: where it was said, by whom, in which message.
        text : str
            The mention, quoted.
        context_id : str
            The agent's session to continue, ``""`` to open one.
        event_id : str
            The turn's id: each (S, message, agent) runs once.

        Returns
        -------
        StreamingResponse
            The turn's AG-UI stream.

        Raises
        ------
        HTTPException
            When the session API refuses it.
        """
        from agent_teams.mentions.contract import RELAYED
        from fastapi import HTTPException

        from ..agents.sessions import SessionRefused, session_app
        from ..routes.agentspecs import (
            NOT_THE_POSTER,
            SessionMessageRequest,
            StartSessionRequest,
            _agent_of,
            _held_by,
            _refused,
            message_turn,
            open_session,
        )

        runs_on = {"kind": RELAYED, "address": said.mentioned_in}
        if context_id:
            try:
                live, bearer, caller = await _held_by(
                    agent_uid, context_id, request, joins=False
                )
            except HTTPException as gone:
                # Not held here any longer, or not theirs: a new one.
                if gone.status_code not in (404, 409):
                    raise
            else:
                if caller.kind != "person" or caller.uid != said.poster:
                    raise HTTPException(status_code=403, detail=NOT_THE_POSTER)
                if dict(live.runs_on or {}) != runs_on:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Session {context_id} was not opened by a mention in "
                            f"{said.mentioned_in}: send no contextId to open one."
                        ),
                    )
                return await message_turn(
                    live,
                    bearer,
                    caller,
                    SessionMessageRequest(text=text, external_event_id=event_id),
                    request,
                )
        agent_id, _ = _agent_of(agent_uid)
        try:
            _, instance = session_app(agent_id)
        except SessionRefused as refused:
            raise _refused(refused) from None
        return await open_session(
            agent_uid,
            StartSessionRequest(
                deployment_uid=str(instance.get("deployment_uid") or ""),
                opener=text,
                name=f"Mentioned in {said.mentioned_in}",
                external_event_id=event_id,
            ),
            request,
            runs_on=runs_on,
            poster=said.poster,
        )


_HOST = RuntimeHost()


def host() -> RuntimeHost:
    """Say this runtime as the host of mentions: what the entry point answers."""
    return _HOST
