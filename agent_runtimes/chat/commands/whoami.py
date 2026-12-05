# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /whoami - who this terminal acts as on Datalayer, and with which key."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "whoami"
ALIASES: list[str] = []
DESCRIPTION = "Who you are on Datalayer, and where the key comes from"
SHORTCUT = None


def key_words(source: Optional[str]) -> str:
    """Where the key comes from, in words."""
    if source is None:
        return "none: run `datalayer sign in`"
    if source == "sign-in":
        return "your sign-in (`datalayer sign in`)"
    return (
        f"the {source} environment variable (your sign-in's key, if any, is not used)"
    )


def _profile() -> dict[str, Any]:
    from datalayer_core.client.client import DatalayerClient

    profile = DatalayerClient()._get_profile()
    if not isinstance(profile, dict):
        return {}
    user = profile.get("profile")
    return user if isinstance(user, dict) else profile


def profile_lines(user: dict[str, Any]) -> list[str]:
    """The person a profile names: name, handle, email, uid and roles."""
    first = user.get("first_name_t") or user.get("first_name") or ""
    last = user.get("last_name_t") or user.get("last_name") or ""
    lines = []
    if f"{first} {last}".strip():
        lines.append(f"  Name:   {first} {last}".rstrip())
    for label, keys in (
        ("Handle", ("handle_s", "handle")),
        ("Email", ("email_s", "email")),
        ("UID", ("uid",)),
    ):
        value = next((user.get(key) for key in keys if user.get(key)), None)
        if value:
            lines.append(f"  {label + ':':<7} {value}")
    roles = user.get("roles_ss") or user.get("roles") or []
    if roles:
        lines.append(f"  Roles:  {', '.join(roles)}")
    return lines


async def execute(tux: "CliTux") -> Optional[str]:
    """Print who this terminal acts as, and where its key comes from."""
    from agent_runtimes.agent.launch import key_source

    from ..tux import STYLE_MUTED, STYLE_PRIMARY

    source = key_source()
    tux.console.print()
    tux.console.print("● Who am I", style=STYLE_PRIMARY)
    tux.console.print()
    if source is None:
        tux.console.print(
            "  Not signed in to Datalayer: agents run on this machine.",
            style=STYLE_MUTED,
        )
        tux.console.print(f"  Key:    {key_words(source)}", style=STYLE_MUTED)
        tux.console.print()
        return None
    try:
        user = await asyncio.to_thread(_profile)
    except Exception as error:  # noqa: BLE001 - said, not raised
        user = {}
        tux.console.print(
            f"  The profile could not be read: {error}", style=STYLE_MUTED
        )
    lines = profile_lines(user)
    if not lines and user:
        lines = ["  The key was refused: run `datalayer sign in`, or set another key."]
    for line in lines:
        tux.console.print(line, style=STYLE_MUTED)
    tux.console.print(f"  Key:    {key_words(source)}", style=STYLE_MUTED)
    tux.console.print()
    return None
