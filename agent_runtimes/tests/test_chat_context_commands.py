# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""/context, /export, /clear and /agentspec read routes that are the agent's
as a whole. An agent that serves a deployment refuses them — what it holds
is every visitor's — with a 404 that says so: the command says the runtime's
sentence, never an HTTP error with its address, and what is the person's
own (their session's usage, a fresh session) still works.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Callable, Dict, List

import httpx
import pytest

from agent_runtimes.agent.session import AgentSession
from agent_runtimes.agents.principal import EVERY_VISITORS
from agent_runtimes.chat.commands import agentspec, clear, context, export
from agent_runtimes.chat.commands import sessions_shared as shared

AGENT = "bills-reviewer"
REFUSED = EVERY_VISITORS.format(agent=AGENT)
SESSION = {
    "address": "01AGENT:01SESSION",
    "turns": 1,
    "usage": {
        "input_tokens": 3704,
        "output_tokens": 172,
        "requests": 2,
        "tool_calls": 0,
    },
}


class Console:
    def __init__(self) -> None:
        self.lines: List[str] = []

    def print(self, text: Any = "", **kwargs: Any) -> None:
        self.lines.append(str(text))


def _prompt(session_uid: str = "01SESSION") -> Any:
    return SimpleNamespace(
        console=Console(),
        server_url="http://127.0.0.1:56575",
        agent_id=AGENT,
        where="Bills Reviewer on Datalayer (ai-agents-env)",
        _agui_client=None,
        stats=None,
        session=AgentSession(
            server_url="http://127.0.0.1:56575",
            agent_id=AGENT,
            agent_uid="01AGENT",
            session_uid=session_uid or None,
            token="ada",
        ),
    )


@pytest.fixture()
def runtime(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """The runtime the commands reach: ``answers`` by path's end, the calls
    made in ``asked``.
    """
    said: Dict[str, Any] = {"asked": [], "answers": {}}

    def answer(request: httpx.Request) -> httpx.Response:
        said["asked"].append(f"{request.method} {request.url.path}")
        for end, made in said["answers"].items():
            if request.url.path.endswith(end):
                return made(request) if callable(made) else made
        return httpx.Response(404, json={"detail": REFUSED})

    transport = httpx.MockTransport(answer)
    client: Callable[..., httpx.AsyncClient] = httpx.AsyncClient

    monkeypatch.setattr(
        shared.httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=transport, **kwargs),
    )
    monkeypatch.setattr(
        shared.httpx,
        "request",
        lambda method, url, **kwargs: httpx.Client(transport=transport).request(
            method, url, headers=kwargs.get("headers")
        ),
    )
    return said


def _run(command: Any, tux: Any, *argv: str) -> List[str]:
    asyncio.run(command.execute(tux, *argv))
    return list(tux.console.lines)


def test_context_prints_the_agents_grid(runtime: Dict[str, Any]) -> None:
    runtime["answers"][f"/agents/{AGENT}/context-table"] = httpx.Response(
        200, json={"agentId": AGENT, "table": "the grid\n"}
    )
    # Before the first message, and with `agent` in a session.
    assert _run(context, _prompt(session_uid="")) == ["the grid"]
    assert _run(context, _prompt(), "agent") == ["the grid"]
    assert (
        runtime["asked"] == [f"GET /api/v1/configure/agents/{AGENT}/context-table"] * 2
    )


def test_context_in_a_session_prints_the_sessions_own_grid(
    runtime: Dict[str, Any],
) -> None:
    runtime["answers"]["/sessions/01SESSION/context-table"] = httpx.Response(
        200,
        json={
            "address": "01AGENT:01SESSION",
            "model": "bedrock:claude",
            "table": "the session's grid\n",
        },
    )
    assert _run(context, _prompt()) == [
        "● This session's context (01AGENT:01SESSION, bedrock:claude): "
        "the agent's instructions and tools, and this conversation alone.",
        "the session's grid",
    ]
    # Never the agent's as a whole.
    assert runtime["asked"] == [
        "GET /api/v1/agents/01AGENT/sessions/01SESSION/context-table"
    ]


def test_context_on_an_older_runtime_says_so_then_what_the_session_used(
    runtime: Dict[str, Any],
) -> None:
    runtime["answers"]["/sessions/01SESSION/context-table"] = httpx.Response(
        404, json={"detail": "Not Found"}
    )
    runtime["answers"]["/sessions/01SESSION"] = httpx.Response(200, json=SESSION)
    assert _run(context, _prompt()) == [
        f"● {context.OLDER_RUNTIME}",
        "  This session (01AGENT:01SESSION): 1 turn, 3,704 tokens in, 172 out, "
        "2 model requests, 0 tool calls.",
    ]


def test_context_of_a_session_not_read_says_the_runtimes_sentence(
    runtime: Dict[str, Any],
) -> None:
    runtime["answers"]["/sessions/01SESSION/context-table"] = httpx.Response(
        404, json={"detail": "No session 01AGENT:01SESSION is kept here."}
    )
    assert _run(context, _prompt()) == [
        "● This session's context could not be read: "
        "No session 01AGENT:01SESSION is kept here."
    ]


def test_context_says_what_it_takes(runtime: Dict[str, Any]) -> None:
    assert _run(context, _prompt(), "everything") == [
        "● `/context` shows this session's context; `/context agent` the agent's as a whole."
    ]
    assert runtime["asked"] == []


def test_context_refused_says_why_then_what_the_session_used(
    runtime: Dict[str, Any],
) -> None:
    runtime["answers"]["/sessions/01SESSION"] = httpx.Response(200, json=SESSION)
    said = _run(context, _prompt(), "agent")
    assert said == [
        f"● {REFUSED}",
        "  This session (01AGENT:01SESSION): 1 turn, 3,704 tokens in, 172 out, "
        "2 model requests, 0 tool calls.",
    ]
    # Never the HTTP error, nor the address asked.
    assert "404" not in " ".join(said) and "127.0.0.1" not in " ".join(said)


def test_context_refused_before_the_first_message_says_why_alone(
    runtime: Dict[str, Any],
) -> None:
    assert _run(context, _prompt(session_uid="")) == [f"● {REFUSED}"]


def test_a_runtime_that_does_not_answer_is_said_in_a_sentence(
    runtime: Dict[str, Any],
) -> None:
    def gone(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    runtime["answers"]["/context-table"] = gone
    assert _run(context, _prompt(session_uid="")) == [
        "● Bills Reviewer on Datalayer (ai-agents-env) did not answer (ConnectError)."
    ]
    # What the relay answers when the cloud runtime is silent: its sentence.
    runtime["answers"]["/context-table"] = httpx.Response(
        502, json={"detail": "The cloud runtime does not answer (ReadTimeout)."}
    )
    assert _run(context, _prompt(session_uid=""))[-1] == (
        "● The cloud runtime does not answer (ReadTimeout)."
    )
    runtime["answers"]["/context-table"] = httpx.Response(500, text="")
    assert _run(context, _prompt(session_uid=""))[-1] == "● The runtime answered 500."


def test_export_refused_says_why_and_how_to_export_the_session(
    runtime: Dict[str, Any],
) -> None:
    assert _run(export, _prompt()) == [
        f"● {REFUSED}",
        "  `/sessions export [file]` writes this session's own conversation.",
    ]
    assert _run(export, _prompt(session_uid="")) == [f"● {REFUSED}"]


def test_clear_starts_afresh_on_an_agent_that_resets_for_nobody(
    runtime: Dict[str, Any],
) -> None:
    tux = _prompt()
    assert _run(clear, tux) == ["● Conversation cleared. Starting fresh."]
    assert runtime["asked"] == [
        f"POST /api/v1/configure/agents/{AGENT}/context-details/reset"
    ]
    assert tux.session.session_uid is None and tux.session.conversation_id is None


def test_clear_leaves_the_conversation_when_the_runtime_is_silent(
    runtime: Dict[str, Any],
) -> None:
    runtime["answers"]["/reset"] = httpx.Response(
        502, json={"detail": "The cloud runtime does not answer (ReadTimeout)."}
    )
    tux = _prompt()
    assert _run(clear, tux) == [
        "[red]The cloud runtime does not answer (ReadTimeout).[/red]"
    ]
    assert tux.session.session_uid == "01SESSION"


def test_agentspec_says_the_runtimes_sentence(runtime: Dict[str, Any]) -> None:
    runtime["answers"]["/spec"] = httpx.Response(404, json={"detail": "No such agent."})
    assert f"● The spec of {AGENT} could not be read: No such agent." in _run(
        agentspec, _prompt()
    )
