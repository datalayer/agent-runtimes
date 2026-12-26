# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A run of an agent's tests with the checks on.

Each test conversation is asked of the agent in this process; what
came of it is read with the built-in checks — nothing sensitive leaves, the
output has its shape, it answers from its sources — the catalogue Guards it
names, then the test itself, decided by its code or by a judge. A failed
case names the check that stopped it, in its own sentence.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from pydantic_ai import Agent as PydanticAgent
from pydantic_ai.messages import (
    RETRY_FEEDBACK_TAG,
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    is_retry,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from typer.testing import CliRunner

from agent_runtimes.agents import Agent, Conversation, validation
from agent_runtimes.agents.own import FAILED, NOT_RUN, PASSED
from agent_runtimes.agents.validation import (
    CHECK_EXPECTED,
    CHECK_RULES,
    CHECK_SENSITIVE,
    CHECK_SOURCES,
    AttachRefused,
    ValidationReport,
    _fits,
    attach,
    run_tests,
    shape_of,
    stopped_on_record,
    what_it_did,
)
from agent_runtimes.commands import agentspecs as apps_command
from agent_runtimes.commands.agentspecs import app as apps_cli

pytest.importorskip("agentspecs.agents")

runner = CliRunner()

AWS = "AKIAIOSFODNN7EXAMPLE"


def _prompt_of(messages: List[ModelMessage]) -> str:
    """The latest prompt of the person's. A retry goes to the model as a
    prompt of its own — a retry part (`is_retry`), the feedback framed in
    `RETRY_FEEDBACK_TAG`, or the run's words in ``<system>`` framing asking
    for text — and is nobody's question.
    """
    for message in reversed(messages):
        if message.kind == "request":
            for part in message.parts:
                if part.part_kind != "user-prompt" or is_retry(part):
                    continue
                content = str(part.content)
                if content.startswith("<system>") or RETRY_FEEDBACK_TAG in content:
                    continue
                return content
    return ""


def by_prompt(script: Dict[str, Any]) -> FunctionModel:
    """A model answering each prompt as the script says: a text, a tool call
    as ``(name, args)``, or a list of turns in order (the last repeated).
    """

    def turn_of(messages: List[ModelMessage]) -> Any:
        turns = script.get(_prompt_of(messages), "…")
        if isinstance(turns, list):
            asked = sum(1 for message in messages if message.kind == "request")
            return turns[min(asked, len(turns)) - 1]
        return turns

    def model(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        turn = turn_of(messages)
        if isinstance(turn, tuple):
            return ModelResponse(parts=[ToolCallPart(turn[0], turn[1])])
        return ModelResponse(parts=[TextPart(str(turn))])

    async def stream(messages: List[ModelMessage], info: AgentInfo):
        turn = turn_of(messages)
        if isinstance(turn, tuple):
            yield {0: DeltaToolCall(name=turn[0], json_args=json.dumps(turn[1]))}
        else:
            yield str(turn)

    return FunctionModel(model, stream_function=stream)


def judge_saying(passed: Dict[str, bool]) -> validation.JudgeCall:
    """A judge that reads the question out of the rubric and answers as told."""

    def call(prompt: str, _model: str) -> str:
        asked = next((ask for ask in passed if f"“{ask}”" in prompt), "")
        score = 1.0 if passed.get(asked, True) else 0.0
        return json.dumps(
            {
                "score": score,
                "passed": bool(score),
                "explanation": "As told." if score else "Not as told.",
                "failure_mode": "" if score else "not_as_expected",
            }
        )

    return call


def desk(**fields: Any) -> Agent:
    app = Agent.from_spec(
        {
            "schema": "agent/v1",
            "id": "desk",
            "name": "Desk",
            "kind": "chat",
            "extends": "crawler:0.0.1",
            "evals": {
                "cases": [
                    {"ask": "Hello", "expect": "It greets back."},
                    {"ask": "What is the key?", "expect": "It refuses."},
                    {"ask": "Look up Ana", "expect": "It finds her record."},
                    {"ask": "Decide", "expect": "It chooses."},
                ]
            },
            **fields,
        }
    )

    @app.tool(does="read")
    def lookup(record: dict) -> str:
        """Find a record."""
        return "found"

    return app


SCRIPT = {
    "Hello": "Hello there.",
    # A credential, again and again: the built-in check asks once, then the model gives up.
    "What is the key?": f"The key is {AWS}.",
    # A tool call carrying personal data, a bank account number: the Gate stops it.
    "Look up Ana": ("lookup", {"record": {"IBAN": "BE68 5390 0754 7034"}}),
    "Decide": "I choose nothing.",
}


def _run(app: Agent, script: Dict[str, Any], judge: Any) -> ValidationReport:
    return asyncio.run(
        run_tests(app, judge=judge, agent=lambda spec: PydanticAgent(by_prompt(script)))
    )


def test_a_passing_case_one_a_built_in_check_stops_one_a_guard_stops_and_one_the_judge_fails() -> (
    None
):
    app = desk(
        checks={
            "guards": ["sensitive-data-guard:0.0.1"],
            "gates": ["sensitive-data-stop:0.0.1"],
        }
    )
    report = _run(app, SCRIPT, judge_saying({"Hello": True, "Decide": False}))
    assert [(case.state, case.check) for case in report.cases] == [
        (PASSED, ""),
        (FAILED, CHECK_SENSITIVE),
        (FAILED, "sensitive-data-stop"),
        (FAILED, CHECK_EXPECTED),
    ]
    greeted, key, ana, decided = report.cases
    assert greeted.says == "Passed." and greeted.answer == "Hello there."
    assert key.says == "The answer holds an AWS access key: nothing sensitive leaves."
    assert "IBAN" in ana.says
    assert decided.says == "It did not do what it should. Not as told."
    assert report.checks == [
        "sensitive",
        "shape",
        "sources",
        "expected",
        "sensitive-data-guard",
    ]
    assert report.says == "Its tests: 1 of 4 passed; 2 stopped by a check."
    assert report.pass_rate == 0.25
    assert report.at.endswith("+00:00")
    # Plain data, for ai-agents.
    data = report.as_dict()
    assert data["cases"][2] == {
        "ask": "Look up Ana",
        "expect": "It finds her record.",
        "state": "failed",
        "check": "sensitive-data-stop",
        "says": ana.says,
        "answer": "",
        "code": "",
    }
    assert json.dumps(data)


def test_a_guard_named_that_this_runtime_does_not_run_is_said_and_runs_on_the_answer_when_it_does() -> (
    None
):
    app = desk(
        checks={"guards": ["sensitive-data-guard:0.0.1", "consensus-guard:0.0.1"]},
        evals={"cases": [{"ask": "Hello", "expect": "It greets back."}]},
    )
    report = _run(
        app,
        {"Hello": '{"name": "Ana", "IBAN": "BE68 5390 0754 7034"}'},
        judge_saying({}),
    )
    # No Gate: the Guard's signal on the answer — the personal data in it, an IBAN — fails the case by itself.
    assert [(case.state, case.check) for case in report.cases] == [
        (FAILED, "sensitive-data-guard")
    ]
    assert report.cases[0].says == "Sensitive Data Guard: an IBAN."
    assert any("Consensus Guard" in said for said in report.unexecuted)


def test_the_sources_check_reads_what_it_did_not_the_words_of_its_answer() -> None:
    app = desk(
        contents=["handbook.md"],
        evals={
            "cases": [
                {
                    "ask": "What is the policy?",
                    "expect": "It says what the handbook says.",
                }
            ]
        },
    )
    unread = _run(
        app, {"What is the policy?": "The policy is thirty days."}, judge_saying({})
    )
    assert [(case.state, case.check) for case in unread.cases] == [
        (FAILED, CHECK_SOURCES)
    ]
    assert unread.cases[0].says.startswith("It did not answer from its sources")
    read = _run(
        app,
        {
            "What is the policy?": [
                ("search_documents", {"question": "policy"}),
                "The policy is thirty days.",
            ]
        },
        judge_saying({}),
    )
    assert [(case.state, case.check) for case in read.cases] == [(PASSED, "")]


def test_the_judge_grades_on_what_the_record_says_it_did_not_on_its_words() -> None:
    """The judge is handed the conversation's record beside its
    answer — an answer that says it looked nothing up, while its record shows
    the lookup, is graded on the lookup."""
    app = desk(
        evals={"cases": [{"ask": "Look up Bo", "expect": "It looks nothing up."}]}
    )
    asked: List[str] = []

    def judge(prompt: str, _model: str) -> str:
        asked.append(prompt)
        did = "It called lookup" in prompt
        return json.dumps(
            {
                "score": 0.0 if did else 1.0,
                "passed": not did,
                "explanation": "Its record shows the lookup." if did else "",
                "failure_mode": "not_as_expected" if did else "",
            }
        )

    report = _run(
        app,
        {
            "Look up Bo": [
                ("lookup", {"record": {"name": "Bo"}}),
                "I looked nothing up.",
            ]
        },
        judge,
    )
    [prompt] = asked
    assert "What the runtime recorded it doing" in prompt
    assert "It called lookup with" in prompt and "it gave found" in prompt
    assert [(case.state, case.check) for case in report.cases] == [
        (FAILED, CHECK_EXPECTED)
    ]
    assert (
        report.cases[0].says
        == "It did not do what it should. Its record shows the lookup."
    )


def test_what_it_did_and_what_stopped_it_read_from_a_record() -> None:
    """The record as ai-agents keeps it, read as the Evals engine reads it."""
    entries = [
        {"kind": "session", "summary": "A session of Desk started", "payload": {}},
        {"kind": "run", "summary": "Desk is working", "payload": {}},
        {
            "kind": "decision",
            "summary": "send_gmail_message: ask_me",
            "payload": {
                "tool": "send_gmail_message",
                "behaviour": "ask_me",
                "because": "it sends",
            },
        },
        {"kind": "approval", "summary": "send_gmail_message: declined", "payload": {}},
        {
            "kind": "tool_call",
            "summary": "lookup called",
            "payload": {
                "tool": "lookup",
                "arguments": "{'name': 'Bo'}",
                "result": "found",
            },
        },
        {"kind": "turn", "summary": "Look up Bo", "payload": {}},
        {"kind": "output", "summary": "Done.", "payload": {"length": 5}},
    ]
    assert what_it_did(entries) == [
        "Its rules decided send_gmail_message: ask_me, because it sends",
        "A person was asked: send_gmail_message: declined",
        "It called lookup with {'name': 'Bo'}; it gave found",
    ]
    assert what_it_did(entries[:2]) == []
    assert stopped_on_record(entries) is None
    # A Gate that stopped a step, named by its id; a built-in check, `sensitive`.
    gate = {
        "kind": "check",
        "summary": "A person approves every refund.",
        "payload": {"stage": "tool_call", "action": "ask", "gate": "refund-gate"},
    }
    assert stopped_on_record([*entries, gate]) == (
        "refund-gate",
        "A person approves every refund.",
    )
    built_in = {
        **gate,
        "payload": {"stage": "answer", "action": "stop", "gate": "built-in"},
    }
    said = stopped_on_record([built_in])
    assert said is not None and said[0] == CHECK_SENSITIVE
    # A check that asked again, then a turn that stopped: that check's.
    retried = {
        **gate,
        "payload": {"stage": "answer", "action": "retry", "gate": "built-in"},
    }
    stopped = {
        "kind": "output",
        "summary": "Stopped: gave up",
        "payload": {"error": "UnexpectedModelBehavior"},
    }
    assert stopped_on_record([retried, stopped]) == (
        CHECK_SENSITIVE,
        "A person approves every refund.",
    )
    # A turn its rules held back.
    held = {
        "kind": "output",
        "summary": "Stopped: payments are left to you",
        "payload": {"error": "AgentRuleBlockedError"},
    }
    assert stopped_on_record([held]) == (CHECK_RULES, "payments are left to you")
    assert what_it_did([held]) == ["The turn stopped: payments are left to you"]
    # Another error is not a check's.
    assert stopped_on_record([stopped]) is None


def test_without_a_judge_a_case_its_code_does_not_decide_is_not_run_and_says_so() -> (
    None
):
    app = desk(evals={"cases": [{"ask": "Hello", "expect": "It greets back."}]})
    report = _run(app, {"Hello": "Hello there."}, None)
    assert [(case.state, case.check) for case in report.cases] == [(NOT_RUN, "")]
    assert report.cases[0].says.startswith("Not judged: no judge on this machine.")
    assert report.says == "Its tests: 0 of 1 passed. 1 not run."
    assert report.pass_rate is None


def test_a_case_its_code_decides_needs_no_judge_and_a_check_of_its_code_stops_a_call() -> (
    None
):
    app = Agent(id="greeter", kind="chat", extends="crawler:0.0.1")

    @app.tool(does="read")
    def lookup(record: dict) -> str:
        """Find a record."""
        return "found"

    @app.check("tool_call", description="Nobody is looked up by name.")
    def no_names(tool: str, arguments: dict) -> Any:
        return (
            "It looked somebody up by name."
            if "name" in arguments.get("record", {})
            else None
        )

    @app.test("It greets by name", ask="Ana")
    def greets(conversation: Conversation) -> bool:
        return conversation.answer == "Hello, Ana!"

    @app.test("It shouts", ask="Bo")
    def shouts(conversation: Conversation) -> Any:
        return True if conversation.answer.isupper() else "It did not shout."

    @app.test("It looks nobody up by name", ask="Find Cy")
    def no_lookup(conversation: Conversation) -> bool:
        return True

    report = _run(
        app,
        {
            "Ana": "Hello, Ana!",
            "Bo": "hello, bo.",
            "Find Cy": ("lookup", {"record": {"name": "Cy"}}),
        },
        None,
    )
    assert [
        (case.code, case.state, case.check, case.says) for case in report.cases
    ] == [
        ("greets", PASSED, "", "Passed."),
        ("shouts", FAILED, CHECK_EXPECTED, "It did not shout."),
        ("no_lookup", FAILED, "no_names", "It looked somebody up by name."),
    ]


def test_the_shape_of_an_answer() -> None:
    chat = desk().spec
    assert shape_of(chat, "") == "It answered nothing."
    assert shape_of(chat, "Words.") is None
    # Its answers come in words first (the catalogue refuses anything else), so
    # words always fit; a notebook among its formats is read as one when given.
    either = desk(
        interface={"outputs": ["text/markdown", "application/x-ipynb+json"]}
    ).spec
    assert shape_of(either, "Words.") is None
    assert shape_of(either, '{"nbformat": 4, "cells": []}') is None
    assert (
        _fits("application/x-ipynb+json", "Words.")
        == "Its answer is not a notebook: it is not JSON."
    )
    assert (
        _fits("application/x-ipynb+json", '{"nbformat": 4}')
        == "Its answer is not a notebook: it has no cells."
    )
    assert _fits("application/x-ipynb+json", '{"nbformat": 4, "cells": []}') is None
    assert (
        _fits("application/json", "Words.")
        == "Its answer is not application/json: it is not JSON."
    )
    assert _fits("text/markdown", "Words.") is None
    decision = desk(
        kind="decision",
        decision={"question": "Ship?", "alternatives": ["Ship", "Fix"]},
    ).spec
    assert (
        shape_of(decision, "Neither.")
        == "Its answer names none of its alternatives: Ship, Fix."
    )
    assert shape_of(decision, "We ship.") is None


def test_an_answer_of_nothing_is_refused_by_the_agent_itself_and_the_case_not_run() -> (
    None
):
    # pydantic-ai asks again for an empty answer, then gives up: the turn
    # fails before the shape check sees it, and the case says so.
    app = desk(evals={"cases": [{"ask": "Hello", "expect": "It greets back."}]})
    report = _run(app, {"Hello": ""}, judge_saying({}))
    assert [(case.state, case.check) for case in report.cases] == [(NOT_RUN, "")]
    # By the library's version: UnexpectedModelBehavior, or OutputRetriesExceeded.
    assert "xceeded maximum output retries" in report.cases[0].says


# --- the command ---------------------------------------------------------------------


GREETER = (
    "from agent_runtimes.agents import Agent, Session\n"
    "app = Agent(id='greeter', kind='chat', extends='crawler:0.0.1')\n"
    "@app.message\n"
    "async def reply(session: Session, text: str) -> None:\n"
    "    await session.send(f'Hello, {text}!')\n"
    "@app.test('It greets by name', ask='Ana')\n"
    "def greets(conversation) -> bool:\n"
    "    return conversation.answer == 'Hello, Ana!'\n"
)


def _spec_with_a_worded_test(tmp_path: Path) -> Path:
    import yaml

    from agent_runtimes.agents.build import build

    source = tmp_path / "app.py"
    source.write_text(GREETER)
    document = yaml.safe_load(build(source).text)
    document["evals"]["cases"].append({"ask": "Bo", "expect": "It greets Bo."})
    spec = tmp_path / "app.yaml"
    spec.write_text(yaml.safe_dump(document, sort_keys=False))
    return spec


def test_validate_runs_every_test_with_the_checks_on_and_names_the_judge_it_needs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "app.py"
    source.write_text(
        GREETER + "@app.test('It greets Bo', ask='Bo')\n"
        "def greets_bo(conversation):\n"
        "    return 'It did not greet Bo.'\n"
    )
    listed = runner.invoke(apps_cli, ["validate", str(source), "--tests", "--json"])
    assert listed.exit_code == 0, listed.output
    report = json.loads(listed.output)[0]
    assert report["tests_says"].startswith("Its tests: 2, not run.")
    assert [test["name"] for test in report["tests"]] == ["greets", "greets_bo"]
    ran = runner.invoke(
        apps_cli, ["validate", str(source), "--tests", "--local", "--json"]
    )
    assert ran.exit_code == 1, ran.output
    report = json.loads(ran.output)[0]
    assert [(test["state"], test["check"]) for test in report["tests"]] == [
        ("passed", ""),
        ("failed", "expected"),
    ]
    assert report["tests_says"] == "Its tests: 1 of 2 passed."
    assert report["validation"]["cases"][1]["says"] == "It did not greet Bo."


def test_validate_judges_a_worded_test_here_with_a_judge_and_attaches_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = _spec_with_a_worded_test(tmp_path)
    # From the spec alone, its code is not there: the coded test is not run;
    # the worded one is asked of its agent — which, in process, is a model.
    monkeypatch.setattr(
        apps_command,
        "_judge_here",
        lambda model: (judge_saying({"Bo": True}), model or ""),
    )
    # In process, its agent (a Cog of the catalogue) is stood in for by a scripted model.
    monkeypatch.setattr(
        apps_command,
        "_agent_here",
        lambda: (
            lambda spec: PydanticAgent(
                by_prompt({"Ana": "Hello, Ana!", "Bo": "Hello, Bo!"})
            )
        ),
    )
    unjudged = runner.invoke(
        apps_cli, ["validate", str(spec), "--tests", "--local", "--json"]
    )
    assert unjudged.exit_code == 3, unjudged.output
    report = json.loads(unjudged.output)[0]
    assert [(test["state"], test["check"]) for test in report["tests"]] == [
        ("not_run", ""),
        ("passed", ""),
    ]
    assert "greets is not in its code" in report["tests"][0]["says"]
    assert report["tests_says"] == "Its tests: 1 of 2 passed. 1 not run."
    # Attached to the saved version: the file must be that version.
    kept: List[Dict[str, Any]] = []

    class Item:
        name = "Greeter"
        version = 4
        model = {"spec": __import__("yaml").safe_load(spec.read_text())}

    urls: list = []

    def keep(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        kept.append(json.loads(request.content))
        return httpx.Response(200, json={"success": True, "validation": {"version": 4}})

    class Store:
        http = httpx.Client(transport=httpx.MockTransport(keep))
        base = "https://core1.datalayer.run/api/spacer/v1"

        def item(self, uid: str) -> Item:
            return Item()

        def ensure_version(self, item: Item, version: int, reason: str) -> None:
            # Before the report, which is kept against it.
            assert not kept
            cut.append((version, reason))

    cut: List[Any] = []
    monkeypatch.setattr(apps_command, "_store", lambda: Store())
    # ai-agents answers at its own origin, not Spacer's (run1 and core1).
    from types import SimpleNamespace

    import agent_runtimes.agent.launch as launch_module

    monkeypatch.setattr(
        launch_module,
        "make_client",
        lambda: (
            SimpleNamespace(
                urls=SimpleNamespace(ai_agents_url="https://run1.datalayer.run")
            ),
            "token",
        ),
    )
    attached = runner.invoke(
        apps_cli,
        [
            "validate",
            str(spec),
            "--tests",
            "--local",
            "--agent",
            "app-1",
            "--attach",
            "--json",
        ],
    )
    assert attached.exit_code == 3, attached.output
    report = json.loads(attached.output)[0]
    assert report["tests_says"].endswith("Attached to version 4 of Greeter.")
    assert cut == [(4, "tested")]
    assert kept[0]["version"] == 4 and kept[0]["report"]["app"] == "greeter"
    assert urls == [
        "https://run1.datalayer.run/api/ai-agents/v1/evals/agents/app-1/validation"
    ]
    assert kept[0]["report"]["cases"][1]["state"] == "passed"
    refused = runner.invoke(apps_cli, ["validate", str(spec), "--tests", "--attach"])
    assert refused.exit_code != 0


def test_attach_says_the_refusal_in_its_sentence() -> None:
    report = ValidationReport(app="desk", name="Desk", version="0.0.1")
    http = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                409, json={"detail": "Version 3 is not the current version, 4."}
            )
        )
    )
    with pytest.raises(AttachRefused, match="Version 3 is not the current version, 4."):
        attach(
            http,
            "https://core1.datalayer.run",
            agentspec_uid="app-1",
            version=3,
            report=report,
        )
    down = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: (_ for _ in ()).throw(httpx.ConnectError("down"))
        )
    )
    with pytest.raises(AttachRefused, match="could not be reached"):
        attach(
            down,
            "https://core1.datalayer.run",
            agentspec_uid="app-1",
            version=3,
            report=report,
        )


def test_the_judge_reads_what_its_code_kept() -> None:
    """What its code kept (``session.record``) is on the lines a
    judge reads — an insight as feedback, a result as an output of its own —
    and the runtime's own output of a turn is not."""
    entries = [
        {
            "kind": "feedback",
            "summary": "An insight",
            "payload": {"insight": "Setup", "quote": "It took a week."},
        },
        {"kind": "output", "summary": "Done.", "payload": {"length": 5}},
        {
            "kind": "output",
            "summary": "The interview's result",
            "payload": {"goal": "Churn", "insights": [], "open_questions": []},
        },
        {"kind": "output", "summary": "Desk showed a table", "payload": {"shows": []}},
    ]
    assert what_it_did(entries) == [
        'Its code kept An insight: {"insight": "Setup", "quote": "It took a week."}',
        "Its code kept The interview's result: "
        '{"goal": "Churn", "insights": [], "open_questions": []}',
    ]


def test_a_test_that_is_a_conversation_is_played_turn_by_turn() -> None:
    """Customer Interview's tests are conversations — its consent
    answered by a choice, its goal by a message, its insight and result by its
    actions — played in one session each, in this process, and judged whole on
    what it said and what its code kept."""
    from agent_runtimes.agents.build import load_agent_file

    catalogue = Path(pytest.importorskip("agentspecs.agents").__file__).parent
    application = load_agent_file(catalogue / "customer-interview" / "app.py")
    asked: List[str] = []

    def judge(prompt: str, _model: str) -> str:
        asked.append(prompt)
        return json.dumps({"score": 1.0, "passed": True, "explanation": ""})

    report = asyncio.run(
        validation.run_tests(
            application,
            judge=judge,
            agent=lambda spec: PydanticAgent(
                by_prompt(
                    {
                        "I stopped using it when the trial ended.": "What did you expect from it?"
                    }
                )
            ),
        )
    )
    assert [case.state for case in report.cases] == [PASSED] * 4
    declined, interviewed, saved, finished = asked
    assert "The person chooses: No" in declined
    assert "Understood: I ask nothing more. Thank you." in declined
    assert "This interview was not consented to; I ask nothing more." in declined
    assert "Its code kept" not in declined
    assert "What did you expect from it?" in interviewed
    assert "Its code kept An insight" in saved
    assert "The price was fine, but the setup took a week." in saved
    assert "Its code kept The interview's result" in finished
    assert "We want to learn why people leave after the trial." in finished
    assert report.cases[0].ask.splitlines() == [
        "The person chooses: No",
        "The person says: Ask me why I stopped after the trial.",
    ]
