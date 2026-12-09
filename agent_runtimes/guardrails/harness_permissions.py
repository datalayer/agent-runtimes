# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The skills and guards rules for a coding-agent harness, through the Shield's proxy.

An organization, its teams and a person withhold skills and require or turn
off guards (:mod:`agent_runtimes.guardrails.agent_permissions`). A pydantic-ai
agent applies them in its own capabilities; a harness — Claude Code, Codex,
OpenCode — runs its own tools, and what decides its steps is the Shield's
proxy (``ACPAgent``). One mechanism for every harness, then: the rules become
documents of the policy the proxy enforces.

- **A withheld skill** is left out of what the harness is given: no
  ``SKILL.md`` is written for it in its skills directory, nor named in its
  instructions file. A ``deny`` rule of the ``organization`` scope names its
  folder in any skills directory (``…/skills/<id>/…``, in a path or a
  command): reading it, running from it or writing it is refused with the
  sentence of the level that withholds it, and the mediator writes the
  receipt. A call of a harness's skill tool naming it (``{"skill": <id>}``) is
  decided as the reading of its folder. The skills the agent names are
  checked, and so are the skill folders already in the workspace (a lent
  repository's, the person's own), read as the harness is made, and every
  skill a level denies by name.
- **A guard** the rules require — whatever the agent's spec names — or one
  the spec names and no level turns off becomes Shield rules where the guard
  has a form the Shield can enforce on a harness's steps
  (:data:`GUARD_RULES`, :data:`GUARD_DOCUMENTS`): the required ones in the
  ``organization`` document, the spec's own in a ``team`` one, each before
  the other documents of its scope, so a deny decides first. A required
  guard with no such form refuses the harness (fail closed); one the spec
  names without it is said, never passed in silence.
- **Fail closed** on a managed runtime whose rules cannot be read, as for
  pydantic-ai: the harness is not made, and a session's start is refused.

What the Shield sees is what the harness asks or reports: a step a harness
runs without asking (:func:`not_enforced`) is decided only once reported, after
it ran. ``agent permissions show --harness`` says it for each harness.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from agent_shield.policy import Policy, Rule
from agent_shield.policy.model import Harnesses

from agent_runtimes.guardrails.agent_permissions import (
    EffectivePermissions,
    _skill_id,
)

__all__ = [
    "GUARD_DOCUMENTS",
    "GUARD_RULES",
    "SKILL_DIRS",
    "HarnessPermissions",
    "guard_forms",
    "harness_permissions",
    "not_enforced",
    "skill_named",
    "skill_rules",
    "workspace_skills",
]

#: The skills directories the catalogue's harnesses read in their workspace
#: (OpenCode reads all three), searched for the skills already there.
SKILL_DIRS: Tuple[str, ...] = (".claude/skills", ".agents/skills", ".opencode/skills")

#: What a credential is as a path a harness reads or writes.
_CREDENTIAL_PATHS = [
    ".env",
    "*/.env",
    ".env.*",
    "*/.env.*",
    "*.pem",
    "*id_rsa*",
    "*id_ed25519*",
    ".ssh/*",
    "*/.ssh/*",
    ".aws/*",
    "*/.aws/*",
    ".netrc",
    "*/.netrc",
    ".datalayer/*",
    "*/.datalayer/*",
    "*datalayerrc*",
]
#: What a credential is in a command line, as the platform's default names it.
_CREDENTIAL_COMMAND = (
    r"(?i)(api[_-]?key|secret|token|password|passwd|credential|\.env\b|id_(rsa|ed25519)"
    r"|\.ssh/|\.aws/|\.netrc|\.datalayer/|datalayerrc)"
)


def _sensitive_data_rules(reason: str) -> List[Rule]:
    return [
        Rule(
            name="sensitive-data-guard: a command naming a credential",
            decision="deny",
            classes=["execute"],
            commands=[_CREDENTIAL_COMMAND],
            reason=reason,
        ),
        Rule(
            name="sensitive-data-guard: a credential's file",
            decision="deny",
            paths=list(_CREDENTIAL_PATHS),
            reason=reason,
        ),
    ]


def _tool_use_policy_rules(reason: str) -> List[Rule]:
    return [
        Rule(
            name="tool-use-policy-guard: a step of no known kind",
            decision="deny",
            kinds=["other"],
            reason=reason,
        )
    ]


#: The guards a harness's steps can be held to by Shield rules, and how.
GUARD_RULES: Dict[str, Callable[[str], List[Rule]]] = {
    "sensitive-data-guard": _sensitive_data_rules,
    "tool-use-policy-guard": _tool_use_policy_rules,
}

#: The guards that are the Policy they extend: on a harness, that Policy in
#: force (the platform's default is under every harness already).
GUARD_DOCUMENTS = ("permission-guard", "data-source-authorization-guard")

#: What each enforceable guard holds a harness to, and what it cannot see.
GUARD_FORMS: Dict[str, Tuple[str, str]] = {
    "sensitive-data-guard": (
        "a command naming a credential, and a credential's file (.env, keys, .ssh, "
        ".aws, .netrc, .datalayer), are refused",
        "the content of a file it writes or edits, a lent tool's other arguments "
        "and its answers are not read",
    ),
    "tool-use-policy-guard": (
        "a step the harness reports with no known kind (ACP's other) is refused",
        "a step it runs without asking is refused only once reported",
    ),
    "permission-guard": (
        "every step is decided by its Policy (the platform's default) for who "
        "launched it, with the authorizer",
        "",
    ),
    "data-source-authorization-guard": (
        "only the servers its Policy lends reach the harness (mcp.allow), and "
        "reading is decided by its Policy",
        "",
    ),
}


def guard_forms() -> Dict[str, Tuple[str, str]]:
    """Each guard a harness can be held to: what it holds, and what it does not see."""
    return dict(GUARD_FORMS)


def _skill_path_globs(skill_id: str) -> List[str]:
    return [
        f"skills/{skill_id}",
        f"skills/{skill_id}/*",
        f"*/skills/{skill_id}",
        f"*/skills/{skill_id}/*",
    ]


def _skill_command(skill_id: str) -> str:
    return r"(?:^|[\s'\"=/])skills/" + re.escape(skill_id) + r"(?:[/\s'\"]|$)"


def skill_rules(skill_id: str, sentence: str) -> List[Rule]:
    """The ``deny`` rules of one withheld skill: its folder in any skills directory, as a path or in a command."""
    return [
        Rule(
            name=f"skill {skill_id} withheld",
            decision="deny",
            paths=_skill_path_globs(skill_id),
            reason=sentence,
        ),
        Rule(
            name=f"skill {skill_id} withheld: a command naming it",
            decision="deny",
            commands=[_skill_command(skill_id)],
            reason=sentence,
        ),
    ]


def workspace_skills(workspace: Path, skills_dir: str = "") -> List[str]:
    """The skill folders already in the workspace's skills directories, by id."""
    found: List[str] = []
    for folder in dict.fromkeys([*SKILL_DIRS, *([skills_dir] if skills_dir else [])]):
        place = workspace / folder
        if not place.is_dir():
            continue
        for item in sorted(place.iterdir()):
            if item.is_dir() and item.name not in found:
                found.append(item.name)
    return found


def _id_of(ref: str) -> str:
    base, _, version = str(ref).rpartition(":")
    return base if base and "." in version else str(ref)


@dataclass(frozen=True)
class HarnessPermissions:
    """What the skills and guards rules make of one harness agent."""

    #: The skills withheld, by id, each with the sentence of its level.
    withheld: Mapping[str, str] = field(default_factory=dict)
    #: The rules of the organization's, teams' and person's levels: the withheld
    #: skills' and the required guards'.
    required_rules: Tuple[Rule, ...] = ()
    #: The rules of the guards the agent's spec names.
    spec_rules: Tuple[Rule, ...] = ()
    #: The Policies guards extend, in force beside the others.
    guard_documents: Tuple[Policy, ...] = ()
    #: The guards held, by id, with who asked for them.
    guards: Mapping[str, str] = field(default_factory=dict)
    #: Required guards a harness cannot be held to: the harness is refused with them.
    refused: Tuple[str, ...] = ()
    #: What the levels changed and what is not enforced, in sentences, said
    #: at each session's start.
    said: Tuple[str, ...] = ()

    def documents(self, credentials: str = "account") -> List[Policy]:
        """The documents the proxy enforces before the others of their scope.

        ``credentials`` is what the other documents say of whose key runs a
        harness: the first document of the strictest scope says it, so these
        say the same.
        """
        said = Harnesses(credentials=credentials)  # type: ignore[arg-type]
        documents: List[Policy] = []
        if self.required_rules:
            documents.append(
                Policy(
                    scope="organization",
                    rules=list(self.required_rules),
                    harnesses=said,
                )
            )
        if self.spec_rules:
            documents.append(
                Policy(scope="team", rules=list(self.spec_rules), harnesses=said)
            )
        documents.extend(self.guard_documents)
        return documents


def harness_permissions(
    app: Any,
    permissions: EffectivePermissions,
    *,
    workspace: Optional[Path] = None,
    skills_dir: str = "",
) -> HarnessPermissions:
    """The skills and guards rules as the documents of a harness's proxy (see the module)."""
    from agent_runtimes.specs.guards import get_guard, policy_of

    named_skills = [str(ref) for ref in getattr(app, "skills", None) or []]
    present = workspace_skills(workspace, skills_dir) if workspace is not None else []
    _, withheld = permissions.withhold([*named_skills, *present])
    # Every skill a level denies by name, wherever the harness would find it.
    for skill_id in permissions.denied:
        withheld.setdefault(skill_id, permissions.skill_refusal(skill_id) or "")
    required_rules: List[Rule] = []
    for skill_id, sentence in sorted(withheld.items()):
        required_rules.extend(skill_rules(skill_id, sentence))
    said: List[str] = list(withheld.values())
    spec_rules: List[Rule] = []
    documents: List[Policy] = []
    guards: Dict[str, str] = {}
    refused: List[str] = []
    required = permissions.required
    disabled = permissions.disabled
    checks = getattr(app, "checks", None)
    named = [_id_of(ref) for ref in getattr(checks, "guards", None) or []]
    for guard_id in dict.fromkeys([*sorted(required), *named]):
        levels = " and ".join(required.get(guard_id, []))
        if guard_id in disabled:
            said.append(
                f"The guard {guard_id} is turned off by {' and '.join(disabled[guard_id])}."
            )
            continue
        by = f"required by {levels}" if levels else "named by the agent"
        reason = (
            f"the {guard_id}, {by}" if levels else f"the {guard_id} the agent names"
        )
        known = get_guard(guard_id)
        if guard_id in GUARD_RULES:
            (required_rules if levels else spec_rules).extend(
                GUARD_RULES[guard_id](reason)
            )
            guards[guard_id] = by
        elif guard_id in GUARD_DOCUMENTS and known is not None:
            from agent_shield.policy import parse_policy

            spec = policy_of(known)
            if spec.id != "default":
                documents.append(parse_policy(spec.policy, spec.id))
            guards[guard_id] = by
        elif levels:
            name = known.name if known is not None else f"guard {guard_id}"
            refused.append(
                f"The {name} is required by {levels}, and a harness's steps cannot be "
                "held to it by the Shield: the harness is not run without it."
            )
        else:
            name = known.name if known is not None else f"guard {guard_id}"
            said.append(
                f"The {name} the agent names is not checked on a harness: the Shield "
                "decides its steps, and has no rule for it."
            )
    return HarnessPermissions(
        withheld=dict(withheld),
        required_rules=tuple(required_rules),
        spec_rules=tuple(spec_rules),
        guard_documents=tuple(documents),
        guards=guards,
        refused=tuple(refused),
        said=tuple(said),
    )


#: The keys a harness's skill tool names its skill under.
_SKILL_KEYS = ("skill", "skill_name", "skillName", "skill_id")


def skill_named(action: Any, withheld: Mapping[str, str]) -> Optional[str]:
    """The withheld skill a call names in its arguments (a harness's skill tool), or ``None``."""
    if not withheld:
        return None
    given = getattr(action, "input", None) or {}
    if not isinstance(given, Mapping):
        return None
    for key in _SKILL_KEYS:
        value = given.get(key)
        if isinstance(value, str) and value.strip():
            # `/name args` as a slash command names it too.
            skill = _skill_id(value.strip().lstrip("/").split()[0])
            if skill in withheld:
                return skill
    return None


def not_enforced(harness: Any) -> List[str]:
    """What the Shield does not see of one harness's steps, in sentences, from its spec.

    Read from the harness's spec (``capabilities.auto_run``, its skills
    directory), never guessed per harness.
    """
    lines = [
        f"{harness.name} reads its skills directories itself as it starts, without "
        "asking: a withheld skill's folder already in the workspace (a lent "
        "repository's, the person's own) is not removed, and its name and description "
        "can reach its model; reading it, running from it or calling it by name is "
        "refused.",
        f"A call of {harness.name}'s own skill tool is decided when {harness.name} asks "
        "or reports it: one it runs before reporting has given the skill's text to its "
        "model by then.",
    ]
    auto_run: Sequence[str] = list(
        getattr(getattr(harness, "capabilities", None), "auto_run", None) or []
    )
    if auto_run:
        lines.append(
            f"{harness.name} runs the commands of its read-only allowlist without asking "
            f"({len(auto_run)} families, cat and ls among them): such a command that "
            "reads a withheld skill's folder, or a credential's file, is refused only once "
            "reported, after it ran; the turn ends there."
        )
    else:
        lines.append(
            f"{harness.name} asks before every command, as its spec says: each is "
            "decided before it runs."
        )
    lines.append(
        "Skills of the harness's own home (outside the workspace) are not searched: "
        "one a level denies is refused by its name, but one only outside an allow "
        "list is refused only when the agent names it."
    )
    return lines
