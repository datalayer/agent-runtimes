# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Which skills an agent may load and which guards must run, as its organization, teams and person say.

IAM stores two rules in each policy layer (organization, team, personal,
and an agent's own):

- ``skills``: ``{"deny": [ids], "allow": [ids] | null}``; ``deny`` withholds
  skills, ``allow``, when a list, is the only set admitted at that level;
- ``guards``: ``{"required": [ids], "disabled": [ids]}``; a required guard
  runs on every agent under that level whatever its spec says, a disabled
  one is turned off.

Every level only narrows, and the effective result (:class:`EffectivePermissions`) is:
denied = every level's ``deny`` and anything outside any level's ``allow``
list; required = the union of ``required``; disabled = the union of
``disabled`` minus anything required at any level.

Read from IAM for the account the runtime runs under
(``GET /api/iam/v1/mcp-policies/agent-permissions/accounts/{account_uid}``),
or, on a runtime launched for an Agent (``DATALAYER_AGENT_UID``), for that
agent (``GET /api/iam/v1/mcp-policies/agent-permissions/agents/{agent_uid}``:
the layers of the one entity it runs as, then its own, the innermost, which
only narrows; a refusal there is never a reason to read the account's),
with the runtime's credential, at each agent's creation and again at each
session's start, so a running (always-on) agent takes a changed rule at its
next session. **Fail closed**, as
the Shield's documents are read (:mod:`agent_runtimes.guardrails.managed_policies`):
on a managed runtime (a credential and ``DATALAYER_IAM_URL``), documents that
cannot be read are :class:`PermissionsUnavailable`: the agent is not made,
and a session's start is refused with the sentence.
With no IAM (a laptop, a test), no rule applies.

Applied in three places: the skills an agent is created with
(:func:`withhold_skills`, before its skills toolset is built and before its
model sees them), a skill invoked by name that was withheld
(:class:`AgentPermissionsCapability`, refused with the sentence), and the
guards that run (``AgentChecks.of``).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from agent_runtimes.guardrails.common import GuardrailBlockedError

__all__ = [
    "AGENT_PERMISSIONS_AGENT_PATH",
    "AGENT_PERMISSIONS_PATH",
    "AgentPermissionsCapability",
    "EffectivePermissions",
    "Layer",
    "NO_PERMISSIONS",
    "PermissionsUnavailable",
    "SkillWithheld",
    "agent_permissions",
    "effective_permissions",
    "forget_withheld",
    "read_layers",
    "use_permissions_source",
    "withheld_of",
    "withhold_again",
    "withhold_skills",
]

#: IAM's route for the layers in force for an account.
AGENT_PERMISSIONS_PATH = (
    "/api/iam/v1/mcp-policies/agent-permissions/accounts/{account_uid}"
)
#: IAM's route for the layers in force for one agent: its entity's, then its own.
AGENT_PERMISSIONS_AGENT_PATH = (
    "/api/iam/v1/mcp-policies/agent-permissions/agents/{agent_uid}"
)

#: The levels, strictest first: what a level above says, a level below cannot undo.
#: The agent's own layer is the innermost: it only narrows.
LEVELS = ("organization", "team", "personal", "agent")

_SKILLS_FIELDS = ("deny", "allow")
_GUARDS_FIELDS = ("required", "disabled")


class PermissionsUnavailable(RuntimeError):
    """The skills and guards rules cannot be read on a managed runtime: nothing is made without them."""


class SkillWithheld(GuardrailBlockedError):
    """A skill its organization, team or person withholds, invoked by name."""


def _skill_id(ref: Any) -> str:
    """A skill's id without its version (``github:0.0.1`` is ``github``)."""
    if isinstance(ref, Mapping):
        ref = ref.get("id") or ref.get("name") or ""
    elif not isinstance(ref, str):
        ref = getattr(ref, "id", None) or getattr(ref, "name", None) or ""
    base, _, version = str(ref).strip().rpartition(":")
    return base.strip() if base and "." in version else str(ref).strip()


@dataclass(frozen=True)
class Layer:
    """One level's ``skills`` and ``guards`` rules."""

    scope: str
    subject: str
    deny: Tuple[str, ...] = ()
    allow: Optional[Tuple[str, ...]] = None
    required: Tuple[str, ...] = ()
    disabled: Tuple[str, ...] = ()

    @property
    def level(self) -> str:
        """How a sentence names it: ``the organization 01H…``, ``the personal policy``."""
        if self.scope == "personal":
            return "the personal policy"
        return f"the {self.scope} {self.subject}"


def _ids(value: Any, where: str) -> Tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise PermissionsUnavailable(
            f"IAM served {where} that is not a list of ids: the agent permissions cannot be read"
        )
    return tuple(
        dict.fromkeys(
            _skill_id(item) if where.startswith("'skills") else item.strip()
            for item in value
        )
    )


def _fields(
    value: Any, name: str, known: Tuple[str, ...], scope: str
) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping) or any(key not in known for key in value):
        raise PermissionsUnavailable(
            f"IAM served a {scope}'s {name!r} this runtime cannot read: the agent permissions cannot be read"
        )
    return value


def layer_of(served: Mapping[str, Any]) -> Layer:
    """One layer as IAM serves it (``scope``, ``subject``, ``skills``, ``guards``)."""
    scope = str(served.get("scope") or "")
    if scope not in LEVELS:
        raise PermissionsUnavailable(
            f"IAM served a layer of no known level ({scope!r}): the agent permissions cannot be read"
        )
    skills = _fields(served.get("skills"), "skills", _SKILLS_FIELDS, scope)
    guards = _fields(served.get("guards"), "guards", _GUARDS_FIELDS, scope)
    allow = skills.get("allow")
    return Layer(
        scope=scope,
        subject=str(served.get("subject") or ""),
        deny=_ids(skills.get("deny") or [], "'skills.deny'"),
        allow=None if allow is None else _ids(allow, "'skills.allow'"),
        required=_ids(guards.get("required") or [], "'guards.required'"),
        disabled=_ids(guards.get("disabled") or [], "'guards.disabled'"),
    )


@dataclass(frozen=True)
class EffectivePermissions:
    """What the runtime applies, from every level's rules, each with the levels that said it."""

    layers: Tuple[Layer, ...] = ()

    def skill_refusal(self, skill: Any) -> Optional[str]:
        """Why a skill is withheld, in a sentence naming the level; ``None`` when it is admitted.

        The strictest level that withholds it: one that denies it, else one
        whose allow list leaves it out.
        """
        skill_id = _skill_id(skill)
        if not skill_id:
            return None
        for layer in self.layers:
            if skill_id in layer.deny:
                return f"The skill {skill_id} is withheld: {layer.level} denies it."
            if layer.allow is not None and skill_id not in layer.allow:
                return f"The skill {skill_id} is withheld: it is outside {layer.level}'s allow list."
        return None

    @property
    def denied(self) -> Dict[str, List[str]]:
        """Every skill a level denies, with the levels that deny it."""
        found: Dict[str, List[str]] = {}
        for layer in self.layers:
            for skill_id in layer.deny:
                found.setdefault(skill_id, []).append(layer.level)
        return found

    @property
    def allow_lists(self) -> List[Tuple[str, Tuple[str, ...]]]:
        """Each level's allow list: a skill outside any of them is withheld."""
        return [
            (layer.level, layer.allow)
            for layer in self.layers
            if layer.allow is not None
        ]

    @property
    def required(self) -> Dict[str, List[str]]:
        """Every guard a level requires, with the levels that require it."""
        found: Dict[str, List[str]] = {}
        for layer in self.layers:
            for guard in layer.required:
                found.setdefault(guard, []).append(layer.level)
        return found

    @property
    def disabled(self) -> Dict[str, List[str]]:
        """Every guard a level disables and none requires, with the levels that disable it."""
        required = self.required
        found: Dict[str, List[str]] = {}
        for layer in self.layers:
            for guard in layer.disabled:
                if guard not in required:
                    found.setdefault(guard, []).append(layer.level)
        return found

    def withhold(self, skills: Iterable[Any]) -> Tuple[List[Any], Dict[str, str]]:
        """The skills kept, as given, and those withheld by id with their sentence."""
        kept: List[Any] = []
        withheld: Dict[str, str] = {}
        for skill in skills:
            sentence = self.skill_refusal(skill)
            if sentence is None:
                kept.append(skill)
            else:
                withheld[_skill_id(skill)] = sentence
        return kept, withheld

    def to_json(self) -> Dict[str, Any]:
        return {
            "skills": {
                "denied": self.denied,
                "allowLists": [
                    {"level": level, "allow": list(allow)}
                    for level, allow in self.allow_lists
                ],
            },
            "guards": {"required": self.required, "disabled": self.disabled},
            "levels": [layer.level for layer in self.layers],
        }


NO_PERMISSIONS = EffectivePermissions()


def effective_permissions(served: Iterable[Mapping[str, Any]]) -> EffectivePermissions:
    """The effective rules of the layers IAM served, strictest level first."""
    layers = [layer_of(item) for item in served]
    layers.sort(key=lambda layer: LEVELS.index(layer.scope))
    return EffectivePermissions(tuple(layers))


# --- reading them -------------------------------------------------------------------

#: What reads the layers in IAM's place (a test's fake), or ``None`` for IAM.
PermissionsSource = Callable[[], List[Mapping[str, Any]]]
_SOURCE: Optional[PermissionsSource] = None


def use_permissions_source(source: Optional[PermissionsSource]) -> None:
    """For a test: a fake in IAM's place; ``None`` to read the environment again."""
    global _SOURCE
    _SOURCE = source


def read_layers(
    iam_url: str,
    credential: str,
    account: str = "",
    *,
    agent: str = "",
    timeout: float = 10.0,
) -> List[Mapping[str, Any]]:
    """The layers IAM serves for an agent when named, else for an account (the credential's when unsaid).

    Raises
    ------
    PermissionsUnavailable
        IAM answered with an error, could not be reached, or answered no layers.
    """
    from urllib.parse import quote

    from agent_runtimes.guardrails.managed_policies import account_of_token

    if agent:
        path = AGENT_PERMISSIONS_AGENT_PATH.format(agent_uid=quote(agent, safe=""))
    else:
        account = account or account_of_token(credential)
        if not account:
            raise PermissionsUnavailable(
                "The agent permissions cannot be read: the token names no account, "
                "so IAM cannot be asked for them"
            )
        path = AGENT_PERMISSIONS_PATH.format(account_uid=account)
    iam_url = iam_url.strip().rstrip("/")
    if not iam_url.startswith(("https://", "http://")):
        raise PermissionsUnavailable(
            f"The agent permissions cannot be read: IAM's URL is http(s), not {iam_url!r}"
        )
    request = urllib.request.Request(  # noqa: S310 - http(s) only, checked above
        iam_url + path,
        headers={"Authorization": f"Bearer {credential}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310  # nosec B310 - IAM's own address
            body = json.loads(answer.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise PermissionsUnavailable(
            f"The agent permissions cannot be read: IAM at {iam_url} answered {error.code} to {path}"
        ) from None
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as error:
        reason = getattr(error, "reason", None) or error
        raise PermissionsUnavailable(
            f"The agent permissions cannot be read: IAM at {iam_url} could not be reached ({reason})"
        ) from None
    layers = body.get("layers") if isinstance(body, Mapping) else None
    if not isinstance(layers, list) or not all(
        isinstance(item, Mapping) for item in layers
    ):
        raise PermissionsUnavailable(
            f"The agent permissions cannot be read: IAM at {iam_url} answered no list of layers"
        )
    return layers


def _runtime_layers() -> Optional[List[Mapping[str, Any]]]:
    """Return this runtime's layers from IAM; ``None`` with no IAM (no rule applies there).

    Managed as the Shield's documents are: a credential (the account's key, else
    the runtime's token) and ``DATALAYER_IAM_URL``; asked for the account the
    first credential names, with the credential held now (a deployment's
    principal token, renewed by its keeper). On a runtime launched for an
    Agent, the agent's layers (``DATALAYER_AGENT_UID``, else the Agent its
    proof names: `agent_of_runtime`), never the account's.
    """
    from agent_runtimes.guardrails.managed_policies import (
        API_KEY_VARIABLE,
        IAM_URL_VARIABLE,
        TOKEN_VARIABLE,
        account_of_token,
        agent_of_runtime,
        runtime_policies,
    )

    first = (
        os.environ.get(API_KEY_VARIABLE) or os.environ.get(TOKEN_VARIABLE) or ""
    ).strip()
    iam_url = (os.environ.get(IAM_URL_VARIABLE) or "").strip()
    if not first or not iam_url:
        return None
    policies = runtime_policies()
    held = policies.credential_now() if policies.is_managed else ""
    return read_layers(
        iam_url, held or first, account_of_token(first), agent=agent_of_runtime()
    )


def agent_permissions() -> EffectivePermissions:
    """The effective skills and guards rules for this runtime's agents, read now.

    Raises
    ------
    PermissionsUnavailable
        On a managed runtime whose rules cannot be read.
    """
    layers = _SOURCE() if _SOURCE is not None else _runtime_layers()
    if layers is None:
        return NO_PERMISSIONS
    return effective_permissions(layers)


# --- what each agent was made without -----------------------------------------------

_WITHHELD: Dict[str, Dict[str, str]] = {}
#: The skills each agent was made with, before any was withheld: what a
#: session's start withholds from again (:func:`withhold_again`).
_GIVEN: Dict[str, List[Any]] = {}


def withhold_skills(
    agent_id: Optional[str],
    skills: Iterable[Any],
    permissions: Optional[EffectivePermissions] = None,
) -> List[Any]:
    """The skills an agent is made with: those its levels withhold left out, before its model sees them.

    What was withheld is kept for the agent (:func:`withheld_of`): its record
    says so at each session's start, and a call naming one is refused with
    its sentence.
    """
    given = list(skills)
    kept, withheld = (permissions or agent_permissions()).withhold(given)
    _GIVEN[str(agent_id or "")] = given
    _WITHHELD[str(agent_id or "")] = withheld
    return kept


def withhold_again(
    agent_id: Optional[str], permissions: EffectivePermissions
) -> Dict[str, str]:
    """The skills withheld from a running agent by the rules read now, by id with their sentence.

    Read at each session's start (``AgentChecksCapability``): a skill its
    levels withhold since it was made is refused by name from then on. One
    withheld when it was made and admitted since stays out of its skills
    toolset until the agent is made again. An agent made without
    :func:`withhold_skills` keeps what it was made without.
    """
    key = str(agent_id or "")
    if key in _GIVEN:
        _WITHHELD[key] = permissions.withhold(_GIVEN[key])[1]
    return withheld_of(agent_id)


def withheld_of(agent_id: Optional[str]) -> Dict[str, str]:
    """The skills withheld from an agent, by id, each with its sentence."""
    return dict(_WITHHELD.get(str(agent_id or ""), {}))


def forget_withheld(agent_id: Optional[str]) -> None:
    _WITHHELD.pop(str(agent_id or ""), None)
    _GIVEN.pop(str(agent_id or ""), None)


#: The tools that name a skill, and the argument names they name it under.
_SKILL_TOOLS = ("run_skill_script", "load_skill", "read_skill_resource")
_SKILL_ARGS = ("skill_name", "skill", "name", "skill_id", "id")


def _canonical(ref: str) -> str:
    import re

    raw = _skill_id(ref).lower().replace("_", "-")
    raw = re.sub(r"[^a-z0-9\-]+", "-", raw)
    return re.sub(r"-+", "-", raw).strip("-")


@dataclass
class AgentPermissionsCapability(AbstractCapability[Any]):
    """Refuse, with its sentence, a call naming a skill the agent's levels withhold."""

    agent_id: Optional[str] = None
    withheld: Optional[Mapping[str, str]] = None
    """The skills withheld by id; the agent's (:func:`withheld_of`) when unsaid."""

    def _withheld(self) -> Dict[str, str]:
        found = (
            self.withheld if self.withheld is not None else withheld_of(self.agent_id)
        )
        return {_canonical(key): sentence for key, sentence in found.items()}

    def refusal(self, tool: str, args: Mapping[str, Any]) -> Optional[str]:
        withheld = self._withheld()
        if not withheld:
            return None
        if tool in _SKILL_TOOLS:
            for key in _SKILL_ARGS:
                value = args.get(key)
                if isinstance(value, str) and value.strip():
                    return withheld.get(_canonical(value))
            return None
        if tool == "execute_code":
            import re

            code = args.get("code")
            if not isinstance(code, str):
                return None
            named = set(
                re.findall(r"generated\.skills\.([A-Za-z0-9_\-]+)", code)
            ) | set(re.findall(r"run_skill_script\s*\(\s*['\"]([^'\"]+)['\"]", code))
            for ref in sorted(named):
                sentence = withheld.get(_canonical(ref))
                if sentence:
                    return sentence
        return None

    async def before_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        sentence = self.refusal(call.tool_name, args)
        if sentence:
            raise SkillWithheld(sentence)
        return args
