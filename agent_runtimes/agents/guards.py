# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's checks, executed.

agentspecs declares Guards and Gates; this is the first runtime that runs
them. Three things happen, at three moments:

- **built in**, for every agent: nothing that looks like a credential
  leaves — not in a tool's arguments, not in the answer — and none is given
  to its model in its instructions;
- **the Guards it names** run at their stages and give their signals, each
  against the Policy it extends (``policy_of``: the Shield's document, read
  from the policies catalogue). A Guard this runtime knows how to execute is
  executed; one it does not (a Guard judged by a Cog or by a person) is said
  at the start of the session, never passed in silence;
- **the Gates it names** read those signals and do what they say: let the
  work go on, stop, send the step back (at most ``max_retries`` times a
  session, then stop), or ask a person — their ``then`` when the condition
  holds, their ``otherwise`` when it is known not to. ``additional_validation``
  is not run yet, and stops; ``continuous`` Gates and ``reviewers`` are not
  read here.

The stages: **preflight**, at a session's start before its model is first
asked — every preflight Guard it names runs once per session, each written
to the record as a ``check`` entry, passed or failed, and one that fails
stops the session with its sentence, a Gate reading it or not (there is
nothing to send back or retry before the first turn); **in_flight**, on
every tool call; **post_run**, on the answer.

A Gate that stops raises :class:`AgentCheckBlockedError`, which the runtime
reports as it reports a rule's refusal.
"""

from __future__ import annotations

import fnmatch
import logging
import re
from dataclasses import dataclass, field, replace
from typing import (
    Any,
    AsyncIterable,
    Awaitable,
    Callable,
    Dict,
    List,
    Mapping,
    Optional,
    Set,
    Tuple,
)

from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    AgentStreamEvent,
    PartDeltaEvent,
    PartEndEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ToolCallPart,
)
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.tools import ToolDefinition

from agent_runtimes.guardrails.common import GuardrailBlockedError

# What a credential is, and what it becomes in what is shown, are the
# runtime's: the secrets it holds by their value, then what looks
# like one. Named here too, as the checks have always named them.
from agent_runtimes.guardrails.credentials import credentials_in, redact
from agent_runtimes.types import AgentSpec

logger = logging.getLogger(__name__)

PREFLIGHT = "preflight"
IN_FLIGHT = "in_flight"
POST_RUN = "post_run"

_PRIVATE_KEY_END = re.compile(r"-----END [A-Z ]+-----")

#: Personal data the Sensitive Data Guard looks for, said as it is reported.
PERSONAL_DATA = {
    "email": "an email address",
    "phone": "a phone number",
    "ssn": "a social security number",
    "credit_card": "a card number",
    "iban": "an IBAN",
}


def _text_of(value: Any) -> str:
    if isinstance(value, Mapping):
        return " ".join(_text_of(inner) for inner in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(_text_of(inner) for inner in value)
    return "" if value is None else str(value)


def personal_data_in(value: Any) -> List[str]:
    """The kinds of personal data a value holds, by the PII detector's patterns."""
    from agent_runtimes.guardrails.input_output_safety import PII_PATTERNS

    text = _text_of(value)
    return [
        said
        for name, said in PERSONAL_DATA.items()
        if re.search(PII_PATTERNS[name], text)
    ]


# --- the Guards -------------------------------------------------------------------


@dataclass
class Signals:
    """What the Guards found at one moment, by signal name."""

    values: Dict[str, Any] = field(default_factory=dict)
    because: Dict[str, str] = field(default_factory=dict)

    def set(self, name: str, value: Any, because: str = "") -> None:
        self.values[name] = value
        if because:
            self.because[name] = because


#: A Guard this runtime executes: from its spec, the agent, the stage
#: and what is checked (a tool call's name and arguments, or the answer), to
#: its signals.
GuardRun = Callable[[Any, AgentSpec, str, Mapping[str, Any], Signals], None]


def _sensitive_data(
    guard: Any, app: AgentSpec, stage: str, seen: Mapping[str, Any], signals: Signals
) -> None:
    """No credential and no personal data in a call's arguments or in the answer."""
    value = seen.get("args") if stage == IN_FLIGHT else seen.get("output")
    found = credentials_in(value) + personal_data_in(value)
    signals.set("sensitive_data_detected", bool(found), ", ".join(found))


def _tool_use_policy(
    guard: Any, app: AgentSpec, stage: str, seen: Mapping[str, Any], signals: Signals
) -> None:
    decision = seen.get("decision")
    unclassed = bool(
        decision is not None and getattr(decision, "because", "") == "unclassed"
    )
    signals.set(
        "tool_violation",
        unclassed,
        f"`{seen.get('tool')}` is not a tool the agent declares" if unclassed else "",
    )


# --- at a session's start --------------------------------------------------------
#
# The catalogue's preflight Guards check an Op before it runs; an agent
# is checked the same way, from its agent spec, before its model is first asked.


def _required_frame(
    guard: Any, app: AgentSpec, stage: str, seen: Mapping[str, Any], signals: Signals
) -> None:
    """Every context it works under is there, enabled, and its organization's when it says so."""
    from agentspecs.frames import is_organization_frame

    from agent_runtimes.agents.frames import NO_ORGANIZATION
    from agent_runtimes.agents.loading import frame_id_of
    from agent_runtimes.specs.frames import get_frame

    organization = seen.get("organization") or NO_ORGANIZATION
    missing: List[str] = []
    for ref in app.context:
        if is_organization_frame(ref):
            if organization.organization_uid is None:
                missing.append(
                    f"`{ref}` is a context of an organization's own, and the "
                    "agent belongs to no organization that was said"
                )
            elif frame_id_of(ref) not in organization.versions:
                missing.append(f"its organization has no context named `{ref}`")
            continue
        frame = get_frame(_id_of(ref))
        if frame is None:
            missing.append(f"there is no context named `{ref}` in the catalogue")
        elif not frame.enabled:
            missing.append(f"the context `{ref}` is not offered today")
    signals.set("frames_missing", bool(missing), "; ".join(missing))


#: The Shield's classes of action, and the kind a check of each is decided as.
CLASS_KINDS = {
    "read": "read",
    "write": "edit",
    "delete": "delete",
    "execute": "execute",
    "send": "send",
    "buy": "buy",
}


def _is_write(access: Any) -> bool:
    # An enum in agentspecs' model, its value in the runtime's.
    return str(getattr(access, "value", access)) == "write"


def _named(tools: List[str]) -> str:
    listed = sorted(set(tools))
    return ", ".join(listed[:3]) + (
        f" and {len(listed) - 3} more" if len(listed) > 3 else ""
    )


def classes_needed(app: AgentSpec) -> Dict[str, str]:
    """What an agent does, by the class of action a Policy's rules decide, with why.

    By class (``read``, ``write``, ``delete``, ``execute``, ``send``,
    ``buy``): it reads what it connects to, its documents and its Spaces; it
    writes through a connection or a Space granted to write, or a tool that
    writes; it deletes through a tool that deletes; it runs commands when its
    computer has a shell; it sends through a tool that sends; it buys through
    a tool that buys. What its computer browses is decided by the Policy's
    ``network`` at each fetch, by its host; what a tool publishes is the
    gateway's class, not one a Policy's rules name.
    """
    from agentspecs.actions import ActionClass, classes_of

    from agent_runtimes.agents.rules import tool_behaviours

    doing: Dict[ActionClass, List[str]] = {}
    for ref in tool_behaviours(app):
        for action in classes_of(ref):
            doing.setdefault(action, []).append(ref)
    for tool in app.code_tools:
        for action in tool.does:
            doing.setdefault(action, []).append(tool.name)
    needs: Dict[str, str] = {}
    reads = (
        [f"`{_id_of(connection.server)}`" for connection in app.mcp_servers]
        + [f"`{content}`" for content in app.contents]
        + [f"the Space `{grant.space}`" for grant in app.permissions.spaces]
    )
    if reads:
        needs["read"] = f"it reads {_named(reads)}"
    writes = (
        [f"`{_id_of(c.server)}`" for c in app.mcp_servers if _is_write(c.access)]
        + [
            f"the Space `{g.space}`"
            for g in app.permissions.spaces
            if _is_write(g.access)
        ]
        + doing.get(ActionClass.WRITE, [])
    )
    if writes:
        needs["write"] = f"it writes through {_named(writes)}"
    if doing.get(ActionClass.DELETE):
        needs["delete"] = f"it deletes through {_named(doing[ActionClass.DELETE])}"
    if app.permissions.computer.shell:
        needs["execute"] = "its computer runs commands"
    if doing.get(ActionClass.SEND):
        needs["send"] = f"it can send ({_named(doing[ActionClass.SEND])})"
    if doing.get(ActionClass.BUY):
        needs["buy"] = f"it can buy ({_named(doing[ActionClass.BUY])})"
    return needs


def _policy_in_force(guard: Any) -> Tuple[str, Any]:
    """The Policy a Guard extends, named, and parsed as the Shield reads one."""
    from agent_shield.policy import parse_policy

    from agent_runtimes.specs.guards import policy_of

    spec = policy_of(guard)
    return f"{spec.id}:{spec.version}", parse_policy(spec.policy, spec.id)


def _decided(
    guard: Any, seen: Mapping[str, Any], action_class: str, why: str
) -> Tuple[str, Any]:
    """What the Guard's Policy decides of one class of action, for the launching identity.

    Decided by the Shield's own engine on a plain action of the class, inside
    the workspace: a rule naming the class, else the Policy's default; a
    class the Policy lists under ``authorize`` is put to the authorizer the
    session carries (``seen['authorize']``) for its subject
    (``seen['subject']``), and refused when there is none — nothing is
    authorized unsaid.
    """
    from agent_shield.policy import Action, Context, decide

    name, policy = _policy_in_force(guard)
    action = Action(
        kind=CLASS_KINDS[action_class],
        action_class=action_class,
        title=why,
        inside=True,
    )
    context = Context(
        workspace="",
        subject=seen.get("subject"),
        authorize=seen.get("authorize"),
    )
    return name, decide(action, context, [policy])


def _permission(
    guard: Any, app: AgentSpec, stage: str, seen: Mapping[str, Any], signals: Signals
) -> None:
    """Each class of action the agent takes, its Policy's rules allow or ask about for who launched it."""
    denied = []
    for action_class, why in classes_needed(app).items():
        name, decision = _decided(guard, seen, action_class, why)
        if decision.verdict == "deny":
            denied.append(f"{why}, which {name} denies ({decision.sentence})")
    signals.set("permission_denied", bool(denied), "; ".join(denied))


def _matches(value: str, patterns: List[str]) -> bool:
    return any(fnmatch.fnmatch(value.lower(), pattern.lower()) for pattern in patterns)


def _data_source_authorization(
    guard: Any, app: AgentSpec, stage: str, seen: Mapping[str, Any], signals: Signals
) -> None:
    """What it reads, its Policy lends it and lets it read.

    Its connections' servers are among the MCP servers the Policy lends
    (``mcp.allow``; a Policy lending none by name lends every one, as the
    Shield cuts nothing then), and reading each of its documents and Spaces
    is not something the Policy's rules deny for who launched it.
    """
    name, policy = _policy_in_force(guard)
    lent = list(policy.mcp.allow)
    unauthorized: List[str] = []
    for connection in app.mcp_servers:
        server = _id_of(connection.server)
        if lent and not _matches(server, lent):
            unauthorized.append(
                f"`{server}` is not among the servers {name} lends ({', '.join(lent)})"
            )
    objects = list(app.contents) + [
        f"the Space `{g.space}`" for g in app.permissions.spaces
    ]
    for what in objects:
        shown = what if what.startswith("the Space") else f"`{what}`"
        _, decision = _decided(guard, seen, "read", f"it reads {shown}")
        if decision.verdict == "deny":
            unauthorized.append(
                f"reading {shown} is denied by {name} ({decision.sentence})"
            )
    signals.set("unauthorized_source", bool(unauthorized), "; ".join(unauthorized))


#: The Guards this runtime executes, by id.
EXECUTORS: Dict[str, GuardRun] = {
    "required-frame-guard": _required_frame,
    "permission-guard": _permission,
    "data-source-authorization-guard": _data_source_authorization,
    "sensitive-data-guard": _sensitive_data,
    "tool-use-policy-guard": _tool_use_policy,
}


def _id_of(ref: str) -> str:
    base, _, version = str(ref).rpartition(":")
    return base if base and "." in version else str(ref)


def instructions_of(app: AgentSpec) -> List[str]:
    """What the agent tells its model besides its agent's own: its
    instructions, and each mode option's and each profile's.
    """
    texts = [app.system_prompt_append or app.system_prompt]
    for mode in app.interface.modes:
        texts.extend(option.instructions for option in mode.options)
    texts.extend(profile.instructions for profile in app.interface.profiles)
    return [text for text in texts if text]


# --- the Gates --------------------------------------------------------------------

_COMPARISON = re.compile(r"^\s*([a-z_]+)\s*(==|!=|<=|>=|<|>)\s*(\S+)\s*$")


def holds(condition: str, signals: Mapping[str, Any]) -> Optional[bool]:
    """Whether a Gate's `when` holds; None when a signal it reads is missing.

    The language of the catalogue: `always`, a signal, a comparison with a
    number or a boolean, joined by `or` and `and`.
    """
    condition = condition.strip()
    if condition == "always":
        return True
    if " or " in condition:
        parts = [holds(part, signals) for part in condition.split(" or ")]
        if any(part is True for part in parts):
            return True
        return None if any(part is None for part in parts) else False
    if " and " in condition:
        parts = [holds(part, signals) for part in condition.split(" and ")]
        if any(part is False for part in parts):
            return False
        return None if any(part is None for part in parts) else True
    match = _COMPARISON.match(condition)
    if match is None:
        if condition not in signals:
            return None
        return bool(signals[condition])
    name, operator, raw = match.groups()
    if name not in signals:
        return None
    value = signals[name]
    expected: Any = {"true": True, "false": False}.get(raw.lower())
    if expected is None:
        try:
            expected = float(raw)
        except ValueError:
            return None
    return {
        "==": value == expected,
        "!=": value != expected,
        "<": value < expected,
        "<=": value <= expected,
        ">": value > expected,
        ">=": value >= expected,
    }[operator]


#: What a Gate may do, and what this runtime does for it. ``proceed`` lets
#: the work go on; ``additional_validation`` is not run yet, and stops.
PROCEEDS = {"proceed"}
STOPS = {"stop", "stop_and_escalate", "pause"}
RETRIES = {"retry"}
ASKS = {"human_approval_required", "human_review_required", "expert_review_required"}


#: Told what came of asking a person: the tool, the sentence it was
#: asked under, the outcome — ``approved``, ``declined`` or ``unanswered`` —
#: and what the person said with it.
Answered = Callable[[str, str, str, str], None]


async def asked_and_answered(
    asking: Awaitable[Any], tool: str, under: str, answered: Optional[Answered]
) -> None:
    """Ask a person, and tell ``answered`` what came of it, before going on.

    Declined is any refusal of the call (the tool-approval path's, a
    session's, a rule's or a Gate's); unanswered, a question that waited past
    its time. Raised on as it was: the record is told, the run decides.
    """
    from agent_runtimes.guardrails.tool_approvals import ToolApprovalTimeoutError

    try:
        await asking
    except (ToolApprovalTimeoutError, TimeoutError) as error:
        if answered is not None:
            answered(tool, under, "unanswered", "")
        raise error
    except GuardrailBlockedError as error:
        if answered is not None:
            answered(tool, under, "declined", str(getattr(error, "note", "") or ""))
        raise error
    if answered is not None:
        answered(tool, under, "approved", "")


class AgentCheckBlockedError(GuardrailBlockedError):
    """What an agent's checks stopped, in a sentence."""


@dataclass(frozen=True)
class Verdict:
    """What the checks decided at one moment: proceed, retry, ask or stop."""

    action: str
    sentence: str = ""
    gate: str = ""
    guard: str = ""
    """The Guard that gave the signal: its id, ``built-in`` for the built-in
    check, several joined by a comma when a Gate read more than one."""
    passed: Optional[bool] = None
    """Whether the check passed; None for a verdict that is no one check's."""


PROCEED = Verdict("proceed")

#: The built-in check's name, where a Guard's id goes.
BUILT_IN = "built-in"


@dataclass
class AgentChecks:
    """An agent's checks: what runs, and what does not."""

    app: AgentSpec
    guards: List[Any] = field(default_factory=list)
    gates: List[Any] = field(default_factory=list)
    #: The Guards named that this runtime cannot execute, in sentences.
    unexecuted: List[str] = field(default_factory=list)
    #: How many times each Gate sent a step back, by session and Gate.
    retried: Dict[Tuple[str, str], int] = field(default_factory=dict)
    #: The guards its organization, team or person requires that this runtime
    #: cannot run, in sentences: every session's start is refused with them.
    refused: List[str] = field(default_factory=list)
    #: What its levels changed — a guard turned off, a skill withheld — in
    #: sentences, kept in the record at each session's start.
    permitted: List[str] = field(default_factory=list)

    @classmethod
    def of(
        cls,
        app: AgentSpec,
        permissions: Optional[Any] = None,
        withheld: Optional[Mapping[str, str]] = None,
    ) -> "AgentChecks":
        """List its checks: the Guards it names, those its levels require (``permissions``,
        `EffectivePermissions`) added and those they disable (and none requires) left
        out; ``withheld``, the skills it was made without, by id with their sentence.
        """
        from agent_runtimes.specs.gates import get_gate
        from agent_runtimes.specs.guards import get_guard

        checks = cls(app=app)
        required: Dict[str, List[str]] = permissions.required if permissions else {}
        disabled: Dict[str, List[str]] = permissions.disabled if permissions else {}
        refs = list(app.checks.guards)
        named = {_id_of(ref) for ref in refs}
        for guard_id in sorted(set(required) - named):
            levels = " and ".join(required[guard_id])
            known = get_guard(guard_id)
            if known is None:
                checks.refused.append(
                    f"The guard {guard_id} is required by {levels}, and this runtime "
                    "does not know it: no session starts without it."
                )
            elif known.id not in EXECUTORS:
                checks.refused.append(
                    f"The {known.name} is required by {levels}, and this runtime "
                    "cannot run it: no session starts without it."
                )
            else:
                refs.append(guard_id)
        checks.permitted.extend(withheld.values() if withheld else [])
        for ref in refs:
            if _id_of(ref) in disabled:
                checks.permitted.append(
                    f"The guard {_id_of(ref)} is turned off by {' and '.join(disabled[_id_of(ref)])}."
                )
                continue
            guard = get_guard(_id_of(ref))
            if guard is None:
                checks.unexecuted.append(f"There is no Guard named {ref!r}.")
            elif guard.id not in EXECUTORS:
                checks.unexecuted.append(
                    f"The {guard.name} is judged by {_judge(guard.method)}, "
                    "which this runtime does not run yet: it is not checked."
                )
            else:
                checks.guards.append(guard)
        for ref in app.checks.gates:
            gate = get_gate(_id_of(ref))
            if gate is None:
                checks.unexecuted.append(f"There is no Gate named {ref!r}.")
            else:
                checks.gates.append(gate)
        return checks

    def signals_at(self, stage: str, seen: Mapping[str, Any]) -> Signals:
        signals = Signals()
        for guard in self.guards:
            if stage in (guard.stages or []):
                EXECUTORS[guard.id](guard, self.app, stage, seen, signals)
        return signals

    def _raised_by(self, stage: str, signals: Signals) -> str:
        """The Guards of a stage whose signal is raised, by id, joined."""
        return ",".join(
            guard.id
            for guard in self.guards
            if stage in (guard.stages or [])
            and any(signals.values.get(signal.name) is True for signal in guard.signals)
        )

    def _gate_verdict(
        self,
        gate: Any,
        signals: Signals,
        guard: str,
        *,
        held: bool,
        session: str,
    ) -> Optional[Verdict]:
        """What a Gate does: its ``then`` when its condition holds, its
        ``otherwise`` when it is known not to; None when that lets the work
        go on.

        A ``retry`` sends the step back at most ``max_retries`` times per
        session; the next time the Gate stops it.
        """
        chosen = gate.then if held else gate.otherwise
        # An enum in agentspecs' model, its value in the runtime's.
        action = str(getattr(chosen, "value", chosen))
        if action in PROCEEDS:
            return None
        if held:
            reasons = "; ".join(
                text
                for name, text in signals.because.items()
                if text and name in gate.when
            )
            sentence = f"{gate.name}: {reasons or gate.when}."
        else:
            sentence = f"{gate.name}: `{gate.when}` does not hold."
        if action in STOPS:
            return Verdict("stop", sentence, gate.id, guard, False)
        if action in RETRIES:
            key = (session, gate.id)
            done = self.retried.get(key, 0)
            limit = int(getattr(gate, "max_retries", 0) or 0)
            if done >= limit:
                return Verdict(
                    "stop",
                    f"{sentence} It was sent back {done} times, its most: stopped.",
                    gate.id,
                    guard,
                    False,
                )
            self.retried[key] = done + 1
            return Verdict("retry", sentence, gate.id, guard, False)
        if action in ASKS:
            return Verdict("ask", sentence, gate.id, guard, False)
        return Verdict(
            "stop",
            f"{sentence} ({action} is not run yet: stopped.)",
            gate.id,
            guard,
            False,
        )

    def verdict_at(self, stage: str, seen: Mapping[str, Any]) -> Verdict:
        """What the checks decide at a stage, built-ins first.

        ``seen['session']`` names the session, which a Gate's retries are
        counted in.
        """
        built_in = credentials_in(
            seen.get("args") if stage == IN_FLIGHT else seen.get("output")
        )
        if built_in:
            where = (
                f"The arguments of `{seen.get('tool')}` hold"
                if stage == IN_FLIGHT
                else "The answer holds"
            )
            sentence = f"{where} {built_in[0]}: nothing sensitive leaves."
            return Verdict(
                "retry" if stage == POST_RUN else "stop",
                sentence,
                BUILT_IN,
                BUILT_IN,
                False,
            )
        signals = self.signals_at(stage, seen)
        raised = self._raised_by(stage, signals)
        session = str(seen.get("session") or "")
        for gate in self.gates:
            # A Gate before anything leaves reads the answer too: it leaves.
            if gate.stage != stage and not (
                stage == POST_RUN and gate.stage == IN_FLIGHT
            ):
                continue
            held = holds(gate.when, signals.values)
            if held is None:
                # A signal it reads is missing: neither branch is known.
                continue
            verdict = self._gate_verdict(
                gate, signals, raised, held=held, session=session
            )
            if verdict is not None:
                return verdict
        return PROCEED

    def preflight(self, seen: Mapping[str, Any]) -> List[Verdict]:
        """What the checks decide at a session's start: one verdict per check.

        The built-in check first — nothing shaped like a credential in what
        the agent tells its model (its instructions, its modes', its
        profiles'; a stop, never a retry: there is no answer to ask again
        for) — then each preflight Guard it names, run on its agent spec and on
        ``seen`` (``prompt``: what the session was opened with;
        ``organization``: its organization's contexts, when known;
        ``subject`` and ``authorize``: who launched it and the Shield's
        authorizer for them, which the Policy's rules are read for). A Guard
        whose signal is raised fails: a stop, with the Gate that reads the
        signal named when the agent names one, the Guard alone
        otherwise — there is nothing to retry before the first turn.

        What it runs without because its organization disabled a context is
        kept with them, each a verdict of no check's that lets it proceed.
        """
        from agent_runtimes.agents.frames import NO_ORGANIZATION, frames_left_out

        verdicts: List[Verdict] = [
            Verdict("proceed", sentence)
            for sentence in frames_left_out(
                self.app.context, seen.get("organization") or NO_ORGANIZATION
            )
        ]
        # What its organization, team or person changed: a guard turned off,
        # a skill withheld; and a guard they require that cannot run, which stops it.
        verdicts.extend(Verdict("proceed", sentence) for sentence in self.permitted)
        verdicts.extend(
            Verdict("stop", sentence, "", "", False) for sentence in self.refused
        )
        found = credentials_in(instructions_of(self.app))
        verdicts.append(
            Verdict(
                "stop",
                f"The instructions hold {found[0]}: nothing sensitive is given to its model.",
                BUILT_IN,
                BUILT_IN,
                False,
            )
            if found
            else Verdict(
                "proceed", "Nothing sensitive in its instructions.", "", BUILT_IN, True
            )
        )
        for guard in self.guards:
            if PREFLIGHT not in (guard.stages or []):
                continue
            signals = Signals()
            EXECUTORS[guard.id](guard, self.app, PREFLIGHT, seen, signals)
            raised = [name for name, value in signals.values.items() if value is True]
            if not raised:
                verdicts.append(
                    Verdict("proceed", f"{guard.name} passed.", "", guard.id, True)
                )
                continue
            because = "; ".join(
                text for name in raised if (text := signals.because.get(name, ""))
            )
            gate = next(
                (
                    gate
                    for gate in self.gates
                    if gate.stage == PREFLIGHT
                    and any(name in gate.when for name in raised)
                    and holds(gate.when, signals.values)
                ),
                None,
            )
            verdicts.append(
                Verdict(
                    "stop",
                    f"{gate.name if gate else guard.name}: {because or ', '.join(raised)}.",
                    gate.id if gate else "",
                    guard.id,
                    False,
                )
            )
        return verdicts


def _session_key(ctx: Any) -> str:
    """The session a check runs in, as its record names it."""
    found = getattr(ctx, "conversation_id", None) or getattr(ctx, "run_id", None)
    return str(found or "run")


def _judge(method: str) -> str:
    return {"cog": "a Cog", "human": "a person"}.get(method, f"the `{method}` method")


Ask = Callable[[str, Dict[str, Any], str], Awaitable[None]]

#: Told that a person is asked: the tool, and why, in a sentence.
Notify = Callable[[str, str], Awaitable[None]]


@dataclass
class AgentChecksCapability(AbstractCapability[Any]):
    """Run an agent's checks at the start, on every tool call and on the answer."""

    checks: AgentChecks

    agent_id: Optional[str] = None

    agentspec_uid: str = ""
    """The agent as the platform knows it, when it does."""

    ask: Optional[Ask] = None
    """How a person is asked, when a Gate says so: the tool-approval path when unsaid."""

    decide: Optional[Callable[[str, Dict[str, Any], Optional[str]], Any]] = None
    """The rules' decision on a call, which some Guards read."""

    server_of: Optional[Callable[[Any], Optional[str]]] = None
    """The MCP server a run's tool is of, as the rules tell it: given to `decide`."""

    record: Optional[Callable[[str, Verdict], None]] = None
    """Told of every verdict that does not let a step pass, by stage."""

    notify: Optional[Notify] = None
    """Told when a person is asked through the tool-approval path: the
    agent's channels."""

    answered: Optional[Answered] = None
    """Told what came of asking a person: the record's approval."""

    organization: Optional[Any] = None
    """The contexts of the organization it belongs to (`OrganizationFrames`),
    which the Required Frame Guard reads; none known when unsaid."""

    subject: Optional[Callable[[], Any]] = None
    """Who launched the session, as the Shield names a subject
    (`agent_shield.policy.Subject`), read at the session's start: the
    Permission Guard checks it against its Policy's rules. Nobody when unsaid."""

    authorize: Optional[Any] = None
    """The Shield's authorize hook for that subject (`hook_for`), which a
    class the Policy lists under ``authorize`` is put to; none means every
    such class is refused."""

    permissions: Optional[Callable[[], Any]] = None
    """The skills and guards rules of its organization, teams and person
    (`agent_permissions`), read again at each session's start: the checks
    are made again with them, so a running agent takes a changed rule at
    its next session, and a read that fails refuses the start with its
    sentence. Read once, when it was made, when unsaid."""

    _preflighted: Set[str] = field(default_factory=set, init=False, repr=False)

    async def before_run(self, ctx: RunContext[Any]) -> None:
        for sentence in self.checks.unexecuted:
            logger.warning("%s: %s", self.checks.app.id, sentence)

    async def preflight(self, session: str, prompt: Any = None) -> None:
        """Run the checks of a session's start, once per session.

        Every verdict of a Guard is recorded, passed or failed; the built-in
        check's when it fails. A session one check stops is not preflighted:
        its next turn is checked, and stopped, again.

        Raises
        ------
        AgentCheckBlockedError
            With the sentences of every check that failed.
        """
        if session in self._preflighted:
            return
        if self.permissions is not None:
            await self._read_permissions()
        verdicts = self.checks.preflight(
            {
                "prompt": prompt,
                "organization": self.organization,
                "subject": self.subject() if self.subject is not None else None,
                "authorize": self.authorize,
            }
        )
        if self.record is not None:
            for verdict in verdicts:
                if verdict.guard != BUILT_IN or verdict.action != "proceed":
                    self.record(PREFLIGHT, verdict)
        failed = [verdict for verdict in verdicts if verdict.action != "proceed"]
        if failed:
            raise AgentCheckBlockedError(
                " ".join(verdict.sentence for verdict in failed)
            )
        self._preflighted.add(session)

    async def _read_permissions(self) -> None:
        """The checks made again with the rules read now; a read that fails refuses the start."""
        import asyncio

        from agent_runtimes.guardrails.agent_permissions import (
            PermissionsUnavailable,
            withhold_again,
        )

        assert self.permissions is not None
        try:
            permissions = await asyncio.to_thread(self.permissions)
        except PermissionsUnavailable as unavailable:
            sentence = str(unavailable)
            if self.record is not None:
                self.record(PREFLIGHT, Verdict("stop", sentence, "", "", False))
            raise AgentCheckBlockedError(sentence) from None
        made = AgentChecks.of(
            self.checks.app, permissions, withhold_again(self.agent_id, permissions)
        )
        made.retried = self.checks.retried
        self.checks = made

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        # The session's start, before its model is first asked: after every
        # capability's `before_run`, so the record is open to its entries.
        prompt = ctx.prompt if isinstance(ctx.prompt, str) else None
        await self.preflight(str(ctx.conversation_id or ctx.run_id or "run"), prompt)
        return request_context

    async def before_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        seen: Dict[str, Any] = {
            "tool": call.tool_name,
            "args": args,
            "session": _session_key(ctx),
        }
        if self.decide is not None:
            try:
                seen["decision"] = self.decide(
                    call.tool_name,
                    args,
                    self.server_of(tool_def) if self.server_of else None,
                ).decision
            except Exception:  # noqa: BLE001 - a Guard that cannot read the rules reads nothing
                pass
        verdict = self.checks.verdict_at(IN_FLIGHT, seen)
        if verdict.action != "proceed" and self.record is not None:
            self.record(IN_FLIGHT, verdict)
        if verdict.action == "retry":
            raise ModelRetry(verdict.sentence)
        if verdict.action == "ask":
            await asked_and_answered(
                self._ask(call.tool_name, args, verdict.sentence),
                call.tool_name,
                verdict.sentence,
                self.answered,
            )
            return args
        if verdict.action == "stop":
            raise AgentCheckBlockedError(verdict.sentence)
        return args

    async def _ask(self, tool_name: str, args: Dict[str, Any], sentence: str) -> None:
        if self.ask is not None:
            await self.ask(tool_name, args, sentence)
            return
        from agent_runtimes.guardrails.tool_approvals import (
            ToolApprovalConfig,
            ToolApprovalManager,
        )

        if self.notify is not None:
            await self.notify(tool_name, sentence)
        config = ToolApprovalConfig.from_env()
        config.agent_id = self.agent_id or config.agent_id
        await ToolApprovalManager(config).request_and_wait(
            tool_name=tool_name,
            tool_args={
                **{key: str(value)[:500] for key, value in args.items()},
                # Whose, and why: a Gate asks as a rule does.
                **_marks_of(self.checks.app.id, self.agentspec_uid, sentence),
            },
        )

    async def wrap_run_event_stream(
        self, ctx: RunContext[Any], *, stream: AsyncIterable[AgentStreamEvent]
    ) -> AsyncIterable[AgentStreamEvent]:
        """What is shown as it streams, credentials withheld.

        Text is let through up to its last whitespace: a credential is one
        run of characters, so it is never cut in two — and a key block is
        withheld from its first line, to its end.
        """
        raw: Dict[int, str] = {}
        shown: Dict[int, str] = {}

        def safe(index: int, final: bool) -> str:
            text = raw.get(index, "")
            if not final:
                cut = max(text.rfind(" "), text.rfind("\n"), text.rfind("\t")) + 1
                # A block that has begun is held until it has ended.
                begun = text.rfind("-----BEGIN")
                if begun >= 0 and not _PRIVATE_KEY_END.search(text, begun):
                    cut = min(cut, begun)
                text = text[:cut]
            red = redact(text)
            done = shown.get(index, "")
            if not red.startswith(done) or len(red) <= len(done):
                return ""
            shown[index] = red
            return red[len(done) :]

        try:
            async for event in stream:
                if isinstance(event, PartStartEvent) and isinstance(
                    event.part, TextPart
                ):
                    raw[event.index] = event.part.content
                    shown[event.index] = ""
                    yield replace(
                        event,
                        part=replace(event.part, content=safe(event.index, False)),
                    )
                elif (
                    isinstance(event, PartDeltaEvent)
                    and isinstance(event.delta, TextPartDelta)
                    and event.index in raw
                ):
                    raw[event.index] += event.delta.content_delta
                    more = safe(event.index, False)
                    if more:
                        yield replace(
                            event, delta=replace(event.delta, content_delta=more)
                        )
                elif isinstance(event, PartEndEvent) and event.index in raw:
                    rest = safe(event.index, True)
                    if rest:
                        yield PartDeltaEvent(
                            index=event.index, delta=TextPartDelta(content_delta=rest)
                        )
                    if isinstance(event.part, TextPart):
                        yield replace(
                            event,
                            part=replace(
                                event.part, content=redact(event.part.content)
                            ),
                        )
                    else:
                        yield event
                    raw.pop(event.index, None)
                else:
                    yield event
        finally:
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()

    async def after_output_process(
        self, ctx: RunContext[Any], *, output_context: Any, output: Any
    ) -> Any:
        verdict = self.checks.verdict_at(
            POST_RUN, {"output": output, "session": _session_key(ctx)}
        )
        if verdict.action != "proceed" and self.record is not None:
            self.record(POST_RUN, verdict)
        if verdict.action == "retry":
            raise ModelRetry(f"{verdict.sentence} Answer again without it.")
        if verdict.action in ("stop", "ask"):
            # An answer is not a call to approve: one that a Gate stops is not given.
            raise AgentCheckBlockedError(verdict.sentence)
        return output


__all__ = [
    "AgentCheckBlockedError",
    "AgentChecks",
    "AgentChecksCapability",
    "BUILT_IN",
    "EXECUTORS",
    "CLASS_KINDS",
    "Verdict",
    "credentials_in",
    "instructions_of",
    "classes_needed",
    "personal_data_in",
    "redact",
    "holds",
]


def _marks_of(app_id: str, agentspec_uid: str, sentence: str) -> Dict[str, str]:
    """A Gate's approval marked as a rule's is, with `_check` for its sentence."""
    from agent_runtimes.agents.enforcement import approval_marks

    marks = approval_marks(app_id, agentspec_uid, sentence)
    marks["_check"] = marks.pop("_rule")
    return marks
