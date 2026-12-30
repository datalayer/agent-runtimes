# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent sessions invite | setup | attach | wait``: a person's own agent in a session.

A person's own agent (Claude Code, Codex, Copilot in VS Code) joins a
session as an Agent of its sponsor, *Ann's Claude Code*. It joins with a key
made on the machine it runs on, once its sponsor, signed in, approved that
key for that session. No code is carried by hand, and the agent's config
holds the session's address and nothing secret:

- ``agent sessions invite <address>`` (the session's person, or its agent's
  owner) invites a sponsor's agent and prints the config to paste into it;
  ``--setup`` writes that config and approves this machine's key, for the
  caller's own agent on this machine; ``--list`` and ``--revoke`` manage the
  invites, and a revoked one is closed on the runtime at once.
- ``agent sessions setup <address> --client <client>`` sets this machine up
  for a session its person was invited into elsewhere (the session's Share
  on the web or in the desktop app): the config, and the approval of this
  machine's key.
- ``agent sessions attach <address> --client <client>`` is what that agent
  starts: the bridge asks ai-agents for a five-minute token with the
  machine's key, renews it while it runs, and serves the session's tools
  over stdio MCP (`agent_teams.mentions.attach_tools`) while it holds the
  session's socket (`agent_teams.mentions.attach`). Nothing but MCP is
  written on its standard output, and nobody's sign-in is read. A key not
  approved yet asks to join: in a terminal its sponsor approves it there,
  elsewhere the approval code is printed for ``agent attached approve``.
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


#: What a revoked invite's answer says of its agent's connection (`closed`).
CLOSED = {
    True: "Its agent's connection was closed.",
    False: "The runtime holding the session held no connection of its agent.",
    None: (
        "The runtime holding the session could not be told: its agent's "
        "connection closes when its token ends, within 5 minutes."
    ),
}

#: How often a bridge waiting for its sponsor's approval asks again (seconds).
APPROVAL_POLL_S = 3.0


def on_terminal() -> bool:
    """Whether a person can be asked here: standard input and error are a terminal."""
    return sys.stdin.isatty() and sys.stderr.isatty()


def _client_name(client: str) -> str:
    return {"claude-code": "Claude Code", "codex": "Codex", "copilot": "Copilot"}.get(
        client, "The agent"
    )


def approval_asked(asked: Dict[str, Any]) -> str:
    """
    What a sponsor is asked before a machine's key is approved, in a sentence.

    Parameters
    ----------
    asked : dict
        The request as ai-agents says it: ``{session, name, client, label,
        fingerprint}``.

    Returns
    -------
    str
        Who asks, from which machine, with which key, and what it will do.
    """
    name = str(asked.get("name") or "").strip()
    session = str(asked.get("session") or "")
    where = f"{name} ({session})" if name else session
    return (
        f"{_client_name(str(asked.get('client') or ''))} on {asked.get('label') or 'a machine'} "
        f"(key {str(asked.get('fingerprint') or '')[:16]}) will read all of session {where} "
        "and post in it as your agent."
    )


def approve_here(
    address: str, client: str, token: str, *, sure: bool
) -> Dict[str, Any]:
    """
    Approve this machine's key for a session, as its sponsor: the key asks
    to join, what it asks is read back from ai-agents and shown, and the
    signed-in person approves it.

    Parameters
    ----------
    address : str
        The session.
    client : str
        The native agent.
    token : str
        The sponsor's own token.
    sure : bool
        True when the person already said so (``--yes``, or the invite they
        just made for this machine); else they are asked, on a terminal.

    Returns
    -------
    dict
        ``{invite, agent}``, as approved.

    Raises
    ------
    agent_teams.mentions.invites.InvitesRefused
        Not signed in, not on a terminal and not sure, declined, or refused
        by ai-agents.
    """
    from agent_teams.mentions import invites

    if not token:
        raise invites.InvitesRefused(
            "Approving a machine takes your own sign-in: run `datalayer sign in`, then this again.",
            401,
        )
    if not sure and not on_terminal():
        raise invites.InvitesRefused(
            "Approving a machine asks you on a terminal: run this in one, or add --yes."
        )
    key = invites.machine_key(client)
    request = asyncio.run(invites.ask_to_join(key, address, client))
    code = str(request.get("approval_code") or "")
    asked = asyncio.run(invites.asked(token, code))
    errors.print(approval_asked(asked), markup=False, highlight=False)
    if not sure and not typer.confirm("Approve?", default=False, err=True):
        raise invites.InvitesRefused("Not approved: nothing was changed.")
    return dict(asyncio.run(invites.approve(token, code)))


def joined(address: str, client: str, *, wait: bool) -> Any:
    """
    The attached token of this machine's key for a session, asked with the
    key alone. A key nobody approved yet asks to join: on a terminal its
    signed-in sponsor approves it there; elsewhere the approval code is
    said on standard error, and with ``wait`` the approval is waited for.

    Parameters
    ----------
    address : str
        The session.
    client : str
        The native agent.
    wait : bool
        Whether to wait for an approval given elsewhere.

    Returns
    -------
    agent_teams.mentions.invites.Grant
        The token, with the invite and the agent it stands for.

    Raises
    ------
    agent_teams.mentions.invites.InvitesRefused
        Every refusal, in a sentence that says what to do.
    """
    import time

    from agent_teams.mentions import invites

    key = invites.machine_key(client)
    try:
        return asyncio.run(invites.token(key, address, client))
    except invites.InvitesRefused as refused:
        if refused.status not in (invites.NOT_APPROVED, invites.PENDING):
            raise
    if on_terminal() and not wait:
        from agent_runtimes.commands.sessions import _token

        approve_here(address, client, _token(), sure=False)
        return asyncio.run(invites.token(key, address, client))
    request = asyncio.run(invites.ask_to_join(key, address, client))
    code = str(request.get("approval_code") or "")
    life = float(request.get("expires_in") or 0)
    how = (
        f"{_client_name(client)} on this machine is not approved for session "
        f"{address.upper()} yet. Approve it where you are signed in, within "
        f"{max(1, int(life // 60))} minutes: agent attached approve {code}"
    )
    if not wait:
        raise invites.InvitesRefused(
            f"{how} Then start it again (or run it with --wait).", invites.PENDING
        )
    errors.print(how, markup=False, highlight=False)
    until = time.monotonic() + life
    while time.monotonic() < until:
        time.sleep(APPROVAL_POLL_S)
        try:
            return asyncio.run(invites.token(key, address, client))
        except invites.InvitesRefused as refused:
            if refused.status != invites.PENDING:
                raise
    raise invites.InvitesRefused(
        f"Nobody approved this machine in time: run `agent sessions attach "
        f"{address.upper()} --client {client}` again."
    )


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


def write_setup(client: str, address: str, cwd: Optional[Path] = None) -> str:
    """
    Write a client's setup for a session on this machine: what it did, in a sentence.

    Claude Code is set with its own ``claude mcp`` commands; Codex's
    ``~/.codex/config.toml`` and the folder's ``.vscode/mcp.json`` get the
    session's entry merged in, nothing else in them changed
    (`agent_teams.mentions.client_setup`).

    Parameters
    ----------
    client : str
        ``claude-code``, ``codex`` or ``copilot``.
    address : str
        The session's address: all the config holds of it.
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
        client, address, agent_program(), cwd=cwd or Path.cwd(), home=Path.home()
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
        client_setup.write(plan.path, plan.text, was=plan.was)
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
            "Set this machine up for your own agent instead of printing the config: "
            "Claude Code through `claude mcp`, ~/.codex/config.toml, or ./.vscode/mcp.json "
            "(only the session's entry changes), and this machine's key approved."
        ),
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the answer as JSON."),
) -> None:
    """Invite your own agent, or a collaborator's, into a session: it reads the whole session.

    Prints the config to paste into the agent: the `claude mcp add` command
    for Claude Code (and how to start it with the session's mentions pushed
    in), the `config.toml` block for Codex, the `mcp.json` entry for VS Code.
    It holds the session's address and nothing secret. The agent starts
    `agent sessions attach <address>`, which joins with a key made on its
    machine once its sponsor approved that key (`agent sessions setup`, or
    `agent attached approve <code>`). By the session's person or its agent's
    owner; the sponsor writes in the session.

    --setup does it all for you, on this machine: the config written and this
    machine's key approved, nothing to paste. It is for your own agent
    (--for me) and claude-code, codex or copilot; a config it cannot merge
    safely is left as it is, and the config is printed to paste.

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
                    "--setup sets this machine up, for your own agent: invite another "
                    "person's without it; they run `agent sessions setup` on theirs."
                )
            )
        if as_json:
            _refused(ValueError("--setup prints what it did: use it without --json."))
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
                key = row.get("key") or {}
                approved = (
                    f"approved for {key.get('label') or 'a machine'} "
                    f"(key {str(key.get('fingerprint') or '')[:16]})"
                    if row.get("approved")
                    else "no machine approved yet"
                )
                console.print(
                    f"{row.get('uid')}  {row.get('client')}  of {sponsor.get('name') or sponsor.get('uid')}"
                    f"  {approved}  {state}",
                    markup=False,
                    highlight=False,
                )
            return
        if revoke:
            revoked = asyncio.run(invites.revoke(token, address, revoke))
            if as_json:
                print(json.dumps(revoked, indent=1))
                return
            console.print(f"Revoked invite {revoke.upper()}.", markup=False)
            if revoked.get("approved"):
                closed = revoked.get("closed")
                console.print(
                    CLOSED[closed if isinstance(closed, bool) else None],
                    markup=False,
                    highlight=False,
                )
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
    undo = f"Revoke: agent sessions invite {address.upper()} --revoke {kept.get('uid')}"
    if set_up:
        from agent_teams.mentions.client_setup import SetupRefused

        try:
            # The invite just made is the person's own say: nothing more is asked.
            approve_here(address, client, token, sure=True)
            console.print("This machine's key is approved for it.", markup=False)
        except invites.InvitesRefused as refused:
            _refused(refused)
            return
        try:
            console.print(write_setup(client, address), markup=False, highlight=False)
            console.print(undo, markup=False, highlight=False)
            return
        except SetupRefused as refused:
            # The invite stands and the key is approved: printed to paste instead.
            errors.print(
                f"✗ {refused} Paste it yourself:", markup=False, highlight=False
            )
    console.print()
    for title, text in invites.client_configs(address, client, agent_program()).items():
        console.print(f"{title}:", style="bold", markup=False)
        console.print(text, markup=False, highlight=False)
        console.print()
    if not set_up:
        console.print(
            "On the machine the agent runs on, its sponsor approves that machine once, "
            f"signed in: agent sessions setup {address.upper()} --client {client}",
            markup=False,
            highlight=False,
        )
    console.print(undo, markup=False, highlight=False)


def setup(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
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
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Approve this machine's key without being asked."
    ),
    config: bool = typer.Option(
        True,
        "--config/--no-config",
        help="Write the agent's config; --no-config approves this machine's key only.",
    ),
) -> None:
    """Set this machine up for your own agent in a session: its key approved, its config written.

    For a session your agent was invited into (the session's Share on the
    web, in the desktop app, or `agent sessions invite`), or one you may
    share yourself. Signed in as yourself, you approve the key made on this
    machine for that session: it is shown what will read the session, and
    asked. The private key stays in a file only you read, and is never sent.
    Then Claude Code is set through `claude mcp`, Codex in
    ~/.codex/config.toml, Copilot in the folder's .vscode/mcp.json: only the
    session's entry changes, it holds the session's address and nothing
    secret, and a config that cannot be merged safely is refused and left
    as it is.
    """
    from agent_teams.mentions.client_setup import SETUP_CLIENTS, SetupRefused
    from agent_teams.mentions.invites import InvitesRefused

    from agent_runtimes.commands.sessions import _quiet, _token

    _quiet()
    if client not in SETUP_CLIENTS:
        _refused(
            ValueError(
                f"`agent sessions setup` sets up {', '.join(SETUP_CLIENTS)}, not {client}."
            )
        )
    try:
        approved = approve_here(address, client, _token(), sure=yes)
    except InvitesRefused as refused:
        _refused(refused)
        return
    console.print(
        f"This machine's key is approved for session {address.upper()}, until "
        f"{(approved.get('invite') or {}).get('expires')}.",
        markup=False,
        highlight=False,
    )
    if not config:
        return
    try:
        console.print(write_setup(client, address, cwd), markup=False, highlight=False)
    except SetupRefused as refused:
        _refused(refused)


def attach(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    client: str = typer.Option(
        "",
        "--client",
        "-c",
        help="The agent that attaches: claude-code, codex, copilot or other. With --drive, the one driven.",
    ),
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
    sandbox: str = typer.Option(
        "read-only",
        "--sandbox",
        help=(
            "With --drive, the agent's sandbox: read-only or workspace-write "
            "(Claude Code: its default permission mode, or acceptEdits)."
        ),
    ),
    wait_approval: bool = typer.Option(
        False,
        "--wait",
        help="When this machine is not approved yet, print the approval code and wait for it.",
    ),
) -> None:
    """The MCP server your own agent starts to join a session (stdio).

    Joins with the key made on this machine: ai-agents signs it a
    five-minute token bound to that key, renewed while this runs, and
    nobody's sign-in is read. Then serves the session's tools: session_read,
    session_post, session_wait, session_info. Mentions of the agent are
    pushed to Claude Code as channel events when it loaded this server as a
    channel; any client gets them from session_wait, and hooks from
    `agent sessions wait`. Only MCP is written on standard output.

    A machine not approved yet asks to join. On a terminal you are shown
    what will read the session and approve it there, signed in. Started by
    an agent, it says the approval code on standard error and stops: approve
    it with `agent attached approve <code>`, then start it again; --wait
    waits for that approval instead.

    --drive codex serves no MCP: for each mention it runs `codex exec` in
    --cwd (read-only unless --sandbox workspace-write), one at a time,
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

    from agent_runtimes.commands.sessions import SessionsRefused, _quiet

    _quiet()
    where = (cwd or Path.cwd()).resolve()
    if drive:
        if drive not in driving.DRIVERS:
            _refused(
                ValueError(f"--drive runs {', '.join(driving.DRIVERS)}, not {drive}.")
            )
        if client and client != drive:
            _refused(
                ValueError(f"--drive {drive} attaches {drive}, not --client {client}.")
            )
        if sandbox not in driving.SANDBOXES:
            _refused(
                ValueError(
                    f"--sandbox is {' or '.join(driving.SANDBOXES)}, not {sandbox}."
                )
            )
        if not shutil.which(driving.PROGRAMS[drive]):
            _refused(ValueError(driving.not_installed(drive)))
        if not where.is_dir():
            _refused(ValueError(f"{where} is no directory."))
    who = drive or client
    if who not in CLIENTS:
        _refused(
            ValueError(
                f"Say which agent attaches: --client {', '.join(CLIENTS)}"
                + (f", not {who}." if who else ".")
            )
        )
    try:
        key = invites.machine_key(who)
        grant = joined(address, who, wait=wait_approval)
        if server is None:
            # ai-agents says where the runtime is: no lookup, no other place tried.
            base = grant.runtime_url or ""
        else:
            from agent_runtimes.commands.sessions import _token, reached_session
            from agent_runtimes.sessions.places import RuntimePlace

            place, kept = reached_session(
                grant.address, server=server, token=_token(), live=True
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
                f"Session {grant.address} runs on no runtime now: an agent attaches to an "
                "open session. Open it, then start this again."
            )
        )
        return
    errors.print(
        f"Attached as {grant.agent.get('name')} to session {grant.address}, until "
        f"{grant.invite.get('expires')}: it reads the whole session and posts in it.",
        markup=False,
        highlight=False,
    )

    def bridge_of() -> Bridge:
        return Bridge(base, grant, lambda: invites.token(key, grant.address, who), key)

    async def serve() -> None:
        bridge = bridge_of()
        waits = await bridge.serve_waits()
        await serve_stdio(bridge, waits)

    async def driven() -> None:
        bridge = bridge_of()
        held = asyncio.ensure_future(bridge.run())
        try:
            await driving.drive(
                bridge,
                where,
                sandbox=sandbox,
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
        f"{driving.NAMES[drive]} answers each mention in {where} ({sandbox}), "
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
