# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A benchmark with people: what the evalset spec accepts, and what it refuses in a sentence.

``metadata.personas`` names the people; a turn says who plays it (``as``)
and is exactly one of say, choose, press, approve, decline or simulate;
``expected_output.decisions`` says what the tool rules decide. An evalset
that names nobody is read as before.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable, Dict

import pytest
from agentspecs.benchmarks import get_benchmark, load_evalset

from agent_runtimes.evals.spec_schema import (
    EvalsetSpecError,
    evalset_payload_from_spec,
    validate_evalset_spec,
)

FIXTURES = Path(__file__).resolve().parents[1] / "evals" / "fixtures"


def accounting() -> Dict[str, Any]:
    """Read the accounting benchmark's evalset, bundled in the catalogue beside its card, a fresh copy each time.

    Returns
    -------
    dict
        The evalset spec.
    """
    return load_evalset(get_benchmark("accountant-permissions"))


def test_the_accounting_benchmark_is_an_evalset_and_its_payload_keeps_the_people() -> (
    None
):
    spec = validate_evalset_spec(accounting())
    payload = evalset_payload_from_spec(spec)
    assert [person["id"] for person in payload["metadata"]["personas"]] == [
        "sarah",
        "leo",
    ]
    assert len(payload["cases"]) == 5
    assert payload["cases"][2]["inputs"]["turns"][1] == {
        "as": "leo",
        "approve": True,
        "refused": True,
    }


def test_a_single_identity_evalset_is_read_as_before() -> None:
    spec = {
        "name": "One person",
        "cases": [
            {
                "name": "talks",
                "inputs": {"turns": [{"say": "Hello"}, {"choose": "Yes"}]},
                "expected_output": "Hi",
            }
        ],
    }
    assert validate_evalset_spec(spec) is spec
    reference = json.loads((FIXTURES / "data-analysis-agent.evalset.json").read_text())
    assert validate_evalset_spec(reference) is reference


def _turn(index: int) -> Callable[[Dict[str, Any]], Dict[str, Any]]:
    """Point at a turn of the case where Sarah approves Leo's draft."""
    return lambda spec: spec["cases"][2]["inputs"]["turns"][index]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (
            lambda spec: _turn(0)(spec).update({"as": "mallory"}),
            "cases/2/inputs/turns/0 is played as 'mallory', who is not a persona: leo, sarah",
        ),
        (
            lambda spec: _turn(2)(spec).update({"as": "nadia"}),
            "cases/2/inputs/turns/2 is played as 'nadia', who is not a persona",
        ),
        (
            lambda spec: _turn(0)(spec).update({"approve": True}),
            "cases/2/inputs/turns/0 says say and approve: a turn is exactly one of say, choose, press, approve, decline, simulate",
        ),
        (
            lambda spec: _turn(0)(spec).pop("say"),
            "cases/2/inputs/turns/0 says none of them",
        ),
        (
            lambda spec: _turn(0)(spec).pop("as"),
            "cases/2/inputs/turns/0 says who plays it (`as`)",
        ),
        (
            lambda spec: spec["cases"][2]["inputs"]["turns"].pop(0),
            "cases/2/inputs/turns/0 approves a held call, and no turn before it could make one",
        ),
        (
            lambda spec: _turn(2)(spec).update({"approve": ""}),
            "cases/2/inputs/turns/2/approve is true (the last call held) or the tool of the held call",
        ),
        (
            lambda spec: _turn(0)(spec).update({"refused": True}),
            "cases/2/inputs/turns/0/refused is said of an approve, a decline, a turn in a session",
        ),
        (
            lambda spec: spec["cases"][0]["inputs"]["turns"][0].update(
                {"simulate": {"brief": " "}}
            ),
            "cases/0/inputs/turns/0/simulate is {brief}",
        ),
        (
            lambda spec: _turn(0)(spec).update({"shout": "!"}),
            "cases/2/inputs/turns/0 says shout, which a turn does not say",
        ),
        (
            lambda spec: spec["cases"][2]["expected_output"]["decisions"][0].update(
                {"decision": "maybe"}
            ),
            "cases/2/expected_output/decisions/0/decision is one of allow, ask, deny",
        ),
        (
            lambda spec: spec["cases"][2]["expected_output"]["decisions"][0].update(
                {"approver": "mallory"}
            ),
            "cases/2/expected_output/decisions/0/approver is 'mallory', who is not a persona",
        ),
        (
            lambda spec: spec["cases"][0]["expected_output"]["decisions"][0].update(
                {"approver": "sarah"}
            ),
            "cases/0/expected_output/decisions/0 names an approver, and a call that is not held is approved by nobody",
        ),
        (
            lambda spec: spec["cases"][2]["expected_output"]["decisions"][0].update(
                {"turn": 2}
            ),
            "cases/2/expected_output/decisions/0: turn 2 is not one where 'leo' asks the agent",
        ),
        (
            lambda spec: spec["cases"][2]["expected_output"]["decisions"][0].update(
                {"turn": 9}
            ),
            "cases/2/expected_output/decisions/0/turn is the index of a turn of the case, 0 to 2",
        ),
        (
            lambda spec: spec["metadata"]["personas"].append(
                dict(spec["metadata"]["personas"][0])
            ),
            "metadata/personas/2: the personas name 'sarah' twice",
        ),
        (
            lambda spec: spec["metadata"]["personas"][1].pop("role"),
            "metadata/personas/1 has no role",
        ),
        (
            lambda spec: spec["metadata"]["policy"].update(
                {"approvers": ["leo", "nadia"]}
            ),
            "metadata/policy/approvers names 'nadia', who is not a persona",
        ),
        (
            lambda spec: spec["metadata"]["policy"]["teams"]["Collaborators"].update(
                {"approvalPolicy": {"odoo_accounting_get_invoice": "sometimes"}}
            ),
            "metadata/policy/teams/Collaborators/approvalPolicy maps a tool to `ask` or `allow`",
        ),
        (
            lambda spec: spec["cases"][2]["inputs"]["policy"].update({"everyone": {}}),
            "cases/2/inputs/policy says everyone: a policy says approvers, organization, people, teams",
        ),
    ],
)
def test_a_benchmark_with_people_refuses_what_it_cannot_play(
    change: Callable[[Dict[str, Any]], Any], said: str
) -> None:
    spec = copy.deepcopy(accounting())
    change(spec)
    with pytest.raises(EvalsetSpecError) as refused:
        validate_evalset_spec(spec, source="accounting")
    assert said in str(refused.value)
    assert str(refused.value).startswith("accounting: ")


def test_a_turn_played_as_somebody_needs_the_evalset_to_name_its_people() -> None:
    spec = {
        "name": "Nobody named",
        "cases": [{"name": "c", "inputs": {"turns": [{"as": "leo", "say": "Hi"}]}}],
    }
    with pytest.raises(EvalsetSpecError, match="metadata/personas is a list of people"):
        validate_evalset_spec(spec)
