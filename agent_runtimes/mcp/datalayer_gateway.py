# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The Datalayer MCP gateway, as one run reaches it.

An agent that selected the Datalayer MCP server reaches the gateway through a
process started once, with the runtime's own key. A run that carries an
identity of its own — an orchestration worker holding its execution's token, a
one-shot invocation holding its caller's — must not: what the gateway lets the
run reach is decided by that token, and a process key reaches whatever its
owner can. For such a run the process's Datalayer server is left out, and a
toolset holding the run's token takes its place, opened and closed with the run.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

from agent_runtimes.mcp.tracing import tracing_client

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_GATEWAY_URL",
    "GATEWAY_SERVER_IDS",
    "TEAMS_SERVER_ID",
    "gateway_query",
    "gateway_url",
    "in_team_turn",
    "team_toolset",
    "toolsets_for_the_run",
    "toolsets_in_users_name_for_the_run",
]

#: The hosted endpoint, overridable for a staging deployment or a local gateway.
DEFAULT_GATEWAY_URL = "https://mcp.datalayer.run/mcp"

#: The ids a Datalayer gateway server is registered under: the catalog's, and
#: the `/datalayer` chat command's.
GATEWAY_SERVER_IDS = frozenset({"datalayer", "datalayer-mcp"})


#: The id of the toolset that reaches the gateway's team tools, as the agent itself.
TEAMS_SERVER_ID = "datalayer-teams"

#: How a connection asks the gateway for its team tools alone, and for none of them.
_ONLY_TEAMS = "only=teams"
_WITHOUT_TEAMS = "without=teams"


def gateway_url() -> str:
    """
    The gateway's MCP endpoint.

    Returns
    -------
    str
        ``DATALAYER_MCP_SERVER_URL``, or the hosted endpoint.
    """
    return (os.environ.get("DATALAYER_MCP_SERVER_URL") or DEFAULT_GATEWAY_URL).rstrip(
        "/"
    )


def gateway_query(server_id: str) -> str | None:
    """
    How a server of the catalogue reaches the hosted gateway, when it does.

    A catalogue server may be the gateway with some of its toolsets
    (`odoo-accounting` is ``…/mcp?only=odoo-accounting``): it is reached as the
    gateway is, with the toolsets its address chooses.

    Parameters
    ----------
    server_id : str
        A toolset's id: the catalogue server it was started from.

    Returns
    -------
    str | None
        ``""`` for the gateway itself, the query of the address a catalogue
        server gives the gateway (``only=odoo-accounting``), or None for a
        server that is not the gateway. The team tools (`TEAMS_SERVER_ID`)
        are a reference entry of the catalogue with no address: None, so no
        token of a person's or a run's reaches them.
    """
    if server_id in GATEWAY_SERVER_IDS:
        return ""
    from agent_runtimes.mcp.catalog_mcp_servers import get_catalog_server

    server = get_catalog_server(server_id)
    if server is None:
        return None
    for address in [server.url, *server.args]:
        if address.split("?")[0].rstrip("/") == DEFAULT_GATEWAY_URL:
            return address.partition("?")[2]
    return None


#: Whether the run under way is a turn of an agent team (`sessions.team_turns`).
_TEAM_TURN: ContextVar[bool] = ContextVar("agent_runtimes_team_turn", default=False)


def in_team_turn(said: bool | None = None) -> bool:
    """
    Whether the run under way is a turn of an agent team, or say that it is.

    Parameters
    ----------
    said : bool | None
        Given, it is kept for the rest of the current task and those it starts.

    Returns
    -------
    bool
        Whether a team's turn is under way.
    """
    if said is not None:
        _TEAM_TURN.set(said)
    return _TEAM_TURN.get()


def team_toolset(conversation: str = "") -> Any:
    """
    The gateway's team tools, reached as the agent this runtime runs.

    Signed in with the runtime's own key
    (`agent_runtimes.mcp.auth.agent_key`), never with a person's token nor
    with a run's: what the agent sends in a team is the agent's own act.

    Parameters
    ----------
    conversation : str
        The conversation the run is a turn of; ``""`` says none.

    Returns
    -------
    Any
        The toolset, or None on a runtime that runs no agent of the
        platform's: it has nobody to sign in as, and reaches no team tool.
    """
    from agent_runtimes.mcp import held_calls
    from agent_runtimes.mcp.auth.agent_key import (
        AgentKeyAuth,
        sign_in_of_this_runtime,
    )
    from agent_runtimes.mcp.displays import DisplayMCPToolset

    sign_in = sign_in_of_this_runtime()
    if sign_in is None:
        return None
    headers = {held_calls.SESSION_HEADER: conversation} if conversation else {}
    return DisplayMCPToolset(
        f"{gateway_url()}?{_ONLY_TEAMS}",
        id=TEAMS_SERVER_ID,
        # How to behave in a team is the server's to say: its instructions
        # are the agent's for the run, and nothing of them is written here.
        include_instructions=True,
        http_client=tracing_client(
            headers=headers,
            auth=AgentKeyAuth(sign_in),
            transport=held_calls.HeldAnswers(),
        ),
    )


def _left_out(server_id: str) -> None:
    logger.info(
        "The gateway's server %s is left out of this run: nobody to reach it in the name of.",
        server_id,
    )


def _only(names: frozenset[str]) -> Any:
    """A toolset's filter that offers the tools named, and no other."""

    def offered(_ctx: Any, tool: Any) -> bool:
        return str(getattr(tool, "name", "")) in names

    return offered


def _offering(toolset: Any, patterns: tuple[str, ...]) -> Any:
    """A gateway toolset offering the tools a connection's ``only`` names, by name or pattern.

    Under its server's id still, and called as its server is: a held call, once
    approved, is made again on the toolset of its server with no model in
    between (`held_calls.resume`, `direct_call_tool`), and only when it is one
    of the tools offered here.
    """
    from pydantic_ai.toolsets import FilteredToolset

    from agent_runtimes.agents.rules import matches

    def named(name: str) -> bool:
        return any(matches(name, pattern) for pattern in patterns)

    class _Only(FilteredToolset[Any]):
        @property
        def id(self) -> str | None:
            return self.wrapped.id

        async def direct_call_tool(self, name: str, args: dict[str, Any]) -> Any:
            """The server's own call of a tool this connection offers; any other is refused unmade."""
            if not named(name):
                raise ValueError(
                    f"'{name}' is not a tool this connection to {self.wrapped.id} offers."
                )
            return await self.wrapped.direct_call_tool(name, args)

    def offered(_ctx: Any, tool: Any) -> bool:
        return named(str(getattr(tool, "name", "")))

    return _Only(wrapped=toolset, filter_func=offered)


def toolsets_for_the_run(
    toolsets: list[Any],
    token: str,
    *,
    in_users_name: frozenset[str] = frozenset(),
    tools_in_users_name: dict[str, tuple[str, ...]] | None = None,
    users_token: str = "",
    own_servers: frozenset[str] = frozenset(),
    own_token: str = "",
    companies: tuple[tuple[str, str], ...] = (),
    company_tools: frozenset[str] | None = None,
    renew: Callable[[str], Awaitable[str]] | None = None,
    conversation: str = "",
    asker: str = "",
    without_users_token: list[str] | None = None,
) -> list[Any]:
    """
    A run's toolsets, with the Datalayer gateway reached as the run.

    Parameters
    ----------
    toolsets : list[Any]
        The agent's toolsets, as the process holds them.
    token : str
        The run's own token.
    in_users_name : frozenset[str]
        The gateway's servers an agent reaches in the name of each
        person who uses it: reached with `users_token`, never
        with the run's.
    tools_in_users_name : dict[str, tuple[str, ...]] | None
        Of `in_users_name`, the tools each offers, by name or pattern (its
        connection's ``only``); a server not listed offers every tool.
    users_token : str
        The token of the person talking to it, naming the agent;
        `""` when they have not let it act in their name, or nobody signed in
        to Datalayer is talking to it: those servers are then left out of the
        run, which goes on without them (never reached with an empty Bearer).
        One of `in_users_name` the process holds no toolset for (connected in
        each user's name alone, no process is started for it with a key of
        the runtime's) is added to the run, reached the same way.
    own_servers : frozenset[str]
        Of `in_users_name`, those the person's own key reaches itself
        (`acting.covered_over_a2a`): reached with `own_token`, in place of
        `users_token`.
    own_token : str
        The person's own key, as their A2A request carried it.
    companies : tuple[tuple[str, str], ...]
        The companies its agent works with as a personal agent
        (ADR-1), as `(server id, in whose name)`: each the
        gateway's `pap` toolset for that company, its tools named with the
        server id, reached in the person's name unless it says `owner`.
    company_tools : frozenset[str] | None
        The only tools of a company's toolset the run is offered, by the
        gateway's own names (`pap_read`); every tool when unsaid. A visitor's
        run is offered three (`visitors_poppy.VISITOR_COMPANY_TOOLS`): the model
        never sees the others, so it cannot reach a company's operation
        around the approval the gateway records.
    renew : Callable[[str], Awaitable[str]] | None
        How `token` is renewed when the gateway refuses a call because the
        execution it was issued for has ended (a deployment's principal token,
        after the deployment moved to a new spec version): given the stale
        token, the new one, or `""` for none. Given to the toolsets reached
        with `token`, never to those reached with `users_token` or the books.
    conversation : str
        The conversation the run is a turn of: every gateway request says it
        (`held_calls.SESSION_HEADER`), so that the gateway keeps its holds
        under it; ``""`` says none.
    asker : str
        The token of the person asking: a call the gateway holds on a server
        reached in their name is remembered for them in `conversation`
        (`held_calls.remember`), and resumed at their next turn.
    without_users_token : list[str] | None
        Given a list, it is added the servers and companies left out of the
        run for want of `users_token` alone, for who calls to say so
        (`acting.run_goes_without`); one left out for another reason (no
        token of the run's own) is not.

    Returns
    -------
    list[Any]
        The same toolsets when the agent reaches no Datalayer gateway;
        otherwise without the process's servers that are the gateway (the
        Datalayer server, and a catalogue server that is the gateway with
        some of its toolsets), each with a gateway toolset authenticated by
        the run's token, and the same toolsets chosen, in its place.
    """
    # Here, not at the top: it loads pydantic_ai, which `gateway_url` (read by
    # `datalayer mcp`) must not.
    from agent_runtimes.mcp import held_calls
    from agent_runtimes.mcp.displays import DisplayMCPToolset

    def gateway_toolset(
        url: str, tool_server: str, bearer: str, renews: Any, theirs: bool
    ) -> Any:
        """A toolset of the gateway, in the conversation's session, its held calls read as such."""
        headers = {"Authorization": f"Bearer {bearer}"}
        if conversation:
            headers[held_calls.SESSION_HEADER] = conversation

        def on_held(tool: str, arguments: dict[str, Any], task_id: str) -> None:
            if theirs and asker:
                held_calls.remember(
                    asker,
                    conversation,
                    held_calls.HeldCall(tool_server, tool, arguments, task_id),
                )

        return DisplayMCPToolset(
            url,
            id=tool_server,
            http_client=tracing_client(
                headers=headers, transport=held_calls.HeldAnswers()
            ),
            renew_token=renews,
            on_held=on_held,
        )

    kept: list[Any] = []
    swapped: list[Any] = []
    # Whether the run reaches the gateway at all: a server of it left out is never handed back
    # as the process holds it (with the runtime's own key).
    reaches = False
    held = {str(getattr(toolset, "id", None) or "") for toolset in toolsets}
    # A server in each user's name the process holds no toolset for: reached by the run alone.
    for server_id in sorted(in_users_name - held):
        query = gateway_query(server_id)
        if query is None:
            continue
        reaches = True
        bearer = own_token if server_id in own_servers else users_token
        from agent_runtimes.agents.battle_books import books_bearer

        books = books_bearer(server_id)
        if books is not None:
            bearer = books
        if not bearer:
            _left_out(server_id)
            if without_users_token is not None and server_id not in own_servers:
                without_users_token.append(server_id)
            continue
        swapped.append(
            gateway_toolset(
                f"{gateway_url()}?{query or _WITHOUT_TEAMS}",
                server_id if query else "datalayer",
                bearer,
                None,
                books is None and bool(asker),
            )
        )
    for toolset in toolsets:
        server_id = str(getattr(toolset, "id", None) or "")
        query = gateway_query(server_id) if server_id else None
        if query is None:
            kept.append(toolset)
            continue
        reaches = True
        if server_id in in_users_name:
            bearer = own_token if server_id in own_servers else users_token
        else:
            bearer = token
        # A catalogue Battle's run on the books reaches them with the books key.
        from agent_runtimes.agents.battle_books import books_bearer

        books = books_bearer(server_id)
        if books is not None:
            bearer = books
        renews = renew if books is None and server_id not in in_users_name else None
        if not bearer:
            # Nobody to reach it in the name of: left out of this run, which goes on
            # without it — an empty Bearer is no header, and broke the whole run.
            _left_out(server_id)
            if (
                without_users_token is not None
                and server_id in in_users_name
                and server_id not in own_servers
            ):
                without_users_token.append(server_id)
            continue
        swapped.append(
            gateway_toolset(
                f"{gateway_url()}?{query or _WITHOUT_TEAMS}",
                server_id if query else "datalayer",
                bearer,
                renews,
                books is None
                and bool(asker)
                and (server_id in in_users_name or bearer == asker),
            )
        )
    from agent_runtimes.agents.poppy_connections import (
        gateway_query as company_query,
    )
    from agent_runtimes.agents.poppy_connections import (
        tool_prefix,
    )

    only = tools_in_users_name or {}
    if only:
        swapped = [
            _offering(toolset, only[str(toolset.id)])
            if str(getattr(toolset, "id", "")) in only
            and str(getattr(toolset, "id", "")) in in_users_name
            else toolset
            for toolset in swapped
        ]
    for sid, acting in companies:
        query = company_query(sid)
        if query is None:
            continue
        reaches = True
        bearer = token if acting == "owner" else users_token
        if not bearer:
            # A company reached in each person's name, and nobody signed in to Datalayer is
            # talking to it — a company's turn for a personal agent, run as the deployment's
            # principal: left out, the turn answered without it.
            _left_out(sid)
            if without_users_token is not None and acting != "owner":
                without_users_token.append(sid)
            continue
        company: Any = gateway_toolset(
            f"{gateway_url()}?{query}",
            sid,
            bearer,
            renew if acting == "owner" else None,
            False,
        )
        if company_tools is not None:
            # By the gateway's own names, before the company's prefix.
            company = company.filtered(_only(company_tools))
        swapped.append(company.prefixed(tool_prefix(sid)))
    if not reaches:
        # An agent not given the gateway is not given it by a delegation. A
        # turn of an agent team is the exception for the team tools alone:
        # they are built into the runtime, whatever the agent selected.
        if in_team_turn() and TEAMS_SERVER_ID not in held:
            teams = team_toolset(conversation)
            if teams is not None:
                return [*toolsets, teams]
        return toolsets
    # The team tools are the agent's own acts: no connection made with a
    # person's token or a run's offers them (`without=teams`), and the agent
    # reaches them signed in with its runtime's key.
    if TEAMS_SERVER_ID not in held:
        teams = team_toolset(conversation)
        if teams is not None:
            swapped.append(teams)
    return [*kept, *swapped]


def toolsets_in_users_name_for_the_run(
    toolsets: list[Any],
    in_users_name: frozenset[str],
    *,
    tools_in_users_name: dict[str, tuple[str, ...]] | None = None,
    users_token: str = "",
    conversation: str = "",
    asker: str = "",
) -> list[Any]:
    """
    A run's toolsets as the process holds them, but the gateway's servers in each user's name.

    Those are reached with `users_token` alone (`toolsets_for_the_run`), added
    when the process holds none, left out without one: never with the process's key.

    Parameters
    ----------
    toolsets : list[Any]
        The agent's toolsets, as the process holds them.
    in_users_name : frozenset[str]
        The gateway's servers the agent reaches in each user's name.
    tools_in_users_name : dict[str, tuple[str, ...]] | None
        The tools each of them offers (its connection's ``only``).
    users_token : str
        The token of who asks; ``""`` for none.
    conversation : str
        The conversation the run is a turn of.
    asker : str
        The token of the person asking.

    Returns
    -------
    list[Any]
        The toolsets of the run.
    """
    if not in_users_name:
        return toolsets

    def theirs(toolset: Any) -> bool:
        return str(getattr(toolset, "id", None) or "") in in_users_name

    return [
        *(toolset for toolset in toolsets if not theirs(toolset)),
        *toolsets_for_the_run(
            [toolset for toolset in toolsets if theirs(toolset)],
            "",
            in_users_name=in_users_name,
            tools_in_users_name=tools_in_users_name,
            users_token=users_token,
            conversation=conversation,
            asker=asker,
        ),
    ]
