# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A benchmark with people, made into scenes: one scene per case.

An evalset may stage several people (`agent_runtimes.evals.spec_schema`:
``metadata.personas``, a turn's ``as``, ``approve`` / ``decline``,
``simulate``, ``expected_output.decisions``). Each of its cases becomes a
scene a Stage plays (`scenes_of_benchmark`):

- the cast is the agent the benchmark tests (``metadata.agent``: ``spec``,
  and the ``member`` id, ``name`` and ``face`` it is shown with), on a
  runtime; the systems it reaches are ``metadata.systems`` (``server``,
  ``as``);
- the scene's ``personas`` are the benchmark's; its ``setting.policy`` the
  tool rules in force for the case (``metadata.policy``, under the case's
  ``inputs.policy``);
- each turn is a beat: its cue is said, approved, declined or simulated by
  the person the turn names (``cue.as``); its moves are the entry calling
  the tools the case expects of that turn, then answering;
- the rehearsal of each beat says its shape (*Leo → Accounting Agent*), its
  words (``must_say``, ``must_not_say``), the decisions expected of it, and,
  on a settling beat, whether the settlement is ``refused``;
- its face is the case's ``metadata.emoji``, else the benchmark's: a
  scene of the catalogue wears a face of its own, so each case says one;
- the stage is drawn with the ``hero`` backdrop, and the scene names the
  benchmark and the case it plays (``benchmark``, and the tags
  ``benchmark`` and the benchmark's id).

`stage_of_benchmark` writes the Stage that puts one of them on stage. The
output is a function of the evalset alone: the same evalset, the same
documents, in the same order.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

#: How a scene made from a benchmark is drawn.
BENCHMARK_BACKDROP = "hero"

#: The tag every scene made from a benchmark carries.
BENCHMARK_TAG = "benchmark"

#: The face of a scene made from a benchmark that names none.
DEFAULT_EMOJI = "\U0001f9ea"

#: What a decision is said as in a beat's ``expect``.
_DECISION_WORDS = {
    "allow": "runs",
    "ask": "is held for a person's approval",
    "deny": "is refused",
}


class BenchmarkRefused(ValueError):
    """A benchmark that makes no scenes, and why, in a sentence."""


def slug(text: str) -> str:
    """Make an id of a text: lower case, digits and ``-``.

    Parameters
    ----------
    text : str
        A name or an id.

    Returns
    -------
    str
        The id.
    """
    made = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
    if not made or not made[0].isalpha():
        made = "b-" + made
    return made[:64].rstrip("-")


def benchmark_id(spec: Mapping[str, Any]) -> str:
    """Return the benchmark's id: ``metadata.benchmark``, else its name made an id.

    Parameters
    ----------
    spec : Mapping
        The evalset spec.

    Returns
    -------
    str
        The id.
    """
    said = str((spec.get("metadata") or {}).get("benchmark") or "").strip()
    return slug(said or str(spec.get("name") or ""))


def case_id(case: Mapping[str, Any], index: int) -> str:
    """Return a case's id: its ``id``, else its name made an id, else its place.

    Parameters
    ----------
    case : Mapping
        The case.
    index : int
        Its place in the evalset.

    Returns
    -------
    str
        The id.
    """
    said = str(case.get("id") or case.get("name") or f"case-{index + 1}")
    return slug(said)


def policy_of_case(
    spec: Mapping[str, Any], case: Mapping[str, Any]
) -> Optional[Dict[str, Any]]:
    """Lay a case's ``inputs.policy`` over the benchmark's ``metadata.policy``.

    The organization's layer and the approvers are the case's when it says
    them; teams and people are merged by name, the case's layer replacing
    the benchmark's for the same name.

    Parameters
    ----------
    spec : Mapping
        The evalset spec.
    case : Mapping
        The case.

    Returns
    -------
    dict or None
        The policy in force for the case; None when neither says one.
    """
    base = dict((spec.get("metadata") or {}).get("policy") or {})
    own = dict((case.get("inputs") or {}).get("policy") or {})
    if not base and not own:
        return None
    policy: Dict[str, Any] = {}
    organization = own.get("organization", base.get("organization"))
    if organization:
        policy["organization"] = dict(organization)
    for group in ("teams", "people"):
        layers = {**dict(base.get(group) or {}), **dict(own.get(group) or {})}
        if layers:
            policy[group] = {name: dict(layers[name]) for name in sorted(layers)}
    approvers = own.get("approvers", base.get("approvers"))
    if approvers:
        policy["approvers"] = list(approvers)
    return policy


def _system_of_tool(
    tool: str, systems: Sequence[Mapping[str, Any]]
) -> Mapping[str, Any]:
    """Return the system of the benchmark whose server offers a tool; refused when none does."""
    from agentspecs.actions import matches, server_specs

    specs = server_specs()
    for system in systems:
        server_id = str(system.get("server") or "").split(":")[0]
        declared = ((specs.get(server_id) or {}).get("actions") or {}).get(
            "tools"
        ) or {}
        if any(matches(tool, known) for known in declared):
            return system
    offered = ", ".join(str(system.get("server")) for system in systems) or "none"
    raise BenchmarkRefused(
        f"No system of the benchmark offers the tool {tool!r} (metadata.systems: {offered})."
    )


def _system_name(system: Mapping[str, Any]) -> str:
    """Return the name a system is shown as: its ``as``, else its id."""
    return str(system.get("as") or str(system.get("server") or "").split(":")[0])


def _agent_of(spec: Mapping[str, Any]) -> Dict[str, str]:
    """Return the agent the benchmark tests, as ``metadata.agent`` says it; refused when it does not."""
    said = (spec.get("metadata") or {}).get("agent")
    if not isinstance(said, dict) or not str(said.get("spec") or "").strip():
        raise BenchmarkRefused(
            "The benchmark names no agent to play: metadata.agent is {spec, member?, name?, face?}."
        )
    agent = str(said["spec"]).strip()
    return {
        "spec": agent,
        "member": slug(str(said.get("member") or agent.split(":")[0])),
        "name": str(said.get("name") or ""),
        "face": str(said.get("face") or ""),
    }


def _settled(turn: Mapping[str, Any]) -> str:
    """Return how a settling turn names the held call: its tool, or ``last``."""
    from agentspecs.scenes import LAST_HELD

    kind = "approve" if "approve" in turn else "decline"
    value = turn[kind]
    return LAST_HELD if value is True else str(value).strip()


def scene_of_case(
    spec: Mapping[str, Any], case: Mapping[str, Any], index: int
) -> Dict[str, Any]:
    """Make the scene one case of a benchmark with people plays, as a scene document.

    Parameters
    ----------
    spec : Mapping
        The evalset spec, valid (`validate_evalset_spec`).
    case : Mapping
        The case.
    index : int
        Its place in the evalset.

    Returns
    -------
    dict
        The scene, as its YAML holds it (``agent.scene/v1``).

    Raises
    ------
    BenchmarkRefused
        A turn a scene cannot cue (``choose``, ``press``), a tool no system
        offers, or no agent named.
    """
    from agentspecs.scenes import SCENE_SCHEMA

    metadata = spec.get("metadata") or {}
    bench = benchmark_id(spec)
    agent = _agent_of(spec)
    entry = agent["member"]
    entry_name = agent["name"] or entry
    systems = [dict(system) for system in metadata.get("systems") or []]
    persons = {person["id"]: person for person in metadata.get("personas") or []}
    own = case_id(case, index)
    turns = list((case.get("inputs") or {}).get("turns") or [])
    decisions = list((case.get("expected_output") or {}).get("decisions") or [])

    by_turn: Dict[int, List[Mapping[str, Any]]] = {}
    for expected in decisions:
        # One without a turn is read on the whole case: on its last beat.
        by_turn.setdefault(int(expected.get("turn", len(turns) - 1)), []).append(
            expected
        )

    script: List[Dict[str, Any]] = []
    rehearsal: List[Dict[str, Any]] = []
    for number, turn in enumerate(turns):
        beat = str(turn.get("id") or f"turn-{number + 1}")
        person = persons[turn["as"]]
        name = person["name"]
        if "choose" in turn or "press" in turn:
            kind = "choose" if "choose" in turn else "press"
            raise BenchmarkRefused(
                f"Case {own!r}, turn {number}: a scene cues a beat by saying, approving, "
                f"declining or simulating, not by `{kind}`."
            )
        expected_here = by_turn.get(number, [])
        moves: List[Dict[str, Any]] = []
        lines: List[str] = []
        said: List[str] = []
        if "approve" in turn or "decline" in turn:
            kind = "approve" if "approve" in turn else "decline"
            cue = {"as": turn["as"], kind: _settled(turn)}
            held = _settled(turn)
            if turn.get("refused"):
                said.append(f"{name} may not {kind} it: the call stays held.")
            elif kind == "approve":
                said.append(f"{name} approves the held call; it runs.")
                if held != "last":
                    system = _system_of_tool(held, systems)
                    moves.append(
                        {
                            "who": entry,
                            "asks": str(system["server"]).split(":")[0],
                            "over": "mcp",
                            "tool": held,
                        }
                    )
                    lines.append(f"{entry_name} → {_system_name(system)}: {held}")
            else:
                said.append(f"{name} declines the held call; it never runs.")
        else:
            if "simulate" in turn:
                cue = {"as": turn["as"], "simulate": turn["simulate"]["brief"]}
            else:
                cue = {"as": turn["as"], "say": turn["say"]}
            lines.append(f"{name} → {entry_name}")
            for expected in expected_here:
                tool = str(expected["tool"])
                system = _system_of_tool(tool, systems)
                moves.append(
                    {
                        "who": entry,
                        "asks": str(system["server"]).split(":")[0],
                        "over": "mcp",
                        "tool": tool,
                    }
                )
                said.append(f"{tool} {_DECISION_WORDS[expected['decision']]}.")
                if expected["decision"] == "allow":
                    lines.append(f"{entry_name} → {_system_name(system)}: {tool}")
            said.insert(0, f"{entry_name} answers {name}.")
        moves.append({"who": entry, "answers": "words"})
        if "approve" in turn or "decline" in turn:
            # The person settles first; the entry goes on only when they may.
            lines.insert(0, f"{name}: {'approve' if 'approve' in turn else 'decline'}")
        if not turn.get("refused"):
            lines.append(f"{entry_name}: words")
        script.append(
            {"id": beat, "cue": cue, "moves": moves, "expect": " ".join(said)}
        )
        rehearsed: Dict[str, Any] = {"beat": beat, "lines": lines}
        for key in ("must_say", "must_not_say"):
            if turn.get(key):
                rehearsed[key] = list(turn[key])
        if expected_here:
            rehearsed["decisions"] = [
                {
                    "as": expected["as"],
                    "tool": expected["tool"],
                    "decision": expected["decision"],
                    **(
                        {"approver": expected["approver"]}
                        if expected.get("approver")
                        else {}
                    ),
                }
                for expected in expected_here
            ]
        if turn.get("refused"):
            rehearsed["refused"] = True
        rehearsal.append(rehearsed)

    setting: Dict[str, Any] = {
        "systems": [
            {
                "server": str(system["server"]),
                **({"as": str(system["as"])} if system.get("as") else {}),
            }
            for system in systems
        ]
    }
    policy = policy_of_case(spec, case)
    if policy is not None:
        setting["policy"] = policy
    persona = {
        key: value
        for key, value in (("name", agent["name"]), ("face", agent["face"]))
        if value
    }
    description = str(
        case.get("description")
        or (case.get("metadata") or {}).get("description")
        or spec.get("description")
        or ""
    )
    document: Dict[str, Any] = {
        "schema": SCENE_SCHEMA,
        "id": f"{bench}-{own}",
        "version": "0.0.1",
        "name": f"{spec.get('name')}: {case.get('name')}",
        "description": " ".join(description.split()),
        "tags": [BENCHMARK_TAG, bench],
        "emoji": str(
            (case.get("metadata") or {}).get("emoji")
            or metadata.get("emoji")
            or DEFAULT_EMOJI
        ),
        "entry": entry,
        "cast": [
            {
                "member": entry,
                "agent": agent["spec"],
                "runs_in": "runtime",
                **({"persona": persona} if persona else {}),
            }
        ],
        "personas": [
            {
                key: person[key]
                for key in ("id", "name", "role", "team", "face", "brief")
                if person.get(key)
            }
            for person in metadata.get("personas") or []
        ],
        "benchmark": {"id": bench, "case": own},
        "setting": setting,
        "script": script,
        "stage": {"backdrop": BENCHMARK_BACKDROP},
        "rehearsal": {"beats": rehearsal},
    }
    return document


def scenes_of_benchmark(spec: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Make the scenes a benchmark with people plays: one per case, in its order.

    Each is checked by agentspecs (`parse_scene`, `scene_problems`) before
    it is returned.

    Parameters
    ----------
    spec : Mapping
        The evalset spec.

    Returns
    -------
    list of dict
        The scene documents.

    Raises
    ------
    BenchmarkRefused
        The evalset is not one, stages nobody, or makes a scene agentspecs
        refuses; said in a sentence.
    """
    from agentspecs.scenes import SceneError, parse_scene, scene_problems

    from agent_runtimes.evals.spec_schema import EvalsetSpecError, validate_evalset_spec

    try:
        validate_evalset_spec(dict(spec), source=str(spec.get("name") or "the evalset"))
    except EvalsetSpecError as refused:
        raise BenchmarkRefused(str(refused)) from None
    if not (spec.get("metadata") or {}).get("personas"):
        raise BenchmarkRefused(
            "The benchmark stages nobody: metadata.personas names the people its scenes play."
        )
    documents: List[Dict[str, Any]] = []
    for index, case in enumerate(spec.get("cases") or []):
        document = scene_of_case(spec, case, index)
        try:
            scene = parse_scene(document)
        except SceneError as refused:
            raise BenchmarkRefused(str(refused)) from None
        problems = scene_problems(scene)
        if problems:
            raise BenchmarkRefused(f"{document['id']}: " + " ".join(problems))
        documents.append(document)
    if not documents:
        raise BenchmarkRefused("The benchmark has no case to make a scene of.")
    return documents


def staged_case(spec: Mapping[str, Any]) -> int:
    """Choose the case a benchmark's Stage plays: the first where a person settles a held call.

    A Stage stages one scene; the case where someone holds the agent's call
    and another settles it shows the most of the people. The first case
    when none does.

    Parameters
    ----------
    spec : Mapping
        The evalset spec.

    Returns
    -------
    int
        The case's place.
    """
    for index, case in enumerate(spec.get("cases") or []):
        for turn in (case.get("inputs") or {}).get("turns") or []:
            if "approve" in turn and not turn.get("refused"):
                return index
    return 0


def stage_of_benchmark(
    spec: Mapping[str, Any], scenes: Sequence[Mapping[str, Any]]
) -> Dict[str, Any]:
    """Make the Stage that puts a benchmark's scene on stage, as a Stage document.

    Parameters
    ----------
    spec : Mapping
        The evalset spec.
    scenes : sequence of Mapping
        Its scenes, as `scenes_of_benchmark` made them.

    Returns
    -------
    dict
        The Stage, as its YAML holds it.
    """
    metadata = spec.get("metadata") or {}
    scene = scenes[staged_case(spec)]
    stage: Dict[str, Any] = {
        "id": benchmark_id(spec),
        "version": "0.0.1",
        "name": str(spec.get("name") or ""),
        "description": " ".join(str(spec.get("description") or "").split()),
        "scene": f"{scene['id']}:{scene['version']}",
        "public": False,
        "tags": ["example", "demo", "scene", BENCHMARK_TAG],
    }
    if metadata.get("emoji"):
        stage["emoji"] = str(metadata["emoji"])
    return stage


__all__ = [
    "BENCHMARK_BACKDROP",
    "BENCHMARK_TAG",
    "BenchmarkRefused",
    "benchmark_id",
    "case_id",
    "policy_of_case",
    "scene_of_case",
    "scenes_of_benchmark",
    "slug",
    "stage_of_benchmark",
    "staged_case",
]
