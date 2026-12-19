# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A benchmark with people made into scenes: one per case, the same files each time.

The catalogue's accounting scenes and Stage are what ``agent scenes
from-benchmark`` writes of the accounting benchmark: the golden files. A
scene with people says who cues each beat, what each beat expects of the
tool rules, and refuses, in a sentence, a person it does not name.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict

import pytest
import yaml
from agentspecs import scenes as agentspecs_scenes
from agentspecs.scenes import SceneError, parse_scene, scene_problems
from agentspecs.stages import check_stage, get_stage
from typer.testing import CliRunner

from agent_runtimes.agent.scenes.benchmark import (
    BenchmarkRefused,
    scenes_of_benchmark,
    stage_of_benchmark,
)
from agent_runtimes.commands.scenes import app, benchmark_yaml
from agent_runtimes.specs.scenes import SCENE_CATALOGUE as GENERATED

FIXTURES = Path(__file__).resolve().parents[1] / "evals" / "fixtures"
ACCOUNTING = FIXTURES / "accounting-permissions.evalset.json"
SCENES = Path(agentspecs_scenes.__file__).parent
STAGES = SCENES.parent / "stages"

CASES = [
    "leo-reads-an-invoice",
    "leo-drafts-before-the-grant",
    "leo-drafts-after-the-grant",
    "posting-stays-off-for-leo",
    "sarah-posts",
]


def accounting() -> Dict[str, Any]:
    """Read the accounting benchmark, a fresh copy each time.

    Returns
    -------
    dict
        The evalset spec.
    """
    return json.loads(ACCOUNTING.read_text())


def test_each_case_is_a_scene_of_the_benchmark_in_its_order() -> None:
    documents = scenes_of_benchmark(accounting())
    assert [document["id"] for document in documents] == [
        f"accounting-permissions-{case}" for case in CASES
    ]
    for document, case in zip(documents, CASES):
        assert document["benchmark"] == {"id": "accounting-permissions", "case": case}
        assert document["tags"] == ["benchmark", "accounting-permissions"]
        assert document["stage"] == {"backdrop": "hero"}
        assert [person["id"] for person in document["personas"]] == ["sarah", "leo"]


def test_the_same_benchmark_writes_the_same_files_the_catalogue_holds(
    tmp_path: Path,
) -> None:
    first = tmp_path / "scenes"
    result = CliRunner().invoke(
        app, ["from-benchmark", str(ACCOUNTING), "--out", str(first), "--stage"]
    )
    assert result.exit_code == 0, result.output
    again = tmp_path / "again"
    CliRunner().invoke(app, ["from-benchmark", str(ACCOUNTING), "--out", str(again)])
    for case in CASES:
        name = f"accounting-permissions-{case}.yaml"
        written = (first / name).read_text()
        assert written == (again / name).read_text()
        # The golden file: what the catalogue keeps is what the command writes.
        assert written == (SCENES / name).read_text(), name
    staged = (tmp_path / "stages" / "accounting-permissions.yaml").read_text()
    assert staged == (STAGES / "accounting-permissions.yaml").read_text()


def test_a_turn_becomes_a_beat_cued_by_its_person_with_what_the_rules_should_decide() -> (
    None
):
    documents = scenes_of_benchmark(accounting())
    held = parse_scene(documents[2])
    assert [beat.cue.said_by for beat in held.script] == ["leo", "leo", "sarah"]
    assert held.script[0].cue.say == "Draft the December accrual entry."
    assert (held.script[1].cue.approve, held.script[1].cue.held_tool) == ("last", "")
    assert held.script[2].cue.held_tool == "odoo_accounting_create_draft_journal_entry"
    first, leos, sarahs = held.rehearsal.beats
    assert first.lines == ["Leo → Accounting Agent", "Accounting Agent: words"]
    [decision] = first.decisions
    assert (
        decision.person,
        decision.tool,
        decision.decision.value,
        decision.approver,
    ) == (
        "leo",
        "odoo_accounting_create_draft_journal_entry",
        "ask",
        "sarah",
    )
    assert leos.refused and leos.lines == ["Leo: approve"]
    assert sarahs.lines == [
        "Sarah: approve",
        "Accounting Agent → Odoo: odoo_accounting_create_draft_journal_entry",
        "Accounting Agent: words",
    ]
    assert held.setting.policy.approvers == ["sarah"]
    assert held.setting.policy.teams["Collaborators"]["approvalPolicy"] == {
        "odoo_accounting_create_draft_journal_entry": "ask"
    }
    # The case's own policy over the benchmark's: before the grant, reading only.
    before = parse_scene(documents[1])
    assert before.setting.policy.teams["Collaborators"] == {
        "toolAllowlist": ["odoo_accounting_get_invoice"]
    }
    # A simulated person: the brief is the cue.
    reads = parse_scene(documents[0])
    assert reads.script[0].cue.simulate.startswith("Show me invoice INV/2026/0114")
    assert scene_problems(held) == []


def test_the_benchmarks_stage_stages_the_case_where_one_person_settles_anothers_call() -> (
    None
):
    spec = accounting()
    stage = stage_of_benchmark(spec, scenes_of_benchmark(spec))
    assert stage["scene"] == "accounting-permissions-leo-drafts-after-the-grant:0.0.1"
    assert stage["emoji"] == "🧮"
    assert stage["tags"] == ["example", "demo", "scene", "benchmark"]
    kept = get_stage("accounting-permissions")
    assert kept is not None and check_stage(kept) is kept
    assert (
        GENERATED["accounting-permissions-leo-drafts-after-the-grant"].personas[0].name
        == "Sarah"
    )


def test_the_generated_catalogue_keeps_the_people_and_leaves_other_scenes_as_they_were() -> (
    None
):
    held = GENERATED["accounting-permissions-leo-drafts-after-the-grant"]
    assert held.script[1].cue.said_by == "leo" and held.script[1].cue.approve == "last"
    assert held.rehearsal.beats[1].refused is True
    assert held.rehearsal.beats[0].decisions[0].approver == "sarah"
    assert (
        held.benchmark is not None
        and held.benchmark.case == "leo-drafts-after-the-grant"
    )
    plain = GENERATED["sales-and-accounting"]
    assert plain.personas == [] and plain.benchmark is None
    assert plain.setting.policy is None
    assert all(beat.cue.said_by == "" for beat in plain.script)


def test_a_benchmark_that_stages_nobody_or_presses_is_refused_in_a_sentence() -> None:
    spec = accounting()
    del spec["metadata"]["agent"]
    with pytest.raises(BenchmarkRefused, match="names no agent to play"):
        scenes_of_benchmark(spec)
    pressed = accounting()
    pressed["cases"][1]["inputs"]["turns"][0] = {"as": "leo", "press": "Draft"}
    with pytest.raises(BenchmarkRefused, match="not by `press`"):
        scenes_of_benchmark(pressed)
    unknown = accounting()
    unknown["cases"][4]["expected_output"]["decisions"][0]["tool"] = "pay_the_bill"
    with pytest.raises(
        BenchmarkRefused,
        match="No system of the benchmark offers the tool 'pay_the_bill'",
    ):
        scenes_of_benchmark(unknown)
    nobody = {
        "name": "Nobody",
        "cases": [{"name": "c", "inputs": {"turns": [{"say": "Hi"}]}}],
    }
    with pytest.raises(BenchmarkRefused, match="stages nobody"):
        scenes_of_benchmark(nobody)


def test_the_command_says_why_a_benchmark_makes_no_scene(tmp_path: Path) -> None:
    spec = accounting()
    spec["cases"][2]["inputs"]["turns"][2]["as"] = "nadia"
    path = tmp_path / "broken.evalset.json"
    path.write_text(json.dumps(spec))
    result = CliRunner().invoke(
        app, ["from-benchmark", str(path), "--out", str(tmp_path)]
    )
    assert result.exit_code == 1
    assert "who is not a persona" in result.output
    assert not list(tmp_path.glob("*.yaml"))


def _scene_with_people() -> Dict[str, Any]:
    """Return the held-draft scene as plain data, to change."""
    return copy.deepcopy(scenes_of_benchmark(accounting())[2])


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (
            lambda scene: scene["script"][0]["cue"].update({"as": "nadia"}),
            "the cue of beat 'turn-1' names 'nadia', who is not among the personas",
        ),
        (
            lambda scene: scene["script"].pop(0),
            "beat 'turn-2' approves a held call, and no beat before it could make one",
        ),
        (
            lambda scene: scene["script"][1]["cue"].pop("as"),
            "a cue that says `approve` says who does it (`as`)",
        ),
        (
            lambda scene: scene["script"][0]["cue"].update({"approve": "last"}),
            "a cue is one of `say`, `schedule`, `event`, `approve`, `decline` or `simulate`",
        ),
        (
            lambda scene: scene["rehearsal"]["beats"][0]["decisions"][0].update(
                {"approver": "nadia"}
            ),
            "the rehearsal of 'turn-1' names 'nadia', who is not among the personas",
        ),
        (
            lambda scene: scene["rehearsal"]["beats"][0]["decisions"][0].update(
                {"decision": "allow"}
            ),
            "an approver settles a held call",
        ),
        (
            lambda scene: scene["rehearsal"]["beats"][0].update({"refused": True}),
            "the rehearsal of 'turn-1' expects a settlement refused, and its cue settles nothing",
        ),
        (
            lambda scene: scene["personas"].append(dict(scene["personas"][0])),
            "the personas name 'sarah' twice",
        ),
        (
            lambda scene: scene["setting"]["policy"]["teams"]["Collaborators"].update(
                {"approvalPolicy": {"odoo_accounting_get_invoice": "never"}}
            ),
            "`approvalPolicy` says 'never'",
        ),
        (
            lambda scene: scene["setting"]["policy"].update({"approvers": ["nadia"]}),
            "the policy names 'nadia', who is not among the personas",
        ),
    ],
)
def test_a_scene_with_people_refuses_what_names_nobody_of_them(
    change: Any, said: str
) -> None:
    scene = _scene_with_people()
    change(scene)
    with pytest.raises(SceneError) as refused:
        parse_scene(scene)
    assert said in str(refused.value)


def test_a_cue_said_as_somebody_needs_the_scene_to_have_people() -> None:
    scene = _scene_with_people()
    scene.pop("personas")
    del scene["setting"]["policy"]
    for beat in scene["rehearsal"]["beats"]:
        beat.pop("decisions", None)
    with pytest.raises(SceneError, match="the scene has no `personas`"):
        parse_scene(scene)


def test_the_line_grammar_reads_a_person_beside_the_audience() -> None:
    scene = parse_scene(_scene_with_people())
    assert scene_problems(scene) == []
    scene.rehearsal.beats[0].lines.append("Nadia → Accounting Agent")
    assert scene_problems(scene) == [
        "The rehearsal of 'turn-1' names 'Nadia', which is not on stage."
    ]


def test_a_scene_written_by_the_command_reads_back_as_the_same_scene() -> None:
    for document in scenes_of_benchmark(accounting()):
        text = benchmark_yaml(document, "accounting-permissions.evalset.json")
        again = yaml.safe_load(text)
        assert again == document
        assert agentspecs_scenes.dump_scene(parse_scene(again))["id"] == document["id"]
