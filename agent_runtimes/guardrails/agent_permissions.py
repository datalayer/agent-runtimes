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
cannot be read are :class:`~agent_shield.saas.permissions.PermissionsUnavailable`: the agent is not made,
and a session's start is refused with the sentence.
With no IAM (a laptop, a test), no rule applies.

Applied in three places: the skills an agent is created with
(:func:`withhold_skills`, before its skills toolset is built and before its
model sees them), a skill invoked by name that was withheld
(:class:`AgentPermissionsCapability`, refused with the sentence), and the
guards that run (``AgentChecks.of``).

The layers, their reading and what they come to are
:mod:`agent_shield.saas.permissions`; here is what a runtime adds: which
layers are its own, and what each of its agents was made without.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

from agent_shield.saas.permissions import (
    NO_PERMISSIONS,
    EffectivePermissions,
    effective_permissions,
    read_layers,
    skill_id,
)
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from agent_runtimes.guardrails.common import GuardrailBlockedError

__all__ = [
    "AgentPermissionsCapability",
    "SkillWithheld",
    "agent_permissions",
    "forget_withheld",
    "use_permissions_source",
    "withheld_of",
    "withhold_again",
    "withhold_skills",
]


class SkillWithheld(GuardrailBlockedError):
    """A skill its organization, team or person withholds, invoked by name."""


# --- reading them -------------------------------------------------------------------

#: What reads the layers in IAM's place (a test's fake), or ``None`` for IAM.
PermissionsSource = Callable[[], List[Mapping[str, Any]]]
_SOURCE: Optional[PermissionsSource] = None


def use_permissions_source(source: Optional[PermissionsSource]) -> None:
    """For a test: a fake in IAM's place; ``None`` to read the environment again."""
    global _SOURCE
    _SOURCE = source


def _runtime_layers() -> Optional[List[Mapping[str, Any]]]:
    """Return this runtime's layers from IAM; ``None`` with no IAM (no rule applies there).

    Managed as the Shield's documents are: a credential (the account's key, else
    the runtime's token) and ``DATALAYER_IAM_URL``; asked for the account the
    first credential names, with the credential held now (a deployment's
    principal token, renewed by its keeper). On a runtime launched for an
    Agent, the agent's layers (``DATALAYER_AGENT_UID``, else the Agent its
    proof names: `agent_of_runtime`), never the account's.
    """
    from agent_shield.saas.tokens import account_of_token

    from agent_runtimes.guardrails.managed_policies import (
        API_KEY_VARIABLE,
        IAM_URL_VARIABLE,
        TOKEN_VARIABLE,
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

    raw = skill_id(ref).lower().replace("_", "-")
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
