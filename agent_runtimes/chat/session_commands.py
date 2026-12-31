# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What `/info`, `/rename` and `/share` do in a chat with an agent on Datalayer.

``/info`` draws this session's information in one panel, read in one request
at ai-agents (``GET …/agents/sessions/{address}/info``): its address and name,
its agent and the account it runs as, its state, when it was opened and last
active and for how long, its turns, the tokens its runs used (input, output,
reasoning) and the credits when said, the runtime it runs on and its image,
and its people — its person, whom it is shared with and at what level, the
agent's collaborators for whoever says its sharing — those connected now lit,
agents included (the runtime's presence, which the chat already reads), and
its attached agents that are away, said so.

``/rename <name>`` renames it, at most 200 characters, on the runtime that
holds it: its person's alone. ``/rename`` alone asks for the name on a line
(an empty answer renames nothing) and ``/rename ""`` takes the name back.
``/sessions rename <name>`` is this same function. The terminal's title says
the new one at once.

``/share`` lists whom it is shared with — each by handle or name, their
role and their permission (read or write); ``/share add <handle> [read|write]``
and ``/share remove <handle>`` change it, for its person and the agent's
owner, within whom the agent's owner made its collaborators and at no more
than the agent gives them: ai-agents decides, and its refusal is said in its
sentence. One read lists it; a change is that read and one write.
"""

from __future__ import annotations

import asyncio
import re
from typing import (
    TYPE_CHECKING,
    Any,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from .tux import CliTux

#: The most characters a session's name has.
NAME_LIMIT = 200

#: The permissions said in a chat, and the sharing levels they are.
PERMISSIONS = {"read": "view", "write": "execute"}
PERMISSION_OF = {level: word for word, level in PERMISSIONS.items()}

#: What somebody is to a session, in words.
STANDING_WORDS = {
    "person": "its person",
    "agent_owner": "the agent's owner",
    "shared": "shared with you",
}

NOT_YOURS_TO_SHARE = "Only the person who opened this session and the agent's owner say whom it is shared with."
NOT_YOURS_TO_RENAME = "Only the person who opened this session renames it."
SHARING_USAGE = (
    "  /share · /share add <handle|uid> [read|write] · /share remove <handle|uid>"
)

#: A uid: a ULID (Crockford base 32, 26 characters). Anything else said to /share is a handle.
ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$", re.IGNORECASE)


class SessionCommandRefused(Exception):
    """Why a command does nothing, in a sentence."""


# --- words ---------------------------------------------------------------------------------


def duration_said(seconds: Optional[float]) -> str:
    """A duration in a few characters: ``45s``, ``12m``, ``2h 05m``, ``3d 4h``; ``—`` unknown."""
    if seconds is None:
        return "—"
    total = max(0, int(seconds))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m"
    return f"{secs}s"


def tokens_said(count: Any) -> str:
    """A count of tokens: ``980``, ``12.3k``, ``4.21M``."""
    try:
        value = int(count or 0)
    except (TypeError, ValueError):
        return "0"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 10_000:
        return f"{value / 1000:.1f}k"
    return f"{value:,}"


def when_said(iso: str) -> str:
    """A moment as ``2026-12-29 10:04 UTC``; ``—`` unknown."""
    if not iso:
        return "—"
    from datetime import datetime, timezone

    try:
        moment = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return str(iso)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def face_said(face: Optional[Mapping[str, Any]], kind: str = "") -> str:
    """Somebody as a chat names them, as ai-agents' answer says them: a person ``Ada Lovelace
    (@ada)`` or ``@ada``; a team or an organization by its name; else their kind and uid.
    """
    if not face:
        return "—"
    kind = kind or str(face.get("kind") or "user")
    name = str(face.get("name") or "").strip()
    handle = str(face.get("handle") or "").strip()
    if kind != "user":
        return name or f"{kind} {handle or face.get('uid') or ''}".strip()
    if name and handle:
        return f"{name} (@{handle})"
    if handle:
        return f"@{handle}"
    if name:
        return name
    uid = str(face.get("uid") or "")
    return uid if kind == "user" else f"{kind} {uid}"


# --- the people of a session ---------------------------------------------------------------


def people_of(
    info: Mapping[str, Any],
    present: Optional[Sequence[Mapping[str, Any]]] = None,
    away: Optional[Sequence[Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Everybody a session names, once each, with their role, permission and whether they are
    connected now: its person, then whom it is shared with, then the agent's other collaborators
    (for whoever says its sharing), then whoever is connected and named nowhere else (an agent
    taking part), then its attached agents that are away (``away``, the presence's second list).
    """
    here = {str(one.get("uid") or "") for one in present or []}
    rows: List[Dict[str, Any]] = []
    seen: set = set()

    def add(
        face: Optional[Mapping[str, Any]], kind: str, role: str, level: str
    ) -> None:
        uid = str((face or {}).get("uid") or "")
        if not uid or (kind, uid) in seen:
            return
        seen.add((kind, uid))
        rows.append(
            {
                "kind": kind,
                "uid": uid,
                "said": face_said(face, kind),
                "handle": str((face or {}).get("handle") or ""),
                "role": role,
                "permission": PERMISSION_OF.get(level, level or "—"),
                "present": uid in here,
            }
        )

    add(info.get("person"), "user", "person", "execute")
    for one in (info.get("sharing") or {}).get("with") or []:
        add(one, str(one.get("kind") or "user"), "shared", str(one.get("level") or ""))
    for one in info.get("collaborators") or []:
        add(one, str(one.get("kind") or "user"), "collaborator", "")
    from agent_runtimes.sessions.presence import who_of

    for one in present or []:
        kind = (
            "agent"
            if str(one.get("kind") or one.get("role") or "") == "agent"
            else "user"
        )
        add(
            {"uid": one.get("uid"), "handle": "", "name": who_of(one)},
            kind,
            "connected",
            "",
        )
    for one in away or []:
        add(
            {"uid": one.get("uid"), "handle": "", "name": who_of(one)},
            "agent",
            "away",
            "",
        )
    return rows


#: A role, in words.
ROLE_WORDS = {
    "person": "Opened it",
    "shared": "Shared with",
    "collaborator": "Collaborator, not shared",
    "connected": "Connected",
    "away": "Away",
}


# --- /info ---------------------------------------------------------------------------------


def info_panel(
    info: Mapping[str, Any],
    present: Optional[Sequence[Mapping[str, Any]]] = None,
    away: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Panel:
    """A session's information, as `/info` draws it."""
    facts = Table.grid(padding=(0, 2))
    facts.add_column(style="dim", no_wrap=True)
    facts.add_column()
    agent = info.get("agent") or {}
    you = info.get("you") or {}
    usage = info.get("usage") or {}
    runtime = info.get("runtime") or {}
    from agent_runtimes.agent.paused import NO_NAME

    name = str(info.get("name") or "").strip()
    facts.add_row("Address", Text(str(info.get("address") or ""), style="bold"))
    facts.add_row("Name", Text(name or NO_NAME, style="" if name else "dim italic"))
    facts.add_row(
        "Agent",
        " · ".join(
            part
            for part in (
                str(
                    agent.get("name")
                    or agent.get("spec_id")
                    or info.get("agent_uid")
                    or ""
                ),
                f"@{agent['slug']}" if agent.get("slug") else "",
                "always on" if agent.get("always_on") else "",
            )
            if part
        ),
    )
    from agent_runtimes.sessions.capability import MODE_WORDS

    mode = MODE_WORDS[str(info["mode"])]
    facts.add_row("Mode", f"{mode['label']} — {mode['description']}")
    facts.add_row("Run as", face_said(info.get("runs_as")))
    facts.add_row(
        "State",
        f"{info.get('state') or '—'} · you: {STANDING_WORDS.get(str(you.get('standing')), '—')}, "
        f"{PERMISSION_OF.get(str(you.get('level') or ''), '—')}",
    )
    facts.add_row("Opened", when_said(str(info.get("opened_at") or "")))
    facts.add_row(
        "Ended" if info.get("ended_at") else "Last active",
        when_said(str(info.get("ended_at") or info.get("last_activity_at") or "")),
    )
    facts.add_row("Duration", duration_said(info.get("duration_seconds")))
    facts.add_row("Turns", str(int(info.get("turns") or 0)))
    if usage:
        facts.add_row(
            "Tokens",
            f"{tokens_said(usage.get('total_tokens'))} — in {tokens_said(usage.get('input_tokens'))}, "
            f"out {tokens_said(usage.get('output_tokens'))}, reasoning {tokens_said(usage.get('reasoning_tokens'))}"
            f" · {int(usage.get('requests') or 0)} requests, {int(usage.get('tool_calls') or 0)} tool calls",
        )
    else:
        facts.add_row("Tokens", Text("not said yet", style="dim"))
    if info.get("credits") is not None:
        facts.add_row("Credits", f"{float(info['credits']):.2f}")
    if runtime:
        facts.add_row(
            "Runtime",
            " · ".join(
                part
                for part in (
                    str(runtime.get("uid") or ""),
                    str(runtime.get("engine") or ""),
                    str(runtime.get("environment") or ""),
                )
                if part
            ),
        )
        if runtime.get("image"):
            facts.add_row("Image", str(runtime["image"]))
    else:
        facts.add_row("Runtime", Text("none holds it", style="dim"))
    people = Table(box=None, show_header=True, header_style="dim", padding=(0, 1))
    people.add_column("")
    people.add_column("Who")
    people.add_column("Role")
    people.add_column("Permission")
    for one in people_of(info, present, away):
        people.add_row(
            Text("●", style="green") if one["present"] else Text("○", style="dim"),
            Text(one["said"], style="bold" if one["present"] else ""),
            ROLE_WORDS.get(one["role"], one["role"]),
            one["permission"],
        )
    sharing = info.get("sharing") or {}
    shared_line = (
        f"Shared by {face_said(sharing.get('shared_by'))}"
        if sharing.get("audience") == "shared"
        else "Shared with nobody: its person and the agent's owner only"
    )
    return Panel(
        Group(facts, Text(""), Text(shared_line, style="dim"), people),
        title="Session",
        title_align="left",
        border_style="rgb(22,160,133)",
        padding=(0, 1),
    )


def _token() -> str:
    from agent_runtimes.commands.policy_view import PolicyRefused

    from .commands.policy import token_of

    try:
        return token_of()
    except PolicyRefused as refused:
        raise SessionCommandRefused(str(refused)) from None


def _address(tux: "CliTux") -> str:
    from agent_runtimes.commands.policy_view import PolicyRefused

    from .commands.policy import where
    from .commands.sessions_shared import NOT_A_SESSION

    try:
        _, address = where(tux)
    except PolicyRefused as refused:
        raise SessionCommandRefused(str(refused)) from None
    if not address:
        raise SessionCommandRefused(NOT_A_SESSION)
    return address


async def read_info(tux: "CliTux") -> Dict[str, Any]:
    """Read this session's information, at ai-agents."""
    from agent_runtimes.agent.cloud_sessions import CloudSessionsRefused, session_info

    address = _address(tux)
    try:
        return await session_info(await asyncio.to_thread(_token), address)
    except CloudSessionsRefused as refused:
        raise SessionCommandRefused(str(refused)) from None


async def info(tux: "CliTux") -> None:
    """Draw this session's information."""
    from .commands.collaborators import roster_now

    try:
        said, (present, away, _) = await asyncio.gather(read_info(tux), roster_now(tux))
    except SessionCommandRefused as refused:
        tux._failed(str(refused))
        return
    tux.console.print()
    tux.console.print(info_panel(said, present, away))
    tux.console.print()


# --- /rename -------------------------------------------------------------------------------


def checked_name(said: str) -> str:
    name = " ".join(str(said or "").split())
    if len(name) > NAME_LIMIT:
        raise SessionCommandRefused(
            f"A session's name is at most {NAME_LIMIT} characters, not {len(name)}."
        )
    return name


#: What takes a session's name back, typed as the name.
NO_NAME_TYPED = ('""', "''")
NOTHING_RENAMED = "Nothing renamed."
RENAME_USAGE = '  /rename <name> · /rename "" takes the name back'


async def ask_name(tux: "CliTux") -> str:
    """The name asked on a line of the terminal; ``""`` for none (an empty line, Ctrl+C, Ctrl+D)."""
    from prompt_toolkit import PromptSession

    try:
        return str(await PromptSession().prompt_async("  Name: "))
    except (KeyboardInterrupt, EOFError):
        return ""


async def rename(tux: "CliTux", argv: str = "") -> None:
    """Rename this session on the runtime that holds it; the terminal's title says it at once.

    One write, nothing listed again. With no name, it is asked on a line in a
    terminal (none answered renames nothing); ``""`` as the name takes it back.
    """
    import sys

    if not str(argv or "").strip():
        if not sys.stdin.isatty():
            tux.console.print(RENAME_USAGE, markup=False, highlight=False)
            return
        argv = (await ask_name(tux)).strip()
        if not argv:
            tux.console.print(NOTHING_RENAMED, markup=False, highlight=False)
            return
    if argv.strip() in NO_NAME_TYPED:
        argv = ""
    from .commands.sessions_shared import (
        NOT_A_SESSION,
        ask,
        current_address,
        current_uid,
    )

    try:
        name = checked_name(argv)
        uid = current_uid(tux)
        if not uid:
            raise SessionCommandRefused(NOT_A_SESSION)
        try:
            renamed = (
                await asyncio.to_thread(ask, tux, "PUT", f"/{uid}", json={"name": name})
            ).json()
        except (RuntimeError, OSError) as refused:
            raise SessionCommandRefused(str(refused)) from None
    except SessionCommandRefused as refused:
        tux._failed(str(refused))
        return
    now = str(renamed.get("name") or "")
    address = str(renamed.get("address") or current_address(tux) or uid)
    from agent_runtimes.agent.paused import NO_NAME

    tux.session_name = now
    tux.console.set_window_title(f"{now or NO_NAME} · agent")
    tux.console.print(
        f"Renamed {address}: {now}" if now else f"{address} has no name now.",
        markup=False,
        highlight=False,
    )


# --- /share ------------------------------------------------------------------------------


def sharing_words(argv: str) -> Tuple[str, str, str]:
    """``(verb, who, permission)`` of what follows `/share`: ``("", "", "")`` lists."""
    words = (argv or "").split()
    if not words:
        return "", "", ""
    verb = words[0].lower()
    if verb == "add" and len(words) in (2, 3):
        permission = words[2].lower() if len(words) == 3 else "write"
        if permission not in PERMISSIONS:
            raise SessionCommandRefused(
                f"A permission is read or write, not {words[2]!r}."
            )
        return verb, words[1], permission
    if verb == "remove" and len(words) == 2:
        return verb, words[1], ""
    raise SessionCommandRefused(SHARING_USAGE.strip())


def principal_named(info: Mapping[str, Any], who: str) -> Dict[str, Any]:
    """Whom ``who`` names among the agent's collaborators and those it is shared with — a ULID by
    uid, anything else by handle (with or without ``@``): nobody else may be named, so nobody else
    is looked up. A person signed in with Google or GitHub may have no handle: their uid names them.
    """
    wanted = who.strip().lstrip("@").lower()
    field = "uid" if ULID.match(wanted) else "handle"
    candidates = list((info.get("sharing") or {}).get("with") or []) + list(
        info.get("collaborators") or []
    )
    for one in candidates:
        if wanted and str(one.get(field) or "").lower() == wanted:
            return dict(one)
    raise SessionCommandRefused(
        f"{who} is no collaborator of this agent: a session is shared within whom its owner "
        "made its collaborators (`agent share`)."
    )


def sharing_with(
    shared: Iterable[Mapping[str, Any]],
    principal: Mapping[str, Any],
    permission: str = "",
) -> Dict[str, Any]:
    """The whole sharing to say: whom it is shared with now, ``principal`` at ``permission`` (one
    level each: named again, they move), or without them when ``permission`` is ``""``.
    """
    kinds = {"user": "userUids", "team": "teamUids", "organization": "organizationUids"}
    access: Dict[str, Dict[str, List[str]]] = {
        level: {kind: [] for kind in kinds.values()} for level in PERMISSIONS.values()
    }
    key = (str(principal.get("kind") or "user"), str(principal.get("uid") or ""))
    held = False
    for one in shared:
        kind, uid = str(one.get("kind") or "user"), str(one.get("uid") or "")
        if (kind, uid) == key:
            held = True
            continue
        access[str(one.get("level") or "view")][kinds[kind]].append(uid)
    if not permission and not held:
        raise SessionCommandRefused(
            f"This session is not shared with {face_said(principal, key[0])}."
        )
    if permission:
        access[PERMISSIONS[permission]][kinds[key[0]]].append(key[1])
    return {"access": access}


def sharing_table(info: Mapping[str, Any]) -> Table:
    """Whom a session is shared with: who, role and permission, its person first."""
    table = Table(box=None, show_header=True, header_style="dim", padding=(0, 2))
    table.add_column("Who")
    table.add_column("Role")
    table.add_column("Permission")
    for one in people_of(info):
        if one["role"] in ("person", "shared"):
            table.add_row(
                one["said"],
                "Opened it"
                if one["role"] == "person"
                else "Collaborator"
                + ("" if one["kind"] == "user" else f" ({one['kind']})"),
                one["permission"],
            )
    return table


async def share(tux: "CliTux", argv: str = "") -> None:
    """List whom this session is shared with, or add or remove one of the agent's collaborators."""
    from agent_runtimes.agent.cloud_sessions import (
        CloudSessionsRefused,
        session_sharing,
    )

    try:
        verb, who, permission = sharing_words(argv)
        said = await read_info(tux)
        if verb:
            if not (said.get("you") or {}).get("may_share"):
                raise SessionCommandRefused(NOT_YOURS_TO_SHARE)
            principal = principal_named(said, who)
            shared = (said.get("sharing") or {}).get("with") or []
            document = sharing_with(
                shared, principal, permission if verb == "add" else ""
            )
            try:
                await session_sharing(
                    await asyncio.to_thread(_token), str(said["address"]), document
                )
            except CloudSessionsRefused as refused:
                raise SessionCommandRefused(str(refused)) from None
            tux.console.print(
                f"Shared with {face_said(principal, str(principal.get('kind') or 'user'))}, to {permission}."
                if verb == "add"
                else f"Shared with {face_said(principal, str(principal.get('kind') or 'user'))} no more.",
                markup=False,
                highlight=False,
            )
            said = await read_info(tux)
    except SessionCommandRefused as refused:
        tux._failed(str(refused))
        return
    tux.console.print()
    tux.console.print(sharing_table(said))
    if (said.get("you") or {}).get("may_share"):
        others = [
            face_said(one, str(one.get("kind") or "user"))
            for one in said.get("collaborators") or []
            if not any(
                str(one.get("uid")) == str(shared.get("uid"))
                for shared in (said.get("sharing") or {}).get("with") or []
            )
        ]
        if others:
            tux.console.print(
                Text(f"May be shared with: {', '.join(others)}.", style="dim")
            )
        tux.console.print(Text(SHARING_USAGE, style="dim"))
    tux.console.print()
