# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A deployment's agent acts as its agent's principal.

An agent is somebody of its own on the platform: a service
principal, whose token names it, its owner, the deployment it acts for, and
exactly what that deployment was granted (`authorization_details`, checked
live by every service reading it). Its agent on a runtime acts with that
token and with nothing else — not the runtime's inference token, not the
token of the person who launched the runtime.

How the token gets here: the agent of a deployment is made on a runtime by
whoever opens its session — the scheduler on a tick, the hosted page — with
`agentspec_instance.deployment_uid` and their own token. With that token and its
own proof the runtime asks ai-agents for the principal's
(`POST /agents/deployments/{uid}/principal-token`), keeps it in memory, by
deployment, and asks again with the token of the latest request when less
than :data:`REFRESH_MARGIN_SECONDS` are left. Without it the agent is not
made; once it has expired the agent calls nothing, and says so.

What it is used for: model calls through ai-inference (metered on the owner,
naming the principal), the Datalayer MCP gateway (as a run with an identity
of its own), and the session's record in ai-agents.

**It goes to the runtime, not to a person.** The token that asks says who
opened the session; it does not say the call comes from a runtime. So a runtime
launched for a deployment holds a proof of that, which the platform minted at
its launch and its companion gave it (`give_runtime_proof`), and sends it to
ai-agents beside that token (`_proved`). ai-agents answers anybody but the
deployment's owner only with it. It is held in this process's memory alone: it
is no variable of the environment, so no subprocess, harness or kernel inherits
it; no route reads it back; it is written in no log, and it is sent to the one
ai-agents this runtime knew as it was given it, whatever the environment says
since — and, for a session that came through the deployment (its
principal's, a host's), to the one Runtimes it knew then, for the Operator that minted it
(`runtime_proof_for_sessions`: the session's object, `sessions.platform`).
The same proof puts the runtime behind the agent's own routes from
its launch rather than from its first agent (`launched_for`).

**What it runs is not the launcher's to say.** A proof is minted for whoever
launches a runtime naming a deployment, and the principal's token follows from
it, so what such a runtime runs as the principal comes from ai-agents, over
that proof: the agent spec, the version and the instance of the version the
deployment runs (`read_deployment`), read as the companion gives the proof
(`read_launched_app`) and again as the agent is made. What the launcher sends,
with the launch, with the agent or to the start hooks, is not read.

**What it declares comes from its owner's vault.** It runs what they wrote, as
their agent, whoever launched it, so its secrets are read over the proof
from ai-agents (`read_owner_secrets`), for its companion to give out as any
runtime's are. ai-agents says which, from the version, and nothing of the visitor
or the launcher says whose. They are read, passed on and not kept here. On a
runtime anybody but its owner launched they stay in this process and never reach
the kernel, where the code the model writes runs (`kernel_holds_owner_secrets`).

**The pod is not its loopback.** Code the model writes runs in the sandbox, and a
harness's commands in this very container, and both reach this server on
127.0.0.1. So every runtime its companion runs beside, a person's own as a
deployment's, is given a secret by the companion (`give_pod_secret`), and from
then on the pod is who sends it (`callers.is_the_pod`). It is given before
anything but the platform's images runs in the pod (as the companion starts, on
a pooled pod before it is anybody's), is written nowhere, and is in no
environment. Its containers
do not share processes, so the sandbox cannot read this process; a harness here
runs as the same user, so the process is first made undumpable
(`_keep_from_this_user`): no process of that user reads its memory or its
`/proc` entries, which holds for the proof and the principal's token as well.
The sandbox reaches the MCP proxy without it, and only as a tool call of the run
whose code is running (`enforcement.through_the_code_run`).

**A Preview is held to the same grants**:
though it runs as the person trying it, it reaches only the Spaces its
agent is granted, and the companies it works with. As its session opens, and on each of its requests, the runtime asks
ai-agents with the person's token for a token of theirs narrowed to what the
agent spec it runs grants (`preview_grants`: its `permissions` and its `pap`
connections, its `pact` businesses and `commerce` merchants; `POST
/apps/{agentspec_uid}/preview-token`, minted by IAM) — nothing
when it grants nothing — keeps it here beside the principals' and asks again
before it runs out, the same way (`ensure_preview_token`). Its runs carry that token in
place of the person's (`sessions.LiveSession.forward`); its model calls do
not change.
"""

from __future__ import annotations

import asyncio
import contextvars
import ctypes
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any, Awaitable, Callable, Mapping, Optional

logger = logging.getLogger(__name__)

__all__ = [
    "ORGANIZATION_ADMIN",
    "ORGANIZATION_ADMINISTRATORS",
    "ORGANIZATION_OWNER",
    "OWN_ROUTES_ONLY",
    "MembershipsUnread",
    "OwnerSecretsUnread",
    "REFRESH_MARGIN_SECONDS",
    "PrincipalTokenMissing",
    "a_deployment_is_served",
    "administers",
    "agent_refused_here",
    "api_key_for",
    "deployment_of",
    "DeploymentCodeUnread",
    "DEPLOYMENT_RUNS_ITS_OWN",
    "deployments_served",
    "ensure_preview_token",
    "ensure_principal_token",
    "forget_principal_token",
    "gateway_toolsets_of_the_run",
    "give_pod_secret",
    "give_principal_token",
    "give_agent_proof",
    "give_runtime_proof",
    "holds_a_runtime_proof",
    "runtime_proof_header",
    "runtime_proof_for_sessions",
    "holds_principal_token",
    "holds_a_pod_secret",
    "pod_secret_headers",
    "pod_secret_is",
    "is_held_principal",
    "kernel_holds_owner_secrets",
    "launched_app",
    "launched_ai_agents_url",
    "launched_agent",
    "launched_for",
    "owner_of",
    "preview_grants",
    "preview_key",
    "preview_token",
    "preview_token_refusal",
    "principal_address",
    "principal_token",
    "principal_token_refusal",
    "principal_uid_of",
    "read_deployment",
    "read_deployment_code",
    "read_launched_app",
    "read_owner_secrets",
    "ensure_launcher_known",
    "renew_principal_token",
    "renewer_after_execution_ended",
    "use_code_reader",
    "use_memberships_asker",
    "use_preview_asker",
]

#: Asked again when less than this is left: a session in progress never meets
#: an expired token while somebody is still talking to it.
REFRESH_MARGIN_SECONDS = 300

#: deployment uid -> {"token", "expires_at", "principal_uid"}. Process memory only.
_HELD: dict[str, dict[str, Any]] = {}

#: The header a runtime's proof is sent in (`datalayer_common.authn.runtime_proof`).
RUNTIME_PROOF_HEADER = "X-Datalayer-Runtime-Proof"

#: How long ai-agents' refusal is held back for a proof not given yet, in
#: seconds: a page's first call can reach a runtime it saw start before the
#: platform has finished its start hooks.
RUNTIME_PROOF_WAIT = 15.0

#: This runtime's proof: {"token", "pod_secret", "deployment_uid", "ai_agents_url",
#: "runtimes_url"}, as it was given. Process memory only: never `os.environ`, which a harness or a kernel
#: could read, and never answered by a route.
_PROOF: dict[str, str] = {}

#: Whether ai-agents said the deployment's owner launched this runtime: unsaid, no.
_LAUNCHED_BY_OWNER: dict[str, bool] = {}

#: What the deployment this runtime was launched for runs, as ai-agents said it:
#: {"spec", "instance"}. Empty when it was not said.
_LAUNCHED_APP: dict[str, dict[str, Any]] = {}


class PrincipalTokenMissing(RuntimeError):
    """A deployment's agent with no principal's token it may use, in a sentence."""


def deployment_of(agentspec_instance: Optional[Mapping[str, Any]]) -> str:
    """The deployment an agent serves, or ``""`` for a Preview, a test or no agent."""
    if not agentspec_instance:
        return ""
    return str(agentspec_instance.get("deployment_uid") or "").strip()


#: Why the conversation an agent that serves a deployment holds in memory is read by nobody.
EVERY_VISITORS = (
    "{agent} serves a deployment: what it holds in memory is every visitor's, so nobody reads it "
    "here; each person reads their own conversation through their own session."
)


def serves_a_deployment(agent_id: Optional[str]) -> bool:
    """Whether an agent serves a deployment, every visitor of which talks to it.

    Its message history, its context, its pending approvals and its events
    are then every visitor's at once — the last run's, whoever ran it — so
    the runtime's agent-wide reads (the monitoring stream, history, context,
    checkpoints) hand them to nobody, and nobody decides an approval there:
    a person's own conversation is their session's (`/agents/sessions`), their
    approvals ai-agents'.
    """
    from agent_runtimes.models.models import agentspec_instance_of

    return bool(deployment_of(agentspec_instance_of(agent_id)))


#: Why a runtime that serves a deployment answers a route that is not the agent's own.
OWN_ROUTES_ONLY = (
    "This runtime serves a deployment: it answers only the agent's own routes."
)


#: `prctl(2)`'s option for whether a process may be dumped or read by its own user.
_PR_SET_DUMPABLE = 4


def _keep_from_this_user() -> None:
    """Make this process unreadable by every other process of its user.

    What is held here is in memory alone, and a harness's commands run in this
    container, as this user. Undumpable, a process's memory, its environment
    and the rest of its `/proc` entries answer them `EACCES`, whatever the
    node's Yama says. A child is itself again at its `exec`.

    Raises
    ------
    ValueError
        When the kernel refuses, or has no such call: nothing that acts as a
        deployment is held then.
    """
    try:
        refused = ctypes.CDLL(None, use_errno=True).prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0)
    except (OSError, AttributeError) as error:
        raise ValueError(f"This process cannot be made private: {error}.") from None
    if refused:
        raise ValueError(
            f"This process cannot be made private: {os.strerror(ctypes.get_errno())}."
        )


def holds_a_pod_secret() -> bool:
    """Whether this runtime holds the pod's secret: once its companion gave it (`give_pod_secret`)."""
    return _PROOF.get("pod_secret") is not None


def pod_secret_is(given: Optional[str]) -> bool:
    """Whether ``given`` is the pod's secret, on a runtime that holds one.

    A runtime that holds none (no companion gave it one yet, or none runs
    beside it: a developer's own) answers ``True``: see `callers.is_the_pod`.
    """
    held = _PROOF.get("pod_secret")
    if held is None:
        return True
    return hmac.compare_digest((given or "").encode("utf-8"), held.encode("utf-8"))


def pod_secret_headers() -> dict[str, str]:
    """The header of this runtime's own calls to itself, on a runtime that holds the pod's secret.

    The runtime is of the pod, as its companion is: a call it makes to its own
    API from the loopback is told from the sandbox's, or a harness's, by the
    secret those two alone hold (`callers.is_the_pod`). Nothing on a runtime
    that holds none, where the loopback is the machine itself.
    """
    from agent_runtimes.agents.callers import POD_SECRET_HEADER

    held = _PROOF.get("pod_secret")
    return {POD_SECRET_HEADER: held} if held else {}


def give_pod_secret(pod_secret: str) -> None:
    """
    Keep the secret this runtime's companion is told by from now on, on any
    runtime a companion runs beside.

    A person's own runtime was given none, so its companion's calls were the
    loopback's alone, which proves nothing (`callers.proves_the_runtime`).
    The companion gives it as it starts, on a pooled pod before it is anybody's
    (before anything but the platform's images runs in it), and again first in
    its start hooks. Given once: the same secret again is no change, another
    is refused.

    Parameters
    ----------
    pod_secret : str
        What the companion holds, and from now on sends on every call.

    Raises
    ------
    ValueError
        When none is given, another is held, or this process cannot be kept
        from its user.
    """
    secret = (pod_secret or "").strip()
    if not secret:
        raise ValueError("No pod secret was given.")
    held = _PROOF.get("pod_secret")
    if held is not None:
        if not hmac.compare_digest(secret.encode("utf-8"), held.encode("utf-8")):
            raise ValueError("This runtime holds another pod secret.")
        return
    _keep_from_this_user()
    _PROOF["pod_secret"] = secret


def give_runtime_proof(proof: str, pod_secret: str) -> str:
    """
    Keep the proof that this runtime was launched for a deployment, and the
    secret its companion is told by from now on.

    Parameters
    ----------
    proof : str
        What the platform minted at its launch, given by its companion. Its
        signature is ai-agents' to verify: here it is read for the deployment
        it names, and a proof that names none is refused.
    pod_secret : str
        What the companion holds, and from now on sends on every call.

    Returns
    -------
    str
        The deployment it names.

    Raises
    ------
    ValueError
        When it names no deployment, it comes with no secret, it names
        another Agent than the one this runtime was launched for
        (``DATALAYER_AGENT_UID``), this runtime holds the proof of an Agent
        run with no deployment (`give_agent_proof`), or this process cannot
        be kept from its user. Nothing is kept of a proof that is refused.
    """
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.agents.callers import _unverified_claims  # noqa: PLC0415
    from agent_runtimes.guardrails.managed_policies import (  # noqa: PLC0415
        AGENT_UID_VARIABLE,
        runtime_policies,
    )

    token = (proof or "").strip()
    claims = _unverified_claims(token)
    deployment = str(claims.get("deployment_uid") or "").strip()
    if not deployment:
        raise ValueError("This proof names no deployment.")
    secret = (pod_secret or "").strip()
    if not secret:
        raise ValueError("A proof comes with the pod's secret.")
    # The Agent it was launched for, when the proof says it. A proof minted
    # by an Operator older than the claim says none, and is taken as it
    # always was: the two images are not rolled together.
    agent = str(claims.get("agent_uid") or "").strip().upper()
    told = (os.environ.get(AGENT_UID_VARIABLE) or "").strip().upper()
    if agent and told and agent != told:
        raise ValueError(
            f"This proof names the agent {agent}, and this runtime was launched "
            f"for the agent {told}: the proof is not kept."
        )
    if _PROOF.get("token") and not _PROOF.get("deployment_uid"):
        # Its owner's runtime never becomes a deployment's: its kernel and
        # its secrets would answer whoever the deployment is opened to.
        raise ValueError(
            "This runtime runs an agent with no deployment: it takes no "
            "deployment's proof."
        )
    give_pod_secret(secret)
    _PROOF.update(
        token=token,
        deployment_uid=deployment,
        agent_uid=agent,
        ai_agents_url=(DatalayerURLs.from_environment().ai_agents_url or "").rstrip(
            "/"
        ),
        runtimes_url=(DatalayerURLs.from_environment().runtimes_url or "").rstrip("/"),
    )
    # Its agent's key for the MCP server's team tools: made, registered with
    # this proof and signed in now, off this call.
    from agent_runtimes.mcp.auth.agent_key import warm_up  # noqa: PLC0415

    warm_up()
    # Its policies are the Agent's from now on: read again for it, off this
    # call, when they were read before the proof said which Agent it is.
    runtime_policies().read_for_agent()
    # What happens in its teams, for the pages of its sessions: read from the
    # MCP server with the same key, once a session is held.
    from agent_runtimes.sessions.team_events import (  # noqa: PLC0415
        start as read_team_events,
    )

    read_team_events()
    return deployment


def give_agent_proof(proof: str, pod_secret: str) -> str:
    """
    Keep the proof that this runtime runs an Agent its owner launched with no
    deployment, and the secret its companion is told by from now on.

    The runtime serves no deployment by it: `launched_for` stays empty, its
    routes, its secrets and its kernel stay its owner's. The proof is sent
    to ai-agents alone (`runtime_proof_header`): to register the key its
    Agent signs in to the MCP server's team tools with, and for the events
    of its sessions.

    Parameters
    ----------
    proof : str
        What the Operator minted for this runtime and its Agent, given by
        its companion. Its signature is ai-agents' to verify: here it is
        read for the Agent it names.
    pod_secret : str
        What the companion holds, and from now on sends on every call.

    Returns
    -------
    str
        The Agent it names (its ULID, upper case).

    Raises
    ------
    ValueError
        When it names no Agent, it names a deployment (a deployment's proof
        is given as one, `give_runtime_proof`), it comes with no secret,
        this runtime holds a deployment's proof already or a proof of
        another Agent, it names another Agent than the one this runtime was
        launched for (``DATALAYER_AGENT_UID``), or this process cannot be
        kept from its user. Nothing is kept of a proof that is refused.
    """
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.agents.callers import _unverified_claims  # noqa: PLC0415
    from agent_runtimes.guardrails.managed_policies import (  # noqa: PLC0415
        AGENT_UID_VARIABLE,
        runtime_policies,
    )

    token = (proof or "").strip()
    claims = _unverified_claims(token)
    agent = str(claims.get("agent_uid") or "").strip().upper()
    if not agent:
        raise ValueError("This proof names no agent.")
    if str(claims.get("deployment_uid") or "").strip():
        raise ValueError(
            "This proof names a deployment: it is given as a deployment's proof."
        )
    secret = (pod_secret or "").strip()
    if not secret:
        raise ValueError("A proof comes with the pod's secret.")
    if _PROOF.get("deployment_uid"):
        # Never in a deployment's place: its routes would answer as its owner's.
        raise ValueError(
            "This runtime was launched for a deployment: it takes no proof for none."
        )
    held = _PROOF.get("agent_uid", "")
    if held and held != agent:
        raise ValueError(
            f"This runtime holds the proof of the agent {held}: it takes no other's."
        )
    told = (os.environ.get(AGENT_UID_VARIABLE) or "").strip().upper()
    if told and agent != told:
        raise ValueError(
            f"This proof names the agent {agent}, and this runtime was launched "
            f"for the agent {told}: the proof is not kept."
        )
    give_pod_secret(secret)
    urls = DatalayerURLs.from_environment()
    _PROOF.update(
        token=token,
        agent_uid=agent,
        ai_agents_url=(urls.ai_agents_url or "").rstrip("/"),
        runtimes_url=(urls.runtimes_url or "").rstrip("/"),
    )
    # As a deployment's runtime does with its proof: its agent's key made,
    # registered and signed in now, its policies read for the Agent, and
    # what happens in its teams read with the same key. All off this call.
    from agent_runtimes.mcp.auth.agent_key import warm_up  # noqa: PLC0415
    from agent_runtimes.sessions.team_events import (  # noqa: PLC0415
        start as read_team_events,
    )

    warm_up()
    runtime_policies().read_for_agent()
    read_team_events()
    return agent


def holds_a_runtime_proof() -> bool:
    """Whether this runtime holds a proof of its launch: a deployment's, or
    the one of the Agent its owner runs on it with no deployment.
    """
    return bool(_PROOF.get("token"))


def forget_runtime_proof() -> None:
    """Forget this runtime's proof and what it read with it (a test)."""
    _PROOF.clear()
    _LAUNCHED_APP.clear()
    _LAUNCHED_BY_OWNER.clear()
    from agent_runtimes.mcp.auth.agent_key import forget_sign_in  # noqa: PLC0415
    from agent_runtimes.sessions.team_events import (  # noqa: PLC0415
        stop as stop_team_events,
    )

    forget_sign_in()
    stop_team_events()


def launched_for() -> str:
    """The deployment this runtime was launched for, or ``""`` for a runtime launched for none.

    As its proof says, from the moment it holds one, before any agent is made
    there: what `own_routes.OwnRoutesOnly` holds it to, so that the time between
    its launch and its first agent is not one in which its routes answer as a
    person's own runtime's do.
    """
    return _PROOF.get("deployment_uid", "")


def launched_agent() -> str:
    """The Agent this runtime was launched for, as its proof says, or ``""``.

    The Operator's Agent (its ULID, upper case), from the moment the runtime
    holds its proof: a runtime taken from the pool is made before it is
    anybody's, so nothing in its environment says which Agent it runs.
    ``""`` without a proof, and with one that names no Agent (minted by an
    Operator older than the claim): what the environment says, if anything,
    is then all that is known (`managed_policies.agent_of_runtime`).
    """
    return _PROOF.get("agent_uid", "")


def launched_ai_agents_url() -> str:
    """The ai-agents this runtime knew as it was given its proof, or ``""`` without one.

    Where the runtime asks whose the deployment it was launched for is
    (`callers.owner_by_deployment`): the one ai-agents it trusts with its
    proof, whatever the environment says since.
    """
    return _PROOF.get("ai_agents_url", "")


def kernel_holds_owner_secrets() -> bool:
    """Whether what this runtime is given may reach its kernel.

    On a runtime launched for no deployment, yes: its secrets are its person's.
    On one launched for a deployment, only when ai-agents said, over the proof
    the Operator signed, that its owner launched it (`read_owner_secrets`). Not
    said, or not yet, no.

    The demo books' key a runtime playing a catalogue Battle holds
    (`battle_books`) never reaches it, whoever launched: taken out of the
    environment as the runtime starts, held in this process, and no spec may
    declare it (``DATALAYER_`` is the runtime's own).
    """
    return not launched_for() or _LAUNCHED_BY_OWNER.get("said") is True


def launched_app() -> tuple[Optional[dict[str, Any]], Optional[dict[str, Any]]]:
    """The agent spec and the instance of the deployment this runtime was launched
    for, as ai-agents said them (`read_launched_app`); ``(None, None)`` when it
    has not.
    """
    if not _LAUNCHED_APP:
        return None, None
    return _LAUNCHED_APP["spec"], _LAUNCHED_APP["instance"]


def agent_refused_here(
    deployment_uid: str, sandbox_variant: Optional[str]
) -> Optional[str]:
    """Why this agent may not be made here, or ``None`` when it may.

    A runtime launched for a deployment makes that deployment's agent and no
    other, and never with a sandbox inside this process, which holds what acts
    as it.
    """
    launched = launched_for()
    if not launched:
        return None
    if deployment_uid != launched:
        return "This runtime was launched for a deployment: it makes that deployment's agent, and no other."
    if sandbox_variant == "eval":
        return NO_SANDBOX_IN_THIS_PROCESS
    return None


#: Why a runtime launched for a deployment takes no spec of anybody's.
DEPLOYMENT_RUNS_ITS_OWN = (
    "This runtime was launched for a deployment: it runs that deployment's version, "
    "as ai-agents says it, and no spec it is sent."
)


#: Why a runtime launched for a deployment runs no code in its own process.
NO_SANDBOX_IN_THIS_PROCESS = (
    "This runtime was launched for a deployment: code runs in its sandbox, never "
    "in the process that holds what acts as it."
)


def runtime_proof_header(url: str) -> dict[str, str]:
    """The header proving this runtime to ai-agents at that address, on a call
    of the runtime's own (a session's event, `sessions.events`; its agent's
    key, `mcp.auth.agent_key`): a deployment's proof, or the one of the Agent
    its owner runs on it with no deployment (`give_agent_proof`). Nothing when
    no proof is held — a machine's runtime, one launched for no deployment
    and no Agent — or the address is another's.
    """
    if not _PROOF.get("token") or _PROOF.get("ai_agents_url") != url.rstrip("/"):
        return {}
    return {RUNTIME_PROOF_HEADER: _PROOF["token"]}


def runtime_proof_for_sessions(deployment_uid: str, url: str) -> dict[str, str]:
    """The header proving this runtime to the Operator, through Runtimes at
    that address, for a session of the deployment it was launched for
    (`sessions.platform`): what a session that came through the deployment
    (its principal's, a host's) is opened and reported with, where a
    person's goes with their bearer. Nothing when
    no proof is held, the deployment is another's, or the address is not the
    Runtimes this runtime knew as it was given its proof.
    """
    if not deployment_uid or _PROOF.get("deployment_uid") != deployment_uid:
        return {}
    if not _PROOF.get("token") or not url:
        return {}
    if _PROOF.get("runtimes_url") != url.rstrip("/"):
        return {}
    return {RUNTIME_PROOF_HEADER: _PROOF["token"]}


def _proved(deployment_uid: str, url: str) -> dict[str, str]:
    """The header proving this runtime to ai-agents, for that deployment and that
    address alone: no header at all for any other.
    """
    if _PROOF.get("deployment_uid") != deployment_uid:
        return {}
    return runtime_proof_header(url)


async def _asked_with_proof(
    deployment_uid: str,
    url: str,
    ask: Callable[[dict[str, str]], Awaitable[Any]],
) -> Any:
    """An answer of ai-agents, asked with this runtime's proof.

    A refusal (403) of a call that carried none is held back while the proof
    may still be on its way (:data:`RUNTIME_PROOF_WAIT`), then asked once more.
    """
    headers = _proved(deployment_uid, url)
    response = await ask(headers)
    if response.status_code != 403 or headers:
        return response
    deadline = time.monotonic() + RUNTIME_PROOF_WAIT
    while time.monotonic() < deadline:
        await asyncio.sleep(0.2)
        headers = _proved(deployment_uid, url)
        if headers:
            return await ask(headers)
    return response


def a_deployment_is_served() -> bool:
    """Whether an agent of this runtime serves a deployment (`serves_a_deployment`).

    Such a runtime — a deployment's always-on runtime, or the one a hosted page
    launched for it — then answers anybody but itself only on the
    agent's own routes (`agent_runtimes.agents.own_routes.path_answered`):
    configuring it, making, changing or listing its agents, its MCP servers,
    its sandbox and its monitoring stream are nobody's to reach from outside.
    """
    from agent_runtimes.models.models import agents_serving_apps

    return any(serves_a_deployment(agent) for agent in agents_serving_apps())


def deployments_served() -> list[str]:
    """The deployments the agents of this runtime serve, by uid, each once."""
    from agent_runtimes.models.models import agents_serving_apps, agentspec_instance_of

    served = (
        deployment_of(agentspec_instance_of(agent)) for agent in agents_serving_apps()
    )
    return sorted({deployment for deployment in served if deployment})


def owner_of(deployment_uid: str) -> str:
    """Whose a deployment an agent here serves is: its owner's account uid, or ``""``.

    As the token of its principal held here says (``account_uid``, which IAM
    signs and ai-agents handed this runtime as its agent was made) — never as
    a caller says. What keeps it on this runtime answers its owner alone.
    ``""`` when no
    token of its principal is held here: nobody's, so nobody is answered.
    """
    held = _HELD.get(deployment_uid)
    if not held:
        return ""
    return str(_claims_of_held(held).get("account_uid") or "")


#: IAM's owner role in an organization (`OrganizationRoles.OWNER`), as its
#: memberships carry it (`roles_ss`).
ORGANIZATION_OWNER = "organization_owner"
#: IAM's admin role in an organization (`OrganizationRoles.ADMIN`): granted
#: and removed by an owner.
ORGANIZATION_ADMIN = "organization_admin"
#: The administrators of an organization: its owners and its admins, the one
#: notion IAM names `ORGANIZATION_ADMINISTRATORS`.
ORGANIZATION_ADMINISTRATORS = frozenset({ORGANIZATION_OWNER, ORGANIZATION_ADMIN})


class MembershipsUnread(RuntimeError):
    """IAM could not say which organizations a person administers, in a sentence."""


async def _ask_iam_memberships(bearer: str) -> list[dict[str, Any]]:
    """The caller's memberships as IAM says them (``GET /api/iam/v1/memberships``)."""
    import httpx

    from agent_runtimes.agents.callers import _platform_url  # noqa: PLC0415

    # The IAM that verified the caller's token (`callers.CallerVerifier`).
    url = _platform_url("DATALAYER_IAM_URL")
    if not url:
        raise MembershipsUnread(
            "This runtime does not know where IAM is, so it cannot read who administers an organization."
        )
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{url}/api/iam/v1/memberships",
                headers={"Authorization": f"Bearer {bearer}"},
            )
    except httpx.HTTPError as error:
        raise MembershipsUnread(
            f"IAM could not be asked who administers the organization ({type(error).__name__})."
        ) from error
    if response.status_code != 200:
        raise MembershipsUnread(
            f"IAM did not say who administers the organization ({response.status_code})."
        )
    try:
        return list((response.json() or {}).get("memberships") or [])
    except (ValueError, AttributeError, TypeError) as error:
        raise MembershipsUnread(
            f"IAM said memberships this runtime cannot read ({type(error).__name__})."
        ) from error


#: Who says a person's memberships: IAM, or a test.
_memberships_asker: dict[str, Callable[[str], Awaitable[list[dict[str, Any]]]]] = {
    "ask": _ask_iam_memberships
}


def use_memberships_asker(
    asker: Optional[Callable[[str], Awaitable[list[dict[str, Any]]]]],
) -> None:
    """Who says a person's memberships: IAM, or a test; ``None`` for IAM."""
    _memberships_asker["ask"] = asker or _ask_iam_memberships


async def administers(organization_uid: str, bearer: str) -> bool:
    """Whether the person whose token ``bearer`` is administers ``organization_uid``.

    Read from IAM with their own token, as Spacer and Contents read an
    organization's owners: their membership of it (``GET
    /api/iam/v1/memberships``, `datalayer_core.models.iam.MembershipsModel`)
    carries one of IAM's administrator roles, :data:`ORGANIZATION_ADMINISTRATORS`
    (owner or admin), which only an organization's memberships carry. A
    member without one does not.
    Fails closed: `MembershipsUnread` when IAM cannot say.
    """
    from datalayer_core.models.iam import MembershipsModel

    if not organization_uid or not bearer:
        return False
    try:
        memberships = MembershipsModel(
            memberships=await _memberships_asker["ask"](bearer)
        ).memberships
    except ValueError as error:
        raise MembershipsUnread(
            f"IAM said memberships this runtime cannot read ({type(error).__name__})."
        ) from error
    return any(
        membership.uid == organization_uid
        and not ORGANIZATION_ADMINISTRATORS.isdisjoint(membership.roles_ss)
        for membership in memberships
    )


def give_principal_token(
    deployment_uid: str,
    token: str,
    *,
    expires_in: int,
    principal_uid: str = "",
    claims: Optional[Mapping[str, Any]] = None,
) -> None:
    """Keep the principal's token for a deployment, for ``expires_in`` seconds.

    ``claims`` is given for a principal this runtime acts as without holding
    its token (`egress_principal`): what the token says, as ai-agents read it,
    kept beside the placeholder that stands for it.
    """
    _HELD[deployment_uid] = {
        "token": token,
        "expires_at": time.time() + max(0, int(expires_in)),
        "principal_uid": principal_uid,
    }
    if claims is not None:
        _HELD[deployment_uid]["claims"] = dict(claims)


def _claims_of_held(held: Mapping[str, Any]) -> dict[str, Any]:
    """What a held principal's token says.

    Read off the token, or, for one put in at egress, as ai-agents said it when
    the runtime asked.
    """
    said = held.get("claims")
    if isinstance(said, Mapping):
        return dict(said)
    from agent_runtimes.agents.callers import _unverified_claims  # noqa: PLC0415

    return _unverified_claims(str(held["token"]))


def principal_address(
    deployment_uid: str, url: str, *, service: str = "ai-agents"
) -> str:
    """
    Where a call made **as a deployment's principal** is sent.

    ``url`` itself on a runtime that holds the principal's token. On one that
    acts as its principal without holding it (`egress_principal`), the
    service's second address, the only one the token is put in for. Called
    where a call is made as the principal and nowhere else: a call that
    carries a caller's own token never asks, so it goes to the usual address,
    where nothing is put in.

    Parameters
    ----------
    deployment_uid : str
        The deployment whose principal the call is made as.
    url : str
        The service's usual address, as this runtime knows it.
    service : str
        ``ai-agents`` or ``ai-inference``.
    """
    held = _HELD.get(deployment_uid)
    if not deployment_uid or not held or "claims" not in held:
        return url
    from agent_runtimes.agents import egress_principal  # noqa: PLC0415

    second = (
        egress_principal.inference_principal_url()
        if service == "ai-inference"
        else egress_principal.agents_principal_url()
    )
    return second or url


def holds_principal_token(deployment_uid: str) -> bool:
    """Whether an agent here was made for a deployment: its principal's token held, expired or not."""
    return deployment_uid in _HELD


def forget_principal_token(deployment_uid: str) -> None:
    """Forget a deployment's token (its agent deleted, a test)."""
    _HELD.pop(deployment_uid, None)


def principal_token_refusal(deployment_uid: str) -> Optional[str]:
    """Why the deployment's agent cannot act now, or ``None`` when it can."""
    held = _HELD.get(deployment_uid)
    if not held:
        return (
            f"The agent of deployment {deployment_uid} holds no token of its "
            "agent's principal: it acts in nobody's name, and calls nothing."
        )
    if held["expires_at"] <= time.time():
        when = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(held["expires_at"]))
        return (
            f"The token of deployment {deployment_uid}'s principal expired at {when}: "
            "it calls nothing more. Open a new session."
        )
    return None


def principal_uid_of(deployment_uid: str) -> str:
    """The uid of the principal a deployment's agent acts as, or ``""`` when it holds none."""
    return str((_HELD.get(deployment_uid) or {}).get("principal_uid") or "")


def is_held_principal(claims: Mapping[str, Any]) -> bool:
    """Whether a token's claims are those of a principal this runtime acts as, for the
    same deployment: its `agent_uid` and the deployment's live grant (`task_grant_uid`)
    those of a token held here. What ai-agents sends an always-on agent's agent a
    company's turn with — never a person's, never another's.
    """
    agent = str(claims.get("agent_uid") or "")
    grant = str(claims.get("task_grant_uid") or "")
    if not agent or not grant:
        return False
    for held in _HELD.values():
        if held.get("principal_uid") != agent or held["expires_at"] <= time.time():
            continue
        if str(_claims_of_held(held).get("task_grant_uid") or "") == grant:
            return True
    return False


def principal_token(deployment_uid: str) -> Optional[str]:
    """The principal's token for a deployment, or ``None`` when it has none it may use."""
    if principal_token_refusal(deployment_uid):
        return None
    return str(_HELD[deployment_uid]["token"])


#: The address of the session the request under way posts in without its
#: caller having opened it (somebody it is shared with): said to ai-agents
#: with the principal's token asked for, which lets them in for that session.
POSTED_SESSION: "contextvars.ContextVar[str]" = contextvars.ContextVar(
    "agent_runtimes_posted_session", default=""
)


async def _ask_ai_agents(deployment_uid: str, bearer: str) -> dict[str, Any]:
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.agents import egress_principal
    from agent_runtimes.agents.opening import page_origin_headers

    if egress_principal.at_egress():
        # This runtime holds no credential: its principal's token is never
        # asked for. What that token says is read through the address it is
        # put in for; nothing the caller sent chooses whose it is.
        try:
            return await egress_principal.read_claims(deployment_uid)
        except egress_principal.ClaimsUnread as unread:
            raise PrincipalTokenMissing(str(unread)) from None

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    if not url:
        raise PrincipalTokenMissing(
            f"The principal of deployment {deployment_uid} cannot be asked for: no ai-agents is configured."
        )
    posted_in = POSTED_SESSION.get()
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await _asked_with_proof(
                deployment_uid,
                url,
                lambda proved: client.post(
                    f"{url.rstrip('/')}/api/ai-agents/v1/agents/deployments/{deployment_uid}/principal-token",
                    # The session a person posts in without having opened it.
                    params={"session": posted_in} if posted_in else None,
                    # An embed's page, which ai-agents checks against the
                    # sites its owner allows it on.
                    headers={
                        "Authorization": f"Bearer {bearer}",
                        **page_origin_headers(),
                        **proved,
                    },
                ),
            )
    except httpx.HTTPError as error:
        raise PrincipalTokenMissing(
            f"ai-agents could not be asked for the principal of deployment {deployment_uid}: {error}."
        ) from error
    if response.status_code >= 300:
        detail = ""
        try:
            detail = str((response.json() or {}).get("detail") or "")
        except ValueError:
            detail = response.text[:200]
        raise PrincipalTokenMissing(
            f"ai-agents gave deployment {deployment_uid} no principal's token "
            f"({response.status_code}){': ' + detail if detail else ''}."
        )
    return dict(response.json() or {})


#: Who is asked; replaced by a test.
_asker: dict[str, Callable[[str, str], Awaitable[dict[str, Any]]]] = {
    "ask": _ask_ai_agents
}


def use_asker(asker: Optional[Callable[[str, str], Awaitable[dict[str, Any]]]]) -> None:
    """Who answers the principal's token: ai-agents, or a test; ``None`` for ai-agents."""
    _asker["ask"] = asker or _ask_ai_agents


class DeploymentCodeUnread(RuntimeError):
    """The code of the version a deployment runs, not read, in a sentence."""


async def _read_from_ai_agents(
    deployment_uid: str, version: Optional[int], bearer: Optional[str]
) -> dict[str, Any]:
    """What ai-agents answers of a deployment's version: the one named, or with
    ``None`` the one it runs. Its ``code`` read; the rest is `read_deployment`'s.
    """
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.agents.opening import page_origin_headers

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    if not url:
        raise DeploymentCodeUnread(
            f"The code of deployment {deployment_uid} cannot be read: no ai-agents is configured."
        )
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await _asked_with_proof(
                deployment_uid,
                url,
                lambda proved: client.get(
                    f"{url.rstrip('/')}/api/ai-agents/v1/agents/deployments/{deployment_uid}/code",
                    params={} if version is None else {"version": int(version)},
                    # An embed's page, checked as for the principal's token.
                    # With no token, asked as nobody: answered only for a deployment
                    # somebody without an account may talk to, and only
                    # with this runtime's proof.
                    headers={
                        **({"Authorization": f"Bearer {bearer}"} if bearer else {}),
                        **page_origin_headers(),
                        **proved,
                    },
                ),
            )
    except httpx.HTTPError as error:
        raise DeploymentCodeUnread(
            f"ai-agents could not be asked for the code of deployment {deployment_uid}: {error}."
        ) from error
    if response.status_code >= 300:
        detail = ""
        try:
            detail = str((response.json() or {}).get("detail") or "")
        except ValueError:
            detail = response.text[:200]
        raise DeploymentCodeUnread(
            f"ai-agents gave deployment {deployment_uid} no code "
            f"({response.status_code}){': ' + detail if detail else ''}."
        )
    try:
        answer = response.json()
    except ValueError as error:
        raise DeploymentCodeUnread(
            f"ai-agents answered the code of deployment {deployment_uid} in no JSON."
        ) from error
    if not isinstance(answer, dict) or "code" not in answer:
        raise DeploymentCodeUnread(
            f"ai-agents answered the code of deployment {deployment_uid} without it."
        )
    code = answer["code"]
    if code is not None and not isinstance(code, dict):
        raise DeploymentCodeUnread(
            f"ai-agents answered the code of deployment {deployment_uid} in another shape."
        )
    return answer


async def _code_from_ai_agents(
    deployment_uid: str, version: int, bearer: Optional[str]
) -> Optional[dict[str, Any]]:
    answer = await _read_from_ai_agents(deployment_uid, version, bearer)
    return answer["code"]


#: Who answers a deployment's code; replaced by a test.
_code_reader: dict[
    str, Callable[[str, int, Optional[str]], Awaitable[Optional[dict[str, Any]]]]
] = {"read": _code_from_ai_agents}


def use_code_reader(
    reader: Optional[
        Callable[[str, int, Optional[str]], Awaitable[Optional[dict[str, Any]]]]
    ],
) -> None:
    """Who answers a deployment's code: ai-agents, or a test; ``None`` for ai-agents."""
    _code_reader["read"] = reader or _code_from_ai_agents


async def read_deployment_code(
    deployment_uid: str, version: int, bearer: Optional[str]
) -> Optional[dict[str, Any]]:
    """
    The ``app.py`` of the version a deployment runs, ``{file, text}``, or
    ``None`` for a version written as a spec.

    Read from ai-agents (`GET /agents/deployments/{uid}/code`) with the token
    of whoever opened the session and this runtime's proof, admitted as for
    the principal's token: never taken from the request that makes the agent.
    With none — the runtime a deployment is kept on, making the agent a
    visitor without an account talks to — asked as nobody, which ai-agents
    answers only for a deployment such a visitor may talk to, with
    this runtime's proof.

    Parameters
    ----------
    deployment_uid : str
        The deployment the agent serves.
    version : int
        The version its agent runs.
    bearer : str | None
        The token of whoever opened the session; ``None`` to ask as nobody.

    Returns
    -------
    dict | None
        The code, or ``None`` when the version has none.

    Raises
    ------
    DeploymentCodeUnread
        When it could not be read: the agent is not made.
    """
    return await _code_reader["read"](deployment_uid, int(version), bearer)


async def read_deployment(
    deployment_uid: str, version: Optional[int], bearer: Optional[str]
) -> dict[str, Any]:
    """
    What a deployment's version is, as ai-agents says it: what makes its agent
    on a runtime launched for it, in place of anything the caller sent.

    Asked as `read_deployment_code` is, and refused to the same people.

    Parameters
    ----------
    deployment_uid : str
        The deployment.
    version : int | None
        A version its owner moves it to, which ai-agents answers them alone;
        ``None`` for the one it runs.
    bearer : str | None
        The token of whoever opened the session; ``None`` to ask as nobody.

    Returns
    -------
    dict
        ``spec``, ``code``, ``version``, ``agentspec_uid``, ``organization_uid`` and
        ``spend_limit``.

    Raises
    ------
    DeploymentCodeUnread
        When ai-agents refused it, or did not say all of it: nothing is made
        from a part of it, and nothing the caller sent takes its place.
    """
    answer = await _read_from_ai_agents(deployment_uid, version, bearer)
    said = answer.get("version")
    if (
        not isinstance(answer.get("spec"), dict)
        or not isinstance(said, int)
        or said < 1
        or not answer.get("agentspec_uid")
    ):
        raise DeploymentCodeUnread(
            f"ai-agents did not say what deployment {deployment_uid} runs."
        )
    return answer


async def read_launched_app(
    bearer: Optional[str], version: Optional[int] = None
) -> Optional[str]:
    """
    Read what the deployment this runtime was launched for runs, as it is given
    its proof, before any agent is made: what its start hooks declare from.

    Parameters
    ----------
    bearer : str | None
        The token of whoever launched it, which ai-agents answers as it would
        a session of theirs.
    version : int | None
        The version its launch names (`read_deployment`).

    Returns
    -------
    str | None
        Why it was not read, or ``None``. Not read, the start hooks declare
        nothing, and the agent is refused in the same sentence as it is made.
    """
    deployment = launched_for()
    try:
        answer = await read_deployment(deployment, version, bearer)
    except DeploymentCodeUnread as unread:
        return str(unread)
    _LAUNCHED_APP.update(
        spec=answer["spec"],
        instance={
            "agentspec_uid": str(answer["agentspec_uid"]),
            "deployment_uid": deployment,
            "version": int(answer["version"]),
            # Its name at its four addresses, when they are on (ai-agents' word).
            **({"address": str(answer["address"])} if answer.get("address") else {}),
        },
    )
    return None


class OwnerSecretsUnread(RuntimeError):
    """The owner's secrets of the deployment this runtime was launched for, not read."""


async def read_owner_secrets() -> dict[str, str]:
    """
    What the deployment this runtime was launched for declares, of its owner's vault.

    Asked over its proof alone, of the ai-agents it was given with it, whatever
    the environment says since: nobody's token says whose vault it is.

    Returns
    -------
    dict[str, str]
        The secrets, by name.

    Raises
    ------
    OwnerSecretsUnread
        When ai-agents refused, or could not be asked: nothing is given then,
        least of all the launcher's in their place.
    """
    import httpx

    deployment = launched_for()
    url = _PROOF.get("ai_agents_url", "")
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{url}/api/ai-agents/v1/agents/deployments/{deployment}/owner-secrets",
                headers=_proved(deployment, url),
            )
    except httpx.HTTPError as error:
        raise OwnerSecretsUnread(
            f"ai-agents could not be asked for what deployment {deployment} declares "
            f"({type(error).__name__})."
        ) from None
    if response.status_code >= 300:
        detail = ""
        try:
            detail = str((response.json() or {}).get("detail") or "")
        except ValueError:
            pass
        raise OwnerSecretsUnread(
            f"ai-agents gave deployment {deployment} none of its owner's secrets "
            f"({response.status_code}){': ' + detail if detail else ''}."
        )
    answer = response.json() or {}
    _LAUNCHED_BY_OWNER["said"] = answer.get("launched_by_owner") is True
    return dict(answer.get("secrets") or {})


async def ensure_launcher_known() -> None:
    """Whether its owner launched this runtime, asked of ai-agents once when it has
    not been said yet.

    The companion reads the owner's secrets in the start hooks, which is when
    ai-agents says who launched the runtime; the keeper's relaunch of a kept
    deployment made its agent before that read, so a skill needing an owner's
    secret in the sandbox was refused on every relaunch, and only the owner's own
    launch from the Studio got through. Asked here, the answer is the same one
    the companion gets; not answered, the kernel gets nothing, as before.
    """
    if not launched_for() or "said" in _LAUNCHED_BY_OWNER:
        return
    try:
        await read_owner_secrets()
    except OwnerSecretsUnread:
        return


async def _ensure_held(
    key: str,
    bearer: Optional[str],
    ask: Callable[[str], Awaitable[dict[str, Any]]],
    refusal: Callable[[], Optional[str]],
    what: str,
) -> dict[str, Any]:
    """A token held under ``key``, asked for with ``bearer`` when none is held
    or it runs out: what a deployment's principal and a Preview share.

    Returns what ai-agents answered when it was asked now, else ``{}``.
    """
    held = _HELD.get(key)
    fresh = (
        held is not None and held["expires_at"] - time.time() > REFRESH_MARGIN_SECONDS
    )
    if fresh:
        return {}
    from agent_runtimes.agents import egress_principal  # noqa: PLC0415

    # A principal put in at egress is read with nobody's token: asked whoever calls.
    if bearer or (egress_principal.at_egress() and not key.startswith("preview:")):
        try:
            answer = await ask(bearer or "")
        except PrincipalTokenMissing:
            if not refusal():
                # Still good for a few minutes: the next request asks again.
                return {}
            raise
        token = str(answer.get("access_token") or "")
        if not token:
            raise PrincipalTokenMissing(f"ai-agents answered {what} no token.")
        give_principal_token(
            key,
            token,
            expires_in=int(answer.get("expires_in") or 0),
            principal_uid=str(answer.get("principal_uid") or ""),
            claims=answer.get("claims"),
        )
        return answer
    said = refusal()
    if said:
        raise PrincipalTokenMissing(said)
    return {}


async def ensure_principal_token(
    deployment_uid: str, bearer: Optional[str], *, session: str = ""
) -> str:
    """
    The principal's token for a deployment, asked for when none is held or it runs out.

    Parameters
    ----------
    deployment_uid : str
        The deployment the agent serves.
    bearer : str | None
        The token of whoever opened the session or sent the request.
    session : str
        The address of the session the caller posts in without having
        opened it (somebody it is shared with), ``""`` for a session of
        their own: said to ai-agents with the question, and kept for the
        request (`POSTED_SESSION`) so a renewal during their turn says it
        too — the agent's own sharing does not let them in.

    Returns
    -------
    str
        The token.

    Raises
    ------
    PrincipalTokenMissing
        When none is held and none could be had: the agent is not made, or
        calls nothing.
    """
    POSTED_SESSION.set(session)
    answer = await _ensure_held(
        deployment_uid,
        bearer,
        lambda asking: _asker["ask"](deployment_uid, asking),
        lambda: principal_token_refusal(deployment_uid),
        f"deployment {deployment_uid}",
    )
    if answer:
        logger.info(
            "Deployment %s acts as its principal %s.",
            deployment_uid,
            answer.get("principal_uid") or "?",
        )
    return str(_HELD[deployment_uid]["token"])


async def renew_principal_token(deployment_uid: str, bearer: str) -> float:
    """
    Ask for a deployment's principal's token now, whatever is held: what keeps
    an always-on agent acting.

    An always-on agent is asked mostly by callers whose token is no reason to
    ask for its principal's — a visitor's over A2A, a key granted to its
    route — so the token its agent was made with runs out an hour later and
    nothing asks again. ai-agents, which keeps it on, renews it before then
    with a key of its owner IAM mints for the runtime.

    Parameters
    ----------
    deployment_uid : str
        The deployment an agent on this runtime serves.
    bearer : str
        The token to ask ai-agents with: its owner's key for the always-on runtime.

    Returns
    -------
    float
        When the new token runs out (epoch seconds).

    Raises
    ------
    PrincipalTokenMissing
        When no agent here serves that deployment, or ai-agents gave no token:
        what is held is left as it is.
    """
    if not holds_principal_token(deployment_uid):
        raise PrincipalTokenMissing(
            f"No agent on this runtime serves deployment {deployment_uid}: its principal is not asked for here."
        )
    answer = await _asker["ask"](deployment_uid, bearer)
    token = str(answer.get("access_token") or "")
    if not token:
        raise PrincipalTokenMissing(
            f"ai-agents answered deployment {deployment_uid} no token."
        )
    give_principal_token(
        deployment_uid,
        token,
        expires_in=int(answer.get("expires_in") or 0),
        principal_uid=str(answer.get("principal_uid") or ""),
        claims=answer.get("claims"),
    )
    logger.info(
        "Deployment %s's principal token renewed by its keeper.", deployment_uid
    )
    return float(_HELD[deployment_uid]["expires_at"])


def api_key_for(deployment_uid: str) -> Callable[[], Awaitable[str]]:
    """
    The API key a deployment's model calls ai-inference with: its principal's token.

    Read as each call is made, as the runtime's inference token is, and never
    that token in its place.

    Parameters
    ----------
    deployment_uid : str
        The deployment.

    Returns
    -------
    Callable[[], Awaitable[str]]
        What the OpenAI client asks before each request.
    """

    async def api_key() -> str:
        from agent_runtimes.models.offered import InferenceTokenMissing

        refusal = principal_token_refusal(deployment_uid)
        if refusal:
            raise InferenceTokenMissing(refusal)
        return str(_HELD[deployment_uid]["token"])

    return api_key


#: deployment uid -> the renewal under way after its execution ended: concurrent
#: calls refused alike wait for one ask.
_RENEWING: dict[str, "asyncio.Future[None]"] = {}


def renewer_after_execution_ended(
    deployment_uid: str, ask_fresh: Callable[[], Awaitable[None]]
) -> Callable[[str], Awaitable[str]]:
    """
    How a run's gateway toolsets renew a deployment's principal token when the
    gateway refuses a call because the execution it was issued for has ended
    (the deployment moved to a new spec version).

    Parameters
    ----------
    deployment_uid : str
        The deployment whose principal token is held here.
    ask_fresh : Callable[[], Awaitable[None]]
        Asks ai-agents for a new token and holds it; never raises.

    Returns
    -------
    Callable[[str], Awaitable[str]]
        Given the token refused, the token now held when it is another one —
        renewed by another call already, or asked for now, once for concurrent
        calls — else ``""``.
    """

    async def renew(stale: str) -> str:
        held = principal_token(deployment_uid)
        if held and held != stale:
            return held
        under_way = _RENEWING.get(deployment_uid)
        if under_way is None:
            under_way = asyncio.ensure_future(ask_fresh())
            _RENEWING[deployment_uid] = under_way
            under_way.add_done_callback(
                lambda _done: _RENEWING.pop(deployment_uid, None)
            )
        await under_way
        fresh = principal_token(deployment_uid) or ""
        return "" if fresh == stale else fresh

    return renew


def _deployment_renewal(
    deployment_uid: str, bearer: Optional[str]
) -> Callable[[], Awaitable[None]]:
    """A deployment's runtime's: asked with the token the run's request carries. A
    token not renewed is left held, as the keeper's renewal reads it.
    """

    async def ask_fresh() -> None:
        from agent_runtimes.agents import egress_principal  # noqa: PLC0415

        if not bearer and not egress_principal.at_egress():
            return
        try:
            answer = await _asker["ask"](deployment_uid, bearer or "")
        except PrincipalTokenMissing as error:
            logger.warning(
                "Deployment %s's execution ended and its principal token could not be renewed: %s",
                deployment_uid,
                error,
            )
            return
        token = str(answer.get("access_token") or "")
        if not token:
            return
        give_principal_token(
            deployment_uid,
            token,
            expires_in=int(answer.get("expires_in") or 0),
            principal_uid=str(answer.get("principal_uid") or ""),
            claims=answer.get("claims"),
        )
        logger.info(
            "Deployment %s's execution ended: its principal token renewed.",
            deployment_uid,
        )

    return ask_fresh


async def gateway_toolsets_of_the_run(
    agent_id: Optional[str],
    toolsets: list[Any],
    bearer: Optional[str],
    conversation: str = "",
) -> list[Any]:
    """
    An agent's run reaches the Datalayer MCP gateway as the agent, never with the runtime's key.

    A deployment's run with its principal's token — its servers in
    each user's name with the token of the person talking to it — and
    a Preview's with the token its run carries, the person's narrowed to the
    Spaces its agent is granted: the gateway holds each to those
    Spaces. Any other agent's toolsets are left as they are.

    Parameters
    ----------
    agent_id : str | None
        The agent running.
    toolsets : list[Any]
        Its toolsets, as the process holds them.
    bearer : str | None
        The token the run's request carries.
    conversation : str
        The conversation the run is a turn of: an A2A request's context, a
        session's uid; the session the run records in when unsaid
        (`record.current_session`). The gateway keeps its holds under it, and
        the calls it held for this person in it are resumed now
        (`held_calls.resume`).

    Returns
    -------
    list[Any]
        The toolsets, the gateway's reached with the agent's token.
    """
    from agent_runtimes.agents.acting import run_goes_without
    from agent_runtimes.agents.record import current_session
    from agent_runtimes.mcp import held_calls

    conversation = conversation or current_session()
    # Said anew by each run: what a run before it in this context went without is not this one's.
    run_goes_without("", ())
    reached = await _gateway_toolsets(agent_id, toolsets, bearer, conversation)
    await held_calls.resume(bearer or "", conversation, reached)
    return reached


async def _gateway_toolsets(
    agent_id: Optional[str],
    toolsets: list[Any],
    bearer: Optional[str],
    conversation: str,
) -> list[Any]:
    """The toolsets of `gateway_toolsets_of_the_run`, before the held calls are resumed."""
    from agent_runtimes.agents.acting import servers_in_users_name, tools_in_users_name
    from agent_runtimes.agents.poppy_connections import companies_of_agent
    from agent_runtimes.mcp.datalayer_gateway import (
        toolsets_for_the_run,
        toolsets_in_users_name_for_the_run,
    )
    from agent_runtimes.models.models import agentspec_instance_of

    instance = agentspec_instance_of(agent_id)
    if not instance or not str(instance.get("agentspec_uid") or "").strip():
        # As the process holds them, but the gateway's servers in each user's
        # name: reached with the token of who asks, never the process's key,
        # left out when nobody asks with one.
        return toolsets_in_users_name_for_the_run(
            toolsets,
            servers_in_users_name(agent_id),
            tools_in_users_name=tools_in_users_name(agent_id),
            users_token=bearer or "",
            conversation=conversation,
            asker=bearer or "",
        )
    deployment = deployment_of(instance)
    if not deployment:
        # A Preview: its session's run carries the person's token narrowed to
        # the granted Spaces (`sessions.LiveSession.run_token`); without one,
        # the gateway is reached with none and refuses.
        return toolsets_for_the_run(
            toolsets,
            bearer or "",
            in_users_name=servers_in_users_name(agent_id),
            tools_in_users_name=tools_in_users_name(agent_id),
            users_token=bearer or "",
            companies=companies_of_agent(agent_id),
            conversation=conversation,
            asker=bearer or "",
        )
    from agent_runtimes.agents.visitors import in_visitor_turn

    if in_visitor_turn():
        # A visitor acts in nobody's name. The gateway's servers the agent
        # connects to in its owner's account are reached as its principal, with
        # its owner's grants, and only read (`visitors.visitor_refusal`); none
        # in each user's name, for there is no user. Of the companies it works
        # with, only one the deployment lets its visitors use, in its owner's
        # account, as ai-agents says it to this runtime (`visitors_poppy`);
        # every other one is left out. Of that company's tools the run is
        # offered three — read, propose, confirm — and no other:
        # `pap_mcp_call` could reach the company's order operation around the
        # approval the gateway records, so the model never sees it.
        from agent_runtimes.agents import visitors_poppy
        from agent_runtimes.agents.poppy_connections import domain_of

        let_in: dict[str, tuple[str, ...]] = {}
        if await visitors_poppy.ensure(deployment):
            visitors_poppy.enter_run(deployment)
            let_in = dict(visitors_poppy.companies_of(deployment))
        return toolsets_for_the_run(
            toolsets,
            principal_token(deployment) or "",
            in_users_name=servers_in_users_name(agent_id),
            tools_in_users_name=tools_in_users_name(agent_id),
            users_token="",
            companies=tuple(
                (sid, acting)
                for sid, acting in companies_of_agent(agent_id)
                if acting == "owner" and domain_of(sid) in let_in
            ),
            company_tools=visitors_poppy.VISITOR_COMPANY_TOOLS,
            # Renewed by the keeper, never asked with a visitor's token.
            renew=renewer_after_execution_ended(
                deployment, _deployment_renewal(deployment, None)
            ),
            conversation=conversation,
        )
    from agent_runtimes.agents.acting import (
        acting_token,
        covered_over_a2a,
        given_to,
        run_goes_without,
    )

    in_users_name = servers_in_users_name(agent_id)
    companies = companies_of_agent(agent_id)
    # A person asked over A2A with their own key reaches the servers it
    # covers with it, IAM asked nothing for them; the others as before.
    own_servers = covered_over_a2a(bearer, in_users_name)
    in_their_name = bool(in_users_name - own_servers) or any(
        acting != "owner" for _, acting in companies
    )
    users_token = await acting_token(deployment, bearer) if in_their_name else ""
    # What the run goes without for want of the person's token alone: said to
    # the run and on its stream when somebody signed in is talking to it and
    # has not let it act in their name — never asked of IAM again for it.
    without: list[str] = []
    reached = toolsets_for_the_run(
        toolsets,
        principal_token(deployment) or "",
        in_users_name=in_users_name,
        tools_in_users_name=tools_in_users_name(agent_id),
        users_token=users_token,
        own_servers=own_servers,
        own_token=(bearer or "") if own_servers else "",
        companies=companies,
        renew=renewer_after_execution_ended(
            deployment, _deployment_renewal(deployment, bearer)
        ),
        conversation=conversation,
        asker=bearer or "",
        without_users_token=without,
    )
    if (
        without
        and bearer
        and in_their_name
        and not users_token
        # A session woken for a person runs on its owner's key: nobody is
        # there to let it act in their name.
        and not given_to(deployment, bearer)
    ):
        run_goes_without(deployment, without)
    return reached


# --- a Preview, held to its agent's Space grants ----------


def preview_grants(app: Any) -> dict[str, Any]:
    """What an agent spec grants a Preview of it, as ai-agents is asked to narrow its token to.

    Its ``permissions`` (the Spaces) and its ``pap`` connections
    (the companies it works with): a Preview whose token
    named no company had every call of the gateway's `pap` toolset refused.
    And its ``pact`` connections and ``commerce`` merchants (the businesses
    and the test merchants it asks for the person):
    without them, a Preview of *Travel Desk* or *Shopping Desk* had every
    call of the gateway's `pact`, `ucp` and `acp` toolsets refused. And the
    sites it reads signed (``signed_fetch``), for the
    gateway's `signed-fetch` toolset.
    """
    pap = app.pap.model_dump(mode="json", by_alias=True, exclude_none=True)
    pact = app.pact.model_dump(mode="json", by_alias=True, exclude_none=True)
    commerce = app.commerce.model_dump(mode="json", by_alias=True, exclude_none=True)
    signed_fetch = app.signed_fetch.model_dump(
        mode="json", by_alias=True, exclude_none=True
    )
    return {
        # A repository lent to its computer, unset, is not said: ai-agents
        # is asked with the shape it knows.
        "permissions": app.permissions.model_dump(mode="json", exclude_none=True),
        "pap": {"connections": pap.get("connections") or []},
        "pact": {"connections": pact.get("connections") or []},
        "commerce": {"merchants": commerce.get("merchants") or []},
        "signed_fetch": {"sites": signed_fetch.get("sites") or []},
    }


def preview_key(agentspec_uid: str, person_uid: str, grants: Mapping[str, Any]) -> str:
    """Where a Preview's token is held: by agent, the person trying it,
    and what its agent spec grants now (`preview_grants`) — a list changed is a
    token asked again, never one narrowed to the list before.
    """
    permissions = grants.get("permissions") or {}
    spaces = sorted(
        (str(grant.get("space") or ""), str(grant.get("access") or "read"))
        for grant in permissions.get("spaces") or []
    )
    companies = sorted(
        json.dumps(connection, sort_keys=True)
        for connection in (grants.get("pap") or {}).get("connections") or []
    )
    # The businesses and merchants it asks for the person,
    # and the sites it reads signed.
    others = sorted(
        json.dumps(connection, sort_keys=True)
        for connection in [
            *((grants.get("pact") or {}).get("connections") or []),
            *((grants.get("commerce") or {}).get("merchants") or []),
            *((grants.get("signed_fetch") or {}).get("sites") or []),
        ]
    )
    digest = hashlib.sha256(
        json.dumps([spaces, companies, *([others] if others else [])]).encode("utf-8")
    ).hexdigest()[:16]
    return f"preview:{agentspec_uid}:{person_uid}:{digest}"


def preview_token_refusal(
    agentspec_uid: str, person_uid: str, grants: Mapping[str, Any]
) -> Optional[str]:
    """Why a Preview of an agent cannot reach anything now, or ``None`` when it can."""
    held = _HELD.get(preview_key(agentspec_uid, person_uid, grants))
    if not held:
        return (
            f"The Preview of {agentspec_uid} holds no token narrowed to the Spaces and the "
            "companies its agent is granted: it reaches nothing."
        )
    if held["expires_at"] <= time.time():
        return (
            f"The token of the Preview of {agentspec_uid} expired: it reaches nothing more. "
            "Send a message again."
        )
    return None


def preview_token(
    agentspec_uid: str, person_uid: str, grants: Mapping[str, Any]
) -> Optional[str]:
    """A Preview's token, or ``None`` when it has none it may use."""
    if preview_token_refusal(agentspec_uid, person_uid, grants):
        return None
    return str(_HELD[preview_key(agentspec_uid, person_uid, grants)]["token"])


async def _ask_ai_agents_for_a_preview(
    agentspec_uid: str, grants: Mapping[str, Any], bearer: str
) -> dict[str, Any]:
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    if not url:
        raise PrincipalTokenMissing(
            f"The Preview of {agentspec_uid} cannot be held to its grants: no ai-agents is configured."
        )
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                f"{url.rstrip('/')}/api/ai-agents/v1/agents/{agentspec_uid}/preview-token",
                json=dict(grants),
                headers={"Authorization": f"Bearer {bearer}"},
            )
    except httpx.HTTPError as error:
        raise PrincipalTokenMissing(
            f"ai-agents could not be asked for the Preview of {agentspec_uid}: {error}."
        ) from error
    if response.status_code >= 300:
        detail = ""
        try:
            detail = str((response.json() or {}).get("detail") or "")
        except ValueError:
            detail = response.text[:200]
        raise PrincipalTokenMissing(
            f"ai-agents gave the Preview of {agentspec_uid} no token "
            f"({response.status_code}){': ' + detail if detail else ''}."
        )
    return dict(response.json() or {})


#: Who answers a Preview's token; replaced by a test.
_preview_asker: dict[
    str, Callable[[str, Mapping[str, Any], str], Awaitable[dict[str, Any]]]
] = {"ask": _ask_ai_agents_for_a_preview}


def use_preview_asker(
    asker: Optional[Callable[[str, Mapping[str, Any], str], Awaitable[dict[str, Any]]]],
) -> None:
    """Who answers a Preview's token: ai-agents, or a test; ``None`` for ai-agents."""
    _preview_asker["ask"] = asker or _ask_ai_agents_for_a_preview


async def ensure_preview_token(
    agentspec_uid: str,
    person_uid: str,
    grants: Mapping[str, Any],
    bearer: Optional[str],
) -> str:
    """
    The token a Preview runs with, asked for when none is held or it runs out.

    The user's own, narrowed by ai-agents and IAM to what the agent spec the
    Preview runs grants (``permissions.spaces``, and the companies of its
    ``pap.connections`` in the person's name) — nothing
    when it grants nothing — asked for with the person's token, as a
    deployment's principal's is with its opener's, and kept in memory.

    Parameters
    ----------
    agentspec_uid : str
        The agent tried, as Datalayer knows it.
    person_uid : str
        Who is trying it.
    grants : Mapping[str, Any]
        What the agent spec the Preview runs grants (`preview_grants`).
    bearer : str | None
        The person's token, from the request.

    Returns
    -------
    str
        The token.

    Raises
    ------
    PrincipalTokenMissing
        When none is held and none could be had: the Preview runs nothing.
    """
    if not agentspec_uid:
        raise PrincipalTokenMissing(
            "A Preview reaches the Spaces its agent is granted on Datalayer, "
            "and this one is not there: save it first."
        )
    key = preview_key(agentspec_uid, person_uid, grants)
    answer = await _ensure_held(
        key,
        bearer,
        lambda asking: _preview_asker["ask"](agentspec_uid, grants, asking),
        lambda: preview_token_refusal(agentspec_uid, person_uid, grants),
        f"the Preview of {agentspec_uid}",
    )
    if answer:
        logger.info(
            "The Preview of %s for %s reaches %d Space(s) and %d company(ies).",
            agentspec_uid,
            person_uid,
            len(answer.get("spaces") or []),
            len(answer.get("companies") or []),
        )
    return str(_HELD[key]["token"])
