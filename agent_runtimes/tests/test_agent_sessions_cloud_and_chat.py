# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent sessions ls --cloud` reads the Operator's sessions and says a missing
runtime in a sentence; an install without the chat says so only when asked.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions
from agent_runtimes.tests.test_app_sessions import uid

runner = CliRunner()


def test_cloud_without_a_server_reads_the_operators_sessions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: List[Dict[str, Any]] = []

    def operator(request: httpx.Request) -> httpx.Response:
        asked.append(
            {
                "path": request.url.path,
                "authorization": request.headers["authorization"],
            }
        )
        return httpx.Response(
            200,
            json={
                "sessions": [
                    {
                        "session_uid": uid("cloud-1"),
                        "agent_uid": uid("cloud-agent"),
                        "state": "paused",
                        "mode": "team",
                        "name": "The autumn campaign",
                        "turns": 3,
                        "runs": {"kind": "agent", "agentSpecId": "marketer"},
                        "last_activity_at": 1794470400,
                    }
                ]
            },
        )

    def no_runtime(server: Any) -> Any:
        raise AssertionError("no runtime is asked with --cloud and no server")

    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "http://runtimes.test")
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.setattr(sessions, "_token", lambda: "the-token")
    cloud_sessions.use_operator_transport(httpx.MockTransport(operator))
    sessions.use_client(None)
    try:
        result = runner.invoke(sessions.app, ["ls", "--cloud", "--json"])
    finally:
        cloud_sessions.use_operator_transport(None)
    assert result.exit_code == 0, result.output
    assert asked == [
        {"path": "/api/runtimes/v1/sessions", "authorization": "Bearer the-token"}
    ]
    [listed] = json.loads(result.output)["sessions"]
    assert (listed["address"], listed["locality"], listed["state"]) == (
        f"{uid('cloud-agent')}:{uid('cloud-1')}",
        "cloud",
        "paused",
    )
    assert (listed["agent"], listed["turns"], listed["name"]) == (
        "marketer",
        3,
        "The autumn campaign",
    )


def test_no_runtime_at_the_address_is_a_sentence() -> None:
    result = runner.invoke(
        sessions.app,
        ["ls", "--server", "http://127.0.0.1:9", "--agent", uid("an-agent")],
    )
    assert result.exit_code == 1
    assert "The runtime at http://127.0.0.1:9 did not answer" in result.output
    assert "Traceback" not in result.output and result.exception is not None


def test_no_runtime_at_the_address_is_a_sentence_for_an_agent_named_by_its_agentspec() -> (
    None
):
    result = runner.invoke(
        sessions.app,
        ["ls", "--server", "http://127.0.0.1:9", "--agent", "marketer"],
    )
    assert result.exit_code == 1, result.exception
    assert "http://127.0.0.1:9" in result.output


def test_the_chat_unavailable_is_said_when_asked_not_at_start() -> None:
    import agent_runtimes.__main__ as main

    source = open(main.__file__).read()
    assert 'logger.warning("Chat CLI disabled at startup' not in source
    assert "The chat cannot start in this installation" in source
