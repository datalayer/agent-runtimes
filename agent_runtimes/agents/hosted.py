# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent at its address, from the terminal: who it runs as, who it is shared with, talking to it.

Two records make a hosted agent, and each thing is kept in one of them:

- the Operator's `Agent` object (``/api/runtimes/v1/agents``) keeps **who it
  runs as** (``launch.billing_entity``: a person, an organization or a team,
  whose policies then apply to it), said once when it is made and never
  changed, and **who may reach it** (``sharing``);
- its deployment at ai-agents (``/api/ai-agents/v1/agents/deployments``) keeps
  **its address** (``slug``, and ``addresses`` for its four hosts), the version
  it runs, always on and its spend limit. Its sharing is said through the
  deployment's route, which writes it on the Operator's agent.

At its address an agent is asked over the **session API** (AG-UI events,
``/api/v1/agents/{agent_uid}/sessions`` on ``https://{slug}.agent.<domain>``)
with the caller's own Datalayer key, as its page does: the session is theirs.
It is not A2A, which carries a key granted to that route alone.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional, Protocol
from urllib.parse import quote, urlparse

import httpx

#: The levels an agent is shared at, the most first, and the lists of each,
#: as the platform spells them.
LEVELS = ("update", "execute", "view")
KINDS = {
    "team": "teamUids",
    "organization": "organizationUids",
    "user": "userUids",
    "agent": "agentUids",
}

#: How `--run-as` and `agent run-as` name the account an agent runs as.
RUN_AS = (
    "@me, an organization's or a team's handle, organization:<handle> or team:<handle>"
)


class HostedRefused(RuntimeError):
    """Why something of a hosted agent was not done, in a sentence."""


def _body(response: httpx.Response, failure: str) -> dict[str, Any]:
    """The JSON object answered, or `HostedRefused` with the server's sentence."""
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    if response.status_code >= 300 or body.get("success") is False:
        said = body.get("detail") or body.get("message") or response.status_code
        raise HostedRefused(f"{failure}: {said}")
    return body


# --- who it runs as ----------------------------------------------------------------


@dataclass(frozen=True)
class People:
    """The caller and what they are a member of, as IAM says it."""

    uid: str
    handle: str
    #: Each ``{type: team|organization, uid, handle, organization_uid}``.
    memberships: tuple[Mapping[str, Any], ...] = ()
    #: The emoji the caller chose for their profile (``profile.emoji_s``), ``""`` for none.
    emoji: str = ""

    def of_kind(self, kind: str) -> list[Mapping[str, Any]]:
        """The teams, or the organizations, the caller is a member of."""
        return [m for m in self.memberships if str(m.get("type") or "").lower() == kind]

    def member(self, kind: str, said: str) -> Mapping[str, Any]:
        """The team or organization ``said`` names, by uid or handle.

        Raises
        ------
        HostedRefused
            When the caller is a member of none so named, or of several.
        """
        wanted = said.strip().lstrip("@")
        found = [
            m
            for m in self.of_kind(kind)
            if str(m.get("uid") or "").upper() == wanted.upper()
        ] or [
            m
            for m in self.of_kind(kind)
            if str(m.get("handle") or "").lower() == wanted.lower()
        ]
        if not wanted or not found:
            mine = ", ".join(
                sorted(str(m.get("handle") or m.get("uid")) for m in self.of_kind(kind))
            )
            raise HostedRefused(
                f"You are not a member of the {kind} “{wanted}”. "
                + (f"Your {kind}s: {mine}." if mine else f"You are in no {kind}.")
            )
        if len(found) > 1:
            raise HostedRefused(
                f"Several {kind}s of yours are named “{wanted}”: name one by its uid, "
                + ", ".join(str(m.get("uid")) for m in found)
                + "."
            )
        return found[0]

    def emoji_of(self, kind: str, uid: str) -> str:
        """The emoji somebody chose for their profile, when it is known here
        (the caller's own; a team's or an organization's as IAM's memberships
        say it); ``""`` otherwise (`sessions.presence.emoji_of` then says the
        kind's own).
        """
        if kind == "user":
            return self.emoji if uid == self.uid else ""
        for one in self.of_kind(kind):
            if one.get("uid") == uid:
                return str(one.get("emoji_s") or one.get("emoji") or "").strip()
        return ""

    def name_of(self, kind: str, uid: str) -> str:
        """How somebody is written: their handle when it is known here, else their uid."""
        if kind == "user" and uid == self.uid:
            return f"@{self.handle}"
        for one in self.of_kind(kind):
            if one.get("uid") == uid and one.get("handle"):
                return f"@{one['handle']}"
        return uid


def read_people(http: httpx.Client, iam_url: str) -> People:
    """Read the caller and their memberships (``GET /api/iam/v1/memberships``)."""
    body = _body(
        http.get(f"{iam_url.rstrip('/')}/api/iam/v1/memberships"),
        "Your teams and organizations could not be read",
    )
    profile = body.get("profile") or {}
    return People(
        uid=str(profile.get("uid") or ""),
        handle=str(profile.get("handle_s") or profile.get("handle") or ""),
        emoji=str(profile.get("emoji_s") or "").strip(),
        memberships=tuple(
            m for m in body.get("memberships") or [] if isinstance(m, dict)
        ),
    )


def run_as(said: str, people: People) -> dict[str, Any]:
    """The billing entity ``--run-as`` names: the account the agent runs as.

    ``@me`` (or ``me``) is the caller's own account; an organization's or a
    team's handle (or uid), with or without ``@``, one the caller is a member
    of; ``organization:<handle>`` or ``team:<handle>`` when a team and an
    organization of theirs share it. A team's names its organization too,
    whose policies apply with the team's.

    Raises
    ------
    HostedRefused
        When it is not written as `RUN_AS`, the caller is no member, or the
        handle names both a team and an organization of theirs.
    """
    said = said.strip()
    if said.lstrip("@") == "me":
        return {"type": "user", "uid": people.uid, "handle": people.handle}
    kind, colon, name = said.partition(":")
    if colon and kind not in ("team", "organization"):
        raise HostedRefused(f"An agent runs as {RUN_AS}, not {said!r}.")
    if not colon:
        name = said
        wanted = said.lstrip("@").lower()
        kinds = [
            each
            for each in ("organization", "team")
            if any(
                wanted
                in (str(m.get("handle") or "").lower(), str(m.get("uid") or "").lower())
                for m in people.of_kind(each)
            )
        ]
        if len(kinds) > 1:
            raise HostedRefused(
                f"@{wanted} is both an organization and a team of yours: say "
                f"organization:{wanted} or team:{wanted}."
            )
        if not kinds:
            mine = ", ".join(
                sorted(
                    f"@{m.get('handle') or m.get('uid')}"
                    for m in (*people.of_kind("organization"), *people.of_kind("team"))
                )
            )
            raise HostedRefused(
                f"You are a member of no organization or team “{wanted}”: an agent runs as @me"
                + (f" or one of {mine}." if mine else ".")
            )
        kind = kinds[0]
    found = people.member(kind, name)
    entity: dict[str, Any] = {
        "type": kind,
        "uid": str(found["uid"]),
        "handle": str(found.get("handle") or ""),
    }
    if kind == "team":
        organization = str(found.get("organization_uid") or "")
        if not organization:
            raise HostedRefused(
                f"The organization of the team “{entity['handle'] or entity['uid']}” is not known: "
                "an agent run as a team is held to its organization's policies too."
            )
        entity["source_organization_uid"] = organization
        handle = people.name_of("organization", organization)
        if handle != organization:
            entity["source_organization_handle"] = handle.lstrip("@")
    return entity


def entity_says(entity: Mapping[str, Any]) -> str:
    """Who an agent runs as, in words: ``@finance (team of @acme)``."""
    handle = str(entity.get("handle") or "")
    who = f"@{handle}" if handle else str(entity.get("uid") or "")
    kind = str(entity.get("type") or "")
    if kind != "team":
        return f"{who} ({kind})" if who and kind else who
    of = str(entity.get("source_organization_handle") or "")
    parent = f"@{of}" if of else str(entity.get("source_organization_uid") or "")
    return f"{who} (team of {parent})" if parent else f"{who} (team)"


def refuse_another_run_as(
    name: str, launch: Mapping[str, Any], entity: Mapping[str, Any], agent_uid: str = ""
) -> None:
    """Refuse to deploy an agent as another account than the one it runs as: it is moved first, by its owner."""
    kept = launch.get("billing_entity") or {}
    if (kept.get("type"), kept.get("uid")) != (entity.get("type"), entity.get("uid")):
        who = (
            f"@{entity.get('handle')}"
            if entity.get("handle")
            else str(entity.get("uid") or "")
        )
        raise HostedRefused(
            f"{name} runs as {entity_says(kept)}: `agent run-as {agent_uid or name} {who}` moves it "
            "first, then deploy it."
        )


# --- who it is shared with ----------------------------------------------------------


def shared_with(
    sharing: Mapping[str, Any],
    level: str,
    principals: Iterable[tuple[str, str]],
    *,
    remove: bool = False,
) -> dict[str, Any]:
    """A sharing with these ``(kind, uid)`` at ``level``, or at none.

    Each is at one level: named at another, it moves.

    Raises
    ------
    HostedRefused
        When the level is not one, or somebody removed is not in it.
    """
    if level not in LEVELS:
        raise HostedRefused(f"A level is view, execute or update, not {level!r}.")
    said = copy.deepcopy(dict(sharing))
    access = said.setdefault("access", {})
    for kind, uid in principals:
        held = False
        for each in LEVELS:
            lists = access.setdefault(each, {})
            names = list(lists.get(KINDS[kind]) or [])
            if uid in names:
                held = True
                names.remove(uid)
            lists[KINDS[kind]] = names
        if remove and not held:
            raise HostedRefused(f"It is not shared with the {kind} {uid}.")
        if not remove:
            access[level][KINDS[kind]].append(uid)
    return said


def principals_of(sharing: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """Who a sharing names, each ``(level, kind, uid)``, the most first."""
    access = sharing.get("access") or {}
    return [
        (level, kind, str(uid))
        for level in LEVELS
        for kind, key in KINDS.items()
        for uid in (access.get(level) or {}).get(key) or []
    ]


class NamesPrincipals(Protocol):
    """Says how a principal is written (`People`, or names an answer gave)."""

    def name_of(self, kind: str, uid: str) -> str:
        """How a principal of ``kind`` and ``uid`` is written."""
        ...


def sharing_says(
    sharing: Mapping[str, Any], people: Optional[NamesPrincipals] = None
) -> str:
    """Who an agent is shared with, on one line: ``team @finance (execute)``; ``private`` for nobody."""
    named = [
        f"{kind} {people.name_of(kind, uid) if people else uid} ({level})"
        for level, kind, uid in principals_of(sharing)
    ]
    if sharing.get("public") is True:
        named.insert(0, "everyone")
    return ", ".join(named) or "private"


# --- its address --------------------------------------------------------------------


def addresses_of(slug: str) -> dict[str, str]:
    """The four addresses of a slug, and where it answers other agents: ``{agent, mcp, api, web, a2a}``."""
    from agent_runtimes.addresses.hosts import AddressHosts

    hosts = AddressHosts.of(slug)
    return {
        "agent": hosts.agent,
        "mcp": hosts.mcp,
        "api": hosts.api,
        "web": hosts.web,
        "a2a": f"{hosts.agent}/a2a/",
    }


def slug_of_address(url: str) -> Optional[str]:
    """The slug an agent's address names, ``https://{slug}.agent.<domain>``; None for any other URL.

    Only under the domain this machine knows (``DATALAYER_COMPANY_HOSTS_DOMAIN``)
    and over HTTPS: the caller's key is sent there, and nowhere that only
    resembles it.
    """
    from agent_runtimes.addresses.hosts import hosts_domain

    try:
        read = urlparse(url.strip())
        if read.scheme != "https" or read.port or read.username or read.password:
            return None
    except ValueError:
        return None
    suffix = f".agent.{hosts_domain()}"
    host = (read.hostname or "").lower()
    slug = host[: -len(suffix)] if host.endswith(suffix) else ""
    return slug if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", slug) else None


@dataclass(frozen=True)
class AtAddress:
    """The agent at an address, as the caller may see it."""

    slug: str
    name: str
    agent_uid: str
    deployment_uid: str
    principal_uid: str
    version: int
    #: Whether the caller owns it.
    owner: bool
    #: Its agent spec, when the answer carries it: a visitor's does.
    spec: Optional[Mapping[str, Any]] = None
    #: The runtime it is always-on on, when the answer says it.
    runtime_uid: str = ""

    @property
    def url(self) -> str:
        return addresses_of(self.slug)["agent"]


def at_address(http: httpx.Client, ai_agents_url: str, slug: str) -> AtAddress:
    """Read the agent at an address as the caller (``GET …/deployments/at/{slug}``).

    Raises
    ------
    HostedRefused
        When nothing is there, it is not shared with the caller, or they may
        not talk to it now, in the server's sentence.
    """
    body = _body(
        http.get(
            f"{ai_agents_url.rstrip('/')}/api/ai-agents/v1/agents/deployments/at/{quote(slug, safe='')}"
        ),
        "The agent cannot be opened",
    )
    found = body.get("deployment") or {}
    name = str(found.get("agentspec_name") or slug)
    session = body.get("session") or {}
    if body.get("visitor") and not session.get("opens"):
        raise HostedRefused(
            str(session.get("reason") or f"{name} does not let you talk to it.")
        )
    if found.get("state") != "live":
        raise HostedRefused(
            f"{name} is paused: nothing answers until its owner resumes it."
        )
    if found.get("addresses") is False:
        # Said to its owner alone: anybody else learns it from the address that does not answer.
        raise HostedRefused(
            f"{name} does not answer at its addresses: "
            f"`agent specs deploy {found.get('agent_uid')} --addresses` turns them on."
        )
    return AtAddress(
        slug=slug,
        name=name,
        agent_uid=str(found.get("agent_uid") or ""),
        deployment_uid=str(found.get("uid") or ""),
        principal_uid=str(found.get("principal_uid") or ""),
        version=int(found.get("version") or 1),
        owner=not body.get("visitor"),
        spec=body.get("spec") if isinstance(body.get("spec"), dict) else None,
        runtime_uid=str((found.get("always_on_record") or {}).get("runtime_uid") or ""),
    )


def shared_slug_of(http: httpx.Client, ai_agents_url: str, deployment_uid: str) -> str:
    """The slug a deployment shared with the caller answers at, as the
    *Shared with you* list says it (``GET …/deployments/shared``), or ``""``
    when it is not one of them: what a collaborator reaches their own
    session of another person's agent through, whose runtime they do not read.

    Raises
    ------
    HostedRefused
        When the list cannot be read, in the server's sentence.
    """
    body = _body(
        http.get(
            f"{ai_agents_url.rstrip('/')}/api/ai-agents/v1/agents/deployments/shared"
        ),
        "The agents shared with you cannot be read",
    )
    return next(
        (
            str(one.get("slug") or "")
            for one in body.get("shared") or []
            if isinstance(one, dict) and str(one.get("uid") or "") == deployment_uid
        ),
        "",
    )


# --- acting in the caller's name ----------------------------------------------------


def servers_in_their_name(spec: Mapping[str, Any]) -> list[str]:
    """The MCP servers an agent reaches in the name of who uses it, what it extends read in."""
    from agent_runtimes.agents.loading import load_agent

    return [c.server for c in load_agent(spec).mcp_servers if c.acts_as == "user"]


def may_act(http: httpx.Client, iam_url: str, deployment_uid: str) -> bool:
    """Whether the caller lets this deployment act in their name now."""
    body = _body(
        http.get(f"{iam_url.rstrip('/')}/api/iam/v1/oauth/task-grants/acting"),
        "What acts in your name could not be read",
    )
    return any(
        item.get("deployment_uid") == deployment_uid and item.get("state") == "standing"
        for item in body.get("acting") or []
    )


def let_act(http: httpx.Client, iam_url: str, agent: AtAddress) -> dict[str, Any]:
    """Let the agent act in the caller's name, as its page's *Let it act in my name* does.

    For 90 days, its connections in the name of who uses it only; given again,
    it replaces the one before. Only ever on the person's own yes.
    """
    return dict(
        _body(
            http.post(
                f"{iam_url.rstrip('/')}/api/iam/v1/oauth/task-grants/acting",
                json={
                    "principal_uid": agent.principal_uid,
                    "deployment_uid": agent.deployment_uid,
                },
            ),
            f"{agent.name} was not let act in your name",
        ).get("acting")
        or {}
    )


__all__ = [
    "AtAddress",
    "HostedRefused",
    "KINDS",
    "LEVELS",
    "People",
    "RUN_AS",
    "addresses_of",
    "at_address",
    "entity_says",
    "let_act",
    "may_act",
    "principals_of",
    "read_people",
    "refuse_another_run_as",
    "run_as",
    "servers_in_their_name",
    "shared_slug_of",
    "shared_with",
    "sharing_says",
    "slug_of_address",
]
