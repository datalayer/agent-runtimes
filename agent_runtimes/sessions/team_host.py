# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""This runtime as the host of a team's mentions (`agent_teams.mentions.host.Host`).

agent-teams decides who may be named in a session, routes a mention to the
agent it names, quotes it, and posts its answer back; it holds no session.
This runtime does, and says here what agent-teams asks of it: who a caller
is and what they may run, the session's messages, its ui socket, its turns
run once, the runtime's own agents never deployed (`sessions.mentioned`),
the agents attached to a session (`sessions.attached`), where ai-agents
publishes the keys a mention token is verified with, and which agents it
takes a team turn for (`RuntimeHost.turn_refusal`). A turn the platform tells this runtime is not asked of
the host: it is taken by `sessions.team_turns`, and answered through the
team tools.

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


def _keys_read_safely(url: str) -> bool:
    """Whether keys read at this address are the ones its host published:
    over HTTPS, or over HTTP on the machine itself.
    """
    from urllib.parse import urlsplit

    from ..agents.callers import is_loopback

    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme == "https":
        return bool(parts.hostname)
    return parts.scheme == "http" and is_loopback(parts.hostname)


#: Said of an agent nobody made on this runtime, or made without sessions.
NO_AGENT = "No agent {agent} is on this runtime."
#: Said of an agent held here with no deployment that takes no team turn here.
NOT_ITS_TURN = (
    "The agent {agent} serves no deployment on this runtime: it takes a team "
    "turn only as an agent its owner runs (agent run) on a runtime of the "
    "platform's launched for no deployment."
)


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
        """Say the attached agents present in the session, from its ledger."""
        from .attached import mentionables

        return mentionables(live)

    def attached_present(self, live: Any) -> Set[str]:
        """Say the uids (upper case) of the attached agents present in the session."""
        from .attached import LEDGER, clock

        now = clock()
        return {
            uid.upper()
            for uid, entry in LEDGER.get(str(live.uid), {}).items()
            if entry.guard.present(now)
        }

    def offline_mentions(self, live: Any) -> Set[str]:
        """Say the names the session's attached agents that are away are known by."""
        from .attached import offline_mentions

        return offline_mentions(live)

    def deliver_attached(self, live: Any, mention: Any) -> bool:
        """Hand a mention to an attached agent; ``False`` when it is away or cannot take it."""
        from .attached import deliver_attached

        return deliver_attached(live, mention)

    def session_keys_url(self) -> str:
        """
        Say where ai-agents publishes its session public keys.

        The ai-agents this runtime was told of (``DATALAYER_AI_AGENTS_URL``,
        which the Operator sets on every runtime it launches), followed by
        the keys' path. Never a default: a runtime not told of one reads no
        mention token. Nor over plain HTTP, where anybody on the way could
        publish keys of their own, except on the machine itself. A runtime
        launched for a deployment answers the one ai-agents it was given
        its proof with: told of another since, it answers none.

        Returns
        -------
        str
            The JWKS document's URL, ``""`` when this runtime was not told.
        """
        from agent_teams.mentions.tokens import KEYS_PATH

        from ..agents.callers import _platform_url
        from ..agents.principal import launched_ai_agents_url, launched_for

        told = _platform_url("DATALAYER_AI_AGENTS_URL")
        if not told or not _keys_read_safely(told):
            return ""
        if launched_for() and launched_ai_agents_url() != told:
            return ""
        return told + KEYS_PATH

    def turn_refusal(self, agent_uid: str) -> str:
        """
        Say why this runtime takes no team turn for an agent, ``""`` when it does.

        Read in this process alone: nothing is asked of anybody on a turn.

        An agent made here, with sessions, that **serves a deployment** takes
        its turns: they run as the deployment's principal, with the token
        this runtime holds for it.

        An agent that **serves no deployment** has no principal: its turn
        runs as its owner, on its owner's runtime. It takes one only when
        all of these hold, and whose mention it then takes is its owner's
        alone (`routes.agentspecs._mentioned_acts_as`):

        - this runtime is one of the platform's (``DATALAYER_RUNTIME_ID``):
          a machine's own agents are mentioned from the session they are
          named in (`sessions.mentioned`), never told a turn;
        - it was launched for no deployment and serves none
          (`mentioned.is_served_here`): a deployment's runtime answers for
          its deployment's agent and no other;
        - the agent is run as an agent (``agent run``), not a Preview: a
          Preview runs with its person's token narrowed to its grants, and
          a turn carries no token of anybody's;
        - when the Operator said which Agent this runtime runs
          (`managed_policies.agent_of_runtime`), it is this one.

        Parameters
        ----------
        agent_uid : str
            The agent a mention token is for, as the route names it.

        Returns
        -------
        str
            ``""``, or the sentence the turn is refused with (404), naming
            the agent as it was sent.
        """
        from ..agents.principal import deployment_of
        from ..agents.session_kinds import session_kind
        from ..agents.sessions import SessionRefused, session_app
        from ..guardrails.managed_policies import agent_of_runtime
        from .agents import agent_id_of, sessions_of
        from .mentioned import is_served_here
        from .platform import runtime_uid

        agent_id = agent_id_of(agent_uid)
        if not agent_id or sessions_of(agent_id) is None:
            return NO_AGENT.format(agent=agent_uid)
        try:
            # What a session of it would be a session of, as the session API reads it.
            _, instance = session_app(agent_id)
        except SessionRefused:
            return NO_AGENT.format(agent=agent_uid)
        if deployment_of(instance):
            return ""
        own = agent_of_runtime().upper()
        if (
            not runtime_uid()
            or not is_served_here(agent_uid)
            or session_kind(instance.get("agentspec_uid")) != "runtime-agent"
            or (own and own != str(agent_uid).strip().upper())
        ):
            return NOT_ITS_TURN.format(agent=agent_uid)
        return ""

    def runs_agent(self, agent_uid: str) -> bool:
        """
        Whether this runtime takes a team turn for an agent (`turn_refusal`).

        Parameters
        ----------
        agent_uid : str
            The agent a mention token is for.

        Returns
        -------
        bool
            True for an agent made here, with sessions, that serves a
            deployment, and for the agent its owner runs on this runtime of
            the platform's with no deployment.
        """
        return not self.turn_refusal(agent_uid)


_HOST = RuntimeHost()


def host() -> RuntimeHost:
    """Say this runtime as the host of mentions: what the entry point answers."""
    return _HOST
