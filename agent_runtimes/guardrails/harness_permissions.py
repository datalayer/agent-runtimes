# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The skills and guards rules for a native agent harness, from an agent's spec.

What the rules make of a harness — a withheld skill's folder refused as a
path and in a command, a guard as Shield rules or as the Policy it extends, a
required guard with no form refusing the harness, a withheld skill's folder
set aside on a managed runtime — is the Shield's
(:mod:`agent_shield.guardrails.harness`), enforced by its proxy. This module
is what the runtime adds: the skills and the guards an agent's spec names,
and the catalogue that says what a guard is called and which Policy it
extends (:mod:`agent_runtimes.specs.guards`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional

from agent_shield.guardrails import harness as shield
from agent_shield.guardrails.harness import HarnessPermissions, KnownGuard
from agent_shield.saas.permissions import EffectivePermissions

__all__ = ["harness_permissions", "known_guard", "rules_for_harness"]


def known_guard(guard_id: str) -> Optional[KnownGuard]:
    """What the catalogue says of a guard: its name, and the Policy it extends when it is not the default."""
    from agent_shield.policy import parse_policy

    from agent_runtimes.specs.guards import get_guard, policy_of

    known = get_guard(guard_id)
    if known is None:
        return None
    policy = None
    if guard_id in shield.GUARD_DOCUMENTS:
        spec = policy_of(known)
        if spec.id != "default":
            policy = parse_policy(spec.policy, spec.id)
    return KnownGuard(name=known.name, policy=policy)


def _skills_of(app: Any) -> List[Any]:
    return list(getattr(app, "skills", None) or [])


def _guards_of(app: Any) -> List[Any]:
    return list(getattr(getattr(app, "checks", None), "guards", None) or [])


def harness_permissions(
    app: Any, permissions: EffectivePermissions, **where: Any
) -> HarnessPermissions:
    """The skills and guards rules of an agent's spec as the documents of a harness's proxy.

    ``where`` is the Shield's: ``workspace``, ``skills_dir``, ``set_aside``, ``home``.
    """
    return shield.harness_permissions(
        permissions,
        skills=_skills_of(app),
        guards=_guards_of(app),
        known=known_guard,
        **where,
    )


def rules_for_harness(
    app: Any,
    permissions: EffectivePermissions,
    *,
    workspace: Path,
    skills_dir: str = "",
    managed: bool = False,
    home: Optional[Path] = None,
) -> HarnessPermissions:
    """The rules of a harness about to start, or to open a session.

    On a managed runtime the withheld skills' folders are set aside first,
    and those allowed again put back; on a person's own machine nothing of
    theirs is moved.

    Raises
    ------
    agent_shield.guardrails.harness.SetAsideRefused
        On a managed runtime, a folder that cannot be set aside or put back.
    """
    return shield.rules_for_harness(
        permissions,
        workspace=workspace,
        skills=_skills_of(app),
        guards=_guards_of(app),
        known=known_guard,
        skills_dir=skills_dir,
        managed=managed,
        home=home,
    )
