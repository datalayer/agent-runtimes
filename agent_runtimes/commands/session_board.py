# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session's board from a terminal: `agent sessions board …`.

Each session of an agent team has one board of work items, in team mode and
in session mode. A person who writes in the session works it as they send
messages, through the team tools of the Datalayer MCP server, signed in as
themselves:

- ``agent sessions board ADDRESS`` (``ls``): one page of its items (50),
  by ``--state``, ``--assignee`` or ``--label``; ``--after`` reads the next;
- ``agent sessions board add ADDRESS TITLE``: adds an item, with its text,
  its assignee, what it waits for and its labels;
- ``agent sessions board assign ADDRESS ITEM MEMBER``: says who it is meant
  for (``--nobody``: any member takes it);
- ``agent sessions board release ADDRESS ITEM``: gives it back, ready again;
- ``agent sessions board cancel ADDRESS ITEM``: ends it, not done.

**What a command costs.** One MCP session (its handshake, once) and one
``tools/call``: ``team_board_list``, ``team_board_add``, ``team_board_update`` or
``team_board_finish``. ``ls`` makes a second call, ``team_members``, only when an
item it prints names a member (its assignee or its holder), to say them by
name. Nothing is read before a write: the server decides and refuses in a
sentence, printed as it is, and the command exits 1 on it.

This module also holds what every `agent sessions` command that calls a
team tool shares: the one session a command opens (`with_team`), and how a
task that waits for a person is said (`task_line`).
"""

from __future__ import annotations

import json
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence

import typer
from typer.core import TyperGroup

#: The gateway's toolset the team tools are (``…/mcp?only=teams``).
TEAMS_TOOLSET = "teams"

#: The states `--state` takes, as the board names them.
STATES = ("blocked", "ready", "in_progress", "done")

#: The outcomes of an item that ended: nobody takes it again.
ENDED = ("done", "cancelled")

SIGN_IN_FIRST = "Sign in first: `datalayer sign in`."


class _ListByDefault(TyperGroup):
    """`board ADDRESS` is `board ls ADDRESS`."""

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
    name="board",
    cls=_ListByDefault,
    help="A session's board of work items: list, `add`, `assign`, `release` or `cancel` one.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


# --- the one MCP session of a command ---------------------------------------------

_opening: Dict[str, Any] = {"connect": None}


def use_connect(opening: Any) -> None:
    """
    Say what opens the MCP session of a command (a test); None for the network.

    Parameters
    ----------
    opening : Callable or None
        A stand-in for `agent_runtimes.mcp.hosted_client.connect`.
    """
    _opening["connect"] = opening


def first_of(answered: Any) -> Dict[str, Any]:
    """
    Read what a team tool answered: its one JSON object.

    Parameters
    ----------
    answered : Any
        What `HostedMCPClient.call` returns: one value per content.

    Returns
    -------
    dict
        The first content when it is an object, else an empty one.
    """
    if isinstance(answered, list):
        answered = answered[0] if answered else None
    return dict(answered) if isinstance(answered, Mapping) else {}


def with_team(work: Callable[[Any], Awaitable[Any]]) -> Any:
    """
    Run ``work(client)`` on one MCP session to the team tools, as the person signed in.

    Parameters
    ----------
    work : Callable
        ``async (client) -> value``; ``client.call(tool, **arguments)`` is
        one ``tools/call``.

    Returns
    -------
    Any
        What ``work`` returned.

    Raises
    ------
    SessionsRefused
        Signed out, the server's own sentence when a tool refuses, one line
        saying why the server was not reached, or one line saying that a
        request on the open session was not answered.
    """
    import asyncio

    from agent_runtimes.commands import sessions
    from agent_runtimes.mcp.hosted_client import (
        MCPConnectError,
        MCPHeldError,
        MCPToolError,
        connect,
    )

    token = sessions._token()
    if not token:
        raise sessions.SessionsRefused(SIGN_IN_FIRST)
    opening = _opening["connect"] or connect

    async def go() -> Any:
        async with opening(toolsets=[TEAMS_TOOLSET], only=True, token=token) as client:
            return await work(client)

    import anyio
    import httpx

    try:
        return asyncio.run(go())
    except MCPToolError as refused:
        said = str(refused)
        lead = f"{refused.tool}: "
        raise sessions.SessionsRefused(
            said[len(lead) :] if said.startswith(lead) else said
        ) from None
    except MCPHeldError as held:
        raise sessions.SessionsRefused(str(held)) from None
    except MCPConnectError as unreached:
        raise sessions.SessionsRefused(
            f"The MCP server was not reached: {unreached}"
        ) from None
    except (
        httpx.HTTPError,
        anyio.BrokenResourceError,
        anyio.ClosedResourceError,
        anyio.EndOfStream,
        ConnectionError,
        TimeoutError,
    ) as lost:
        # The session was open and the request was not answered: nothing is
        # sent again, and what the server did with it is not known.
        why = " ".join(str(lost).split())
        raise sessions.SessionsRefused(
            "The MCP server did not answer the request "
            f"({type(lost).__name__}{': ' + why if why else ''}): "
            "what it did of it is not known."
        ) from None


def _refused(refused: Exception) -> None:
    """Print a refusal's sentence on standard error and exit 1."""
    from agent_runtimes.commands import sessions

    sessions.errors.print(f"✗ {refused}", markup=False, highlight=False)
    raise typer.Exit(1)


def _say(line: str) -> None:
    from agent_runtimes.commands import sessions

    sessions.console.print(line, markup=False, highlight=False)


async def member_names(client: Any, address: str) -> Dict[str, str]:
    """
    Read the members of a session, each by its id: one ``team_members`` call.

    Parameters
    ----------
    client : HostedMCPClient
        The command's MCP session.
    address : str
        The session's address.

    Returns
    -------
    dict
        ``{AGENT_ULID: "@mention"}`` (its name for a member with no mention).
    """
    answered = first_of(await client.call("team_members", session=address))
    names: Dict[str, str] = {}
    for member in answered.get("members") or []:
        if not isinstance(member, Mapping):
            continue
        mention = str(member.get("mention") or "").lstrip("@")
        names[str(member.get("agent_uid") or "").upper()] = (
            f"@{mention}" if mention else str(member.get("name") or "")
        )
    return names


def typed_names(item: Mapping[str, Any], typed: str) -> Dict[str, str]:
    """
    Say an item's assignee as the person typed it, for an answer that carries no name.

    Parameters
    ----------
    item : Mapping
        The item a tool answered.
    typed : str
        The member as the person named it (``@researcher``, ``researcher``).

    Returns
    -------
    dict
        ``{AGENT_ULID: "@typed"}``; empty with no assignee, or when the
        person typed its id.
    """
    uid = str(item.get("assignee") or "").upper()
    said = typed.strip().lstrip("@")
    if not uid or not said or said.upper() == uid:
        return {}
    return {uid: f"@{said}"}


# --- a task that waits for a person -----------------------------------------------


def task_line(status: Mapping[str, Any], who: str = "") -> str:
    """
    Say the state of a message sent to an agent, in one line.

    Parameters
    ----------
    status : Mapping
        What ``team_request_status`` answers: ``request_id``, ``state``,
        ``task``, ``answer``, ``refusal`` and ``waits_for``.
    who : str
        The agent it was sent to, as it is named (``@researcher``); unsaid,
        the message is named by its id.

    Returns
    -------
    str
        For a task that is ``input_required``: that the turn waits, and for
        whom. Else its state, with its refusal or the first line of its
        answer.
    """
    subject = who or f"Message {status.get('request_id') or ''}".rstrip()
    task = str(status.get("task") or "")
    state = str(status.get("state") or "")
    if task == "input_required":
        waits_for = " ".join(str(status.get("waits_for") or "").split())
        return (
            f"{subject} waits for {waits_for or 'a person'} to answer an approval "
            "(input_required): its time to answer does not run meanwhile."
        )
    if state == "refused" or task == "failed":
        why = " ".join(str(status.get("refusal") or "").split())
        return f"{subject} was refused" + (f": {why}" if why else ".")
    if task == "cancelled":
        return f"{subject} was stopped before it answered."
    if state == "answered":
        answer = str(status.get("answer") or "").strip().splitlines()
        return f"{subject} answered" + (f": {answer[-1]}" if answer else ".")
    if state == "read":
        return f"{subject} is working on it."
    return f"{subject} has not started yet ({state or task or 'delivered'})."


def request_statuses(
    address: str, requests: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    """
    Read the state of messages sent to agents: one MCP session, one call each.

    Parameters
    ----------
    address : str
        The session's address.
    requests : sequence of Mapping
        Each ``{request_id, …}``; three at most are named in one message.

    Returns
    -------
    list of dict
        What ``team_request_status`` answers for each, in order.
    """

    async def go(client: Any) -> List[Dict[str, Any]]:
        return [
            first_of(
                await client.call(
                    "team_request_status",
                    session=address,
                    request_id=str(request.get("request_id") or ""),
                )
            )
            for request in requests
        ]

    return list(with_team(go))


# --- the board --------------------------------------------------------------------


def item_line(item: Mapping[str, Any], names: Mapping[str, str]) -> str:
    """
    Say one item of the board in a line.

    Parameters
    ----------
    item : Mapping
        An item as ``team_board_list`` answers it.
    names : Mapping
        The members by their id (`member_names`, `typed_names`); a name
        the item carries itself (``assignee_name``, ``holder_name``) is said
        first.

    Returns
    -------
    str
        Its place, its state, its title, who it is meant for, who holds it,
        what it waits for, its labels, the note of who gave it back while
        it is not ended, and its id last.
    """

    def named(role: str) -> str:
        # The name the answer carries, else the member's as it was read or typed.
        uid = str(item.get(role) or "").upper()
        carried = " ".join(str(item.get(f"{role}_name") or "").split())
        return carried or names.get(uid) or uid

    outcome = str(item.get("outcome") or "")
    state = outcome or str(item.get("state") or "")
    parts = [f"#{item.get('seq')}", f"{state:<11}", str(item.get("title") or "")]
    if item.get("assignee"):
        parts.append(f"for {named('assignee')}")
    if item.get("holder"):
        left = int(item.get("lease_s") or 0)
        parts.append(
            f"held by {named('holder')}" + (f" ({left // 60} min left)" if left else "")
        )
    if item.get("blocked_by"):
        parts.append("waits for " + ", ".join(str(one) for one in item["blocked_by"]))
    if item.get("labels"):
        parts.append("[" + ", ".join(str(one) for one in item["labels"]) + "]")
    if item.get("note") and outcome not in ENDED:
        # Who held it before it was given back: nothing to say of an item that ended.
        parts.append(f"({item['note']})")
    parts.append(str(item.get("item_id") or ""))
    return "  ".join(part for part in parts if part)


@app.command(name="ls")
def ls(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    state: str = typer.Option(
        "",
        "--state",
        help="Only the items in this state: blocked, ready, in_progress or done.",
    ),
    assignee: str = typer.Option(
        "",
        "--assignee",
        help="Only the items meant for this member, by its name or its id.",
    ),
    label: str = typer.Option("", "--label", help="Only the items with this label."),
    after: int = typer.Option(
        0,
        "--after",
        help="Read the page after this cursor (printed under a page that has more).",
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the server's answer as JSON."
    ),
) -> None:
    """List one page of a session's board: 50 items at most, oldest first.

    One call of the MCP server (`team_board_list`); a second (`team_members`)
    only when an item names a member, to say its assignee and its holder by
    name. A page that has more says the --after that reads the next.
    """
    from agent_runtimes.commands.sessions import SessionsRefused

    if state and state not in STATES:
        _refused(
            SessionsRefused(
                f"A state is one of {', '.join(STATES)}: {state!r} is none."
            )
        )

    async def go(client: Any) -> Any:
        page = first_of(
            await client.call(
                "team_board_list",
                session=address,
                state=state,
                assignee=assignee,
                label=label,
                after=after,
            )
        )
        items = [item for item in page.get("items") or [] if isinstance(item, Mapping)]
        names: Dict[str, str] = {}
        if not as_json and any(
            item.get("assignee") or item.get("holder") for item in items
        ):
            names = await member_names(client, address)
        return page, items, names

    try:
        page, items, names = with_team(go)
    except SessionsRefused as refused:
        _refused(refused)
        return
    if as_json:
        typer.echo(json.dumps(page, indent=2))
        return
    if not items:
        _say(
            "No item on this board."
            if not (state or assignee or label or after)
            else "No item."
        )
    for item in items:
        _say(item_line(item, names))
    if page.get("more"):
        _say(f"More: agent sessions board ls {address} --after {page.get('cursor')}")


@app.command(name="add")
def add(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    title: str = typer.Argument(..., help="What is to be done, in a line."),
    text: str = typer.Option(
        "", "--text", help="What is to be done, 8,000 characters at most."
    ),
    assign: str = typer.Option(
        "",
        "--assign",
        help="The member it is meant for, by its name or its id; unsaid, any member takes it.",
    ),
    blocked_by: List[str] = typer.Option(
        [], "--blocked-by", help="An item it waits for, by its id; said again for more."
    ),
    label: List[str] = typer.Option(
        [], "--label", help="A label; said again for more, 10 at most."
    ),
    message: str = typer.Option(
        "",
        "--message",
        help="The message of the session it came from: its result is posted as an answer to it.",
    ),
) -> None:
    """Add an item to a session's board, as yourself.

    One call of the MCP server (`team_board_add`). An item with an assignee
    tells that member; one with none wakes nobody, and any member takes it.
    """
    from agent_runtimes.commands.sessions import SessionsRefused

    async def go(client: Any) -> Dict[str, Any]:
        return first_of(
            await client.call(
                "team_board_add",
                session=address,
                title=title,
                text=text,
                assignee=assign,
                blocked_by=list(blocked_by),
                labels=list(label),
                message_id=message,
            )
        )

    try:
        item = with_team(go)
    except SessionsRefused as refused:
        _refused(refused)
        return
    _say(f"Added: {item_line(item, typed_names(item, assign))}")


def _changed(
    what: str, address: str, tool: str, typed: str = "", **arguments: Any
) -> None:
    """Call one tool that changes an item, and say the item as it is after.

    ``typed`` is the member the person named for it, said in place of its id
    when the answer carries no name.
    """
    from agent_runtimes.commands.sessions import SessionsRefused

    async def go(client: Any) -> Dict[str, Any]:
        return first_of(await client.call(tool, session=address, **arguments))

    try:
        item = with_team(go)
    except SessionsRefused as refused:
        _refused(refused)
        return
    _say(f"{what}: {item_line(item, typed_names(item, typed))}")


@app.command(name="assign")
def assign(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    item: str = typer.Argument(..., help="The item, by its id."),
    member: Optional[str] = typer.Argument(
        None, help="The member it is meant for now, by its name or its id."
    ),
    nobody: bool = typer.Option(
        False, "--nobody", help="Meant for nobody: any member takes it."
    ),
) -> None:
    """Say who an item of a session's board is meant for.

    One call of the MCP server (`team_board_update`). A person who writes in the
    session assigns any item; the member it is assigned to is told.
    """
    from agent_runtimes.commands.sessions import SessionsRefused

    if bool(member) == nobody:
        _refused(
            SessionsRefused(
                "Name the member it is meant for, or say --nobody: one of the two."
            )
        )
    _changed(
        "Assigned" if member else "Unassigned",
        address,
        "team_board_update",
        typed=member or "",
        item_id=item,
        assignee=(member or "").lstrip("@"),
    )


@app.command(name="release")
def release(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    item: str = typer.Argument(..., help="The item, by its id."),
) -> None:
    """Give an item of a session's board back: ready again, for any member.

    One call of the MCP server (`team_board_finish`, outcome `released`). A
    person who writes in the session releases any item, whoever holds it.
    """
    _changed(
        "Released",
        address,
        "team_board_finish",
        item_id=item,
        outcome="released",
        result="",
    )


@app.command(name="cancel")
def cancel(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    item: str = typer.Argument(..., help="The item, by its id."),
    reason: str = typer.Option("", "--reason", help="Why, kept with the item."),
) -> None:
    """End an item of a session's board without it being done.

    One call of the MCP server (`team_board_finish`, outcome `cancelled`). The
    items that waited for it are blocked, and their creators are told.
    """
    _changed(
        "Cancelled",
        address,
        "team_board_finish",
        item_id=item,
        outcome="cancelled",
        result=reason,
    )


__all__ = [
    "STATES",
    "TEAMS_TOOLSET",
    "app",
    "first_of",
    "item_line",
    "member_names",
    "request_statuses",
    "task_line",
    "typed_names",
    "use_connect",
    "with_team",
]
