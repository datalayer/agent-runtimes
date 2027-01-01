# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The Shield's policies from IAM, on a runtime.

A Datalayer runtime is **managed**: the organization's and the teams' Shield
documents are IAM's, pulled for the account the runtime runs under
(``agent_shield.saas.ManagedPolicies`` over ``GET
/mcp-policies/shield/accounts/{account_uid}`` with the runtime's token),
kept until their ``expires``, and polled every thirty seconds while any
agent of the runtime listens — so a change an administrator saves reaches a
running harness within a minute. **Pushed too**: while it watches, a
managed runtime holds a socket to ai-agents' ``/ws`` (the one the approvals
ride, authenticated with the same token, so it sits on the account's own
channel) and, told ``shield_policy_changed`` — IAM tells ai-agents at every
write of a ``shield`` rule, ai-agents tells the members' sockets — pulls IAM
at once, so the change is in force within seconds; the poll stays for a
runtime whose socket is down. The source, the copy, the poll and the socket
are the package's (``agent_shield.saas``: ``IamPolicySource``,
``ManagedPolicies.watch`` and ``hold_socket``), and so is what a token says
(``agent_shield.saas.tokens``); this module is the runtime's one place that
knows IAM's URL and the account's token, and that fans a change out to every
agent and every session's budget.

**For one Agent.** A runtime the Operator launched for an Agent says its uid
in ``DATALAYER_AGENT_UID`` (the Operator's Agent, never the runtime nor its
pod); a runtime taken from the pool, made before it was anybody's, is told
its Agent by the proof of its launch instead (`agent_of_runtime`), and
documents read before that are read again for the Agent
(:meth:`RuntimePolicies.read_for_agent`). It reads ``GET /mcp-policies/shield/agents/{agent_uid}`` in place of
the account's route: the policies of the one entity the agent runs as (a
team: its organization's and the team's; an organization: its own; a person:
nothing of the owner's memberships) and the agent's own document last, which
only narrows. A refusal of that route (403, 404, 503) is an outage like any
other: the copy held is honoured until it expires, then every action is
refused; the account's route is never read in its place. A push for scope
``agent`` pulls only when it names this agent.

**The credential is read at each read.** The account is decided once, by the
credential the runtime first holds; what IAM is asked with is read every time
(:meth:`RuntimePolicies.credential_now`, which the Shield's source calls at each
fetch): the principal's token of a deployment
of that account served here, which its keeper renews for as long as it is kept
on, else that first credential. A kept harness starts under a key minted for
its owner, or the owner's own token, which outlive nothing: held for the
runtime's life, IAM answered 401 and the Shield refused every step once the
copy it held expired.

**Fail closed.** With a token and IAM's URL, a policy that cannot be read and
no unexpired copy is :class:`agent_shield.saas.PolicyUnavailable`, a
sentence naming IAM: the harness is refused with it at creation, and every
further action of a running one is refused with it until IAM answers. A
runtime with no token at all — the terminal's ``agent``, a test — is
**unmanaged**: the agent's Rules and the platform's default alone, as
the standalone proxy runs on its file. So is a process with a token but no
``DATALAYER_IAM_URL`` — a developer's shell, CI — said once in the log: a
Datalayer runtime's pod always carries IAM's URL (the operator sets it), so
on the platform nothing is decided without a readable policy, and off it
the Rules decide as the proxy's file does. (1.5.37 refused such a process outright, which refused
every agent run in a shell that only held a token.)
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import (
    Awaitable,
    Callable,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

from agent_shield.policy import Policy
from agent_shield.saas import (
    POLL_SECONDS,
    IamPolicySource,
    ManagedPolicies,
    PolicySource,
    PolicyUnavailable,
    policies_socket_url,
)
from agent_shield.saas.tokens import account_of_token, expired

logger = logging.getLogger(__name__)

__all__ = [
    "AGENT_UID_VARIABLE",
    "RuntimePolicies",
    "agent_of_runtime",
    "runtime_policies",
    "use_source",
]

#: The variables the runtime reads IAM and its token from (the configure route sets the token).
IAM_URL_VARIABLE = "DATALAYER_IAM_URL"
TOKEN_VARIABLE = "DATALAYER_USER_TOKEN"  # noqa: S105 - a variable's name, not a secret
#: The account's own key, among its secrets: it outlives a runtime kept for days,
#: where the user's token lapses within the hour and nothing renews it here.
API_KEY_VARIABLE = "DATALAYER_API_KEY"
#: Where ai-agents is, whose ``/ws`` pushes a policy change (the approvals' socket).
AI_AGENTS_URL_VARIABLE = "DATALAYER_AI_AGENTS_URL"
#: The Operator's Agent this runtime serves: its policies are read for that agent.
AGENT_UID_VARIABLE = "DATALAYER_AGENT_UID"


def agent_of_runtime() -> str:
    """The Agent this runtime serves, or ``""`` when it serves none.

    What the Operator said at its launch (``DATALAYER_AGENT_UID``), else the
    Agent the proof of its launch names (`principal.launched_agent`): a
    runtime taken from the pool is made before it is anybody's, so its
    environment says no Agent, and its proof, given as it is assigned, does.
    The two never differ: a proof naming another Agent than the environment
    is refused as it is given (`principal.give_runtime_proof`).
    """
    told = (os.environ.get(AGENT_UID_VARIABLE) or "").strip()
    if told:
        return told
    from agent_runtimes.agents.principal import launched_agent  # noqa: PLC0415

    return launched_agent()


OnChange = Callable[[List[Policy]], Union[None, Awaitable[None]]]
OnUnavailable = Callable[[str], Union[None, Awaitable[None]]]


class RuntimePolicies:
    """The documents in force on this runtime, and who is told when they change."""

    def __init__(self) -> None:
        self._managed: Optional[ManagedPolicies] = None
        self._source_override: Optional[PolicySource] = None
        self._socket_url_override: Optional[str] = None
        #: What the runtime first held, and the account it names (`credential_now`).
        self._credential: str = ""
        self._account: str = ""
        #: The Agent the documents are read for (`agent_of_runtime`), ``""`` for the account's.
        self._agent: str = ""
        self._said_unmanaged = False
        self._listeners: List[Tuple[OnChange, OnUnavailable]] = []
        self._watcher: Optional[asyncio.Task[None]] = None
        self._socket: Optional[asyncio.Task[None]] = None
        #: The pull under way since the proof said the Agent, kept so that it is not collected.
        self._reading: Set["asyncio.Task[None]"] = set()
        self.poll_seconds = POLL_SECONDS

    # -- configuration -----------------------------------------------------------------

    def use_source(self, source: Optional[PolicySource]) -> None:
        """Use a source in IAM's place (a test's fake); ``None`` reads the environment again."""
        self._source_override = source
        self._managed = None
        self._credential = ""
        self._account = ""
        self._agent = ""
        self._said_unmanaged = False
        self.stop_watching()

    def use_socket(self, url: Optional[str]) -> None:
        """Hold the socket at ``url`` in ai-agents' place (a test's fake); ``None`` reads the environment."""
        self._socket_url_override = url
        self.stop_watching()

    def credential_now(self) -> str:
        """What IAM is asked with now: read at each read, never kept.

        The principal's token of a deployment served here, as
        ``ACPAgent._decision_credential`` reads it: what the keeper renews
        for as long as the deployment is kept on. Only one that acts for the
        account these documents are read for: a person's runtime of somebody
        else's deployment goes on reading that person's. Else what the
        runtime first held, which IAM refuses once it has expired: nothing
        valid held is the Shield's refusal, never a read in another's name.
        """
        if not self._account:
            return self._credential
        from agent_runtimes.agents.principal import (  # noqa: PLC0415
            deployments_served,
            principal_token,
        )

        for deployment in deployments_served():
            held = principal_token(deployment)
            if held and account_of_token(held) == self._account:
                return held
        return self._credential

    def socket_url(self) -> Optional[str]:
        """Where the push is listened for now, or ``None`` when ai-agents is not configured.

        Read at each connection. The first credential while it lasts: only
        the account's own token sits on the channel a change is told on, and
        ai-agents' ``/ws`` takes no narrowed token. Once it has run out, the
        one held now, never an expired one: until ai-agents takes it the
        socket is not held, and the poll stands in.
        """
        if self._socket_url_override is not None:
            return self._socket_url_override or None
        ai_agents_url = (os.environ.get(AI_AGENTS_URL_VARIABLE) or "").strip()
        credential = (
            self._credential
            if self._credential and not expired(self._credential)
            else self.credential_now()
        )
        if not ai_agents_url or not credential:
            return None
        return policies_socket_url(ai_agents_url, credential)

    def _source(self, token: Optional[str]) -> Optional[PolicySource]:
        if self._source_override is not None:
            return self._source_override
        credential = (
            os.environ.get(API_KEY_VARIABLE)
            or token
            or os.environ.get(TOKEN_VARIABLE)
            or ""
        ).strip()
        if not credential:
            return None
        iam_url = (os.environ.get(IAM_URL_VARIABLE) or "").strip().rstrip("/")
        if not iam_url:
            if not self._said_unmanaged:
                logger.warning(
                    "The Shield runs unmanaged here: a token is held but %s is not set, "
                    "so no policy of IAM's is read; the agent's Rules decide",
                    IAM_URL_VARIABLE,
                )
                self._said_unmanaged = True
            return None
        account = account_of_token(credential)
        if not account:
            raise PolicyUnavailable(
                "The Shield cannot read its policy: the runtime's token names no account, "
                "so IAM cannot be asked for its documents"
            )
        self._credential = credential
        self._account = account
        self._agent = agent_of_runtime()
        # The credential is the Shield's to read at each fetch: the first one's expiry ends nothing.
        return IamPolicySource(
            iam_url, self.credential_now, account, agent_uid=self._agent
        )

    def managed(self, token: Optional[str] = None) -> Optional[ManagedPolicies]:
        """Build the managed documents once; ``None`` on an unmanaged runtime."""
        if self._managed is None:
            source = self._source(token)
            if source is None:
                return None
            self._managed = self._held(source)
        return self._managed

    def _held(self, source: PolicySource) -> ManagedPolicies:
        """The Shield's copy of a source's documents, a change or an outage of which is fanned out from here."""
        managed = ManagedPolicies(source, poll_seconds=self.poll_seconds)
        managed.listen(self._changed, self._unavailable)
        return managed

    def read_for_agent(self) -> bool:
        """Read the documents for the Agent this runtime serves, when they were read for its account.

        A runtime taken from the pool learns its Agent with the proof of its
        launch (`agent_of_runtime`). Documents built before that were the
        account's: they are dropped here, so that nothing more is decided
        with them, and the Agent's are pulled at once, off the caller's
        path (who listens is told them, or the outage). Until that pull
        answers, a read pulls them itself or refuses: the account's are never
        read in their place.

        Returns
        -------
        bool
            Whether the documents are now read for another Agent than before.
            ``False`` when nothing was built yet (the first read is the
            Agent's then), when they are that Agent's already, on a runtime
            that serves none, and under a test's source.
        """
        agent = agent_of_runtime()
        if (
            self._managed is None
            or self._source_override is not None
            or not agent
            or agent == self._agent
        ):
            return False
        iam_url = (os.environ.get(IAM_URL_VARIABLE) or "").strip().rstrip("/")
        self.stop_watching()
        self._agent = agent
        self._managed = self._held(
            IamPolicySource(
                iam_url, self.credential_now, self._account, agent_uid=agent
            )
        )
        logger.info("Shield policies: read for the agent %s from now on", agent)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return True
        task = loop.create_task(self._first_of_agent(), name="shield-policies-agent")
        self._reading.add(task)
        task.add_done_callback(self._reading.discard)
        return True

    async def _first_of_agent(self) -> None:
        """Pull the Agent's documents now and tell who listens; then watch them."""
        managed = self._managed
        if managed is None:
            return
        await managed.refresh()
        if self._listeners:
            self.ensure_watching()

    @property
    def is_managed(self) -> bool:
        return self._managed is not None

    @property
    def agent_uid(self) -> str:
        """The Agent the documents are read for, ``""`` when they are the account's."""
        return self._agent

    @property
    def pushed(self) -> int:
        """How many changes told over the socket were pulled (for a test, and the panel)."""
        return self._managed.pushed if self._managed is not None else 0

    # -- reading -----------------------------------------------------------------------

    def in_force(self, token: Optional[str] = None) -> List[Policy]:
        """Read IAM's documents for this runtime: ``[]`` unmanaged; raises ``PolicyUnavailable``."""
        managed = self.managed(token)
        if managed is None:
            return []
        if self._listeners:
            # A listener that came before the first read: watched from now on.
            self.ensure_watching()
        return managed.in_force()

    @property
    def last_refusal(self) -> Optional[str]:
        return self._managed.last_refusal if self._managed is not None else None

    # -- watching ----------------------------------------------------------------------

    def listen(
        self, on_change: OnChange, on_unavailable: OnUnavailable
    ) -> Callable[[], None]:
        """Listen for a changed set of documents, or an outage; returns how to stop."""
        pair = (on_change, on_unavailable)
        self._listeners.append(pair)
        self.ensure_watching()

        def stop() -> None:
            if pair in self._listeners:
                self._listeners.remove(pair)
            if not self._listeners:
                self.stop_watching()

        return stop

    def ensure_watching(self) -> None:
        """Start the poll, and the socket, on this loop if a managed runtime is not watching yet."""
        if self._managed is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._watcher is None or self._watcher.done():
            self._watcher = loop.create_task(
                self._managed.watch(), name="shield-policies"
            )
        if (self._socket is None or self._socket.done()) and self.socket_url():
            # Told of a change, the Shield pulls IAM at once; a lost socket is opened
            # again with the credential held by then, and the poll stands in meanwhile.
            self._socket = loop.create_task(
                self._managed.hold_socket(self.socket_url),
                name="shield-policies-socket",
            )

    def stop_watching(self) -> None:
        for task in (self._watcher, self._socket):
            if task is not None:
                task.cancel()
        self._watcher = None
        self._socket = None

    async def _changed(self, policies: List[Policy]) -> None:
        logger.info(
            "Shield policies changed: %s",
            ", ".join(p.scope for p in policies) or "none",
        )
        for on_change, _ in list(self._listeners):
            result = on_change(policies)
            if asyncio.iscoroutine(result):
                await result

    async def _unavailable(self, sentence: str) -> None:
        logger.error("%s", sentence)
        for _, on_unavailable in list(self._listeners):
            result = on_unavailable(sentence)
            if asyncio.iscoroutine(result):
                await result


_RUNTIME = RuntimePolicies()


def runtime_policies() -> RuntimePolicies:
    """The runtime's one holder of IAM's documents."""
    return _RUNTIME


def use_source(source: Optional[PolicySource]) -> None:
    """For a test: a fake in IAM's place; ``None`` to read the environment again."""
    _RUNTIME.use_source(source)
