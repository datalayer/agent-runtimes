# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /policy - The policy in force for this agent, read and changed.

``/policy`` says what the Studio's Policy page says, in its words and its
order: a summary, what the agent does alone, asks first and never does, then
its Permissions, its Policy in force, level by level, and its Rules, each at a
glance. ``/policy <part>`` says one part exactly (permissions, levels, rules,
tools, skills, guards), ``/policy tools <server>`` narrows the tools, and
``/policy all`` leaves nothing out. ``/policy rules`` and ``/policy all`` add,
in a session, the rules of this session, as its runtime answers them
(``…/sessions/{uid}/rules``).

``/policy <change>`` changes what that page lets the agent's owner change
(:mod:`agent_runtimes.commands.policy_changes`; ``/policy help`` lists them):
it says what changes, before and after, then asks, *no* being the answer Enter
gives; ``--yes`` answers with the command.

Read and written on Datalayer with the person's sign-in, never on the
runtime, and never by the agent: the same as ``agent permissions policy
<agent>``. Policy follows the account an agent runs as; whoever it is shared
with is said by ``/collaborators``.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Mapping, Optional, Tuple

from reactor.slash import CommandArgSpec

if TYPE_CHECKING:
    from agent_runtimes.commands.policy_changes import Asked

    from ..tux import CliTux

NAME = "policy"
ALIASES: list[str] = []
DESCRIPTION = (
    "The policy in force: what the agent does alone, asks you first and never does, what "
    "it reaches, who decided; `/policy <part>` or `/policy all` says more, `/policy help` "
    "how its owner changes it"
)
SHORTCUT = None
GROUP = "Agents"


def _first_words() -> Tuple[str, ...]:
    """What follows ``/policy``: its parts, then its changes."""
    from agent_runtimes.commands.policy_changes import VERBS
    from agent_runtimes.commands.policy_view import PARTS

    return ("all", *PARTS, "help", *VERBS)


ARGS = (
    CommandArgSpec(
        name="part",
        description="a part to read (after tools, a server or a part of a name), all, help, or a change",
        choices=_first_words,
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


async def _draw(tux: "CliTux", asked: "Asked") -> None:
    """Draw the policy in force for this chat's agent: whole at a glance, a part, or everything."""
    from agent_runtimes.commands.policy_view import (
        draw_policy,
        draw_rules_of_session,
        policy_of,
    )

    agent_uid, address = where(tux)
    reading = asked.part or ("all" if asked.whole else "")
    of_session = bool(address) and reading in ("rules", "all")
    answers = await asyncio.gather(
        asyncio.to_thread(policy_of, agent_uid, session=address, part=reading),
        *([asyncio.to_thread(rules_of_session, tux, address)] if of_session else []),
        return_exceptions=True,
    )
    view = answers[0]
    if isinstance(view, BaseException):
        raise view
    tux.console.print()
    draw_policy(tux.console, view, part=asked.part, only=asked.only, whole=asked.whole)
    if of_session:

        def read() -> Mapping[str, Any]:
            if isinstance(answers[1], BaseException):
                raise answers[1]
            return dict(answers[1])

        draw_rules_of_session(tux.console, read)
    tux.console.print()


async def _change(tux: "CliTux", asked: "Asked", argv: str) -> None:
    """Say what a change does, ask, and save it."""
    from agent_runtimes.commands.policy_changes import NOTHING_CHANGED, planned

    from .sessions_shared import confirmed

    agent_uid, _ = where(tux)
    change = await asyncio.to_thread(planned, agent_uid, asked.change)
    tux.console.print(change.says, markup=False, highlight=False)
    tux.console.print(change.kept, style="dim", markup=False, highlight=False)
    if await confirmed(
        tux,
        f"{NAME} {argv.strip()}",
        "--yes" if asked.yes else "",
        f"Change the policy of {change.agent}?",
        NOTHING_CHANGED,
    ):
        saved = await asyncio.to_thread(change.save)
        tux.console.print(saved, markup=False, highlight=False)


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Draw the policy in force for this chat's agent, or change it as its owner."""
    from agent_runtimes.commands.policy_changes import asked_of, draw_help
    from agent_runtimes.commands.policy_view import PolicyRefused

    try:
        asked = asked_of(argv or "")
        if asked.help:
            tux.console.print()
            draw_help(tux.console, agent_uid=where(tux)[0])
            tux.console.print()
        elif asked.change:
            await _change(tux, asked, argv)
        else:
            await _draw(tux, asked)
    except PolicyRefused as refused:
        tux._failed(str(refused))
        if not getattr(tux, "cloud_runtime", None):
            tux.status_console.print(ON_THIS_MACHINE, markup=False, highlight=False)
    return None
