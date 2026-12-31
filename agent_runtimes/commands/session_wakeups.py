# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session's wake-ups from a terminal: `agent sessions wakeups …`.

A member of an agent team asks to be told later (`team_wake`): in a delay,
at a time, or on a rule. A person who writes in the session reads those
wake-ups, sets one for a member they name (it runs for them), renews a
repeating one that runs for them (it ends after 7 days otherwise), and ends
any, through the same tool of the Datalayer MCP server, signed in as
themselves:

- ``agent sessions wakeups ADDRESS`` (``ls``): the wake-ups pending in the
  session, soonest first (``--member``: those of one member);
- ``agent sessions wakeups add ADDRESS MEMBER WHEN --note TEXT``;
- ``agent sessions wakeups renew ADDRESS WAKE-UP``;
- ``agent sessions wakeups rm ADDRESS WAKE-UP``.

**What a command costs.** One MCP session and one ``tools/call``
(``team_wake`` with the action ``list``, ``set``, ``renew`` or ``end``). ``ls`` makes
a second call, ``team_members``, only when there is a wake-up to print, to
say its member by name. The server's refusal is printed as its sentence,
and the command exits 1 on it.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping

import typer
from typer.core import TyperGroup


class _ListByDefault(TyperGroup):
    """`wakeups ADDRESS` is `wakeups ls ADDRESS`."""

    def parse_args(self, ctx: Any, args: List[str]) -> List[str]:
        """
        Read the arguments, `ls` first when no verb leads them.

        Returns
        -------
        list of str
            What is left once the group's own options are read.
        """
        if args and not args[0].startswith("-") and args[0] not in self.commands:
            args = ["ls", *args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    name="wakeups",
    cls=_ListByDefault,
    help="A session's wake-ups: list them, `add` one for a member, `renew` a repeating one, `rm` one.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


def wake_line(wake: Mapping[str, Any], names: Mapping[str, str]) -> str:
    """
    Say one wake-up in a line.

    Parameters
    ----------
    wake : Mapping
        A wake-up as ``team_wake`` answers it.
    names : Mapping
        The members by their id.

    Returns
    -------
    str
        Its member, what was said when it was set, when it is due, when a
        repeating one ends, its note, and its id last.
    """
    member = str(wake.get("member") or "").upper()
    due = str(wake.get("due") or "")
    parts = [
        names.get(member) or member,
        str(wake.get("when") or ""),
        f"due {due}" if due else "due at its member's next wait",
    ]
    if wake.get("ends"):
        parts.append(f"ends {wake['ends']} unless renewed")
    note = " ".join(str(wake.get("note") or "").split())
    if note:
        parts.append(f"“{note}”")
    parts.append(str(wake.get("wake_id") or ""))
    return "  ".join(part for part in parts if part)


def _wake(address: str, action: str, *, names: bool = False, **said: Any) -> Any:
    """Call ``team_wake`` once; with ``names``, the members too when there is a wake-up."""
    from agent_runtimes.commands.session_board import first_of, member_names, with_team

    async def go(client: Any) -> Any:
        answered = first_of(
            await client.call("team_wake", session=address, action=action, **said)
        )
        named: Dict[str, str] = {}
        if names and answered.get("wake_ups"):
            named = await member_names(client, address)
        return answered, named

    return with_team(go)


@app.command(name="ls")
def ls(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    member: str = typer.Option(
        "", "--member", help="Only the wake-ups of this member, by its name or its id."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the server's answer as JSON."
    ),
) -> None:
    """List the wake-ups pending in a session, soonest first.

    One call of the MCP server (`team_wake`, action `list`); a second
    (`team_members`) only when there is a wake-up, to say its member by
    name. A session holds 20 at most.
    """
    from agent_runtimes.commands import sessions
    from agent_runtimes.commands.session_board import _refused, _say

    try:
        answered, names = _wake(
            address, "list", names=not as_json, member=member.lstrip("@")
        )
    except sessions.SessionsRefused as refused:
        _refused(refused)
        return
    if as_json:
        typer.echo(json.dumps(answered, indent=2))
        return
    wakes = [
        wake for wake in answered.get("wake_ups") or [] if isinstance(wake, Mapping)
    ]
    if not wakes:
        _say("No wake-up is pending in this session.")
    for wake in wakes:
        _say(wake_line(wake, names))


@app.command(name="add")
def add(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    member: str = typer.Argument(
        ..., help="The member to wake, by its name or its id."
    ),
    when: str = typer.Argument(
        ...,
        help=(
            'When: a delay ("in 20m"), a time with its timezone '
            '(2031-03-04T09:00+01:00), an interval ("every 10m") or a cron '
            'rule ("0 9 * * 1-5").'
        ),
    ),
    note: str = typer.Option(
        ..., "--note", help="What the member reads when it is woken."
    ),
    start: str = typer.Option(
        "",
        "--start",
        help="For an interval or a cron rule: the time before which it does not run.",
    ),
    end: str = typer.Option(
        "",
        "--end",
        help="For an interval or a cron rule: the time after which it does not run.",
    ),
    timezone: str = typer.Option(
        "",
        "--timezone",
        help="The timezone of a time written with no offset and of a cron rule (Europe/Brussels).",
    ),
) -> None:
    """Set a wake-up for a member of a session: it starts a turn of that member, for you.

    One call of the MCP server (`team_wake`, action `set`). The wake-up
    runs for you and is paid by the account the member is run as. A member
    holds 10 at most and a session 20; a repeating one runs at most once
    every 5 minutes and ends after 7 days unless you renew it. A wake-up
    starts no agent: one that comes while its member is not running is
    lost, and you are told once.
    """
    from agent_runtimes.commands import sessions
    from agent_runtimes.commands.session_board import _refused, _say

    typed = member.strip().lstrip("@")
    try:
        answered, _ = _wake(
            address,
            "set",
            member=typed,
            when=when,
            note=note,
            start=start,
            end=end,
            timezone=timezone,
        )
    except sessions.SessionsRefused as refused:
        _refused(refused)
        return
    # The answer is the member's pending wake-ups: the one set says this note.
    said = " ".join(note.split())
    mine = [
        wake
        for wake in answered.get("wake_ups") or []
        if isinstance(wake, Mapping)
        and " ".join(str(wake.get("note") or "").split()) == said
    ]
    kept = next((wake for wake in mine if str(wake.get("when") or "") == when), None)
    if kept is None and mine:
        kept = mine[-1]
    if kept is None:
        _say(f"Set: @{typed}  {when}")
        return
    uid = str(kept.get("member") or "").upper()
    _say(f"Set: {wake_line(kept, {} if typed.upper() == uid else {uid: f'@{typed}'})}")


def _one(address: str, wake_up: str, action: str, done: str) -> None:
    from agent_runtimes.commands import sessions
    from agent_runtimes.commands.session_board import _refused, _say

    try:
        answered, _ = _wake(address, action, wake_id=wake_up)
    except sessions.SessionsRefused as refused:
        _refused(refused)
        return
    kept = next(
        (
            wake
            for wake in answered.get("wake_ups") or []
            if isinstance(wake, Mapping) and str(wake.get("wake_id")) == wake_up
        ),
        None,
    )
    _say(f"{done}: {wake_line(kept, {})}" if kept else f"{done}: {wake_up}")


@app.command(name="renew")
def renew(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    wake_up: str = typer.Argument(
        ..., metavar="WAKE-UP", help="The wake-up, by its id."
    ),
) -> None:
    """Renew a repeating wake-up that runs for you: it ends 7 days from now.

    One call of the MCP server (`team_wake`, action `renew`). Only the
    person a wake-up runs for renews it.
    """
    _one(address, wake_up, "renew", "Renewed")


@app.command(name="rm")
def rm(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    wake_up: str = typer.Argument(
        ..., metavar="WAKE-UP", help="The wake-up, by its id."
    ),
) -> None:
    """End a wake-up of a session: it wakes its member no more.

    One call of the MCP server (`team_wake`, action `end`). Anybody who
    writes in the session ends any wake-up of it.
    """
    _one(address, wake_up, "end", "Ended")


__all__ = ["app", "wake_line"]
