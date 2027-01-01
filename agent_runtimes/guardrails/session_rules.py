# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The rules people added to the sessions this runtime runs.

What such a rule is, what it may say and how it tightens a decision are the
Shield's (:mod:`agent_shield.rules.session`): in force at once, gone with the
session, and refused when it would permit more than the agent's Rules, than
what an agent does of a class they do not name, or than the organization's
documents. The runtime keeps one registry (:func:`session_rules`) and says
which documents are above a session (:func:`above_a_session`).

It is read at every decision: by a harness's session through the Shield's own
``SessionState`` (``rules_from``), by any other in
``AgentRulesCapability.decide``.
"""

from __future__ import annotations

from typing import List

from agent_shield.policy import Policy
from agent_shield.rules.session import SessionRules

from agent_runtimes.guardrails.managed_policies import runtime_policies

__all__ = ["above_a_session", "forget_session_rules", "session_rules"]

_RULES = SessionRules()


def session_rules() -> SessionRules:
    """The runtime's one registry of session rules."""
    return _RULES


def forget_session_rules() -> None:
    """Every session's rules, forgotten."""
    global _RULES
    _RULES = SessionRules()


def above_a_session() -> List[Policy]:
    """The organization's documents in force, which a session's rule tightens under.

    Raises
    ------
    PolicyUnavailable
        On a managed runtime whose documents cannot be read: nothing is
        tightened under nothing.
    """
    return [
        document
        for document in runtime_policies().in_force()
        if document.scope == "organization"
    ]
