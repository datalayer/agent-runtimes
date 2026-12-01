# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What the record keeps of a person's answers, and for how long.

An approval's outcome is an entry of its own — approved, declined, or not
answered in time — whether a rule or a Gate asked. An agent that names
a Track keeps its record as the Track says.
"""

import asyncio
from typing import Any

import pytest
from pydantic_ai.messages import ToolCallPart

from agent_runtimes.agents.enforcement import AgentRuleBlockedError
from agent_runtimes.agents.guards import (
    AgentCheckBlockedError,
    AgentChecks,
    AgentChecksCapability,
    Verdict,
)
from agent_runtimes.agents.record import (
    _SESSION,
    AgentRecorder,
    keep_days_of,
    kept_of,
)
from agent_runtimes.agents.rules import Decision
from agent_runtimes.guardrails.tool_approvals import ToolApprovalTimeoutError
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE
from agent_runtimes.tests.test_apps_enforcement import Harness
from agent_runtimes.types import AgentSpec

TRIAGE = AGENT_CATALOGUE["inbox-triage"]
SEND = "google-workspace__send_gmail_message"


def recorder_of_triage(include: list[str]) -> AgentRecorder:
    spec = AgentSpec.model_validate(
        {
            **TRIAGE.model_dump(),
            "record": {"keep_for": "90_days", "include": include},
        }
    )
    recorder = AgentRecorder(app=spec, agentspec_uid="app-1")
    _SESSION.set("s-1")
    return recorder


def approvals(recorder: AgentRecorder) -> list[dict[str, Any]]:
    return [e for e in recorder._pending.get("s-1", []) if e["kind"] == "approval"]


@pytest.mark.asyncio
async def test_an_approval_given_is_an_entry_of_its_own() -> None:
    recorder = recorder_of_triage(["approvals", "decisions"])
    harness = Harness(recorder.app, answered=recorder.answered)
    await harness.call(SEND, {"to": "marta@example.com"})
    [entry] = approvals(recorder)
    assert entry["summary"] == f"{SEND}: approved"
    assert entry["payload"]["outcome"] == "approved"
    assert "Send a message" in entry["payload"]["asked_under"]


@pytest.mark.asyncio
async def test_an_approval_declined_is_kept_and_the_call_refused() -> None:
    recorder = recorder_of_triage(["approvals"])
    harness = Harness(recorder.app, approve=False, answered=recorder.answered)
    with pytest.raises(AgentRuleBlockedError):
        await harness.call(SEND, {})
    assert [e["payload"]["outcome"] for e in approvals(recorder)] == ["declined"]


@pytest.mark.asyncio
async def test_a_question_nobody_answered_in_time_says_so() -> None:
    recorder = recorder_of_triage(["approvals"])
    harness = Harness(recorder.app, answered=recorder.answered)

    async def late(tool: str, args: dict, decision: Decision) -> None:
        raise ToolApprovalTimeoutError(f"Approval for tool '{tool}' timed out after 1s")

    harness.capability.ask = late
    with pytest.raises(ToolApprovalTimeoutError):
        await harness.call(SEND, {})
    [entry] = approvals(recorder)
    assert entry["summary"] == f"{SEND}: not answered in time"


@pytest.mark.asyncio
async def test_no_approval_is_kept_unless_approvals_are() -> None:
    recorder = recorder_of_triage(["decisions"])
    harness = Harness(recorder.app, answered=recorder.answered)
    await harness.call(SEND, {})
    assert approvals(recorder) == []


@pytest.mark.asyncio
async def test_a_gate_that_asks_keeps_the_answer_too() -> None:
    recorder = recorder_of_triage(["approvals", "checks"])
    checks = AgentChecks.of(recorder.app)
    checks.verdict_at = lambda stage, seen: Verdict(  # type: ignore[method-assign]
        "ask", "Confidence is low: a person decides.", "gate-low-confidence"
    )

    async def decline(tool: str, args: dict, sentence: str) -> None:
        raise AgentCheckBlockedError(sentence)

    capability = AgentChecksCapability(
        checks=checks, ask=decline, answered=recorder.answered
    )
    with pytest.raises(AgentCheckBlockedError):
        await capability.before_tool_execute(
            None, call=ToolCallPart("search", {}), tool_def=None, args={}
        )
    [entry] = approvals(recorder)
    assert entry["payload"] == {
        "tool": "search",
        "outcome": "declined",
        "asked_under": "Confidence is low: a person decides.",
        "note": "",
    }


# --- the Track ----------------------------------------------------------------


def test_an_application_without_a_track_keeps_its_record_as_it_says() -> None:
    recorder = recorder_of_triage(["conversations"])
    assert keep_days_of(recorder.app) == 90
    assert recorder.kept("turn") and not recorder.kept("approval")


def test_an_application_naming_a_track_keeps_its_record_as_the_track_says() -> None:
    report = AGENT_CATALOGUE["pipeline-report"]
    assert report.checks.track.startswith("financial-reporting")
    kept = kept_of(report)
    assert (keep_days_of(report), kept.track) == (2555, "financial-reporting")
    recorder = AgentRecorder(app=report, agentspec_uid="app-2")
    # Its Track keeps approvals, checks and the rules' decisions, whatever
    # its own `record.include` leaves out.
    assert all(recorder.kept(kind) for kind in ("approval", "check", "decision"))


def test_a_run_starts_in_the_record_at_once() -> None:
    sent: list = []

    async def send(body: dict) -> None:
        sent.append(body)

    async def run() -> None:
        recorder = AgentRecorder(app=recorder_of_triage([]).app, send=send)
        recorder.start("s-2")
        recorder.ran("s-2")
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(run())
    assert [e["kind"] for e in sent[0]["entries"]] == ["session", "run"]
    assert sent[0]["entries"][1]["summary"] == "Inbox Triage is working"


def test_a_start_that_names_no_agent_names_its_applications() -> None:
    """Every start that gave no facts — a harness's session, a schedule's
    tick, a question asked — wrote an opening naming an agent of ``""``, and
    the record listed such a session nowhere (run1, 29 November 2026: a Code
    Explainer's sessions). The agent's agent is named, without its
    version; what the facts do say is kept; an agent with no agent
    names itself, as the record's re-index does."""
    sent: list = []

    async def send(body: dict) -> None:
        sent.append(body)

    async def settle() -> None:
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    explainer = AGENT_CATALOGUE["code-explainer"]
    bare = AgentSpec.model_validate(
        {**explainer.model_dump(), "id": "bare", "extends": ""}
    )

    async def started(spec: AgentSpec, session: str, **facts: Any) -> None:
        recorder = AgentRecorder(app=spec, send=send)
        recorder.start(session, **facts)
        recorder.ran(session)
        await settle()

    async def run() -> None:
        await started(explainer, "s-5")
        await started(
            explainer,
            "s-6",
            facts={
                "agent": "",
                "title": "Explain it",
                "runs_on": {"kind": "runtime", "uid": "rt-9"},
            },
        )
        await started(bare, "s-7")

    asyncio.run(run())
    openings = [body["entries"][0]["payload"] for body in sent]
    assert [opening["agent"] for opening in openings] == [
        "code-explainer",
        "code-explainer",
        "bare",
    ]
    assert openings[1]["title"] == "Explain it"
    assert openings[1]["runs_on"] == {"kind": "runtime", "uid": "rt-9"}


def test_a_swapped_in_recorder_goes_on_with_the_session_without_a_second_opening() -> (
    None
):
    """After a swap the new agent's recorder adopts the session another
    recorder started on this runtime: no second opening, which said an agent of
    ``""`` and had the record refuse every later entry.
    A resume still writes its own opening."""
    sent: list = []

    async def send(body: dict) -> None:
        sent.append(body)

    async def settle() -> None:
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    async def run() -> None:
        app = recorder_of_triage([]).app
        first = AgentRecorder(app=app, send=send)
        first.start(
            "s-3",
            facts={"agent": "coding-agent-claude-code", "harness": "claude-code"},
        )
        first.ran("s-3")
        await settle()
        second = AgentRecorder(app=app, send=send)
        second.start("s-3")
        second.ran("s-3")
        await settle()
        third = AgentRecorder(app=app, send=send)
        third.start("s-3", resumed=True, facts={"agent": "world-clock"})
        third.ran("s-3")
        await settle()

    asyncio.run(run())
    kinds = [[e["kind"] for e in body["entries"]] for body in sent]
    assert kinds == [["session", "run"], ["run"], ["session", "run"]]
    assert sent[0]["entries"][0]["payload"]["agent"] == "coding-agent-claude-code"
    assert sent[2]["entries"][0]["payload"]["agent"] == "world-clock"
    assert sent[2]["entries"][0]["payload"]["resumed"] is True


def test_a_swapped_in_recorder_keeps_the_sessions_opener() -> None:
    """The new agent's turns after a swap are sent with the session's opener,
    so the person's read of the session has them (r1, 22 October 2026: a
    Codex turn after a swap had its `turn` row left out of the read)."""
    sent: list = []

    async def send(body: dict) -> None:
        sent.append(body)

    async def run() -> None:
        app = recorder_of_triage([]).app
        first = AgentRecorder(app=app, send=send)
        first.opened("s-4", "ada", "Ada")
        first.start("s-4", facts={"agent": "coding-agent-claude-code"})
        first.ran("s-4")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        second = AgentRecorder(app=app, send=send)
        second.start("s-4")
        assert second.opener("s-4") == "ada"
        second.ran("s-4")
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(run())
    assert [body.get("opened_by") for body in sent] == ["ada", "ada"]
