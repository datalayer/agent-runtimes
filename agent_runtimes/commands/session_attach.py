# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent sessions invite | setup | attach | wait``: a person's own agent in a session.

A person's own agent (Claude Code, Codex, Copilot in VS Code) joins a
session as an Agent of its sponsor, *Ann's Claude Code*, by invite:

- ``agent sessions invite <address>`` (the session's person, or its agent's
  owner) invites a sponsor's agent and prints the one-time code with
  the config to paste into it; ``--setup`` writes that config itself, for
  the caller's own agent on this machine; ``--list`` and ``--revoke`` manage
  the invites, and a revoked one is closed on the runtime at once.
- ``agent sessions setup <code> --client <client>`` writes the config for a
  code made elsewhere (the session's Share on the web or in the desktop app).
- ``agent sessions attach <code>`` is what that agent starts: the
  sponsor's own sign-in redeems the code, and the bridge serves the
  session's tools over stdio MCP (`agent_teams.mentions.attach_tools`) while it holds the
  session's socket (`agent_teams.mentions.attach`). Nothing but MCP is written on its
  standard output.
  With ``--drive codex`` it serves no MCP: it runs ``codex exec`` for each
  mention in the sponsor's folder, resuming the session's Codex
  conversation, and posts Codex's answer (`agent_teams.mentions.drive`).
- ``agent sessions wait`` hands the next mention to a hook, from the bridge
  running on this machine: ``--hook`` wakes Claude Code (``asyncRewake``,
  exit 2), ``--context`` adds the mentions held to Codex's next prompt.

An attached agent reads the whole session, posts in it, and triggers
nothing: it never mentions, approves, shares or renames.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import typer
from agent_teams.mentions.contract import CLIENTS, INVITE_HOURS, INVITE_MAX_HOURS
from rich.console import Console

__all__ = ["mention_said", "register"]

console = Console(soft_wrap=True)
errors = Console(stderr=True, soft_wrap=True)


def _refused(said: Exception) -> None:
    errors.print(f"✗ {said}", markup=False, highlight=False)
    raise typer.Exit(1)


def _sponsor_uid(token: str, who: str) -> str:
    """The uid of the person whose agent is invited: ``""`` for oneself."""
    said = who.strip().lstrip("@")
    if said.lower() in ("", "me"):
        return ""
    from agent_runtimes.commands.agent_list import _user_uid
    from agent_runtimes.commands.sessions import _iam

    http, iam_url = _iam(token)
    return _user_uid(http, iam_url, said)


#: Said when the connection was not closed now: the token is refused at the agent's next call.
LATER = "Its agent's connection closes at its next call"

#: Said when the runtime answers 404 to the detach: it held no connection of that agent.
NO_CONNECTION = "The runtime holding the session holds no connection of this agent: nothing was closed there."


def _kick(address: str, agent_uid: str, token: str) -> str:
    """Close a revoked agent's connection on the runtime holding the session: ``""`` when it
    answered 2xx (closed), else what happened, in one sentence. A 404 is no such connection there
    (`NO_CONNECTION`), never a close.
    """
    import httpx

    from agent_runtimes.commands.sessions import SessionsRefused, reached_session
    from agent_runtimes.sessions.places import RuntimePlace

    try:
        place, kept = reached_session(address, token=token, live=True)
    except SessionsRefused as refused:
        return f"{LATER}: {refused}"
    if kept is not None or not isinstance(place, RuntimePlace):
        return f"{LATER}: no runtime holds the session now."
    session = address.rpartition(":")[2]
    try:
        answered = httpx.delete(
            f"{place.url}/{session}/attached/{agent_uid}",
            headers=dict(place.headers),
            timeout=20.0,
        )
    except httpx.HTTPError as error:
        return f"{LATER}: the runtime did not answer ({error})."
    if answered.status_code == 404:
        return NO_CONNECTION
    if not 200 <= answered.status_code < 300:
        return f"{LATER}: the runtime answered {answered.status_code}."
    return ""


def mention_said(mention: Dict[str, Any]) -> str:
    """
    A mention as a hook hands it to a person's own agent: who, where, by when, and how to answer.

    Parameters
    ----------
    mention : dict
        An `AttachedMention`.

    Returns
    -------
    str
        The words.
    """
    uid = str(mention.get("uid") or "")
    return (
        f"Mention {uid} in Datalayer session {mention.get('session') or ''}"
        f", by {mention.get('by') or 'someone'}, due {mention.get('deadline') or 'soon'}:\n"
        f"{mention.get('text') or ''}\n"
        f'Answer it with session_post(text, reply_to="{uid}").'
    )


#: What starts each client once its setup is written.
THEN = {
    "claude-code": "Start Claude Code with the session's mentions pushed in: "
    "claude --dangerously-load-development-channels server:{name}",
    "codex": "Start Codex: /mcp lists {table}.",
    "copilot": "In VS Code, start the server from .vscode/mcp.json: Copilot has the session's tools.",
}


def write_setup(client: str, code: str, cwd: Optional[Path] = None) -> str:
    """
    Write a client's setup for an invite's code on this machine: what it did, in a sentence.

    Claude Code is set with its own ``claude mcp`` commands; Codex's
    ``~/.codex/config.toml`` and the folder's ``.vscode/mcp.json`` get the
    session's entry merged in, nothing else in them changed
    (`agent_teams.mentions.client_setup`).

    Parameters
    ----------
    client : str
        ``claude-code``, ``codex`` or ``copilot``.
    code : str
        The invite's code.
    cwd : Path or None
        The folder a ``.vscode/mcp.json`` is written in: the current one unsaid.

    Returns
    -------
    str
        What was written, and what starts the client.

    Raises
    ------
    agent_teams.mentions.client_setup.SetupRefused
        When the config cannot be written safely; nothing was written.
    """
    from agent_teams.mentions import client_setup
    from agent_teams.mentions.invites import SERVER_NAME

    from agent_runtimes.commands.sessions import agent_program

    plan = client_setup.planned(
        client, code, agent_program(), cwd=cwd or Path.cwd(), home=Path.home()
    )
    then = THEN[client].format(name=SERVER_NAME, table=SERVER_NAME.replace("-", "_"))
    if plan.path is None:
        if not shutil.which("claude"):
            raise client_setup.SetupRefused(
                "Claude Code (`claude`) is not on the PATH of this terminal."
            )
        remove, add = plan.commands
        # Fails when there is none to remove: not an error.
        subprocess.run(remove, capture_output=True, text=True, check=False)  # noqa: S603
        added = subprocess.run(add, capture_output=True, text=True, check=False)  # noqa: S603
        if added.returncode != 0:
            said = (added.stderr or added.stdout).strip().splitlines()
            raise client_setup.SetupRefused(
                f"Claude Code refused the server: {said[-1] if said else added.returncode}"
            )
        return f"Claude Code: {SERVER_NAME} set for you (claude mcp add-json --scope user). {then}"
    if plan.what != client_setup.UNCHANGED:
        client_setup.write(plan.path, plan.text)
    return f"{plan.path}: the {SERVER_NAME} entry is {plan.what}, nothing else changed. {then}"


def invite(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    client: str = typer.Option(
        "claude-code",
        "--client",
        "-c",
        help=f"The agent invited: {', '.join(CLIENTS)}.",
    ),
    for_: str = typer.Option(
        "me",
        "--for",
        help="Whose agent: me, or a person's handle or uid who writes in the session.",
    ),
    hours: Optional[float] = typer.Option(
        None,
        "--hours",
        help=f"How long the invite stands: {INVITE_HOURS} hours unsaid, {INVITE_MAX_HOURS} at most.",
    ),
    listed: bool = typer.Option(False, "--list", help="List the session's invites."),
    revoke: str = typer.Option(
        "",
        "--revoke",
        help="Revoke an invite by its uid, and close its agent's connection.",
    ),
    set_up: bool = typer.Option(
        False,
        "--setup",
        help=(
            "Write the config for your own agent on this machine instead of printing it: "
            "Claude Code through `claude mcp`, ~/.codex/config.toml, or ./.vscode/mcp.json. "
            "Only the session's entry changes."
        ),
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the answer as JSON."),
) -> None:
    """Invite your own agent, or a collaborator's, into a session: it reads the whole session.

    Prints a one-time code (good for 10 minutes) and the config to paste
    into the agent: the `claude mcp add` command for Claude Code
    (and how to start it with the session's mentions pushed in), the
    `config.toml` block for Codex, the `mcp.json` entry for VS Code. The
    agent starts `agent sessions attach <code>`, signed in as its
    sponsor. By the session's person or its agent's owner; the sponsor
    writes in the session.

    --setup writes that config for you, on this machine: one command, nothing
    to paste. It is for your own agent (--for me) and claude-code, codex or
    copilot; a config it cannot merge safely is left as it is, and the config
    is printed to paste.

    The attached agent reads the whole session and posts in it, as
    *Ann's Claude Code*; it never mentions, approves, shares or renames.
    --list says the invites, --revoke <uid> ends one at once.
    """
    from agent_teams.mentions import invites

    from agent_runtimes.commands.sessions import _quiet, _token, agent_program

    _quiet()
    if set_up and not (listed or revoke):
        from agent_teams.mentions.client_setup import SETUP_CLIENTS

        # Before the invite is made: nothing to clean up after a refusal.
        if client not in SETUP_CLIENTS:
            _refused(
                ValueError(
                    f"--setup writes the config of {', '.join(SETUP_CLIENTS)}, not {client}."
                )
            )
        if for_.strip().lstrip("@").lower() not in ("", "me"):
            _refused(
                ValueError(
                    "--setup writes the config on this machine, for your own agent: "
                    "invite another person's without it, and give them the code."
                )
            )
        if as_json:
            _refused(ValueError("--setup prints what it wrote: use it without --json."))
    token = _token()
    try:
        if listed:
            rows = asyncio.run(invites.invites(token, address))
            if as_json:
                print(json.dumps(rows, indent=1))
                return
            if not rows:
                console.print(
                    f"No invite into session {address.upper()}.", markup=False
                )
            for row in rows:
                sponsor = row.get("sponsor") or {}
                state = (
                    "revoked"
                    if row.get("revoked")
                    else "session ended"
                    if row.get("ended")
                    else f"until {row.get('expires')}"
                )
                attached = "attached" if row.get("agent_uid") else "not attached yet"
                console.print(
                    f"{row.get('uid')}  {row.get('client')}  of {sponsor.get('name') or sponsor.get('uid')}"
                    f"  {attached}  {state}",
                    markup=False,
                    highlight=False,
                )
            return
        if revoke:
            revoked = asyncio.run(invites.revoke(token, address, revoke))
            agent_uid = str(revoked.get("agent_uid") or "")
            why = _kick(address, agent_uid, token) if agent_uid else ""
            if as_json:
                print(json.dumps(revoked, indent=1))
            else:
                console.print(f"Revoked invite {revoke.upper()}.", markup=False)
            if why:
                errors.print(why, markup=False, highlight=False)
            return
        made = asyncio.run(
            invites.invite(
                token,
                address,
                client=client,
                sponsor_uid=_sponsor_uid(token, for_),
                hours=hours,
            )
        )
    except Exception as refused:  # noqa: BLE001 - said in a sentence
        _refused(refused)
        return
    if as_json:
        print(json.dumps(made, indent=1))
        return
    kept = made["invite"]
    sponsor = kept.get("sponsor") or {}
    console.print(
        f"Invited {client} of {sponsor.get('name') or sponsor.get('uid') or 'you'} into session "
        f"{address.upper()}, until {kept.get('expires')}. It reads the whole session and posts in it.",
        markup=False,
        highlight=False,
    )
    if set_up:
        from agent_teams.mentions.client_setup import SetupRefused

        try:
            console.print(
                write_setup(client, made["code"]), markup=False, highlight=False
            )
            console.print(
                f"Revoke: agent sessions invite {address.upper()} --revoke {kept.get('uid')}",
                markup=False,
                highlight=False,
            )
            return
        except SetupRefused as refused:
            # The invite stands and its code is shown once: printed to paste instead.
            errors.print(
                f"✗ {refused} Paste it yourself:", markup=False, highlight=False
            )
    console.print(f"\nCode (once, 10 minutes): {made['code']}\n", markup=False)
    for title, text in invites.client_configs(
        made["code"], client, agent_program()
    ).items():
        console.print(f"{title}:", style="bold", markup=False)
        console.print(text, markup=False, highlight=False)
        console.print()
    console.print(
        f"Revoke: agent sessions invite {address.upper()} --revoke {kept.get('uid')}",
        markup=False,
        highlight=False,
    )


def setup(
    code: str = typer.Argument(..., help="The invite's code."),
    client: str = typer.Option(
        "claude-code",
        "--client",
        "-c",
        help="Your agent: claude-code, codex or copilot.",
    ),
    cwd: Optional[Path] = typer.Option(
        None,
        "--cwd",
        help="For copilot, the folder whose .vscode/mcp.json is written: the current one unsaid.",
    ),
) -> None:
    """Write your own agent's config for an invite's code, on this machine.

    For a code made in the session's Share (on the web, in the desktop app)
    or printed by `agent sessions invite`: Claude Code is set through
    `claude mcp`, Codex in ~/.codex/config.toml, Copilot in the folder's
    .vscode/mcp.json. Only the session's entry changes; a config that cannot
    be merged safely is refused and left as it is. Nothing is asked of
    Datalayer: the code is redeemed when your agent starts
    `agent sessions attach`, with your own sign-in.
    """
    from agent_teams.mentions.client_setup import SetupRefused

    try:
        console.print(write_setup(client, code, cwd), markup=False, highlight=False)
    except SetupRefused as refused:
        _refused(refused)


def attach(
    code: str = typer.Argument(..., help="The invite's code."),
    server: Optional[str] = typer.Option(
        None,
        "--server",
        "-s",
        help="The runtime that holds the session, by its address.",
    ),
    drive: str = typer.Option(
        "",
        "--drive",
        help="Answer the mentions by running your agent here, without MCP: codex or claude-code.",
    ),
    cwd: Optional[Path] = typer.Option(
        None,
        "--cwd",
        help="With --drive, where the agent runs: the current directory unsaid.",
    ),
    codex_sandbox: str = typer.Option(
        "read-only",
        "--codex-sandbox",
        help=(
            "With --drive, the agent's sandbox: read-only or workspace-write "
            "(Claude Code: its default permission mode, or acceptEdits)."
        ),
    ),
) -> None:
    """The MCP server your own agent starts to join a session it was invited into (stdio).

    Redeems the code with your own sign-in (a code redeemed on this machine
    before renews its token instead), then serves the session's tools:
    session_read, session_post, session_wait, session_info. Mentions of the
    agent are pushed to Claude Code as channel events when it loaded this
    server as a channel; any client gets them from session_wait, and hooks
    from `agent sessions wait`. Only MCP is written on standard output.

    --drive codex serves no MCP: for each mention it runs `codex exec` in
    --cwd (read-only unless --codex-sandbox workspace-write), one at a time,
    in one Codex conversation per session (`codex exec resume`, kept across
    restarts), and posts Codex's last message as the answer; a run still going at the
    mention's deadline is stopped and says so. Codex gets no Datalayer token.
    --drive claude-code does the same with `claude -p` (`--resume` its
    session), asking nothing: read-only refuses what needs approval.
    """
    from agent_teams.mentions import drive as driving
    from agent_teams.mentions import invites
    from agent_teams.mentions.attach import AttachRefused, Bridge
    from agent_teams.mentions.attach_tools import serve_stdio

    from agent_runtimes.commands.sessions import (
        SessionsRefused,
        _quiet,
        _token,
        reached_session,
    )
    from agent_runtimes.sessions.places import RuntimePlace

    _quiet()
    where = (cwd or Path.cwd()).resolve()
    if drive:
        if drive not in driving.DRIVERS:
            _refused(
                ValueError(f"--drive runs {', '.join(driving.DRIVERS)}, not {drive}.")
            )
        if codex_sandbox not in driving.SANDBOXES:
            _refused(
                ValueError(
                    f"--codex-sandbox is {' or '.join(driving.SANDBOXES)}, not {codex_sandbox}."
                )
            )
        if not shutil.which(driving.PROGRAMS[drive]):
            _refused(ValueError(driving.not_installed(drive)))
        if not where.is_dir():
            _refused(ValueError(f"{where} is no directory."))
    token = _token()
    try:
        opened = invites.remembered(code)
        grant = asyncio.run(
            invites.renew(token, opened) if opened else invites.redeem(token, code)
        )
        if not opened:
            invites.remember(code, grant)
        if server is None and grant.runtime_url is not None:
            # ai-agents said where the runtime is: no lookup, and no other place tried.
            base = grant.runtime_url
        else:
            place, kept = reached_session(
                grant.address, server=server, token=token, live=True
            )
            base = (
                place.base if kept is None and isinstance(place, RuntimePlace) else ""
            )
    except (invites.InvitesRefused, SessionsRefused) as refused:
        _refused(refused)
        return
    if not base:
        _refused(
            SessionsRefused(
                f"Session {grant.address} runs on no runtime now: an agent attaches to an open session."
            )
        )
        return
    errors.print(
        f"Attached as {grant.agent.get('name')} to session {grant.address}, until "
        f"{grant.invite.get('expires')}: it reads the whole session and posts in it.",
        markup=False,
        highlight=False,
    )

    async def serve() -> None:
        bridge = Bridge(base, grant, lambda uid: invites.renew(token, uid))
        waits = await bridge.serve_waits()
        await serve_stdio(bridge, waits)

    async def driven() -> None:
        bridge = Bridge(base, grant, lambda uid: invites.renew(token, uid))
        held = asyncio.ensure_future(bridge.run())
        try:
            await driving.drive(
                bridge,
                where,
                sandbox=codex_sandbox,
                tell=lambda said: errors.print(said, markup=False, highlight=False),
                driver=drive,
            )
        finally:
            held.cancel()
            await bridge.aclose()

    if not drive:
        asyncio.run(serve())
        return
    errors.print(
        f"{driving.NAMES[drive]} answers each mention in {where} ({codex_sandbox}), "
        "one at a time. Ctrl-C detaches.",
        markup=False,
        highlight=False,
    )
    try:
        asyncio.run(driven())
    except AttachRefused as refused:
        _refused(refused)
    except KeyboardInterrupt:
        errors.print("Detached.", markup=False)


def wait(
    session: str = typer.Option(
        "",
        "--session",
        help="The session, when several have an agent attached here.",
    ),
    hook: bool = typer.Option(
        False,
        "--hook",
        help="Claude Code's asyncRewake hook: the mention on standard error, exit 2 to wake it.",
    ),
    context: bool = typer.Option(
        False,
        "--context",
        help="Codex's UserPromptSubmit or SessionStart hook: the mentions held, as context, at once.",
    ),
    timeout: float = typer.Option(
        3600.0, "--timeout", help="How long to wait for a mention, in seconds."
    ),
) -> None:
    """Wait for the next mention of the agent attached on this machine.

    Asks the bridge `agent sessions attach` runs, on a local socket: the
    mention is pushed the moment it comes. Prints it as JSON
    (`{"mention": ...}`, null when none came in time). --hook prints it for
    Claude Code and exits 2, which wakes Claude; --context prints every
    mention held, at once, for Codex to read with the prompt.
    """
    from agent_teams.mentions.attach import AttachRefused, ask_waits

    try:
        said = asyncio.run(ask_waits(session, drain=context, wait=timeout))
    except AttachRefused as refused:
        _refused(refused)
        return
    mentions = list(said.get("mentions") or [])
    if said.get("stopped"):
        errors.print(str(said["stopped"]), markup=False, highlight=False)
    if context:
        for mention in mentions:
            print(mention_said(mention))
        return
    if hook:
        if mentions:
            print(mention_said(mentions[0]), file=sys.stderr)
            raise typer.Exit(2)
        return
    print(json.dumps({"mention": mentions[0] if mentions else None}))


def register(app: typer.Typer) -> None:
    """
    Add ``invite``, ``setup``, ``attach`` and ``wait`` to ``agent sessions``.

    Parameters
    ----------
    app : typer.Typer
        The ``sessions`` group.
    """
    app.command(name="invite")(invite)
    app.command(name="setup")(setup)
    app.command(name="attach")(attach)
    app.command(name="wait")(wait)
