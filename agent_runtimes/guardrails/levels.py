# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Each level of the policy in force only ever tightens.

IAM serves the documents of every level that governs an agent: its
organization's, its teams', and the agent's own (scope ``session``,
innermost). The Shield's engine reads them strictest scope first and **the
first that matches decides**: a looser document's *ask me first* is never
read once a stricter one said *do it*, and a document allowing a class lifts
what the agent's own rules refuse. Two documents are therefore never left to
decide between them here: each says alone what it holds a call to
(:func:`held_to`), and the strictest answer is the *floor* the session's
mediator decides above (``Mediator.evaluate(floor=...)``), which no document
lifts.

What one document says of a call, alone:

- its **rules** and its context rules, for every class the call does; a
  document no rule of which matches says nothing (a catch-all *do it* stands
  for that here, never its default);
- its **limits** over what the session used so far;
- its **hosts** (``network.fetch``), for a call that says the address it opens;
- its **MCP servers** (``mcp.allow``), for a call of one.

Its ``authorize`` and its Dogwood set are not read here: the engine already
puts every document's to the call, and a deny of any of them is final.

Nothing here asks IAM anything: the documents are those the runtime holds.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from typing import Any, List, Mapping, Optional, Sequence, Set, Tuple

from agent_shield.aarm import Mediator
from agent_shield.policy import (
    LIMIT_NAMES,
    SCOPES_STRICTEST_FIRST,
    Action,
    Context,
    LimitState,
    Policy,
    Rule,
    decide,
    default_policy,
)
from agent_shield.policy.model import Limits, Mcp, Network

__all__ = [
    "SAYS_NOTHING",
    "Floor",
    "PlatformDefault",
    "held_to",
    "host_refusal",
    "hard_limit_reached",
    "is_platform_default",
    "lending_the_fewest",
    "levels_of",
    "said_by_the_floor",
    "soft_limits_crossed",
    "soft_limit_of",
    "state_for",
    "told_of_limits",
    "warnings_apart",
]

#: How strict each answer is, as the mediator names them.
_STRICTNESS: Mapping[str, int] = {"allow": 0, "step_up": 1, "defer": 2, "deny": 3}
_OF_VERDICT: Mapping[str, str] = {"allow": "allow", "ask": "step_up", "deny": "deny"}

#: Stands for a document that says nothing of a call.
SAYS_NOTHING = Rule(name="nothing is said of it", decision="allow")


@dataclass(frozen=True)
class Floor:
    """The least a call is held to, and who says so."""

    answer: str
    """``step_up``, ``defer`` or ``deny``."""

    sentence: str
    """Why, as a person reads it."""

    soft_limits: Tuple[Tuple[str, str], ...] = ()
    """The soft limits crossed, each asked about until a yes (``LimitState.soft_asked``)."""

    warnings: Tuple[str, ...] = ()
    """What is said of each of them."""


def _alone(policy: Policy) -> Policy:
    """A document's rules and context rules, and nothing else of it."""
    return policy.model_copy(
        update={
            "rules": [*policy.rules, SAYS_NOTHING],
            "limits": Limits(),
            "network": Network(),
            "mcp": Mcp(),
            "authorize": [],
            "dogwood": None,
        }
    )


def soft_limit_of(policy: Policy, name: str) -> Optional[Tuple[str, str]]:
    """What a yes to one soft limit of a document is kept under, or ``None`` with no such limit.

    The Shield's documents do not say whose they are: a document is known by
    its scope and its two thresholds, so that one whose threshold changes asks
    again. Two documents of a scope with the same thresholds are crossed by
    the same call, as they read the same counters: one question is about both.
    """
    threshold = getattr(policy.limits, name, None)
    if threshold is None:
        return None
    return f"{policy.scope}:{threshold.soft}:{threshold.hard}", name


def _said_yes_to(policy: Policy, state: LimitState) -> Set[Tuple[str, str]]:
    """The soft limits of one document a person said yes to, as the Shield's engine names them."""
    return {
        (policy.scope, name)
        for name in LIMIT_NAMES
        if soft_limit_of(policy, name) in state.soft_asked
    }


def state_for(policy: Policy, state: LimitState) -> LimitState:
    """What the session used, as one document reads it: the shared counters, and the yeses to it alone."""
    return replace(state, soft_asked=_said_yes_to(policy, state))


_EVERY_SOFT_LIMIT = {
    (str(scope), name) for scope in SCOPES_STRICTEST_FIRST for name in LIMIT_NAMES
}


def warnings_apart(context: Context) -> Context:
    """The context the documents are decided in together: no soft limit is asked about there.

    The engine knows a yes by scope alone. What is asked is each document's,
    in the floor (``held_to``); a hard limit refuses here too.
    """
    return replace(
        context, state=replace(context.state, soft_asked=set(_EVERY_SOFT_LIMIT))
    )


def _of_limits(action: Action, context: Context, policy: Policy) -> Optional[Any]:
    if policy.limits == Limits():
        return None
    said = decide(
        action,
        Context(
            workspace=context.workspace,
            session_id=context.session_id,
            state=state_for(policy, context.state),
        ),
        [Policy(scope=policy.scope, rules=[SAYS_NOTHING], limits=policy.limits)],
    )
    return said if said.decided_by == "limit" else None


def hard_limit_reached(
    action: Action, state: LimitState, documents: Sequence[Policy]
) -> Optional[str]:
    """Why a call may not run now, by a hard limit of a document, or ``None``.

    Read again after a wait: other calls of the session ran meanwhile, and a
    person's yes lifts no hard limit. With nothing awaited between this and
    ``LimitState.count``, two calls never take the same place.
    """
    context = Context(workspace="", state=state)
    for policy in documents:
        limit = _of_limits(action, context, policy)
        if limit is not None and limit.verdict == "deny":
            return str(limit.sentence)
    return None


def host_refusal(title: str, url: Optional[str], policy: Policy) -> Optional[str]:
    """Why a document's hosts refuse an address, or ``None``; a document listing none refuses none."""
    if not url or not policy.network.fetch:
        return None
    said = decide(
        Action(kind="fetch", action_class="read", title=title, url=url),
        Context(workspace=""),
        [Policy(scope=policy.scope, network=policy.network)],
    )
    return said.sentence if said.verdict == "deny" else None


def _lends(policy: Policy, server: str) -> bool:
    """Whether a document that lists MCP servers lists one: names and patterns, whatever their case."""
    return any(fnmatchcase(server.lower(), name.lower()) for name in policy.mcp.allow)


def _of_servers(action: Action, server: Optional[str], policy: Policy) -> Optional[str]:
    """Why the document does not lend the MCP server a call is of, or ``None``."""
    lent = policy.mcp.allow
    if not server or not lent:
        return None
    if _lends(policy, server):
        return None
    return (
        f"{action.title}: leave it to me — {server} is not among the MCP servers "
        f"the {policy.scope} policy lets it use ({', '.join(lent)})"
    )


def held_to(
    mediator: Mediator,
    action: Action,
    context: Context,
    documents: Sequence[Policy],
    *,
    classes: Optional[Sequence[str]] = None,
    server: Optional[str] = None,
    url: Optional[str] = None,
    at_least: Optional[Floor] = None,
) -> Optional[Floor]:
    """The strictest of what each document, alone, holds a call to.

    Parameters
    ----------
    mediator : Mediator
        The session's: its labels are what a context rule reads.
    action : Action
        The call.
    context : Context
        What the session used so far (``state``).
    documents : Sequence[Policy]
        One a level. The agent's own decision on the call is not one of them.
    classes : Sequence[str], optional
        Every class the call does, when it does more than its own.
    server : str, optional
        The MCP server the call is of.
    url : str, optional
        The address the call opens, which the hosts are read for.
    at_least : Floor, optional
        What the agent's own rules already hold it to.

    Returns
    -------
    Floor or None
        ``None`` when nothing holds it to more than *do it*.
    """
    answer, sentence = (
        (at_least.answer, at_least.sentence) if at_least is not None else ("allow", "")
    )
    soft: List[Tuple[str, str]] = []
    warnings: List[str] = []

    def hold(to: str, why: str) -> None:
        nonlocal answer, sentence
        if _STRICTNESS[to] > _STRICTNESS[answer]:
            answer, sentence = to, why

    for policy in documents:
        refused = _of_servers(action, server, policy) or host_refusal(
            action.title, url, policy
        )
        if refused:
            hold("deny", refused)
        limit = _of_limits(action, context, policy)
        if limit is not None:
            hold(_OF_VERDICT[limit.verdict], limit.sentence)
            crossed = soft_limit_of(policy, limit.rule) if limit.rule else None
            if limit.verdict == "ask" and crossed is not None and crossed not in soft:
                soft.append(crossed)
                warnings.append(limit.sentence)
        if policy.rules or (policy.aarm is not None and policy.aarm.context):
            said = mediator.would(action, context, [_alone(policy)], classes=classes)
            hold(said.answer, said.sentence)
    if answer == "allow":
        return None
    return Floor(answer, sentence, tuple(soft), tuple(warnings))


def told_of_limits(sentence: str, floor: Optional[Floor]) -> str:
    """What a person is asked, naming every soft limit their yes is a yes to."""
    missing = [
        said for said in (floor.warnings if floor else ()) if said not in sentence
    ]
    return ". ".join([sentence, *missing]) if missing else sentence


def soft_limits_crossed(
    action: Action, context: Context, documents: Sequence[Policy]
) -> Tuple[Tuple[str, str], ...]:
    """The soft limits a call crosses that nobody was asked about yet, whichever level sets them."""
    found: List[Tuple[str, str]] = []
    for policy in documents:
        limit = _of_limits(action, context, policy)
        if limit is not None and limit.verdict == "ask" and limit.rule:
            crossed = soft_limit_of(policy, limit.rule)
            if crossed is not None and crossed not in found:
                found.append(crossed)
    return tuple(found)


def said_by_the_floor(outcome: Any, floor: Optional[Floor]) -> bool:
    """Whether the mediator's answer is the floor's rather than its own reading of the documents."""
    if floor is None or outcome.context_rule is not None:
        return False
    return _STRICTNESS[_OF_VERDICT[outcome.base.verdict]] < _STRICTNESS[floor.answer]


# --- a native agent's -------------------------------------------------------------


class PlatformDefault(Policy):
    """The platform's default, as this runtime makes it: what holds when no level speaks.

    Known by what made it, which a copy keeps, and never by what it says: a
    document read from IAM or from a file is a ``Policy``, whatever the names
    of its rules, and only tightens.
    """

    @classmethod
    def made(cls) -> "PlatformDefault":
        """Make the default from the Shield's."""
        return cls(**dict(default_policy()))


def is_platform_default(policy: Policy) -> bool:
    """Whether a document is the platform's default, which every level may loosen."""
    return isinstance(policy, PlatformDefault)


def levels_of(policies: Sequence[Policy], rules: Sequence[Rule] = ()) -> List[Policy]:
    """The documents that only tighten: a person's rules for the session, and every document but the platform's default, of which its limits alone."""
    found = [
        Policy(scope=policy.scope, limits=policy.limits)
        if is_platform_default(policy)
        else policy
        for policy in policies
    ]
    if rules:
        found.append(Policy.model_construct(scope="session", rules=list(rules)))
    return found


def lending_the_fewest(
    policies: Sequence[Policy], connected: Sequence[str]
) -> List[Policy]:
    """The documents, those that list MCP servers all listing the connected ones each of them lends.

    The Shield lends a native agent the servers that the strictest document
    listing any names, letter for letter, whatever a looser one left out. A
    level names them by pattern too, in any case, as a call of one is held to
    it (``held_to``), so each connected server is looked for in every list.
    Levels that agree on none list none, and the Shield then lends none.
    """
    listing = [policy for policy in policies if policy.mcp.allow]
    common = [
        name for name in connected if all(_lends(policy, name) for policy in listing)
    ]
    return [
        policy.model_copy(update={"mcp": Mcp(allow=common)})
        if policy.mcp.allow
        else policy
        for policy in policies
    ]
