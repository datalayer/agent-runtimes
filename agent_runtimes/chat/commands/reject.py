# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /reject [id] - Reject a call of this conversation that waits on you."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from reactor.slash import CommandArgSpec

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "reject"
ALIASES: list[str] = []
DESCRIPTION = "Reject a call of this conversation that waits on you"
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
    """Reject the call ``argv`` names: the run, or the asker's next turn, is refused it."""
    await tux.settle_waiting((argv or "").strip(), approve=False)
    return None
