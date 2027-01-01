# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A deployment's connections in the name of who uses it.

An agent's connection may act in the name of each person who uses it
(`as: user`) rather than its owner's. Its principal's token never reaches such
a connection to the Datalayer MCP gateway: the gateway refuses it, saying so.
What reaches it is a token of **the person** naming the agent, which IAM
mints from what that person let the agent do in their name — given at
its address, listed and ended in their settings.

How it gets here: on each request of a deployment's agent, with the token of
the person talking to it, the runtime asks IAM for what they let this
deployment do (`GET /oauth/task-grants/acting`) and, when one stands, a token
from it (`POST /oauth/task-grants/acting/{uid}/token`), kept in memory by
person and deployment until less than :data:`REFRESH_MARGIN_SECONDS` are left.
The gateway's servers in the person's name are reached with it, the others
with the principal's. When the person has not let it act in their name, those
servers are left out of their turn, never reached with an empty Bearer nor
with anybody else's token: the run is told so (:func:`goes_without_instruction`),
and so is whoever reads its stream (:data:`ACTING_REQUIRED_EVENT`), so that
the agent says how the person lets it act in their name.

**A session woken for a person**: a session nobody opened,
woken by an event of one person's own source — a message in their mailbox
— runs on the owner's temporary key, with which IAM would list what the
*owner* let agents do, never the person's. The scheduler, which wakes
it, mints that person's token naming the agent from their grant (as
its mail watch does to read the mailbox) and gives it with the session
request, in :data:`ACTING_TOKEN_HEADER`, minted per wake and never kept
anywhere; the route puts it where a person's own session's would be
(`given`), keyed on the request's bearer, so every run of the session finds
it through `acting_token` as any session does — Gmail and the gateway's
servers in the person's name alike. A token given is the only one that
session acts with: ended, nothing more is reached in their name, and IAM is
never asked with the owner's key in its place.

**A person asked over A2A with their own key**: a key granted
to the agent's A2A route, minted with the person as its subject, whose
``datalayer_connection`` detail covers a server in each user's name
(:func:`covered_over_a2a`), reaches that server itself for that turn: IAM is
asked no acting grant, and the gateway decides each call for that person.
The key is held in the turn's toolset's header only: never logged, never
kept here, never given to the model or a child process.
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
import json
import logging
import time
from typing import Any, Awaitable, Callable, Iterable, Mapping, Optional

logger = logging.getLogger(__name__)

__all__ = [
    "ACTING_REQUIRED_EVENT",
    "ACTING_TOKEN_HEADER",
    "REFRESH_MARGIN_SECONDS",
    "CONNECTION_DETAIL",
    "acting_token",
    "catalogue_connections",
    "connection_acts_as",
    "connection_server",
    "covered_over_a2a",
    "forget_acting",
    "given",
    "given_to",
    "goes_without_event",
    "goes_without_instruction",
    "only_in_users_name",
    "person_woken_for",
    "remember_servers_in_users_name",
    "run_goes_without",
    "run_went_without",
    "servers_in_users_name",
    "tools_in_users_name",
    "use_iam",
]

#: The request header a session woken for a person is given their token in.
ACTING_TOKEN_HEADER = "X-Datalayer-Acting-Token"

#: Asked again when less than this is left.
REFRESH_MARGIN_SECONDS = 120

#: agent id -> the gateway's servers its agent reaches in each user's name.
_IN_USERS_NAME: dict[str, frozenset[str]] = {}

#: agent id -> server -> the tools its connections in each user's name offer (`only`).
_ONLY: dict[str, dict[str, tuple[str, ...]]] = {}

#: (person's token digest, deployment) -> {"token", "expires_at"}. Process memory only.
_HELD: dict[tuple[str, str], dict[str, Any]] = {}


def _id_of(ref: str) -> str:
    base, _, version = str(ref).rpartition(":")
    return base if base and "." in version else str(ref)


def _field(connection: Any, *keys: str) -> Any:
    for key in keys:
        value = (
            connection.get(key)
            if isinstance(connection, Mapping)
            else getattr(connection, key, None)
        )
        if value is not None:
            return value
    return None


def connection_acts_as(connection: Any) -> str:
    """In whose name a connection (a model or its dict) acts: ``owner`` when it says nothing."""
    value = _field(connection, "acts_as", "as")
    return str(getattr(value, "value", value) or "owner")


def connection_server(connection: Any) -> str:
    """The server a connection (a model, its dict or a ref) reaches, without its version."""
    if isinstance(connection, str):
        return _id_of(connection)
    return _id_of(str(_field(connection, "server") or ""))


def _on_the_gateway_in_users_name(connections: Iterable[Any] | None) -> list[Any]:
    from agent_runtimes.mcp.datalayer_gateway import gateway_query

    return [
        connection
        for connection in connections or ()
        if connection_acts_as(connection) == "user"
        and connection_server(connection)
        and gateway_query(connection_server(connection)) is not None
    ]


def only_in_users_name(connections: Iterable[Any] | None) -> frozenset[str]:
    """The gateway's servers an agent connects to in each user's name and never in its owner's.

    The runtime starts no process for them and is given no key for them: each
    run reaches them with the token of who asks (`toolsets_for_the_run`).
    """
    listed = list(connections or ())
    owners = {
        connection_server(connection)
        for connection in listed
        if connection_acts_as(connection) != "user"
    }
    return (
        frozenset(
            connection_server(connection)
            for connection in _on_the_gateway_in_users_name(listed)
        )
        - owners
    )


def catalogue_connections(agent_id: str | None) -> list[Any]:
    """The connections of a catalogue agent, flat over what it extends; none for an id it lacks."""
    if not agent_id:
        return []
    from agentspecs import agents as spec

    found = spec.get_agent(str(agent_id))
    if found is None:
        return []
    return list(spec.resolve_agent(found).mcp_servers)


def remember_servers_in_users_name(
    agent_id: str, connections: Iterable[Any] | None
) -> None:
    """Keep which of an agent's connections reach the gateway in each user's name; none forgets.

    With them, the tools each may offer (its ``only``): none kept is every tool.
    """
    users = _on_the_gateway_in_users_name(connections)
    servers = frozenset(connection_server(connection) for connection in users)
    only: dict[str, tuple[str, ...]] = {}
    unrestricted: set[str] = set()
    for connection in users:
        server = connection_server(connection)
        patterns = tuple(str(pattern) for pattern in _field(connection, "only") or ())
        if not patterns:
            unrestricted.add(server)
        else:
            only[server] = (*only.get(server, ()), *patterns)
    if servers:
        _IN_USERS_NAME[agent_id] = servers
        _ONLY[agent_id] = {
            server: patterns
            for server, patterns in only.items()
            if server not in unrestricted
        }
    else:
        _IN_USERS_NAME.pop(agent_id, None)
        _ONLY.pop(agent_id, None)


def servers_in_users_name(agent_id: str | None) -> frozenset[str]:
    """The gateway's servers the agent an agent extends reaches in each user's name."""
    return _IN_USERS_NAME.get(agent_id or "", frozenset())


def tools_in_users_name(agent_id: str | None) -> dict[str, tuple[str, ...]]:
    """Of those servers, the tools each may offer (its connections' ``only``); unlisted, every tool."""
    return dict(_ONLY.get(agent_id or "", {}))


def forget_acting() -> None:
    """Forget every token held: a test, or a runtime told to."""
    _HELD.clear()


def given_to(deployment_uid: str, bearer: Optional[str]) -> bool:
    """Whether the token a session of this deployment acts with was given with
    its request (`given`): its bearer is then its owner's key, and whoever
    the session was woken for is not there to let the agent act in their name.
    """
    if not deployment_uid or not bearer:
        return False
    held = _HELD.get((hashlib.sha256(bearer.encode()).hexdigest(), deployment_uid))
    return held is not None and bool(held.get("given"))


# --- a turn of a person who has not let the agent act in their name -------------------

#: The AG-UI custom event of a turn that goes without the servers its agent
#: reaches in each person's name, for the person talking has not let it act
#: in theirs: ``{"deployment_uid": ..., "principal_uid": ..., "person_uid":
#: ..., "servers": [...]}``.
ACTING_REQUIRED_EVENT = "acting.grant_required"

#: The deployment the run in this context is of and the servers it goes
#: without for that reason, sorted; set as its toolsets are made
#: (`principal.gateway_toolsets_of_the_run`).
_GOES_WITHOUT: contextvars.ContextVar[tuple[str, tuple[str, ...]]] = (
    contextvars.ContextVar("acting_goes_without", default=("", ()))
)


def run_goes_without(deployment_uid: str, servers: Iterable[str]) -> None:
    """Say which servers this run of a deployment goes without, for the person
    talking has not let its agent act in their name; none says it goes without none.
    """
    _GOES_WITHOUT.set((deployment_uid, tuple(sorted(set(servers)))))


def run_went_without() -> tuple[str, tuple[str, ...]]:
    """The deployment this run is of and the servers it goes without for want
    of the person's yes, sorted; ``("", ())`` when it goes without none.
    """
    return _GOES_WITHOUT.get()


#: The channels a chat says it is (`sessions.presence.CLIENT_CHANNELS`): its
#: notice has the button.
_CHAT_CHANNELS = frozenset({"web", "desktop", "vscode", "mobile"})


def goes_without_instruction(servers: Iterable[str], channel: str = "") -> str:
    """What a run is told when the person talking has not let its agent act in their name.

    The way to allow it is the one that fits where the turn came from, as
    its request said its channel: the button of a chat's notice, `agent
    sessions join` from a terminal in a session, else the agent's page or
    `agent ask`.
    """
    if channel in _CHAT_CHANNELS:
        how = "press Let it act in my name, shown with your answer"
    elif channel == "cli":
        how = "allow it with `agent sessions join <address> --in-my-name`"
    elif channel == "client":
        # Asked through a client (`sessions.asked`): it never acts in their name.
        how = (
            "ask it on your page or with `agent ask <address> --in-my-name` instead: "
            "a question asked through a client never acts in their name"
        )
    else:
        how = (
            "allow it on your page (Let it act in my name) or with "
            "`agent ask <address> --in-my-name`"
        )
    return (
        "The person talking to you now has not let you act in their name, so these "
        f"servers are not reachable this turn: {', '.join(servers)}. When they ask for "
        "something that needs one of them, do not say its tools are missing or broken: "
        f"say that they can {how}, then ask again."
    )


def goes_without_event(
    deployment_uid: str,
    servers: Iterable[str],
    principal_uid: str = "",
    person_uid: str = "",
) -> Any:
    """Build the AG-UI custom event that says which servers a turn goes without.

    With the agent's principal and whose turn it was, a chat gives the
    person's yes itself, and shows the notice to nobody else.
    """
    from ag_ui.core import CustomEvent

    return CustomEvent(
        name=ACTING_REQUIRED_EVENT,
        value={
            "deployment_uid": deployment_uid,
            "principal_uid": principal_uid,
            "person_uid": person_uid,
            "servers": list(servers),
        },
    )


def person_woken_for(woken_by: Optional[Mapping[str, Any]]) -> tuple[str, str]:
    """Whose own source an event woke a session for, and their grant: ``("", "")`` when nobody's.

    An event's details are ids (`deployments.event_details`); a mail watch
    names the ``person`` whose mailbox the message arrived in and the
    ``grant`` they gave the agent. Read only of what
    `routes.agentspecs._woken_by` let by, and what it names grants nothing here: the
    token that comes with it does, which the scheduler mints only for a wake
    its own watch sealed, and which :func:`given` holds to this deployment.
    """
    if not isinstance(woken_by, Mapping):
        return "", ""
    details = woken_by.get("details")
    if not isinstance(details, Mapping):
        return "", ""
    return str(details.get("person") or "").strip(), str(
        details.get("grant") or ""
    ).strip()


def _claims_of(token: str) -> dict[str, Any]:
    """What a token says, unverified: IAM verifies it wherever it is used."""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("not a token IAM minted")
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
    except (ValueError, UnicodeError, TypeError):
        raise ValueError("not a token IAM minted") from None
    if not isinstance(claims, dict):
        raise ValueError("not a token IAM minted")
    return claims


def given(
    deployment_uid: str,
    bearer: str,
    token: str,
    *,
    person: str,
    grant: str = "",
) -> None:
    """A person's token naming the agent, given with the request of a
    session woken for their own source: held where the
    session's runs find it, as a person's own session's is.

    Parameters
    ----------
    deployment_uid : str
        The deployment the woken session runs.
    bearer : str
        The session request's own bearer: the owner's key the scheduler
        runs the session with, which every run of the session carries.
    token : str
        The token IAM minted for the person from their grant, as the
        scheduler was given it.
    person : str
        Who the event says the session is woken for: the token's ``sub``.
    grant : str
        Their grant, when the event names it: the token's ``task_grant_uid``.

    Raises
    ------
    ValueError
        The token is not one IAM minted for that person from that grant, or
        has ended, in a sentence: the session is refused, never run with
        the owner's or the principal's in its place.
    """
    if not deployment_uid or not bearer:
        raise ValueError(
            "A token naming the agent is given to a deployment's session only."
        )
    try:
        claims = _claims_of(token)
    except ValueError as why:
        raise ValueError(f"The token given naming the agent is {why}.") from None
    if str(claims.get("sub") or "") != person:
        raise ValueError(
            f"The token given naming the agent is not {person}'s, whose source the session is woken for."
        )
    if grant and str(claims.get("task_grant_uid") or "") != grant:
        raise ValueError(
            "The token given naming the agent was not minted from the grant the event names."
        )
    from agent_runtimes.agents.principal import principal_uid_of

    if str(claims.get("agent_uid") or "") != principal_uid_of(deployment_uid):
        raise ValueError("The token given names another agent than this deployment's.")
    try:
        expires_at = float(claims.get("exp") or 0)
    except (TypeError, ValueError):
        expires_at = 0.0
    if expires_at <= time.time():
        raise ValueError("The token given naming the agent has ended.")
    key = (hashlib.sha256(bearer.encode()).hexdigest(), deployment_uid)
    _HELD[key] = {"token": token, "expires_at": expires_at, "given": True}


#: The detail of a key naming a connection it reaches (`datalayer_common.authorization_details`).
CONNECTION_DETAIL = "datalayer_connection"


def _details_of(claims: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """A token's ``authorization_details``, as a list or as the JSON string IAM may write."""
    details = claims.get("authorization_details")
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except ValueError:
            return []
    return [
        detail
        for detail in (details if isinstance(details, list) else ())
        if isinstance(detail, Mapping)
    ]


def covered_over_a2a(bearer: Optional[str], servers: Iterable[str]) -> frozenset[str]:
    """
    The servers in each user's name a person's own key, granted to an A2A
    route this runtime serves, reaches with itself.

    A person asked over A2A with a key granted to the agent's route — a task
    grant's token IAM minted with them as its subject, its task one of this
    runtime's route (`a2a.task_prefix`), as the gate admitted it — is asked
    no acting grant of IAM, which refuses one for such a token: the gateway
    is reached with that key itself, and decides each call for that person.
    Only for a server its ``datalayer_connection`` detail ``as: owner``
    covers: the gateway's own (``datalayer``) covers each of its toolsets,
    another names one. On a person's own task token, ``owner`` is that
    person.

    Parameters
    ----------
    bearer : str | None
        The token the run's request carries.
    servers : Iterable[str]
        The gateway's servers the agent reaches in each user's name.

    Returns
    -------
    frozenset[str]
        Those the key covers; none for any other token: a person's own
        session's, a deployment's principal, a visitor's, a key for another
        route, one ended, or one whose details reach nothing in that name.
    """
    servers = frozenset(servers)
    if not bearer or not servers:
        return frozenset()
    try:
        claims = _claims_of(bearer)
    except ValueError:
        return frozenset()
    subject = str(claims.get("sub") or "").strip()
    if not subject or not str(claims.get("task_grant_uid") or "").strip():
        return frozenset()
    from agent_runtimes.agents.a2a import served_apps, task_prefix
    from agent_runtimes.agents.visitors import is_anonymous_audience

    if is_anonymous_audience(claims):
        return frozenset()
    agent_uid = str(claims.get("agent_uid") or "").strip()
    if agent_uid and agent_uid == subject:
        # An agent's own principal: nobody's own key.
        return frozenset()
    task = str(claims.get("task_id") or "")
    if not any(task.startswith(task_prefix(app)) for app in served_apps()):
        return frozenset()
    try:
        expires_at = float(claims.get("exp") or 0)
    except (TypeError, ValueError):
        return frozenset()
    if expires_at <= time.time():
        return frozenset()
    from agent_runtimes.mcp.datalayer_gateway import GATEWAY_SERVER_IDS

    covered: set[str] = set()
    for detail in _details_of(claims):
        if detail.get("type") != CONNECTION_DETAIL or detail.get("as") != "owner":
            continue
        named = _id_of(str(detail.get("server") or ""))
        covered |= servers if named in GATEWAY_SERVER_IDS else servers & {named}
    return frozenset(covered)


async def _ask_iam(deployment_uid: str, bearer: str) -> Optional[dict[str, Any]]:
    """The person's token for this deployment from IAM, or ``None`` when they have not let it act in their name."""
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    url = str(getattr(DatalayerURLs.from_environment(), "iam_url", "") or "").rstrip(
        "/"
    )
    if not url:
        logger.warning(
            "No IAM is configured: deployment %s acts in nobody's name.", deployment_uid
        )
        return None
    acting = f"{url}/api/iam/v1/oauth/task-grants/acting"
    headers = {"Authorization": f"Bearer {bearer}"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        listed = await client.get(acting, headers=headers)
        if listed.status_code >= 300:
            logger.info(
                "IAM did not list what this person lets agents do (%s).",
                listed.status_code,
            )
            return None
        standing = [
            item
            for item in (listed.json() or {}).get("acting") or []
            if item.get("deployment_uid") == deployment_uid
            and item.get("state") == "standing"
        ]
        if not standing:
            logger.info(
                "The person talking to deployment %s has not let it act in their name: "
                "its servers in their name are left out of their turn.",
                deployment_uid,
            )
            return None
        minted = await client.post(
            f"{acting}/{standing[0]['uid']}/token", headers=headers
        )
        if minted.status_code >= 300:
            logger.info(
                "IAM minted no token in this person's name (%s).", minted.status_code
            )
            return None
        return dict(minted.json() or {})


#: Who is asked; replaced by a test.
_iam: dict[str, Callable[[str, str], Awaitable[Optional[dict[str, Any]]]]] = {
    "ask": _ask_iam
}


def use_iam(
    asker: Optional[Callable[[str, str], Awaitable[Optional[dict[str, Any]]]]],
) -> None:
    """Who answers the person's token: IAM, or a test; ``None`` for IAM."""
    _iam["ask"] = asker or _ask_iam


async def acting_token(deployment_uid: str, bearer: Optional[str]) -> str:
    """
    The token of the person talking to a deployment, naming its agent, or ``""``.

    Parameters
    ----------
    deployment_uid : str
        The deployment the agent serves.
    bearer : str | None
        The user's own token, as their request carries it.

    Returns
    -------
    str
        ``""`` when nobody signed in is talking to it, or they have not let it
        act in their name, or IAM could not be asked: the servers in their
        name are then left out of the run (`datalayer_gateway.toolsets_for_the_run`),
        which is told so when somebody signed in is talking to it
        (`goes_without_instruction`).
    """
    if not deployment_uid or not bearer:
        return ""
    key = (hashlib.sha256(bearer.encode()).hexdigest(), deployment_uid)
    held = _HELD.get(key)
    if held is not None and held.get("given"):
        # Given with the session's request: the only token this
        # session acts with. Ended, nothing is asked in its place — the
        # request's bearer is the owner's key, whose grants are not the person's.
        if held["expires_at"] > time.time():
            return str(held["token"])
        logger.warning(
            "The token given in the person's name for a session of deployment %s ended: "
            "nothing more is reached in their name.",
            deployment_uid,
        )
        return ""
    if held is not None and held["expires_at"] - time.time() > REFRESH_MARGIN_SECONDS:
        return str(held["token"])
    try:
        answer = await _iam["ask"](deployment_uid, bearer)
    except Exception as error:  # noqa: BLE001 - said, and nothing is reached in their name
        logger.warning(
            "IAM could not be asked for a token in this person's name: %s", error
        )
        answer = None
    token = str((answer or {}).get("access_token") or "")
    if not token:
        _HELD.pop(key, None)
        return ""
    _HELD[key] = {
        "token": token,
        "expires_at": time.time() + int((answer or {}).get("expires_in") or 0),
    }
    return token
