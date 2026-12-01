# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Threads: what an agent's code names its conversation —
``session.title``, ``session.tags``, ``session.metadata`` — kept as a
``thread`` entry of its record; ``@app.feedback`` hearing a person's word on
an answer; and a person's threads and a thread's feedback read from
ai-agents, as `agent specs threads` and `agent specs feedback` print them.
"""

from typing import Any, Dict, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agents import AgentspecHost, Agent, Feedback, Session
from agent_runtimes.agents.record import AgentRecorder
from agent_runtimes.agents.session import MemoryChannel
from agent_runtimes.agents.threads import (
    RECORDS_PATH,
    THREADS_PATH,
    ThreadsRefused,
    feedback_line,
    list_threads,
    thread_feedback,
    thread_line,
)


def _host(application: Agent) -> tuple[AgentspecHost, List[Dict[str, Any]]]:
    sent: List[Dict[str, Any]] = []

    async def send(body: Dict[str, Any]) -> None:
        sent.append(body)

    recorder = AgentRecorder(app=application.spec, agentspec_uid="app-1", send=send)
    return AgentspecHost(application, MemoryChannel(), recorder=recorder), sent


def _threads(sent: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        entry for body in sent for entry in body["entries"] if entry["kind"] == "thread"
    ]


async def test_its_code_names_tags_and_describes_its_conversation() -> None:
    application = Agent(id="desk", extends="chat-agent")

    @application.start
    async def opened(session: Session) -> None:
        session.title = "  Billing   question "
        session.tags = ["billing", "billing", "eu"]
        session.metadata["plan"] = "pro"
        session.metadata.update(seats=12)

    host, sent = _host(application)
    session = await host.open(uid="s-1")
    await host.recorder.settled("s-1")
    assert (session.title, session.tags, dict(session.metadata)) == (
        "Billing question",
        ("billing", "eu"),
        {"plan": "pro", "seats": 12},
    )
    named = _threads(sent)
    # One entry per change; the latest stands.
    assert len(named) == 4
    assert named[-1] == {
        "kind": "thread",
        "summary": "Billing question",
        "payload": {
            "title": "Billing question",
            "tags": ["billing", "eu"],
            "metadata": {"plan": "pro", "seats": 12},
        },
    }
    assert all(body["session_uid"] == "s-1" for body in sent)


async def test_what_a_conversation_is_called_is_refused_beyond_its_limits() -> None:
    application = Agent(id="desk", extends="chat-agent")
    host, sent = _host(application)
    session = await host.open(uid="s-2")
    with pytest.raises(ValueError, match="at most 200 characters"):
        session.title = "x" * 201
    with pytest.raises(ValueError, match="at most 20 tags"):
        session.tags = [f"t{n}" for n in range(21)]
    with pytest.raises(ValueError, match="at most 40 characters"):
        session.tags = ["x" * 41]
    session.metadata["note"] = "kept"
    with pytest.raises(ValueError, match="at most 10000 characters"):
        session.metadata["blob"] = "x" * 10_001
    # What was refused is not kept: what was there stays.
    assert dict(session.metadata) == {"note": "kept"}
    session.metadata = {"ticket": 7}
    assert dict(session.metadata) == {"ticket": 7}
    await host.recorder.settled("s-2")
    assert [entry["payload"]["metadata"] for entry in _threads(sent)] == [
        {"note": "kept"},
        {"ticket": 7},
    ]


async def test_feedback_reaches_its_code() -> None:
    application = Agent(id="desk", extends="chat-agent")
    heard: List[Feedback] = []

    @application.feedback
    def said(session: Session, feedback: Feedback) -> None:
        heard.append(feedback)

    host, _ = _host(application)
    session = await host.open(uid="s-3")
    word = Feedback(liked=True, comment="Clear.", message="answer-1", by="ada")
    assert await host.feedback(session, word) is True
    assert heard == [word]
    assert application.handler("feedback") is said
    # Without one, nothing runs.
    plain, _ = _host(Agent(id="plain", extends="chat-agent"))
    assert await plain.feedback(await plain.open(uid="s-4"), word) is False


# --- read from ai-agents ------------------------------------------------------------


THREADS = {
    "threads": [
        {
            "session_uid": "s-2",
            "agentspec_uid": "app-1",
            "title": "",
            "first_asked": "Prices for north",
            "turns": 1,
            "tags": [],
            "metadata": {},
        },
        {
            "session_uid": "s-1",
            "agentspec_uid": "app-1",
            "title": "Export help",
            "first_asked": "How do I export?",
            "turns": 2,
            "tags": ["csv"],
            "metadata": {"ticket": 42},
        },
    ]
}

FEEDBACK = {
    "entries": [
        {
            "kind": "feedback",
            "created_at": "2026-10-07T10:00:00Z",
            "payload": {"liked": True, "by": "ada"},
        },
        {
            "kind": "feedback",
            "created_at": "2026-10-07T10:01:00Z",
            "payload": {
                "liked": False,
                "comment": "Too long.",
                "message": "answer-2",
                "by": "bob",
            },
        },
    ]
}


def _ai_agents(asked: List[httpx.Request], status: int = 200) -> httpx.Client:
    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if status != 200:
            return httpx.Response(status, json={"detail": "Not yours."})
        if request.url.path == THREADS_PATH:
            return httpx.Response(200, json=THREADS)
        if request.url.path == RECORDS_PATH:
            return httpx.Response(200, json=FEEDBACK)
        return httpx.Response(404)

    return httpx.Client(
        base_url="https://ai-agents.test", transport=httpx.MockTransport(answer)
    )


def test_a_persons_threads_and_a_threads_feedback_are_read() -> None:
    asked: List[httpx.Request] = []
    client = _ai_agents(asked)
    threads = list_threads(client, agentspec_uid="app-1", search=" export ", tag="csv")
    assert dict(asked[0].url.params) == {
        "limit": "50",
        "agentspec_uid": "app-1",
        "q": "export",
        "tag": "csv",
    }
    assert [thread_line(thread) for thread in threads] == [
        "Prices for north — 1 turn (s-2)",
        "Export help — 2 turns [csv] (s-1)",
    ]
    assert threads[1].metadata == {"ticket": 42}
    said = thread_feedback(client, "s-1")
    assert dict(asked[1].url.params) == {
        "session_uid": "s-1",
        "kind": "feedback",
        "limit": "1000",
    }
    assert [feedback_line(each) for each in said] == [
        "👍 by ada",
        "👎 on answer-2 by bob: Too long.",
    ]
    with pytest.raises(ThreadsRefused, match=r"\(403\): Not yours."):
        thread_feedback(_ai_agents([], status=403), "s-1")


def test_agent_apps_threads_and_feedback_are_retired_naming_the_session_verbs() -> None:
    """`agent specs threads|feedback` are retired: each answers
    a sentence naming `agent sessions …`, and forwards to nothing."""
    from agent_runtimes.commands import agentspecs as commands

    runner = CliRunner()
    listed = runner.invoke(commands.app, ["threads"])
    assert listed.exit_code != 0
    assert "agent sessions list" in listed.output
    feedback = runner.invoke(commands.app, ["feedback"])
    assert feedback.exit_code != 0
    assert "agent sessions feedback" in feedback.output
