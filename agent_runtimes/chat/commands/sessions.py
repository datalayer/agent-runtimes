# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /sessions — this agent's sessions on its runtime, and the
verbs on the current one.

``/sessions`` lists them, numbered, local and cloud told apart, the current
one marked; ``/sessions <n|address>`` switches the prompt to one;
``/sessions new`` opens a new one and switches to it; ``/sessions fork``
forks the current one; ``/sessions rename <title>`` renames it;
``/sessions delete`` deletes it for good (its conversation written beside
you first); ``/sessions export [file]`` writes its conversation as JSON.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from reactor.slash import CommandArgSpec

from agent_runtimes.commands.sessions import session_line

from .sessions_shared import (
    NOT_A_SESSION,
    ask,
    current_address,
    current_uid,
    session_of,
)

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "sessions"
ALIASES: list[str] = []
DESCRIPTION = (
    "This agent's sessions, numbered, local and cloud told apart, the current one marked; "
    "`/sessions <n or address>` switches; `new`, `fork`, `rename <title>`, `delete`, `export [file]` act"
)
SHORTCUT = None
GROUP = "Sessions"
ARGS = (
    CommandArgSpec(
        name="what",
        description="A session's number or address to switch to; or new, fork, rename, delete, export",
    ),
)

VERBS = ("new", "fork", "rename", "delete", "export")


def _said(tux: "CliTux", text: str, **style: Any) -> None:
    tux.console.print(text, markup=False, **style)


async def _switch(tux: "CliTux", named: str) -> None:
    """The prompt goes on with another session, as `/resume` does."""
    from . import resume

    was = current_address(tux)
    await resume.execute(tux, named)
    now = current_address(tux)
    if now and now != was:
        _said(
            tux,
            f"This prompt is on session {now} now"
            + (
                f"; {was} is left as it is: `/sessions {was}` comes back to it."
                if was
                else "."
            ),
        )


async def _list(tux: "CliTux") -> None:
    try:
        answer = ask(tux, "GET", "").json()
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]{refused}[/red]")
        return
    sessions: List[Dict[str, Any]] = answer.get("sessions") or []
    if not sessions:
        _said(tux, "No session yet: your first message opens one.")
        return
    from agent_runtimes.agent.paused import MANAGED

    _said(tux, " ".join(MANAGED), style="dim")
    listed = session_of(tux)
    if listed is not None:
        listed.extras["listed_sessions"] = [
            str(s.get("address") or "") for s in sessions
        ]
    now = current_uid(tux)
    for number, session in enumerate(sessions, 1):
        sid = session.get("uid") or session.get("session_uid")
        mark = "❯" if now and sid == now else " "
        _said(tux, f"{mark}{number:>2}  {session_line(session)}")


async def _new(tux: "CliTux") -> None:
    try:
        response = ask(tux, "POST", "", json={})
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]{refused}[/red]")
        return
    opened: Optional[Dict[str, Any]] = None
    for block in response.text.split("\n\n"):
        data = "".join(
            line[len("data:") :].strip()
            for line in block.splitlines()
            if line.startswith("data:")
        )
        if not data:
            continue
        try:
            event = json.loads(data)
        except ValueError:
            continue
        if event.get("type") == "CUSTOM" and event.get("name") == "agent.session":
            opened = dict(event.get("value") or {})
            break
    if opened is None:
        _said(tux, "The runtime opened a session but did not say it.")
        return
    await _switch(tux, str(opened.get("address") or opened.get("uid") or ""))


async def _fork(tux: "CliTux", uid: str) -> None:
    try:
        forked = ask(tux, "POST", f"/{uid}/fork", json={}).json()
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]{refused}[/red]")
        return
    turns = int(forked.get("turns") or 0)
    _said(
        tux,
        f"Forked as {forked.get('address')} ({turns} turn{'s' if turns != 1 else ''}): "
        f"`/sessions {forked.get('address')}` goes on from it here, `agent --resume {forked.get('address')}` in a new prompt.",
    )


async def _rename(tux: "CliTux", uid: str, title: str) -> None:
    try:
        renamed = ask(tux, "PUT", f"/{uid}", json={"title": title}).json()
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]{refused}[/red]")
        return
    _said(
        tux, f"Renamed {renamed.get('address')}: {renamed.get('title') or '(no title)'}"
    )


async def _export(tux: "CliTux", uid: str, file: str = "") -> Optional[Path]:
    try:
        exported = ask(tux, "GET", f"/{uid}/conversation").json()
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]{refused}[/red]")
        return None
    address = str(exported.get("address") or uid)
    path = Path(file or f"{address.replace(':', '-')}.session.json").expanduser()
    path.write_text(json.dumps(exported, indent=1), encoding="utf-8")
    _said(
        tux,
        f"Exported {address}: {len(exported.get('messages') or [])} messages → {path}.",
    )
    return path


async def _delete(tux: "CliTux", uid: str) -> None:
    address = current_address(tux) or uid
    try:
        exported = ask(tux, "DELETE", f"/{uid}").json()
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]{refused}[/red]")
        return
    path = Path(f"{address.replace(':', '-')}.session.json").expanduser()
    path.write_text(json.dumps(exported, indent=1), encoding="utf-8")
    session = session_of(tux)
    if session is not None:
        session.session_uid = None
        session.conversation_id = None
    client = getattr(tux, "_agui_client", None)
    if client is not None:
        client.conversation.clear()
    _said(
        tux,
        f"Deleted {address}: nothing of it stays on the runtime; its conversation is in {path}. "
        "Your next message opens a new session.",
    )


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """List, switch, or act on the current session."""
    words = (argv or "").split()
    if not words:
        await _list(tux)
        return None
    verb, rest = words[0], " ".join(words[1:])
    if verb not in VERBS:
        # `/sessions 2`, `/sessions <address>`: the prompt goes on with that
        # session. The one it was on is left as it is.
        await _switch(tux, argv.strip())
        return None
    if verb == "new":
        await _new(tux)
        return None
    uid = current_uid(tux)
    if not uid:
        _said(tux, NOT_A_SESSION)
        return None
    if verb == "fork":
        await _fork(tux, uid)
    elif verb == "rename":
        if not rest.strip():
            _said(tux, "  /sessions rename <title>")
            return None
        await _rename(tux, uid, rest.strip())
    elif verb == "delete":
        await _delete(tux, uid)
    elif verb == "export":
        await _export(tux, uid, rest.strip())
    return None
