# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /approve [id] - Approve a call of this conversation that waits on you."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from reactor.slash import CommandArgSpec

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "approve"
ALIASES: list[str] = []
DESCRIPTION = "Approve a call of this conversation that waits on you"
SHORTCUT = None
GROUP = "Approvals"
ARGS = (
    CommandArgSpec(
        name="id",
        description="The call's id or its start (as /approvals lists it); none when one call waits",
    ),
)


def OFFERED(tux: "CliTux") -> bool:
    """Listed for an agent on Datalayer: a local run asks as it reaches the call."""
    return bool(getattr(tux, "cloud_runtime", None))


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Approve the call ``argv`` names: ai-agents tells the run, or the gateway makes it at the asker's next turn."""
    await tux.settle_waiting((argv or "").strip(), approve=True)
    return None
