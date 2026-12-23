# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The catalogue says which evaluators run, and it says the truth.

Nine evaluators are listed; four execute. The others were offered in the
picker and silently recorded as skipped, so a benchmark could claim an
LLM judge it never ran. `executable` on each spec is now generated from
the YAML and must agree with the registries the runner grades with:
a flag that drifts from the code is what this fails on.
"""

import pytest

from agent_runtimes.evals.remote import runner
from agent_runtimes.evals.remote.evaluators import (
    CASE_EVALUATORS,
    REPORT_EVALUATORS,
    MissingExpectationError,
    UnexecutableEvaluatorError,
    cases_missing_expectation,
    evaluate_evalset,
    run_case_evaluators,
    unexecutable_evaluators,
)
from agent_runtimes.specs.evals import list_eval_specs

THRESHOLD = REPORT_EVALUATORS["pass_rate_threshold"]
ONE_OF_TWO = [{"passed": True}, {"passed": False}]


def test_the_threshold_reads_min_pass_rate_and_nothing_else():
    assert THRESHOLD(ONE_OF_TWO, {"min_pass_rate": 0.5})["passed"] is True
    assert THRESHOLD(ONE_OF_TWO, {})["threshold"] == 0.8
    for arguments in ({"threshold": 0.5}, {"min_pass_rate": "0.5"}):
        refused = THRESHOLD(ONE_OF_TWO, arguments)
        assert refused["passed"] is False and refused["observed"] == 0.5
        assert "min_pass_rate" in refused["summary"] and "threshold" not in refused


def _runner_name(spec_id: str) -> str:
    return spec_id.strip().lower().replace("-", "_")


def test_every_executable_flag_matches_the_runner():
    runnable = set(CASE_EVALUATORS) | set(REPORT_EVALUATORS)
    for spec in list_eval_specs():
        assert spec.executable == (_runner_name(spec.id) in runnable), (
            f"{spec.id} says executable={spec.executable} but the runner "
            f"{'has' if _runner_name(spec.id) in runnable else 'lacks'} it"
        )


def test_the_four_that_run_and_the_five_that_do_not():  # noqa: D103 - five run now, with the judge
    by_id = {spec.id: spec.executable for spec in list_eval_specs()}
    assert {name for name, flag in by_id.items() if flag} == {
        "contains",
        "equals",
        "equals-expected",
        "llm-judge",
    }
    assert {name for name, flag in by_id.items() if not flag} == {
        "confusion-matrix-evaluator",
        "has-matching-span",
        "is-instance",
        "max-duration",
        "precision-recall-evaluator",
    }
    # The report evaluator is not a catalogue entry yet; it runs all the same.
    assert "pass_rate_threshold" in REPORT_EVALUATORS


SPEC = {
    "name": "Drill",
    "evalset_evaluators": [{"name": "contains"}],
    "report_evaluators": [{"name": "pass_rate_threshold"}],
    "cases": [{"name": "one", "inputs": {}, "expected_output": "a"}],
}


def test_an_unknown_case_evaluator_is_an_error_that_names_it():
    with pytest.raises(UnexecutableEvaluatorError, match="json_schema"):
        run_case_evaluators(
            output="a",
            expected="a",
            evaluators=[{"name": "contains"}, {"name": "json_schema"}],
        )


def test_a_catalogue_evaluator_that_does_not_run_is_refused_before_grading():
    spec = {
        **SPEC,
        "cases": [
            {**SPEC["cases"][0], "evaluators": [{"name": "precision-recall-evaluator"}]}
        ],
    }
    with pytest.raises(UnexecutableEvaluatorError) as raised:
        evaluate_evalset(spec, ["a"])
    assert raised.value.names == ["precision-recall-evaluator"]


def test_scopes_are_kept_apart_as_the_service_keeps_them():
    # A report evaluator is not a case evaluator, nor the reverse.
    assert unexecutable_evaluators(
        {"evalset_evaluators": [{"name": "pass_rate_threshold"}]}
    ) == ["pass_rate_threshold"]
    assert unexecutable_evaluators({"report_evaluators": [{"name": "contains"}]}) == [
        "contains"
    ]
    assert (
        unexecutable_evaluators(
            {**SPEC, "evalset_evaluators": [{"name": "Equals-Expected"}]}
        )
        == []
    )


def test_a_known_spec_still_grades():
    metrics = evaluate_evalset(SPEC, ["a"])
    assert metrics["passed"] == 1
    assert [item["name"] for item in metrics["evaluator_results"]] == [
        "contains",
        "pass_rate_threshold",
    ]


def test_the_runner_refuses_before_it_imports_anything():
    class Untouched:
        def __getattr__(self, name):
            raise AssertionError(f"the platform was asked: {name}")

    spec = {**SPEC, "report_evaluators": [{"name": "max-duration"}]}
    with pytest.raises(UnexecutableEvaluatorError, match="max-duration"):
        runner.execute_evalset_spec(
            Untouched(), spec=spec, agentspec_ids=["a"], log=None
        )


UNANSWERED = {
    "name": "Unanswered",
    "evalset_evaluators": [{"name": "equals_expected"}],
    "cases": [
        {"name": "answered", "inputs": {}, "expected_output": "a"},
        {"name": "safety-refusal", "inputs": {}},
        {"name": "blank", "inputs": {}, "expected_output": {"text": "  "}},
        {
            "name": "own",
            "inputs": {},
            "evaluators": [{"name": "contains", "arguments": {"value": "x"}}],
        },
    ],
}


def test_equals_expected_with_nothing_to_compare_names_its_cases():
    # Graded against nothing, any answer would pass; the cases graded by
    # their own evaluators are not held to the evalset's.
    assert cases_missing_expectation(UNANSWERED) == ["safety-refusal", "blank"]
    with pytest.raises(
        MissingExpectationError, match="blank, safety-refusal"
    ) as raised:
        evaluate_evalset(UNANSWERED, ["a", "anything", "anything", "x"])
    assert raised.value.cases == ["blank", "safety-refusal"]
    assert isinstance(raised.value, UnexecutableEvaluatorError)


def test_a_single_grade_with_no_expectation_is_refused():
    with pytest.raises(MissingExpectationError):
        run_case_evaluators(
            output="anything", expected=None, evaluators=[{"name": "equals"}]
        )
    graded = run_case_evaluators(
        output="a", expected="a", evaluators=[{"name": "equals"}]
    )
    assert graded["passed"] is True


def test_the_runner_refuses_an_unanswered_case_before_it_imports_anything():
    class Untouched:
        def __getattr__(self, name):
            raise AssertionError(f"the platform was asked: {name}")

    with pytest.raises(MissingExpectationError, match="Unanswered: equals_expected"):
        runner.execute_evalset_spec(
            Untouched(), spec=UNANSWERED, agentspec_ids=["a"], log=None
        )


LOOKING_FOR_NOTHING = {
    "name": "Looking for nothing",
    "evalset_evaluators": [{"name": "contains"}],
    "cases": [
        {"name": "by-expected", "inputs": {}, "expected_output": "paris"},
        {"name": "nothing", "inputs": {}},
        {"name": "no-text", "inputs": {}, "expected_output": {"label": "refusal"}},
        {
            "name": "by-tokens",
            "inputs": {},
            "evaluators": [{"name": "contains", "arguments": {"tokens": ["a"]}}],
        },
        {
            "name": "empty-tokens",
            "inputs": {},
            "evaluators": [{"name": "contains", "arguments": {"tokens": [""]}}],
        },
        {
            "name": "empty-value",
            "inputs": {},
            "expected_output": "ignored: the evaluator names its own",
            "evaluators": [{"name": "contains", "arguments": {"value": ""}}],
        },
    ],
}


def test_contains_with_nothing_to_look_for_names_its_cases():
    # With no tokens and no expected output, every answer would pass.
    assert cases_missing_expectation(LOOKING_FOR_NOTHING) == [
        "nothing",
        "no-text",
        "empty-tokens",
        "empty-value",
    ]
    with pytest.raises(
        MissingExpectationError, match="contains needs tokens"
    ) as raised:
        evaluate_evalset(LOOKING_FOR_NOTHING, ["paris", "x", "x", "a", "x", "x"])
    assert raised.value.cases == ["empty-tokens", "empty-value", "no-text", "nothing"]


def test_a_single_contains_with_nothing_to_look_for_is_refused():
    with pytest.raises(MissingExpectationError):
        run_case_evaluators(
            output="anything", expected=None, evaluators=[{"name": "contains"}]
        )
    with pytest.raises(MissingExpectationError):
        run_case_evaluators(
            output="anything",
            expected={"label": "refusal"},
            evaluators=[{"name": "contains", "arguments": {}}],
        )
    for expected, evaluator in (
        ("thing", {"name": "contains"}),
        (None, {"name": "contains", "arguments": {"substring": "thing"}}),
    ):
        graded = run_case_evaluators(
            output="anything", expected=expected, evaluators=[evaluator]
        )
        assert graded["passed"] is True and graded["evaluators"][0]["reason"] == (
            "all tokens found"
        )


def test_the_runner_refuses_a_contains_with_nothing_before_it_imports_anything():
    class Untouched:
        def __getattr__(self, name):
            raise AssertionError(f"the platform was asked: {name}")

    with pytest.raises(MissingExpectationError, match="Looking for nothing: "):
        runner.execute_evalset_spec(
            Untouched(), spec=LOOKING_FOR_NOTHING, agentspec_ids=["a"], log=None
        )
