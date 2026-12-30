# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /policy - The policy in force for this agent and session.

``/policy`` says who the agent runs as, the layers that decide (the account
it runs as, whoever asks, the agent's own), the skills withheld, the guards
required or disabled, the agent's own rules, the limits, and the gateway's
tools, a table a server: each tool with its class, its decision (allow, ask
or deny), the layer that decided and whether its definition changed since it
was approved; the allowed first, counted in each heading. The denied tools are
counted and not listed: ``/policy all`` lists them too, and ``/policy`` ends
by saying so, in grey.

``/policy rules`` (and ``/policy`` whole) adds, in a session, the rules of
this session: those a person added to it, and the policies in force above
them, as its runtime answers them (``…/sessions/{uid}/rules``).

``/policy <part>`` shows one part (layers, skills, guards, rules, limits,
tools); ``/policy tools <server>`` narrows the tools to a server, or to the
names that hold the word.

Read on Datalayer with the person's sign-in
(:mod:`agent_runtimes.commands.policy_view`), never on the runtime: the same
view as ``agent permissions policy <agent>``. Policy follows the account an
agent runs as; whoever it is shared with is said by ``/collaborators``.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Mapping, Optional, Tuple

from reactor.slash import CommandArgSpec

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "policy"
ALIASES: list[str] = []
DESCRIPTION = (
    "The policy in force: who the agent runs as, its layers, skills, guards, rules "
    "and the gateway tools allowed or asked about; `/policy tools <server>` narrows, "
    "`/policy all` lists the denied tools too"
)
SHORTCUT = None
GROUP = "Agents"
ARGS = (
    CommandArgSpec(
        name="part",
        description="all for the denied tools too; layers, skills, guards, rules, limits or tools; after tools, a server or a part of a name",
    ),
)

#: Said for an agent Datalayer does not keep: one that runs on this machine alone.
ON_THIS_MACHINE = (
    "An agent that runs on this machine alone has no policy of its own on Datalayer: "
    "`agent permissions show` and `agent permissions tools` say what applies to your agents."
)


def token_of() -> str:
    """Read the person's sign-in.

    Returns
    -------
    str
        Their token.

    Raises
    ------
    PolicyRefused
        Signed out.
    """
    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.commands.policy_view import PolicyRefused

    try:
        _, token = make_client()
    except NotSignedIn as error:
        raise PolicyRefused(f"{error} Sign in with `datalayer sign in`.") from None
    return str(token)


def where(tux: "CliTux") -> Tuple[str, str]:
    """Say which agent this chat talks to, and which session this conversation is.

    Parameters
    ----------
    tux : CliTux
        The chat.

    Returns
    -------
    tuple of str
        The agent's uid, and the session's address (``""`` before its first message).

    Raises
    ------
    PolicyRefused
        The runtime does not say which agent it serves.
    """
    from agent_runtimes.commands.policy_view import PolicyRefused

    from .sessions_shared import current_address, session_of

    address = current_address(tux)
    if address:
        return address.partition(":")[0].upper(), address
    session = session_of(tux)
    try:
        return str(session.agent_uid_known()).upper(), ""
    except Exception as refused:  # noqa: BLE001 - whatever the runtime answered, said
        raise PolicyRefused(f"The agent of this chat is not known: {refused}") from None


def rules_of_session(tux: "CliTux", address: str) -> Mapping[str, Any]:
    """Read what decides this chat's session from the runtime the chat talks to.

    Parameters
    ----------
    tux : CliTux
        The chat.
    address : str
        The session's address.

    Returns
    -------
    Mapping
        The runtime's answer: ``policies``, ``session_rules``, ``unavailable``.

    Raises
    ------
    RulesRefused
        The runtime's sentence.
    """
    from urllib.parse import quote

    from agent_runtimes.commands.policy_rules import RulesRefused

    from .sessions_shared import ask

    try:
        return dict(
            ask(
                tux, "GET", f"/{quote(address.partition(':')[2], safe='')}/rules"
            ).json()
        )
    except Exception as refused:  # noqa: BLE001 - whatever kept the runtime from answering, said
        raise RulesRefused(str(refused)) from None


async def draw(tux: "CliTux", argv: str = "") -> None:
    """Draw the policy in force for this chat's agent, whole or one part.

    Parameters
    ----------
    tux : CliTux
        The chat.
    argv : str
        What was typed after the command's name: ``all`` first lists the
        denied tools too (the same reading either way, the denied left out
        as it is drawn).
    """
    from agent_runtimes.commands.policy_view import (
        MORE_DETAILS,
        PolicyRefused,
        draw_policy,
        draw_rules_of_session,
        policy_asked,
        policy_of,
    )

    try:
        denied, section, only = policy_asked(argv)
        agent_uid, address = where(tux)
        view = await asyncio.to_thread(policy_of, agent_uid, session=address)
        tux.console.print()
        draw_policy(tux.console, view, section=section, only=only, denied=denied)
        if address and section in ("", "rules"):
            from agent_runtimes.commands.policy_rules import RulesRefused

            answered: Any
            try:
                answered = await asyncio.to_thread(rules_of_session, tux, address)
            except RulesRefused as refused:
                answered = refused

            def read() -> Mapping[str, Any]:
                if isinstance(answered, Exception):
                    raise answered
                return dict(answered)

            draw_rules_of_session(tux.console, read)
        tux.console.print()
        if not denied:
            tux.console.print(
                f"  {MORE_DETAILS}",
                style="rgb(89,89,92)",
                markup=False,
                highlight=False,
            )
            tux.console.print()
    except PolicyRefused as refused:
        tux._failed(str(refused))
        if not getattr(tux, "cloud_runtime", None):
            tux.status_console.print(ON_THIS_MACHINE, markup=False, highlight=False)


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Draw the policy in force for this chat's agent, the denied tools counted, not listed."""
    await draw(tux, argv)
    return None
