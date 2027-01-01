# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The skills and guards rules for a native agent harness, through the Shield's proxy.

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
- **A withheld skill's folder already in the workspace** (``.claude/skills``,
  ``.agents/skills``, ``.opencode/skills``, the harness's own) or in the
  harness's home (:data:`HOME_SKILL_DIRS`) is read by the harness itself as it
  starts, so its name and description would reach its
  model. On a managed runtime it is set aside (:func:`set_aside_skills`)
  before the harness starts and at each session's start: moved, never
  deleted, out of the workspace into the Shield's home
  (``<AGENT_SHIELD_HOME>/set-aside-skills/<workspace>/``), said in a
  manifest beside it, and put back when the skill is allowed again. A
  repository's tracked files moved so are marked ``skip-worktree``, so that
  a commit of the harness's does not record them removed. On a person's own
  machine nothing of theirs is moved: the limit is said.
- **Fail closed** on a managed runtime whose rules cannot be read, as for
  pydantic-ai: the harness is not made, and a session's start is refused; a
  folder that cannot be set aside refuses them too.

Each harness is made to ask before every step (:func:`enforced_before`), so
the Shield decides it before it runs; what it still does not decide first is
said (:func:`not_enforced`). ``agent permissions show --harness`` says both
for each harness, and what was set aside on this machine.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from agent_shield.aarm.receipts import shield_home
from agent_shield.policy import Policy, Rule
from agent_shield.policy.model import Harnesses
from agent_shield.saas.permissions import EffectivePermissions
from agent_shield.saas.permissions import skill_id as _skill_id

logger = logging.getLogger(__name__)

__all__ = [
    "GUARD_DOCUMENTS",
    "GUARD_RULES",
    "SET_ASIDE_DIR",
    "SKILL_DIRS",
    "HOME_SKILL_DIRS",
    "HarnessPermissions",
    "SetAside",
    "SetAsideRefused",
    "enforced_before",
    "guard_forms",
    "harness_home",
    "harness_permissions",
    "not_enforced",
    "rules_for_harness",
    "set_aside_kept",
    "set_aside_place",
    "set_aside_skills",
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
        "a step a harness runs without asking (pi on your own machine) is refused "
        "only once reported",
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


#: The skills directories the catalogue's harnesses read in their home, outside
#: the workspace (Claude Code's; Codex's, OpenCode's and pi's ``.agents``;
#: OpenCode's own; pi's), written as under ``~``.
HOME_SKILL_DIRS: Tuple[str, ...] = (
    "~/.claude/skills",
    "~/.agents/skills",
    "~/.config/opencode/skills",
    "~/.pi/agent/skills",
)


def harness_home() -> Path:
    """The home a harness reads its own skills from: its process's ``HOME``, this one's."""
    named = os.environ.get("HOME")
    return Path(named) if named else Path.home()


def _skill_places(
    workspace: Path, skills_dir: str, home: Optional[Path]
) -> List[Tuple[str, Path]]:
    """Each skills directory searched, as it is written down and where it is."""
    places = [
        (folder, workspace / folder)
        for folder in dict.fromkeys(
            [*SKILL_DIRS, *([skills_dir] if skills_dir else [])]
        )
    ]
    if home is not None:
        places += [(folder, home / folder[2:]) for folder in HOME_SKILL_DIRS]
    return places


def _where(root: Path, home: Optional[Path], source: str) -> Path:
    """Where a folder set aside was: under the workspace, or under the harness's home (``~/``)."""
    if source.startswith("~/"):
        return (home if home is not None else harness_home()) / source[2:]
    return root / source


def workspace_skills(
    workspace: Path, skills_dir: str = "", home: Optional[Path] = None
) -> List[str]:
    """The skill folders already in the workspace's skills directories, and in the harness's home's when ``home`` is named, by id."""
    found: List[str] = []
    for _, place in _skill_places(workspace, skills_dir, home):
        if not place.is_dir():
            continue
        for item in sorted(place.iterdir()):
            if item.is_dir() and item.name not in found:
                found.append(item.name)
    return found


def _id_of(ref: str) -> str:
    base, _, version = str(ref).rpartition(":")
    return base if base and "." in version else str(ref)


#: Under the Shield's home: where a managed runtime keeps the withheld skills'
#: folders it set aside, one directory per workspace.
SET_ASIDE_DIR = "set-aside-skills"
#: What was set aside from one workspace, beside the folders.
_MANIFEST = "set-aside.json"


class SetAsideRefused(RuntimeError):
    """A withheld skill's folder that cannot be set aside: the harness does not start, nor its session."""


@dataclass(frozen=True)
class SetAside:
    """A withheld skill's folder a managed runtime moved out of the workspace."""

    #: The skill, by id.
    skill: str
    #: Where it was: under the workspace (``.claude/skills/<id>``), or under the
    #: harness's home (``~/.claude/skills/<id>``).
    source: str
    #: Where it is kept now, outside the workspace.
    kept: str
    #: The sentence of the level that withholds it.
    sentence: str = ""
    #: When it was set aside (ISO-8601, UTC).
    at: str = ""

    def to_json(self) -> Dict[str, str]:
        return {
            "skill": self.skill,
            "source": self.source,
            "kept": self.kept,
            "sentence": self.sentence,
            "at": self.at,
        }


def set_aside_place(workspace: Path) -> Path:
    """Where one workspace's withheld skills' folders are kept: under the Shield's home, by the workspace's path."""
    resolved = workspace.resolve()
    key = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:16]
    return shield_home() / SET_ASIDE_DIR / f"{resolved.name or 'root'}-{key}"


def _read_manifest(place: Path) -> List[SetAside]:
    manifest = place / _MANIFEST
    if not manifest.is_file():
        return []
    try:
        rows = json.loads(manifest.read_text(encoding="utf-8")).get("items") or []
        return [SetAside(**row) for row in rows]
    except (ValueError, TypeError, AttributeError) as error:
        raise SetAsideRefused(
            f"The record of the skills set aside ({manifest}) cannot be read ({error}): "
            "what it holds would be lost."
        ) from None


def _write_manifest(place: Path, workspace: Path, items: Sequence[SetAside]) -> None:
    said = json.dumps(
        {
            "workspace": str(workspace.resolve()),
            "items": [item.to_json() for item in items],
        },
        indent=2,
    )
    written = place / (_MANIFEST + ".tmp")
    try:
        place.mkdir(parents=True, exist_ok=True)
        written.write_text(said + "\n", encoding="utf-8")
        os.replace(written, place / _MANIFEST)
    except OSError as error:
        raise SetAsideRefused(
            f"The record of the skills set aside ({place / _MANIFEST}) cannot be "
            f"written ({error}): what it holds would be lost."
        ) from None


def _there(path: Path) -> bool:
    """Whether something is at a path, a link to nothing included."""
    return path.exists() or path.is_symlink()


def _move(root: Path, source: str, at: Path, to: Path, *, hidden: bool) -> None:
    """Move a withheld skill's folder, git told of it; moved back when git cannot be."""
    to.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(at), str(to))
    if source.startswith("~/"):
        return
    try:
        _skip_worktree(root, source, hidden=hidden)
    except SetAsideRefused:
        shutil.move(str(to), str(at))
        raise


def set_aside_kept(workspace: Optional[Path] = None) -> List[Tuple[str, SetAside]]:
    """What this machine holds set aside: of one workspace, or of every one, with its workspace."""
    if workspace is not None:
        places = [set_aside_place(workspace)]
    else:
        root = shield_home() / SET_ASIDE_DIR
        places = (
            sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
        )
    found: List[Tuple[str, SetAside]] = []
    for place in places:
        manifest = place / _MANIFEST
        if manifest.is_file():
            whose = str(
                json.loads(manifest.read_text(encoding="utf-8")).get("workspace") or ""
            )
            found.extend((whose, item) for item in _read_manifest(place))
    return found


def _skip_worktree(workspace: Path, source: str, *, hidden: bool) -> None:
    """A repository's tracked files of a folder moved away: hidden from git, or shown again.

    A commit of the harness's (``git add -A``) would otherwise record the
    organization's withheld skill removed from the repository.
    """
    if not (workspace / ".git").exists():
        return
    git = shutil.which("git")
    if git is None:
        raise SetAsideRefused(
            f"{source} is tracked by the workspace's repository and git is not here to keep "
            "its files out of a commit."
        )
    listed = subprocess.run(  # noqa: S603 - git, with paths of the workspace
        [git, "-C", str(workspace), "ls-files", "-z", "--", source],
        capture_output=True,
        check=False,
    )
    files = [name for name in listed.stdout.decode().split("\0") if name]
    if listed.returncode != 0 or not files:
        return
    flag = "--skip-worktree" if hidden else "--no-skip-worktree"
    marked = subprocess.run(  # noqa: S603
        [git, "-C", str(workspace), "update-index", flag, "--", *files],
        capture_output=True,
        check=False,
    )
    if marked.returncode != 0:
        raise SetAsideRefused(
            f"git could not mark the files of {source} ({marked.stderr.decode().strip()})."
        )


def set_aside_skills(
    workspace: Path,
    withheld: Mapping[str, str],
    skills_dir: str = "",
    home: Optional[Path] = None,
) -> Tuple[List[SetAside], List[str]]:
    """Set aside every withheld skill's folder in the workspace's skills directories, and in the harness's home's (``home``); put back those allowed again.

    Moved, never deleted, to :func:`set_aside_place` (outside the workspace),
    and said in its manifest before it is moved, so that no folder is ever
    moved and unsaid, whatever fails or stops next. A folder allowed again is
    put back where it was, unless something is there now: then it stays set
    aside, and that is said.

    Returns
    -------
    tuple
        What is set aside now, and the sentences of what changed.

    Raises
    ------
    SetAsideRefused
        The place is inside the workspace, or a folder cannot be moved: the
        harness does not start, nor its session (fail closed).
    """
    root = workspace.resolve()
    place = set_aside_place(root)
    inside = place.resolve() == root or root in place.resolve().parents
    items = _read_manifest(place)
    # Said and not there: the move it was said for did not happen, or it was
    # put back and that could not be written.
    held = [item for item in items if _there(Path(item.kept))]
    said: List[str] = []
    for item in list(held):
        if item.skill in withheld:
            continue
        back = _where(root, home, item.source)
        if _there(back):
            said.append(
                f"The skill {item.skill} is allowed again, and {item.source} is there "
                f"again: its folder stays set aside in {item.kept}."
            )
            continue
        try:
            _move(root, item.source, Path(item.kept), back, hidden=False)
        except OSError as error:
            raise SetAsideRefused(
                f"The skill {item.skill}'s folder could not be put back in {item.source} ({error})."
            ) from None
        held.remove(item)
        _write_manifest(place, root, held)
        said.append(
            f"The skill {item.skill} is allowed again: its folder is back in {item.source}."
        )
    for folder, directory in _skill_places(root, skills_dir, home):
        if not directory.is_dir():
            continue
        for found in sorted(directory.iterdir()):
            if found.name not in withheld or not (found.is_dir() or found.is_symlink()):
                continue
            source = f"{folder}/{found.name}"
            if inside:
                raise SetAsideRefused(
                    f"The withheld skill {found.name}'s folder ({source}) would be set "
                    f"aside inside the workspace ({place}): set AGENT_SHIELD_HOME outside it."
                )
            # The home's folders kept apart from the workspace's.
            under = place / (
                "home/" + folder[2:] if folder.startswith("~/") else folder
            )
            kept = under / found.name
            n = 1
            while _there(kept):
                n += 1
                kept = under / f"{found.name}.{n}"
            item = SetAside(
                skill=found.name,
                source=source,
                kept=str(kept),
                sentence=withheld[found.name],
                at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
            _write_manifest(place, root, [*held, item])
            try:
                _move(root, source, found, kept, hidden=True)
            except (OSError, SetAsideRefused) as error:
                # What was moved stays said; what was not is not.
                if not _there(kept):
                    _write_manifest(place, root, held)
                if isinstance(error, SetAsideRefused):
                    raise
                raise SetAsideRefused(
                    f"The withheld skill {found.name}'s folder ({source}) could not be set "
                    f"aside ({error})."
                ) from None
            held.append(item)
            logger.info(
                "Set aside the withheld skill %s: %s -> %s", found.name, source, kept
            )
    if held != items:
        _write_manifest(place, root, held)
    return held, said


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
    #: The withheld skills' folders set aside out of the workspace (a managed runtime).
    set_aside: Tuple[SetAside, ...] = ()

    def documents(self, credentials: str = "account") -> List[Policy]:
        """The documents the proxy enforces before the others of their scope.

        ``credentials`` is what the other documents say of whose key runs a
        harness: the first document of the strictest scope says it, so these
        say the same.
        """
        said = Harnesses(credentials=credentials)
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
    set_aside: Sequence[str] = (),
    home: Optional[Path] = None,
) -> HarnessPermissions:
    """The skills and guards rules as the documents of a harness's proxy (see the module).

    ``set_aside`` names the skills whose folders were set aside out of the
    workspace: checked as if still there, so that one still withheld stays
    so and one allowed again is put back. ``home`` names the harness's home,
    whose skills directories are searched too.
    """
    from agent_runtimes.specs.guards import get_guard, policy_of

    named_skills = [str(ref) for ref in getattr(app, "skills", None) or []]
    present = (
        workspace_skills(workspace, skills_dir, home) if workspace is not None else []
    )
    present = [*present, *(skill for skill in set_aside if skill not in present)]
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

    The skills directories of the workspace and of the harness's home
    (``home``, its ``HOME`` unsaid) are searched. On a managed runtime the
    withheld skills' folders in them are set aside first
    (:func:`set_aside_skills`), and those allowed again put back; elsewhere —
    a person's own machine — nothing of theirs is moved.

    Raises
    ------
    SetAsideRefused
        On a managed runtime, a folder that cannot be set aside or put back.
    """
    home = home if home is not None else harness_home()
    if not managed:
        return harness_permissions(
            app, permissions, workspace=workspace, skills_dir=skills_dir, home=home
        )
    kept = [item.skill for item in _read_manifest(set_aside_place(workspace))]
    held = harness_permissions(
        app,
        permissions,
        workspace=workspace,
        skills_dir=skills_dir,
        set_aside=kept,
        home=home,
    )
    if held.refused:
        return held
    items, changed = set_aside_skills(workspace, held.withheld, skills_dir, home)
    lines = [
        f"The skill {item.skill}'s folder ({item.source}) is set aside out of the "
        f"{'harness home' if item.source.startswith('~/') else 'workspace'} while it "
        "is withheld."
        for item in items
    ]
    return replace(held, set_aside=tuple(items), said=(*held.said, *changed, *lines))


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


#: How each harness is made to ask before every step, so that the Shield decides
#: it before it runs (:mod:`agent_runtimes.adapters.harness_inference`).
_ASKED_BEFORE: Dict[str, str] = {
    "claude-code": (
        "{name} asks before every command, read and edit, its read-only commands "
        "({families}) included: each session is given an ask rule for each tool that "
        "acts and the modes that stop asking are off, here and on a Datalayer runtime; "
        "the Shield decides each step before it runs."
    ),
    "codex": (
        "{name} holds every command for the Shield before it runs, the ones its sandbox "
        "would run unasked included: a PreToolUse hook asks the runtime, and a hook "
        "that gets no answer refuses the command. Its writes are asked as before."
    ),
    "opencode": (
        "{name} asks before every tool: its configuration sets each tool, and each of "
        "its agents, to ask; the Shield decides each step before it runs."
    ),
    "pi": (
        "On a Datalayer runtime, {name} asks before every tool (an extension in its "
        "configuration directory), and the Shield decides each step before it runs."
    ),
}


def enforced_before(harness: Any) -> List[str]:
    """How one harness is made to ask before each step, in sentences; empty when it is not."""
    said = _ASKED_BEFORE.get(getattr(harness, "id", ""))
    if said is None:
        return []
    auto_run: Sequence[str] = list(
        getattr(getattr(harness, "capabilities", None), "auto_run", None) or []
    )
    families = f"{len(auto_run)} families, cat and ls among them" if auto_run else ""
    return [said.format(name=harness.name, families=families)]


def not_enforced(harness: Any) -> List[str]:
    """What the Shield does not decide before one of the harness's steps, in sentences.

    Read from the harness's spec (its skills directory) and from how it is
    made to ask (:func:`enforced_before`), never guessed.
    """
    name = harness.name
    home = ", ".join(HOME_SKILL_DIRS)
    lines = [
        f"On your own machine, your files are not moved: {name} reads its skills "
        f"directories itself as it starts, in the workspace and in its home ({home}), "
        "so a withheld skill's folder already there is read, and its name and "
        "description can reach its model; reading it, running from it or calling it "
        "by name is refused. On a Datalayer runtime it is set aside first.",
        f"On a Datalayer runtime, a withheld skill's folder that comes back during a "
        f"session (a checkout or a reset that names no skill) is set aside only at the "
        f"next session's start; until then {name} can read it if it reads its skills "
        "directories again.",
    ]
    harness_id = getattr(harness, "id", "")
    if harness_id == "claude-code":
        lines += [
            "On your own machine, a Claude Code mod you installed can approve a call "
            "before it is asked, unless managed settings or a Team or Enterprise login "
            "load Claude Code's guard: that call is decided only once reported.",
            "A call of Claude Code's skill tool is decided when it reports it: on your "
            "own machine, a withheld skill of your home it loads has given its text to "
            "its model by then (on Datalayer that folder is set aside).",
        ]
    elif harness_id == "codex":
        lines += [
            "Codex is refused where its hook cannot be given or trusted: over the "
            "sidecar bridge, or a Codex that does not list the hook at its start.",
            "A tool a lent server serves Codex is decided when Codex asks or reports "
            "it: the hook holds commands.",
            "Input sent to a command already running (unified exec) is not held again, "
            "and the skills of /etc/codex/skills and Codex's bundled ones are not "
            "searched nor set aside.",
        ]
    elif harness_id == "pi":
        lines.append(
            "On your own machine pi has no asking extension (its configuration "
            "directory is yours): a step it runs is decided only once reported, after "
            "it ran, and a call of its skill tool has given the skill's text to its "
            "model by then."
        )
    elif not enforced_before(harness):
        lines.append(
            f"{name} is not made to ask: a step it runs without asking is decided only "
            "once reported, after it ran."
        )
    return lines
