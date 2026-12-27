# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /policy-all - The policy in force, with the denied tools listed too.

``/policy`` counts the tools the policy denies and lists those it allows or
asks about; ``/policy-all`` lists every tool, the denied included. The same
reading and the same drawing (:mod:`.policy`), the same parts and the same
narrowing: ``/policy-all tools <server>``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from . import policy

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "policy-all"
ALIASES: list[str] = []
DESCRIPTION = (
    "The policy in force with every gateway tool, the denied too; "
    "`/policy-all tools <server>` narrows"
)
SHORTCUT = None
GROUP = policy.GROUP
ARGS = policy.ARGS


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Draw the policy in force for this chat's agent, every tool listed."""
    await policy.draw(tux, argv, denied=True)
    return None
