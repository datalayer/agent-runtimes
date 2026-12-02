# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The ``session.carry`` point's default policy: what a swap carries, what
it drops, and the sentence the new agent is told.

A swap never decides on its own: it asks the policy read through the point
(:func:`carry_policy`), so an organization's Shield document may narrow it
later by contributing a stricter one.

**On a swap** (§2 of the session model): the conversation, the files, the
session's Rules and the settings carry (the settings only when the target
agent's inputs accept them — else the swap is refused, not here); the
harness's own state, the model and effort picks, and the ``allow_always``
answers given to the old harness's tools do not. The new agent is told in a
sentence: *This conversation was with Claude Code until turn 4; from here it
is with Codex. What was said stays; what Claude Code kept for itself waits
for a swap back.* — the last clause *is gone* when the old harness's
``resume`` capability is ``none``, since nothing of it can be loaded again;
a target whose ``resume`` is ``none`` is warned that a swap back to it will
start over. A fork shares the conversation's history and carries nothing
else: it asks no policy.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping

from agent_runtimes.plugins.points import SESSION_CARRY, Carried

#: The rules a person answered *always* with: a harness's tool's, re-asked after a swap.
ALWAYS_PREFIX = "always:"


def _name(target: Mapping[str, Any], fallback: str = "the agent") -> str:
    return str(target.get("name") or target.get("agent") or fallback)


def _rules_of(session: Any) -> List[Dict[str, Any]]:
    from agent_runtimes.guardrails.session_rules import session_rules

    return session_rules().as_values(str(session.uid))


def _always(rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        rule for rule in rules if str(rule.get("name") or "").startswith(ALWAYS_PREFIX)
    ]


def swap_sentence(
    *,
    old_name: str,
    new_name: str,
    at_turn: int,
    old_resume: str,
    new_resume: str,
) -> str:
    """The sentence of §2, its last clause by the old harness's ``resume`` capability."""
    said = (
        f"This conversation was with {old_name} until turn {at_turn}; from here it is with {new_name}. "
        "What was said stays; "
    )
    if old_resume == "none":
        said += f"what {old_name} kept for itself is gone."
    else:
        said += f"what {old_name} kept for itself waits for a swap back."
    if new_resume == "none":
        said += f" A swap back to {new_name} later will start it over."
    return said


@dataclass
class DefaultCarry:
    """The default policy."""

    def swap(self, session: Any, target: Mapping[str, Any]) -> Carried:
        """``target``: ``{agent, name, harness, capabilities: {resume, …}, model}``."""
        rules = _rules_of(session)
        always = _always(rules)
        kept_by_harness = int(getattr(session, "allow_always_count", lambda: 0)() or 0)
        old_capabilities = dict(getattr(session, "capabilities", None) or {})
        new_capabilities = dict(target.get("capabilities") or {})
        turns = int(getattr(session, "turns", 0) or 0)
        said = swap_sentence(
            old_name=str(getattr(session, "agent_name", "") or session.agent_spec),
            new_name=_name(target),
            at_turn=turns,
            old_resume=str(old_capabilities.get("resume") or "none"),
            new_resume=str(new_capabilities.get("resume") or "none"),
        )
        carried = {
            "turns": turns,
            "files": len(getattr(session, "files", [])),
            "rules": len(rules) - len(always),
            "settings": sorted(dict(getattr(session, "settings", {}) or {})),
            "workspace": True,
        }
        dropped: Dict[str, Any] = {
            "allow_always": len(always) + kept_by_harness,
            "harness_state": "kept for a swap back"
            if old_capabilities.get("resume", "none") != "none"
            else "gone",
        }
        model = getattr(session, "model", None) or target.get("from_model")
        if model:
            dropped["model"] = str(model)
        return Carried(carried=carried, dropped=dropped, said=said)


#: The default policy.
DEFAULT_CARRY = DefaultCarry()


def carry_policy(platform: Any = None) -> Any:
    """The policy a swap reads: the first contributed (the default unless a stricter one comes first)."""
    from agent_runtimes.plugins.host import accepted, session_platform

    policies = accepted(session_platform(platform), SESSION_CARRY)
    if not policies:
        raise LookupError(
            "No session.carry policy is contributed: nothing decides what a swap carries."
        )
    return policies[0].value


__all__ = [
    "ALWAYS_PREFIX",
    "DEFAULT_CARRY",
    "DefaultCarry",
    "carry_policy",
    "swap_sentence",
]
