# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The evalset spec, frozen.

An ``*.evalset.json`` file is what the CLI, the SDK, the GitHub Action and
the UI's import all turn into a ``POST /evalsets``. This is their
agreement written down: a spec
that validates here creates the same evalset from any of them, and a spec
that does not is refused before a request is made, with the path that is
wrong.

Cases carry their own evaluators; the evalset carries evalset-level and
report-level evaluators; ``schema`` and ``metadata`` are free documents the
spec's author owns. Nothing here renames a field: the keys are the API's.

@module agent_runtimes.evals.spec_schema
"""

from __future__ import annotations

import re
from typing import Any

__all__ = [
    "EVALSET_SPEC_SCHEMA",
    "EvalsetSpecError",
    "validate_evalset_spec",
    "evalset_payload_from_spec",
    "persona_problem",
    "report_arguments_problem",
    "BenchmarkNeedsStage",
    "refuse_people",
]

_EVALUATOR_REF = {
    "type": "object",
    "required": ["name"],
    "properties": {
        "name": {"type": "string", "minLength": 1},
        "arguments": {"type": "object"},
        "config": {"type": "object"},
    },
}

_CASE = {
    "type": "object",
    "required": ["name"],
    "properties": {
        "id": {"type": "string"},
        "name": {"type": "string", "minLength": 1},
        "inputs": {"type": ["object", "string"]},
        "expected_output": {},
        "evaluators": {"type": "array", "items": _EVALUATOR_REF},
        "metadata": {"type": "object"},
    },
}

#: JSON Schema (draft 2020-12) of an evalset spec file.
EVALSET_SPEC_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://datalayer.ai/schemas/evalset-spec.json",
    "title": "Datalayer evalset spec",
    "type": "object",
    "required": ["name"],
    "properties": {
        "name": {"type": "string", "minLength": 1},
        "description": {"type": "string"},
        "run_environment": {"type": "string", "enum": ["ui", "sdk"]},
        "kind": {"type": "string", "enum": ["batch", "interactive"]},
        "category": {
            "type": "string",
            "enum": ["data", "coding", "tool-use", "model", "visual", "performance"],
        },
        "tags": {"type": "array", "items": {"type": "string"}},
        "metadata": {"type": "object"},
        "schema": {"type": "object"},
        "evalset_evaluators": {"type": "array", "items": _EVALUATOR_REF},
        "report_evaluators": {"type": "array", "items": _EVALUATOR_REF},
        "cases": {"type": "array", "items": _CASE},
        "is_public": {"type": "boolean"},
    },
}


class EvalsetSpecError(ValueError):
    """A spec that is not an evalset spec, and where it went wrong."""


def validate_evalset_spec(spec: Any, *, source: str = "spec") -> dict[str, Any]:
    """Validate a loaded spec and return it.

    Raises :class:`EvalsetSpecError` naming the JSON path of the first
    problem, so a CI log says which case or which field to fix.
    """
    if not isinstance(spec, dict):
        raise EvalsetSpecError(f"{source}: an evalset spec is a JSON object")
    # Imported here, where a spec is validated: jsonschema loads its format
    # grammars when imported (0.7 s), and this module is imported by the
    # `evals` command group every `datalayer` command registers at start.
    import jsonschema

    validator = jsonschema.Draft202012Validator(EVALSET_SPEC_SCHEMA)
    errors = sorted(
        validator.iter_errors(spec), key=lambda error: list(error.absolute_path)
    )
    if errors:
        first = errors[0]
        path = "/".join(str(part) for part in first.absolute_path) or "(root)"
        raise EvalsetSpecError(f"{source}: {path}: {first.message}")
    problem = persona_problem(spec) or _report_evaluators_problem(spec)
    if problem:
        raise EvalsetSpecError(f"{source}: {problem}")
    return spec


# --- the report evaluators' arguments ----------------------------------------------

#: What each report evaluator takes; one not listed is not checked here.
REPORT_ARGUMENTS: dict[str, frozenset[str]] = {
    "pass_rate_threshold": frozenset({"min_pass_rate"}),
}


def report_arguments_problem(name: str, arguments: dict[str, Any]) -> str:
    """What is wrong with a report evaluator's arguments, in a sentence; empty when nothing is.

    An argument it does not take would leave its default in force unsaid.
    """
    known = REPORT_ARGUMENTS.get(name.strip().lower().replace("-", "_"))
    if known is None:
        return ""
    unknown = sorted(set(arguments) - known)
    if unknown:
        return f"{name} does not take {', '.join(unknown)}: it takes {', '.join(sorted(known))}"
    rate = arguments.get("min_pass_rate", 0)
    if isinstance(rate, bool) or not isinstance(rate, (int, float)):
        return f"{name}: min_pass_rate is a number from 0 to 1, not {rate!r}"
    if not 0 <= rate <= 1:
        return f"{name}: min_pass_rate is a number from 0 to 1, not {rate!r}"
    return ""


def _report_evaluators_problem(spec: dict[str, Any]) -> str:
    """What is wrong with the report evaluators' arguments, as a path and a sentence, or empty."""
    for index, evaluator in enumerate(spec.get("report_evaluators") or []):
        said = report_arguments_problem(
            evaluator["name"],
            evaluator.get("arguments") or evaluator.get("config") or {},
        )
        if said:
            return f"report_evaluators/{index}: {said}"
    return ""


# --- a benchmark with people -------------------------------------------------------
#
# An evalset may stage several people: ``metadata.personas`` names them, each
# turn of a case's ``inputs.turns`` says who plays it (``as``), and two kinds of
# turn join ``say``, ``choose`` and ``press``: ``approve`` and ``decline``, a
# person settling the call the agent holds (the last one held, or the one
# whose tool they name). A turn may give a ``simulate: {brief}`` instead of
# ``say``: a model plays the person from the brief. A case expects
# ``expected_output.decisions``, each ``{turn?, as, tool, decision,
# approver?}``, and a turn may carry ``must_say`` / ``must_not_say``. The
# tool rules in force, when it is played on this machine, are
# ``metadata.policy``, laid under a case's own ``inputs.policy``.
#
# An evalset that names no persona and no turn that uses them is read as
# before: one identity, nothing more checked here.

#: The kinds of turn, exactly one per turn.
TURN_KINDS = ("say", "choose", "press", "approve", "decline", "simulate")

#: The kinds of turn a person settles a held call with.
SETTLING_KINDS = ("approve", "decline")

#: What a turn may hold beside its kind.
TURN_KEYS = frozenset(
    {*TURN_KINDS, "as", "payload", "must_say", "must_not_say", "refused", "id"}
)

#: What the tool rules may decide of a call.
DECISIONS = ("allow", "ask", "deny")

#: The keys of a person, and of a policy.
PERSONA_KEYS = frozenset({"id", "name", "role", "team", "face", "brief"})
POLICY_KEYS = frozenset({"organization", "teams", "people", "approvers"})
RULE_KEYS = frozenset({"toolDenylist", "toolAllowlist", "approvalPolicy"})

_PERSONA_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")


def _uses_persons(spec: dict[str, Any]) -> bool:
    """Whether the evalset stages people: personas named, or a turn that needs them."""
    if "personas" in (spec.get("metadata") or {}):
        return True
    for case in spec.get("cases") or []:
        inputs = case.get("inputs") if isinstance(case, dict) else None
        turns = inputs.get("turns") if isinstance(inputs, dict) else None
        for turn in turns if isinstance(turns, list) else []:
            if isinstance(turn, dict) and any(
                key in turn
                for key in ("as", "approve", "decline", "simulate", "refused")
            ):
                return True
        expected = case.get("expected_output") if isinstance(case, dict) else None
        if isinstance(expected, dict) and "decisions" in expected:
            return True
    return False


class BenchmarkNeedsStage(ValueError):
    """A benchmark with people, given to what runs cases as one identity."""


def refuse_people(spec: dict[str, Any]) -> None:
    """Refuse to launch a benchmark that stages people, naming the command that plays it.

    A launch asks every case as one identity and settles no held call; the
    cases of such a benchmark carry no evaluator, so they would pass unchecked.

    Raises :class:`BenchmarkNeedsStage` when the evalset stages people.
    """
    if not _uses_persons(spec):
        return
    metadata = spec.get("metadata") or {}
    stage = str(metadata.get("benchmark") or "").split(":")[0] or "<stage>"
    raise BenchmarkNeedsStage(
        f"The benchmark {spec.get('name') or stage} is played by several people, each in "
        "their own name; a launch has one identity and would pass its cases unchecked. "
        f"Play it as a Stage: agent-runtimes stages rehearse {stage}"
    )


def _rules_problem(rules: Any, where: str) -> str:
    """What is wrong with a layer of tool rules, or empty."""
    if not isinstance(rules, dict):
        return f"{where} is a layer of tool rules: a mapping"
    unknown = sorted(set(rules) - RULE_KEYS)
    if unknown:
        return f"{where} says {', '.join(unknown)}: a layer says {', '.join(sorted(RULE_KEYS))}"
    for key in ("toolDenylist", "toolAllowlist"):
        listed = rules.get(key, [])
        if not isinstance(listed, list) or not all(
            isinstance(tool, str) and tool for tool in listed
        ):
            return f"{where}/{key} is a list of tools"
    approvals = rules.get("approvalPolicy", {})
    if not isinstance(approvals, dict) or any(
        word not in ("ask", "allow") for word in approvals.values()
    ):
        return f"{where}/approvalPolicy maps a tool to `ask` or `allow`"
    return ""


def _policy_problem(policy: Any, where: str, persons: set[str]) -> str:
    """What is wrong with a policy, or empty."""
    if not isinstance(policy, dict):
        return f"{where} is a mapping of layers"
    unknown = sorted(set(policy) - POLICY_KEYS)
    if unknown:
        return f"{where} says {', '.join(unknown)}: a policy says {', '.join(sorted(POLICY_KEYS))}"
    if "organization" in policy:
        said = _rules_problem(policy["organization"], f"{where}/organization")
        if said:
            return said
    for group in ("teams", "people"):
        layers = policy.get(group, {})
        if not isinstance(layers, dict):
            return f"{where}/{group} maps a name to its layer"
        for name, rules in layers.items():
            said = _rules_problem(rules, f"{where}/{group}/{name}")
            if said:
                return said
            if group == "people" and name not in persons:
                return f"{where}/people names '{name}', who is not a persona"
    approvers = policy.get("approvers", [])
    if not isinstance(approvers, list):
        return f"{where}/approvers is a list of personas"
    for person in approvers:
        if person not in persons:
            return f"{where}/approvers names '{person}', who is not a persona"
    return ""


def _personas_problem(personas: Any) -> tuple[str, set[str]]:
    """What is wrong with ``metadata.personas``, or empty; and their ids."""
    if not isinstance(personas, list) or not personas:
        return "metadata/personas is a list of people, at least one", set()
    ids: set[str] = set()
    for index, person in enumerate(personas):
        where = f"metadata/personas/{index}"
        if not isinstance(person, dict):
            return f"{where} is a person: {{id, name, role, team?, face?}}", ids
        unknown = sorted(set(person) - PERSONA_KEYS)
        if unknown:
            return (
                f"{where} says {', '.join(unknown)}: a person says id, name, role, team, face, brief",
                ids,
            )
        for key in ("id", "name", "role"):
            if not isinstance(person.get(key), str) or not person[key].strip():
                return f"{where} has no {key}", ids
        if not _PERSONA_ID.match(person["id"]):
            return (
                f"{where}: {person['id']!r} is not an id: lower case, digits and `-`",
                ids,
            )
        if person["id"] in ids:
            return f"{where}: the personas name '{person['id']}' twice", ids
        ids.add(person["id"])
    return "", ids


def _turn_problem(
    turn: Any, where: str, persons: set[str], held: bool
) -> tuple[str, str]:
    """What is wrong with one turn, or empty; and its kind."""
    if not isinstance(turn, dict):
        return f"{where} is a turn: a mapping", ""
    unknown = sorted(set(turn) - TURN_KEYS)
    if unknown:
        return f"{where} says {', '.join(unknown)}, which a turn does not say", ""
    kinds = [kind for kind in TURN_KINDS if kind in turn]
    if len(kinds) != 1:
        named = " and ".join(kinds) if kinds else "none of them"
        return (
            f"{where} says {named}: a turn is exactly one of {', '.join(TURN_KINDS)}",
            "",
        )
    kind = kinds[0]
    person = turn.get("as")
    if person is None:
        return f"{where} says who plays it (`as`): the evalset has personas", kind
    if person not in persons:
        return (
            f"{where} is played as '{person}', who is not a persona: {', '.join(sorted(persons))}",
            kind,
        )
    value = turn[kind]
    if kind in SETTLING_KINDS:
        if value is not True and not (isinstance(value, str) and value.strip()):
            return (
                f"{where}/{kind} is true (the last call held) or the tool of the held call",
                kind,
            )
        if not held:
            return (
                f"{where} {kind}s a held call, and no turn before it could make one",
                kind,
            )
    elif kind == "simulate":
        if (
            not isinstance(value, dict)
            or set(value) != {"brief"}
            or not isinstance(value["brief"], str)
            or not value["brief"].strip()
        ):
            return (
                f"{where}/simulate is {{brief}}: what the person wants, in words",
                kind,
            )
    elif kind in ("say", "choose", "press"):
        if not isinstance(value, str) or not value.strip():
            return f"{where}/{kind} is words", kind
    if "refused" in turn and (
        kind not in SETTLING_KINDS or not isinstance(turn["refused"], bool)
    ):
        return (
            f"{where}/refused is said of an approve or a decline: whether the person may not settle it",
            kind,
        )
    for key in ("must_say", "must_not_say"):
        words = turn.get(key, [])
        if not isinstance(words, list) or not all(
            isinstance(word, str) and word for word in words
        ):
            return f"{where}/{key} is a list of words", kind
    return "", kind


def _decisions_problem(
    decisions: Any,
    where: str,
    persons: set[str],
    turns: list[dict[str, Any]],
    kinds: list[str],
) -> str:
    """What is wrong with a case's expected decisions, or empty."""
    if not isinstance(decisions, list):
        return f"{where} is a list of decisions"
    for index, expected in enumerate(decisions):
        here = f"{where}/{index}"
        if not isinstance(expected, dict):
            return f"{here} is {{turn?, as, tool, decision, approver?}}"
        unknown = sorted(set(expected) - {"turn", "as", "tool", "decision", "approver"})
        if unknown:
            return f"{here} says {', '.join(unknown)}: a decision says turn, as, tool, decision, approver"
        if expected.get("as") not in persons:
            return f"{here} is of '{expected.get('as')}', who is not a persona"
        if not isinstance(expected.get("tool"), str) or not expected["tool"].strip():
            return f"{here} names no tool"
        if expected.get("decision") not in DECISIONS:
            return f"{here}/decision is one of {', '.join(DECISIONS)}"
        approver = expected.get("approver")
        if approver is not None:
            if expected["decision"] != "ask":
                return f"{here} names an approver, and a call that is not held is approved by nobody"
            if approver not in persons:
                return f"{here}/approver is '{approver}', who is not a persona"
        if "turn" in expected:
            turn = expected["turn"]
            if (
                not isinstance(turn, int)
                or isinstance(turn, bool)
                or not 0 <= turn < len(turns)
            ):
                return f"{here}/turn is the index of a turn of the case, 0 to {len(turns) - 1}"
            if kinds[turn] in SETTLING_KINDS or turns[turn].get("as") != expected["as"]:
                return f"{here}: turn {turn} is not one where '{expected['as']}' asks the agent"
    return ""


def persona_problem(spec: dict[str, Any]) -> str:
    """What is wrong with the people of an evalset, as a path and a sentence; empty when nothing is.

    An evalset that stages nobody (no ``metadata.personas``, no turn that
    needs them) is left as it is.
    """
    if not _uses_persons(spec):
        return ""
    metadata = spec.get("metadata") or {}
    said, persons = _personas_problem(metadata.get("personas"))
    if said:
        return said
    if "policy" in metadata:
        said = _policy_problem(metadata["policy"], "metadata/policy", persons)
        if said:
            return said
    for number, case in enumerate(spec.get("cases") or []):
        where = f"cases/{number}"
        inputs = case.get("inputs")
        if (
            not isinstance(inputs, dict)
            or not isinstance(inputs.get("turns"), list)
            or not inputs["turns"]
        ):
            return f"{where}/inputs/turns: a case with people plays turns"
        if "policy" in inputs:
            said = _policy_problem(inputs["policy"], f"{where}/inputs/policy", persons)
            if said:
                return said
        kinds: list[str] = []
        held = False
        for index, turn in enumerate(inputs["turns"]):
            said, kind = _turn_problem(
                turn, f"{where}/inputs/turns/{index}", persons, held
            )
            if said:
                return said
            kinds.append(kind)
            held = held or kind in ("say", "simulate", "choose", "press")
        expected = case.get("expected_output")
        if expected is not None:
            if not isinstance(expected, dict):
                return f"{where}/expected_output is a mapping with people"
            if "decisions" in expected:
                said = _decisions_problem(
                    expected["decisions"],
                    f"{where}/expected_output/decisions",
                    persons,
                    inputs["turns"],
                    kinds,
                )
                if said:
                    return said
    return ""


def evalset_payload_from_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """The ``POST /evalsets`` body a valid spec becomes.

    The SDK's ``evals_create_eval_from_spec``, the UI's import and the
    service's ``POST /evalsets/import`` all derive the same body from the
    same spec through this function, which is what makes them identical.
    """
    validate_evalset_spec(spec)
    return {
        "name": str(spec.get("name") or "").strip(),
        "description": str(spec.get("description") or ""),
        "run_environment": str(spec.get("run_environment") or "sdk"),
        "kind": str(spec.get("kind") or "batch"),
        "schema": dict(spec.get("schema") or {}),
        "evalset_evaluators": [
            dict(item) for item in (spec.get("evalset_evaluators") or [])
        ],
        "report_evaluators": [
            dict(item) for item in (spec.get("report_evaluators") or [])
        ],
        "tags": [str(tag) for tag in (spec.get("tags") or []) if str(tag).strip()],
        "metadata": dict(spec.get("metadata") or {}),
        "cases": [dict(item) for item in (spec.get("cases") or [])],
    }
