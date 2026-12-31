# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent attached``: your own agents (Claude Code, Codex, Copilot), attached to sessions by invite.

Each is an Agent of yours, one per client (*Ann's Claude Code*), made the
first time a machine of yours is approved for that client and reused in
every session after (`agent sessions invite`, `agent sessions attach`):

- ``agent attached ls``: them;
- ``agent attached set <client> [--name] [--emoji]``: make one ahead, or rename it;
- ``agent attached approve <code>``: approve the machine that asked to join
  a session with that code, as its sponsor;
- ``agent attached rm <uid>``: remove one, and every invite it joined with;
- ``agent attached key add <agent uid> --jwk <file> [--label]``, ``key show
  <agent uid>``, ``key rm <agent uid>``: the key of one of them hosted outside
  the platform, which signs it in to the Datalayer MCP server
  (``/api/ai-agents/v1/machines/hosted/{agent_uid}/key``). Only the public
  half is read and sent, and a thumbprint is all that is kept and shown.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import typer
from agent_teams.mentions.contract import CLIENTS
from rich.console import Console

__all__ = ["app"]

app = typer.Typer(
    name="attached",
    help="Your own agents (Claude Code, Codex, Copilot), attached to sessions by invite.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)

console = Console(soft_wrap=True)
errors = Console(stderr=True, soft_wrap=True)


def _run(call: Any) -> Any:
    from agent_teams.mentions.invites import InvitesRefused

    from agent_runtimes.commands.sessions import _token

    try:
        return asyncio.run(call(_token()))
    except InvitesRefused as refused:
        errors.print(f"✗ {refused}", markup=False, highlight=False)
        raise typer.Exit(1)


@app.command(name="ls")
def ls(
    as_json: bool = typer.Option(False, "--json", help="Print them as JSON."),
) -> None:
    """Your attached agents: one per client (Claude Code, Codex, Copilot), reused in sessions."""
    from agent_teams.mentions import invites

    rows = _run(invites.attached_agents)
    if as_json:
        print(json.dumps(rows, indent=1))
        return
    if not rows:
        console.print(
            "No attached agent yet: `agent sessions invite <address>` invites one.",
            markup=False,
        )
    for row in rows or []:
        console.print(
            f"{row.get('emoji') or ''} {row.get('name')}  {row.get('client')}  {row.get('uid')}".strip(),
            markup=False,
            highlight=False,
        )


@app.command(name="set")
def set_(
    client: str = typer.Argument(..., help=f"The client: {', '.join(CLIENTS)}."),
    name: str = typer.Option("", "--name", help="Its name, as sessions show it."),
    emoji: str = typer.Option("", "--emoji", help="Its emoji."),
) -> None:
    """Make your attached agent of a client ahead of an invite, or rename it."""
    from agent_teams.mentions import invites

    kept = _run(
        lambda token: invites.set_attached(token, client, name=name, emoji=emoji)
    )
    console.print(
        f"{kept.get('emoji') or ''} {kept.get('name')} ({kept.get('uid')})".strip(),
        markup=False,
        highlight=False,
    )


@app.command(name="approve")
def approve(
    code: str = typer.Argument(
        ..., help="The approval code the agent's machine printed, ABCD-EFGH."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Approve without being asked."),
) -> None:
    """Approve a machine that asked to join a session with your agent, as its sponsor.

    `agent sessions attach` prints the code when its machine's key is not
    approved for the session yet. You are shown which agent, on which
    machine and with which key, will read which session, and asked. Approved,
    that key gets five-minute tokens for that one session until its invite
    ends or is revoked (`agent sessions invite <address> --revoke <uid>`).
    The code names the request and grants nothing by itself: it is approved
    with your own sign-in only, for an agent of yours.
    """
    from agent_teams.mentions import invites

    from agent_runtimes.commands.session_attach import approval_asked, on_terminal

    asked = _run(lambda token: invites.asked(token, code))
    errors.print(approval_asked(asked), markup=False, highlight=False)
    if not yes:
        if not on_terminal():
            errors.print(
                "✗ Approving a machine asks you on a terminal: run this in one, or add --yes.",
                markup=False,
            )
            raise typer.Exit(1)
        if not typer.confirm("Approve?", default=False, err=True):
            errors.print("Not approved: nothing was changed.", markup=False)
            raise typer.Exit(1)
    approved = _run(lambda token: invites.approve(token, code))
    kept = approved.get("invite") or {}
    console.print(
        f"Approved for session {asked.get('session')}, until {kept.get('expires')}. "
        f"Revoke: agent sessions invite {asked.get('session')} --revoke {kept.get('uid')}",
        markup=False,
        highlight=False,
    )


@app.command(name="rm")
def rm(uid: str = typer.Argument(..., help="The attached agent's uid.")) -> None:
    """Remove an attached agent: every invite it joined with ends with it."""
    from agent_teams.mentions import invites

    _run(lambda token: invites.remove_attached(token, uid))
    console.print(f"Removed attached agent {uid.upper()}.", markup=False)


# --- the key of an agent hosted outside the platform -------------------------------------

key_app = typer.Typer(
    name="key",
    help="The key of an agent of yours hosted outside the platform.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)
app.add_typer(key_app, name="key")

#: ai-agents' routes of a hosted agent's key, under its address.
HOSTED_KEY_PATH = "/api/ai-agents/v1/machines/hosted/{agent_uid}/key"

#: What a private JSON Web Key holds and a public one never does.
PRIVATE_MEMBERS = frozenset({"d", "p", "q", "dp", "dq", "qi", "oth", "k"})

#: What stands in for the HTTP transport (a test).
_TRANSPORT: Any = None


class KeyRefused(Exception):
    """A hosted agent's key was not read, kept or forgotten, in one sentence."""


def public_jwk(path: Path) -> Dict[str, Any]:
    """
    Read the public half of a key from a JSON Web Key file.

    Parameters
    ----------
    path : Path
        The file: a JSON Web Key, as the agent's machine wrote it.

    Returns
    -------
    dict
        The key, as it is sent.

    Raises
    ------
    KeyRefused
        The file is not read, is no JSON object, or holds a private key:
        a private key never leaves the machine that made it.
    """
    try:
        read = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise KeyRefused(f"{path} was not read: {error.strerror or error}.") from None
    except ValueError:
        raise KeyRefused(f"{path} is no JSON Web Key: it is not JSON.") from None
    if not isinstance(read, dict) or not read.get("kty"):
        raise KeyRefused(f"{path} is no JSON Web Key: it names no key type (kty).")
    if PRIVATE_MEMBERS & set(read):
        raise KeyRefused(
            f"{path} holds a private key: register the public half only, "
            "the private half stays on the machine that made it."
        )
    return dict(read)


async def hosted_key(
    token: str,
    method: str,
    agent_uid: str,
    body: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Ask ai-agents for the key of a hosted agent, as its owner: one request.

    Parameters
    ----------
    token : str
        The owner's token.
    method : str
        ``PUT`` to register, ``GET`` to read, ``DELETE`` to forget.
    agent_uid : str
        The attached agent the key is of.
    body : Mapping, optional
        What ``PUT`` sends: ``{jwk, label}``.

    Returns
    -------
    dict
        What ai-agents answered.

    Raises
    ------
    KeyRefused
        No sign-in, no ai-agents, or ai-agents' own sentence.
    """
    import httpx
    from agent_teams.mentions.service import ai_agents_url

    if not token:
        raise KeyRefused(
            "A key is registered with your own sign-in: `datalayer sign in`."
        )
    address = ai_agents_url()
    if not address:
        raise KeyRefused(
            "No ai-agents service is configured (DATALAYER_AI_AGENTS_URL)."
        )
    url = address + HOSTED_KEY_PATH.format(agent_uid=agent_uid.strip().upper())
    try:
        async with httpx.AsyncClient(timeout=20.0, transport=_TRANSPORT) as client:
            response = await client.request(
                method,
                url,
                headers={"Authorization": f"Bearer {token}"},
                json=dict(body) if body is not None else None,
            )
    except httpx.HTTPError as error:
        raise KeyRefused(f"ai-agents did not answer: {error}") from None
    try:
        answered = response.json()
    except ValueError:
        answered = None
    if response.status_code >= 300:
        detail = answered.get("detail") if isinstance(answered, dict) else None
        raise KeyRefused(
            str(detail or f"ai-agents answered {response.status_code}.")[:300]
        )
    return dict(answered) if isinstance(answered, dict) else {}


def _keyed(
    method: str, agent_uid: str, body: Optional[Mapping[str, Any]] = None
) -> Any:
    from agent_runtimes.commands.sessions import _token

    try:
        return asyncio.run(hosted_key(_token(), method, agent_uid, body))
    except KeyRefused as refused:
        errors.print(f"✗ {refused}", markup=False, highlight=False)
        raise typer.Exit(1)


def _key_line(kept: Mapping[str, Any]) -> str:
    key = kept.get("key") or {}
    label = str(key.get("label") or "")
    return f"{key.get('fingerprint') or ''}" + (f"  {label}" if label else "")


@key_app.command(name="add")
def key_add(
    agent_uid: str = typer.Argument(..., help="The attached agent's uid."),
    jwk: Path = typer.Option(
        ..., "--jwk", help="The file holding the key's public half, a JSON Web Key."
    ),
    label: str = typer.Option("", "--label", help="What you call its machine."),
    as_json: bool = typer.Option(False, "--json", help="Print the answer as JSON."),
) -> None:
    """Register the public key an agent hosted outside the platform signs in with.

    The agent makes an Ed25519 key and keeps its private half; you register
    the public half here, with your own sign-in, for an attached agent of
    yours (`agent attached ls`). The key signs the agent in to the Datalayer
    MCP server with five-minute tokens bound to it, and lets it in no
    session: an invite does (`agent sessions invite`). One key an agent:
    another is refused until the first is removed (`agent attached key rm`).
    A file that holds a private key is refused, and nothing is sent.
    """
    try:
        public = public_jwk(jwk)
    except KeyRefused as refused:
        errors.print(f"✗ {refused}", markup=False, highlight=False)
        raise typer.Exit(1)
    kept = _keyed("PUT", agent_uid, {"jwk": public, "label": label})
    if as_json:
        print(json.dumps(kept, indent=1))
        return
    console.print(
        f"Registered key {_key_line(kept)} for agent {agent_uid.upper()}. "
        f"It signs in as {kept.get('client_id') or 'hosted:' + agent_uid.upper()}.",
        markup=False,
        highlight=False,
    )


@key_app.command(name="show")
def key_show(
    agent_uid: str = typer.Argument(..., help="The attached agent's uid."),
    as_json: bool = typer.Option(False, "--json", help="Print it as JSON."),
) -> None:
    """Show the thumbprint and label of the key registered for a hosted agent."""
    kept = _keyed("GET", agent_uid)
    if as_json:
        print(json.dumps(kept, indent=1))
        return
    console.print(_key_line(kept), markup=False, highlight=False)


@key_app.command(name="rm")
def key_rm(
    agent_uid: str = typer.Argument(..., help="The attached agent's uid."),
) -> None:
    """Forget the key of a hosted agent: it signs in no more and leaves its sessions."""
    gone = _keyed("DELETE", agent_uid)
    closed = [str(address) for address in gone.get("closed") or []]
    console.print(
        f"Removed the key of agent {agent_uid.upper()}."
        + (f" It left: {', '.join(closed)}." if closed else ""),
        markup=False,
        highlight=False,
    )
