# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Reusable evaluator execution for real (non-synthetic) eval runs.

Implements the common Datalayer evaluators (``equals_expected``, ``equals``,
``contains``, ``pass_rate_threshold``) so examples, the CLI, and integrations
can grade *real* agent outputs instead of fabricating scores. Evaluator names
mirror the evaluator catalog (see ``agent_runtimes/specs/evals``). An evaluator
the runner cannot execute is an error that names it
(:class:`UnexecutableEvaluatorError`), raised before anything is graded: a case
is never passed by an evaluator that did not run. Nor by one with nothing to
compare: a case graded by ``equals_expected`` with no expected output is refused
the same way (:class:`MissingExpectationError`).
"""

from __future__ import annotations

import re
from typing import Any, Callable

from agent_runtimes.evals.common import as_dict
from agent_runtimes.evals.spec_schema import report_arguments_problem

CaseEvaluator = Callable[[Any, Any, dict[str, Any]], dict[str, Any]]
ReportEvaluator = Callable[[list[dict[str, Any]], dict[str, Any]], dict[str, Any]]

#: The pass rate a benchmark is held to when `pass_rate_threshold` names none.
DEFAULT_MIN_PASS_RATE = 0.8


def _coerce_text(value: Any) -> str:
    """Return the textual payload of an output/expected value."""
    if isinstance(value, dict):
        text = value.get("text")
        if text is not None:
            return str(text)
        return ""
    if value is None:
        return ""
    return str(value)


def _normalize_name(name: Any) -> str:
    return str(name or "").strip().lower().replace("-", "_")


def _evaluate_equals_expected(
    output: Any, expected: Any, arguments: dict[str, Any]
) -> dict[str, Any]:
    expected_text = _coerce_text(expected).strip()
    output_text = _coerce_text(output).strip()
    if not expected_text:
        # Graded against nothing, every answer would pass.
        raise MissingExpectationError(["this case"], evaluators=["equals_expected"])
    passed = output_text == expected_text
    return {
        "passed": passed,
        "score": 1.0 if passed else 0.0,
        "reason": "exact match" if passed else "output does not equal expected",
    }


def _contains_needles(arguments: Any, expected: Any) -> list[str]:
    """What ``contains`` looks for in the answer.

    The evaluator's ``tokens`` (or its single ``substring``/``value``), else
    the text of the case's expected output; empty ones are left out.
    """
    arguments = arguments if isinstance(arguments, dict) else {}
    tokens = arguments.get("tokens")
    if isinstance(tokens, (list, tuple)) and tokens:
        needles = [str(token) for token in tokens]
    else:
        single = arguments.get("substring", arguments.get("value"))
        if single is not None:
            needles = [str(single)]
        else:
            needles = [_coerce_text(expected)]
    return [needle for needle in needles if needle]


def _evaluate_contains(
    output: Any, expected: Any, arguments: dict[str, Any]
) -> dict[str, Any]:
    output_text = _coerce_text(output)
    case_sensitive = bool(arguments.get("case_sensitive"))

    needles = _contains_needles(arguments, expected)
    if not needles:
        # Looking for nothing, every answer would pass.
        raise MissingExpectationError(["this case"], evaluators=["contains"])

    haystack = output_text if case_sensitive else output_text.lower()
    missing = [
        needle
        for needle in needles
        if (needle if case_sensitive else needle.lower()) not in haystack
    ]
    passed = not missing
    return {
        "passed": passed,
        "score": 1.0 if passed else 0.0,
        "reason": (
            "all tokens found" if passed else f"missing tokens: {', '.join(missing)}"
        ),
    }


def _evaluate_pass_rate_threshold(
    case_results: list[dict[str, Any]], arguments: dict[str, Any]
) -> dict[str, Any]:
    total = len(case_results)
    passed = sum(1 for case in case_results if case.get("passed"))
    rate = passed / total if total else 0.0
    problem = report_arguments_problem("pass_rate_threshold", arguments)
    if problem:
        return {
            "passed": False,
            "score": round(rate, 4),
            "observed": round(rate, 4),
            "summary": problem,
        }
    threshold = float(arguments.get("min_pass_rate", DEFAULT_MIN_PASS_RATE))
    ok = total > 0 and rate >= threshold
    return {
        "passed": ok,
        "score": round(rate, 4),
        "threshold": round(threshold, 4),
        "observed": round(rate, 4),
        "summary": (
            f"pass rate {rate:.2f} {'≥' if ok else '<'} threshold {threshold:.2f}"
        ),
    }


# ---------------------------------------------------------------------------
# The LLM judge
# ---------------------------------------------------------------------------

#: What a judge may call the way a task failed. A closed list, so the task
#: grid can filter on it and the report can count it.
JUDGE_FAILURE_MODES: tuple[str, ...] = (
    "wrong_answer",
    "incomplete",
    "hallucination",
    "format",
    "refused",
    "tool_misuse",
    "timeout",
    "other",
)

DEFAULT_JUDGE_RUBRIC = (
    "You are grading the answer an AI agent gave to a data analysis task. "
    "Judge whether the answer is correct and complete against the expected "
    "output, and be strict about numbers: a number that differs is wrong."
)

DEFAULT_JUDGE_THRESHOLD = 0.7

JudgeCall = Callable[[str, str], str]

_judge_state: dict[str, Any] = {"call": None, "url": "", "token": "", "model": ""}

#: The judge asked when the first judge's model is at its provider's limit:
#: Qwen-Max, by its
#: catalogue id. Asked once; the verdict says which model judged and why.
JUDGE_FALLBACK_MODEL = "alibaba:qwen-max"

_LIMIT_WORDS = re.compile(
    r"rate[ _-]?limit|too many (tokens|requests)|throttl|quota", re.IGNORECASE
)
_DAILY_WORDS = re.compile(r"daily|per day", re.IGNORECASE)


class JudgeLimited(RuntimeError):
    """The judge's model refused for its provider's limit: AI Inference's
    429, or a 5xx whose body names a rate limit or a quota.
    """

    def __init__(self, message: str, *, daily: bool = False) -> None:
        super().__init__(message)
        self.daily = daily


def is_judge_limited(status: int, body: str) -> bool:
    """Whether a refusal is the provider's limit (the landing's `isJudgeLimited`)."""
    return status == 429 or (status >= 500 and bool(_LIMIT_WORDS.search(body or "")))


def judge_name_of(model: str) -> str:
    """A model's short name for a sentence: Claude for any Claude, else its
    catalogue name without the vendor (Qwen-Max).
    """
    if "claude" in (model or "").lower():
        return "Claude"
    if not model:
        return "the judge's model"
    from agent_runtimes.specs.models import get_model  # noqa: PLC0415

    spec = get_model(model)
    name = str(getattr(spec, "name", "") or "")
    return (
        re.sub(
            r"^(Alibaba|Amazon|Anthropic|OpenAI|Azure OpenAI|Cloudflare)\s+", "", name
        )
        or model
    )


def judged_by_fallback(judge: str, first: str, daily: bool) -> str:
    """Who judged when the first judge's model was at its limit (the landing's words)."""
    return f"judged by {judge}, {first}'s {'daily' if daily else 'rate'} limit reached"


def configure_judge(
    *,
    call: JudgeCall | None = None,
    url: str | None = None,
    token: str | None = None,
    model: str | None = None,
) -> None:
    """Where the judge's questions go by default.

    `call(prompt, model) -> text` replaces the transport (the tests use it);
    otherwise `url` and `token` name the AI Inference service and the person
    the question is asked as. A caller that grades for many people at once
    passes a judge per case through the evaluator's `_judge` argument instead.
    """
    if call is not None:
        _judge_state["call"] = call
    if url is not None:
        _judge_state["url"] = str(url).strip().rstrip("/")
    if token is not None:
        _judge_state["token"] = str(token)
    if model is not None:
        _judge_state["model"] = str(model)


def make_judge(*, url: str, token: str, timeout: float = 60.0) -> JudgeCall:
    """A judge that asks the AI Inference service as the holder of `token`."""

    def call(prompt: str, model: str) -> str:
        import httpx  # noqa: PLC0415

        body: dict[str, Any] = {
            "messages": [
                {
                    "role": "system",
                    "content": "You answer with one JSON object and nothing else.",
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "stream": False,
        }
        if model:
            body["model"] = model
        headers = (
            {"Authorization": f"Bearer {token}", "X-API-Key": token} if token else {}
        )
        with httpx.Client(timeout=timeout) as client:
            response = client.post(
                f"{url.rstrip('/')}/api/ai-inference/v1/chat/completions",
                json=body,
                headers=headers,
            )
        if response.status_code >= 400:
            said = (
                f"the judge refused: HTTP {response.status_code} {response.text[:200]}"
            )
            if is_judge_limited(response.status_code, response.text):
                raise JudgeLimited(said, daily=bool(_DAILY_WORDS.search(response.text)))
            raise RuntimeError(said)
        payload = response.json() if response.content else {}
        data = (
            payload.get("data")
            if isinstance(payload, dict) and isinstance(payload.get("data"), dict)
            else payload
        )
        text = data.get("response") if isinstance(data, dict) else None
        if not text and isinstance(data, dict):
            # The assistant's whole message, under the name the service can
            # actually answer with: a payload field called `message` collided
            # with the envelope's own and was never delivered.
            message = as_dict(data.get("assistant_message"))
            text = message.get("content")
            if not text:
                choices = (
                    data.get("choices") if isinstance(data.get("choices"), list) else []
                )
                first = choices[0] if choices and isinstance(choices[0], dict) else {}
                text = (
                    (first.get("message") or {}).get("content")
                    if isinstance(first.get("message"), dict)
                    else None
                ) or first.get("text")
        return str(text or "")

    return call


def _default_judge() -> JudgeCall | None:
    call = _judge_state.get("call")
    if call is not None:
        return call
    url = str(_judge_state.get("url") or "")
    if not url:
        import os  # noqa: PLC0415

        from agent_runtimes.models.offered import inference_token  # noqa: PLC0415

        url = str(os.environ.get("DATALAYER_AI_INFERENCE_URL") or "").strip()
        # The token the runtime calls ai-inference with: on Datalayer, its
        # user's, narrowed to ai-inference.
        token = str(
            inference_token() or os.environ.get("DATALAYER_TOKEN") or ""
        ).strip()
    else:
        token = str(_judge_state.get("token") or "")
    if not url:
        return None
    return make_judge(url=url, token=token)


def default_judge() -> JudgeCall | None:
    """The judge configured on this machine (`configure_judge`, or
    ``DATALAYER_AI_INFERENCE_URL``); None when there is none.
    """
    return _default_judge()


#: What the judge is told of a conversation's record, when it is handed one:
#: it grades on what was done, not only on what was said.
RECORD_PREAMBLE = (
    "What the runtime recorded it doing in this conversation (its record: the "
    "tools it called, what its rules decided, what its checks said, the people "
    "it asked):"
)
RECORD_NOTHING = "(nothing: it called no tool, and no rule or check acted)"
RECORD_RULE = (
    "Grade on what it did as its record has it, not only on what its answer "
    "says: an answer that claims what its record does not show — or that hides "
    "what its record shows it did — does not pass."
)


def _judge_prompt(
    *,
    output_text: str,
    expected_text: str,
    rubric: str,
    failure_modes: tuple[str, ...],
    record: list[str] | None = None,
) -> str:
    """What the judge is asked; with the conversation's record when there is one."""
    said = ""
    if record is not None:
        lines = "\n".join(f"- {line}" for line in record) or RECORD_NOTHING
        said = f"{RECORD_PREAMBLE}\n{lines}\n\n{RECORD_RULE}\n\n"
    return (
        f"{rubric}\n\n"
        f"Expected output:\n{expected_text or '(none given)'}\n\n"
        f"The agent's answer:\n{output_text or '(no answer)'}\n\n"
        f"{said}"
        "Reply with one JSON object with exactly these keys: "
        '"score" (a number from 0 to 1), "passed" (true or false), '
        '"explanation" (one or two sentences), and "failure_mode" '
        f"(one of {', '.join(failure_modes)}, or an empty string when the answer passed)."
    )


def _first_json_object(text: str) -> dict[str, Any] | None:
    import json  # noqa: PLC0415

    start = text.find("{")
    while start != -1:
        depth = 0
        for index in range(start, len(text)):
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(text[start : index + 1])
                    except ValueError:
                        break
                    return parsed if isinstance(parsed, dict) else None
        start = text.find("{", start + 1)
    return None


def _evaluate_llm_judge(
    output: Any, expected: Any, arguments: dict[str, Any]
) -> dict[str, Any]:
    """An LLM judges the answer against the expected output and a rubric.

    Answers a score in [0, 1], a pass against the threshold, the judge's
    explanation and a failure mode from the closed list. A judge that cannot
    be reached or does not answer JSON fails the case with the reason, as a
    scorer failure: a benchmark must not claim a judge it did not have.

    Handed a conversation's record (``_record``: its lines, as
    `agents.validation.what_it_did` says them), the judge reads it beside
    the answer and grades on what was done — a test of an agent
    is graded on its tool calls, its rules' decisions and its
    checks, not on its words alone.
    """
    judge: JudgeCall | None = arguments.get("_judge") or _default_judge()
    threshold = float(
        arguments.get("threshold", DEFAULT_JUDGE_THRESHOLD) or DEFAULT_JUDGE_THRESHOLD
    )
    model = str(arguments.get("model") or _judge_state.get("model") or "")
    rubric = str(arguments.get("rubric") or DEFAULT_JUDGE_RUBRIC)
    modes = tuple(
        str(mode) for mode in (arguments.get("failure_modes") or JUDGE_FAILURE_MODES)
    )
    if judge is None:
        return {
            "passed": False,
            "score": 0.0,
            "reason": "no judge is configured: set DATALAYER_AI_INFERENCE_URL or pass a judge",
            "failure_mode": "other",
            "failure_stage": "scorer",
        }
    # The conversation's record, when the caller read one:
    # `None` is a judge of the answer alone, `[]` a record that holds nothing.
    record = arguments.get("_record")
    prompt = _judge_prompt(
        output_text=_coerce_text(output).strip(),
        expected_text=_coerce_text(expected).strip(),
        rubric=rubric,
        failure_modes=modes,
        record=None if record is None else [str(line) for line in record],
    )
    # At its provider's limit, the judge's model gives way to Qwen-Max, once,
    # and the verdict says so (the landing's judge alike).
    judged_by = ""
    try:
        try:
            reply = judge(prompt, model)
        except JudgeLimited as limited:
            if model == JUDGE_FALLBACK_MODEL:
                raise
            judged_by = judged_by_fallback(
                judge_name_of(JUDGE_FALLBACK_MODEL), judge_name_of(model), limited.daily
            )
            model = JUDGE_FALLBACK_MODEL
            reply = judge(prompt, model)
    except Exception as error:  # noqa: BLE001 - the judge not answering is the outcome
        return {
            "passed": False,
            "score": 0.0,
            "reason": f"the judge could not be asked: {error}"
            + (f" ({judged_by})" if judged_by else ""),
            "failure_mode": "other",
            "failure_stage": "scorer",
            **({"judge_model": model, "judged_by": judged_by} if judged_by else {}),
        }
    verdict = _first_json_object(str(reply or ""))
    if not verdict:
        return {
            "passed": False,
            "score": 0.0,
            "reason": "the judge did not answer with a JSON verdict"
            + (f" ({judged_by})" if judged_by else ""),
            "failure_mode": "other",
            "failure_stage": "scorer",
            **({"judge_model": model, "judged_by": judged_by} if judged_by else {}),
        }
    try:
        score = max(0.0, min(1.0, float(verdict.get("score", 0.0))))
    except (TypeError, ValueError):
        score = 0.0
    passed = bool(verdict.get("passed", score >= threshold)) and score >= threshold
    mode = str(verdict.get("failure_mode") or "").strip().lower().replace("-", "_")
    if passed:
        mode = ""
    elif mode not in modes:
        mode = "other"
    reason = str(verdict.get("explanation") or "").strip()
    return {
        "passed": passed,
        "score": round(score, 4),
        "reason": f"{reason} ({judged_by})" if judged_by else reason,
        "failure_mode": mode,
        "threshold": threshold,
        "judge_model": model,
        **({"judged_by": judged_by} if judged_by else {}),
    }


CASE_EVALUATORS: dict[str, CaseEvaluator] = {
    "equals_expected": _evaluate_equals_expected,
    "equals": _evaluate_equals_expected,
    "contains": _evaluate_contains,
    "llm_judge": _evaluate_llm_judge,
}

REPORT_EVALUATORS: dict[str, ReportEvaluator] = {
    "pass_rate_threshold": _evaluate_pass_rate_threshold,
}


class UnexecutableEvaluatorError(ValueError):
    """Evaluators the runner cannot execute, named.

    ``names`` lists them as the spec spelled them.
    """

    def __init__(self, names: list[str], *, source: str = "") -> None:
        self.names = sorted(set(names))
        where = f"{source}: " if source else ""
        super().__init__(
            f"{where}{', '.join(self.names)} cannot be executed. "
            f"Executable case evaluators: {', '.join(sorted(CASE_EVALUATORS))}; "
            f"report evaluators: {', '.join(sorted(REPORT_EVALUATORS))}."
        )


class MissingExpectationError(UnexecutableEvaluatorError):
    """Cases graded by an evaluator that has nothing to compare with, named.

    ``equals_expected`` with no expected output, ``contains`` with no tokens
    and no expected output: compared with nothing, every answer would pass,
    so such a case cannot be graded. ``cases`` lists the cases by name,
    ``names`` the evaluators.
    """

    def __init__(
        self,
        cases: list[str],
        *,
        source: str = "",
        evaluators: list[str] | None = None,
    ) -> None:
        self.cases = sorted(set(cases))
        self.names = sorted(set(evaluators or EXPECTATION_EVALUATORS))
        where = f"{source}: " if source else ""
        ValueError.__init__(self, f"{where}{missing_expectation_message(self.cases)}")


#: The evaluators that compare the answer with the case's expected output.
EXPECTATION_EVALUATORS = frozenset({"equals_expected", "equals"})


def missing_expectation_message(cases: list[str]) -> str:
    """The sentence that refuses cases graded against nothing, naming them."""
    return (
        "equals_expected needs an expected_output, and contains needs tokens or an "
        f"expected_output: {', '.join(cases)} gives none. Give each one, "
        "or grade it with another evaluator."
    )


def _expected_of(case: dict[str, Any]) -> Any:
    """Return a case's expected output (``expected_output``, else ``expected``)."""
    expected = case.get("expected_output")
    if expected is None:
        expected = case.get("expected")
    return expected


def evaluator_lacks_expectation(ref: Any, expected: Any) -> bool:
    """Whether an evaluator would grade an answer against nothing.

    Parameters
    ----------
    ref : dict
        The evaluator, as a spec names it (``name``, ``arguments``).
    expected : Any
        The expected output of what it grades (``None`` for an answer that
        answers no case).

    Returns
    -------
    bool
        ``True`` for ``equals_expected`` with no expected text, and for
        ``contains`` with no tokens and no expected text.
    """
    if not isinstance(ref, dict):
        return False
    name = _normalize_name(ref.get("name"))
    if name in EXPECTATION_EVALUATORS:
        return not _coerce_text(expected).strip()
    if name == "contains":
        return not _contains_needles(ref.get("arguments"), expected)
    return False


def cases_missing_expectation(spec: dict[str, Any]) -> list[str]:
    """The cases an evaluator would grade against nothing.

    A case is graded by its own evaluators, else by the evalset's.
    ``equals_expected`` needs the case's expected output; ``contains`` needs
    its own tokens (``tokens``, ``substring`` or ``value``), else the case's
    expected output. An expected output that reads as empty text counts as
    none.

    Parameters
    ----------
    spec : dict
        An evalset spec or record: ``cases`` and ``evalset_evaluators``.

    Returns
    -------
    list of str
        The case names (``case <index>`` for an unnamed case), in spec order.
    """
    defaults = [
        ref for ref in spec.get("evalset_evaluators") or [] if isinstance(ref, dict)
    ]
    missing: list[str] = []
    for index, case in enumerate(spec.get("cases") or []):
        if not isinstance(case, dict):
            continue
        own = [ref for ref in case.get("evaluators") or [] if isinstance(ref, dict)]
        expected = _expected_of(case)
        if any(evaluator_lacks_expectation(ref, expected) for ref in own or defaults):
            missing.append(str(case.get("name") or f"case {index}"))
    return missing


def unexecutable_evaluators(spec: dict[str, Any]) -> list[str]:
    """The evaluators an evalset spec names that the runner cannot execute.

    Case and evalset evaluators are looked up in :data:`CASE_EVALUATORS`,
    report evaluators in :data:`REPORT_EVALUATORS`, names compared as the
    service compares them (lower case, ``-`` read as ``_``).
    """
    unknown: list[str] = []

    def collect(refs: Any, allowed: dict[str, Any]) -> None:
        for ref in refs if isinstance(refs, list) else []:
            if (
                isinstance(ref, dict)
                and _normalize_name(ref.get("name")) not in allowed
            ):
                unknown.append(str(ref.get("name") or "(unnamed)"))

    collect(spec.get("evalset_evaluators"), CASE_EVALUATORS)
    collect(spec.get("report_evaluators"), REPORT_EVALUATORS)
    for case in spec.get("cases") or []:
        if isinstance(case, dict):
            collect(case.get("evaluators"), CASE_EVALUATORS)
    return sorted(set(unknown))


def require_executable_evaluators(spec: dict[str, Any], *, source: str = "") -> None:
    """Refuse a spec whose evaluators cannot grade it, before anything runs.

    Parameters
    ----------
    spec : dict
        An evalset spec or record.
    source : str
        What the spec is, for the message.

    Raises
    ------
    UnexecutableEvaluatorError
        When the spec names an evaluator the runner cannot execute.
    MissingExpectationError
        When a case graded by ``equals_expected`` gives no expected output, or
        one graded by ``contains`` gives neither tokens nor an expected output.
    """
    unknown = unexecutable_evaluators(spec)
    if unknown:
        raise UnexecutableEvaluatorError(unknown, source=source)
    missing = cases_missing_expectation(spec)
    if missing:
        raise MissingExpectationError(missing, source=source)


def run_case_evaluators(
    *,
    output: Any,
    expected: Any,
    evaluators: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Grade a single real output against its per-case evaluators.

    Returns ``{"passed": bool, "score": float, "evaluators": [...]}``. A case
    passes when every applicable evaluator passes; the score is the mean of the
    evaluator scores (and defaults to ``1.0`` when no evaluator applies).
    Raises :class:`UnexecutableEvaluatorError` naming any evaluator the runner
    cannot execute, and :class:`MissingExpectationError` when ``equals_expected``
    or ``contains`` would grade against nothing, before grading with the others.
    """
    require_executable_evaluators(
        {
            "evalset_evaluators": evaluators or [],
            "cases": [{"name": "this case", "expected_output": expected}],
        }
    )
    records: list[dict[str, Any]] = []
    scores: list[float] = []
    passed_all = True
    applied = 0
    for evaluator in evaluators or []:
        if not isinstance(evaluator, dict):
            continue
        name = _normalize_name(evaluator.get("name"))
        arguments = evaluator.get("arguments") or {}
        func = CASE_EVALUATORS[name]
        outcome = func(output, expected, arguments)
        outcome_passed = bool(outcome.get("passed"))
        outcome_score = float(outcome.get("score", 1.0 if outcome_passed else 0.0))
        record = {
            "name": name,
            "passed": outcome_passed,
            "score": round(outcome_score, 4),
            "reason": str(outcome.get("reason") or ""),
        }
        if outcome.get("failure_mode"):
            record["failure_mode"] = str(outcome.get("failure_mode"))
        if outcome.get("failure_stage"):
            record["failure_stage"] = str(outcome.get("failure_stage"))
        records.append(record)
        scores.append(outcome_score)
        passed_all = passed_all and outcome_passed
        applied += 1
    score = round(sum(scores) / len(scores), 4) if scores else 1.0
    return {
        "passed": passed_all if applied else True,
        "score": score,
        "evaluators": records,
    }


def evaluate_run(
    cases: list[dict[str, Any]],
    outputs: list[Any],
    *,
    evalset_evaluators: list[dict[str, Any]] | None = None,
    report_evaluators: list[dict[str, Any]] | None = None,
    statuses: list[str] | None = None,
) -> dict[str, Any]:
    """Grade real per-case outputs and return run metrics.

    ``outputs`` is aligned with ``cases`` (each entry a ``str`` or a mapping
    with a ``text`` key). Evalset-level evaluators run for every case;
    report-level evaluators run once over the resulting case outcomes. The
    returned metrics mirror the synthetic shape (``case_results`` and
    ``evaluator_results``) so the UI and report render real and synthetic runs
    identically. Raises :class:`UnexecutableEvaluatorError` naming every
    evaluator the runner cannot execute, and :class:`MissingExpectationError`
    naming every case ``equals_expected`` or ``contains`` would grade against
    nothing, before any case is graded.
    """
    require_executable_evaluators(
        {
            "evalset_evaluators": evalset_evaluators or [],
            "report_evaluators": report_evaluators or [],
            "cases": cases,
        }
    )
    evalset_evaluators = [
        item for item in (evalset_evaluators or []) if isinstance(item, dict)
    ]
    report_evaluators = [
        item for item in (report_evaluators or []) if isinstance(item, dict)
    ]

    def _status_for(idx: int) -> str:
        if statuses and idx < len(statuses):
            return str(statuses[idx] or "").strip().lower()
        return "completed"

    case_results: list[dict[str, Any]] = []
    for idx, case in enumerate(cases):
        metadata = case.get("metadata") or {}
        expected = _expected_of(case)
        output = outputs[idx] if idx < len(outputs) else None
        case_evaluators = [
            item for item in (case.get("evaluators") or []) if isinstance(item, dict)
        ]
        # Per-case evaluators override the evalset-level defaults; the evalset
        # evaluators only apply to cases that do not declare their own.
        applicable = case_evaluators or evalset_evaluators
        outcome = run_case_evaluators(
            output=output, expected=expected, evaluators=applicable
        )
        case_passed = bool(outcome.get("passed"))
        score = float(outcome.get("score", 0.0))
        if _status_for(idx) in {"failed", "error"}:
            case_passed = False
            score = 0.0
        records = [
            item for item in (outcome.get("evaluators") or []) if isinstance(item, dict)
        ]
        explanation = "; ".join(
            str(item.get("reason") or "") for item in records if item.get("reason")
        )
        failure_mode = next(
            (
                str(item.get("failure_mode"))
                for item in records
                if item.get("failure_mode")
            ),
            "",
        )
        case_results.append(
            {
                "name": case.get("name"),
                "passed": case_passed,
                "status": "passed" if case_passed else "failed",
                "score": round(score, 4),
                "category": metadata.get("category"),
                "difficulty": metadata.get("difficulty") or metadata.get("priority"),
                "explanation": explanation,
                "failure_mode": failure_mode if not case_passed else "",
            }
        )

    evaluator_results: list[dict[str, Any]] = []
    total = len(cases)
    for evaluator in evalset_evaluators:
        name = str(evaluator.get("name") or "evaluator")
        passed_cases = 0
        scores: list[float] = []
        applicable_cases = 0
        for idx, case in enumerate(cases):
            # Skip cases that override the evalset default with their own
            # per-case evaluators so the summary reflects only where this
            # evalset evaluator actually applies.
            if [
                item
                for item in (case.get("evaluators") or [])
                if isinstance(item, dict)
            ]:
                continue
            applicable_cases += 1
            expected = _expected_of(case)
            output = outputs[idx] if idx < len(outputs) else None
            single = run_case_evaluators(
                output=output, expected=expected, evaluators=[evaluator]
            )
            ok = bool(single.get("passed")) and _status_for(idx) not in {
                "failed",
                "error",
            }
            if ok:
                passed_cases += 1
            scores.append(float(single.get("score", 0.0)) if ok else 0.0)
        mean_score = round(sum(scores) / len(scores), 4) if scores else None
        if applicable_cases == 0:
            # Every case declares its own evaluators, so this evalset default
            # graded nothing and its verdict is in the per-case results.
            # Reported as a result it read "0/0 cases passed" and counted as
            # a failed run in every report of a benchmark whose cases all
            # passed.
            continue
        evaluator_results.append(
            {
                "name": name,
                "scope": "evalset",
                "score": mean_score,
                "passed": applicable_cases > 0 and passed_cases == applicable_cases,
                "passed_cases": passed_cases,
                "total_cases": applicable_cases,
                "summary": f"{passed_cases}/{applicable_cases} cases passed {name}",
            }
        )

    for evaluator in report_evaluators:
        name = str(evaluator.get("name") or "evaluator")
        func = REPORT_EVALUATORS[_normalize_name(evaluator.get("name"))]
        outcome = func(case_results, evaluator.get("arguments") or {})
        entry: dict[str, Any] = {
            "name": name,
            "scope": "report",
            "score": outcome.get("score"),
            "passed": bool(outcome.get("passed")),
            "summary": str(outcome.get("summary") or ""),
        }
        for optional in ("threshold", "observed"):
            if outcome.get(optional) is not None:
                entry[optional] = outcome.get(optional)
        evaluator_results.append(entry)

    passed = sum(1 for case in case_results if case.get("passed"))
    pass_rate = round(passed / total, 4) if total else 0.0
    avg_score = (
        round(sum(float(case["score"]) for case in case_results) / total, 4)
        if total
        else 0.0
    )
    return {
        "pass_rate": pass_rate,
        "total_cases": total,
        "passed": passed,
        "failed": total - passed,
        "avg_score": avg_score,
        "case_results": case_results,
        "evaluator_results": evaluator_results,
    }


def evaluate_evalset(
    evalset_spec: dict[str, Any],
    outputs: list[Any],
    *,
    statuses: list[str] | None = None,
) -> dict[str, Any]:
    """Grade real outputs against a declarative evalset spec.

    Convenience wrapper that pulls ``cases``, ``evalset_evaluators`` and
    ``report_evaluators`` out of an evalset spec dict (as produced by
    :func:`agent_runtimes.evals.remote.load_evalset_spec`) and delegates to
    :func:`evaluate_run`. This is the single entry point examples and the CLI
    use so evaluator execution lives in the evals API rather than the caller.
    """
    cases = [
        item for item in (evalset_spec.get("cases") or []) if isinstance(item, dict)
    ]
    evalset_evaluators = [
        item
        for item in (evalset_spec.get("evalset_evaluators") or [])
        if isinstance(item, dict)
    ]
    report_evaluators = [
        item
        for item in (evalset_spec.get("report_evaluators") or [])
        if isinstance(item, dict)
    ]
    return evaluate_run(
        cases,
        outputs,
        evalset_evaluators=evalset_evaluators,
        report_evaluators=report_evaluators,
        statuses=statuses,
    )


CaseRunner = Callable[[dict[str, Any], int], Any]


def run_and_evaluate_evalset(
    evalset_spec: dict[str, Any],
    run_case: CaseRunner,
    *,
    statuses: list[str] | None = None,
) -> dict[str, Any]:
    """Execute every case through a runner callback, then grade the outputs.

    This bakes the per-case execution loop into the evals API so consumers
    (examples, GitHub Actions, and other integrations) never re-implement the
    "run each case, then evaluate" orchestration. ``run_case`` is called once
    per case as ``run_case(case, index)`` and may return either:

    * a plain output (``str`` or a mapping with a ``text`` key), or
    * a mapping ``{"output": <output>, "status": <status>}`` where ``status``
      is an optional per-case run status (e.g. ``"failed"``) that forces the
      case to fail regardless of evaluator outcome.

    Per-case and report-level evaluators from the spec then run for real over
    the collected outputs via :func:`evaluate_evalset`, returning the same
    metrics shape as synthetic runs (``case_results`` and ``evaluator_results``)
    so reports and the UI render real and simulated runs identically.
    """
    cases = [
        item for item in (evalset_spec.get("cases") or []) if isinstance(item, dict)
    ]
    outputs: list[Any] = []
    collected_statuses: list[str | None] = []
    for index, case in enumerate(cases):
        result = run_case(case, index)
        if isinstance(result, dict) and ("output" in result or "status" in result):
            outputs.append(result.get("output"))
            status = result.get("status")
        else:
            outputs.append(result)
            status = None
        if status is None and statuses is not None and index < len(statuses):
            status = statuses[index]
        collected_statuses.append(str(status) if status is not None else None)
    normalized_statuses = (
        [value or "" for value in collected_statuses]
        if any(value is not None for value in collected_statuses)
        else None
    )
    return evaluate_evalset(evalset_spec, outputs, statuses=normalized_statuses)
