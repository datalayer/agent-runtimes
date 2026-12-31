# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent sessions rm <address>` on Datalayer: a session is deleted whether or
not a runtime holds it, in one request to ai-agents
(``DELETE …/sessions/{address}``); ``--export`` writes its conversation first,
and deletes nothing when there is none to write. `agent sessions show` reads
one its agent's runtime does not hold as the Operator lists it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions as command
from agent_runtimes.sessions.places import RuntimePlace

runner = CliRunner()

AGENT = "01MB1JF7K3X22WNS3WRVAK2AEG"
SESSION = "01MB1JR21KFJ0N6V7Y3PGCTSMN"
ADDRESS = f"{AGENT}:{SESSION}"
OPERATOR = ("GET", f"/api/runtimes/v1/sessions/{SESSION}")
KEPT = ("GET", f"/api/ai-agents/v1/agents/sessions/{ADDRESS}/conversation")
DELETE = ("DELETE", f"/api/ai-agents/v1/agents/sessions/{ADDRESS}")
RUNTIME = ("GET", f"/api/v1/agents/{AGENT}/sessions/{SESSION}/conversation")
MESSAGES = [{"kind": "request"}, {"kind": "response"}]


class Platform:
    """What Datalayer and the runtime answer, by method and path."""

    def __init__(self) -> None:
        self.asked: List[Tuple[str, str]] = []
        self.answers: Dict[Tuple[str, str], Tuple[int, Any]] = {
            DELETE: (200, {"success": True, "address": ADDRESS})
        }

    def listed(self, state: str, turns: int = 0) -> None:
        self.answers[OPERATOR] = (
            200,
            {
                "session": {
                    "session_uid": SESSION,
                    "agent_uid": AGENT,
                    "state": state,
                    "mode": "team",
                    "name": "Drill: timing",
                    "turns": turns,
                    "runs": {"kind": "agent", "agentSpecId": "blank"},
                    "runtime_uid": "01mb000000000000000000runt",
                }
            },
        )

    def answer(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer the-token"
        asked = (request.method, request.url.path)
        self.asked.append(asked)
        status, body = self.answers.get(asked, (404, {"detail": "Not found."}))
        return httpx.Response(status, json=body)


@pytest.fixture
def platform(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Platform]:
    state = Platform()
    transport = httpx.MockTransport(state.answer)
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.setattr(cloud_sessions, "_ai_agents_url", lambda: "https://ai")
    monkeypatch.setattr(cloud_sessions, "_runtimes_url", lambda: "https://runtimes")
    monkeypatch.setattr(command, "_token", lambda: "the-token")
    monkeypatch.setattr(
        command, "_session_runtime_base", lambda *asked: "https://runtime"
    )
    monkeypatch.setattr(
        command,
        "runtime_place",
        lambda base, agent_uid, token: RuntimePlace(
            base=base,
            agent_uid=agent_uid,
            headers={"Authorization": f"Bearer {token}"},
            client=httpx.Client(transport=transport),
        ),
    )
    command.use_client(None)
    cloud_sessions.use_operator_transport(transport)
    try:
        yield state
    finally:
        cloud_sessions.use_operator_transport(None)


def _not_running(*asked: Any) -> str:
    raise command.RuntimeNotRunning("Runtime 01mb… has no address while it is paused.")


def test_a_session_is_deleted_in_one_request_wherever_it_is(platform: Platform) -> None:
    """Neither the Operator nor a runtime is asked where it is first."""
    done = runner.invoke(command.app, ["rm", ADDRESS.lower(), "--yes"])
    assert done.exit_code == 0, done.output
    assert "nothing of it is kept" in done.stdout
    assert platform.asked == [DELETE]


@pytest.mark.parametrize(
    "status, said",
    [
        (404, f"You have no session {ADDRESS}."),
        (409, f"Session {ADDRESS} was not deleted: its runtime is resuming now."),
    ],
)
def test_a_refusal_is_ai_agents_sentence(
    platform: Platform, status: int, said: str
) -> None:
    platform.answers[DELETE] = (status, {"detail": said})
    refused = runner.invoke(command.app, ["rm", ADDRESS, "--yes"])
    assert refused.exit_code == 1
    assert said in " ".join(refused.output.split())
    assert "Deleted" not in refused.output


def test_a_live_sessions_conversation_is_exported_from_its_runtime_first(
    platform: Platform, tmp_path: Path
) -> None:
    platform.listed("open", 1)
    platform.answers[RUNTIME] = (200, {"address": ADDRESS, "messages": MESSAGES})
    out = tmp_path / "kept.json"
    done = runner.invoke(command.app, ["rm", ADDRESS, "--yes", "--export", str(out)])
    assert done.exit_code == 0, done.output
    assert platform.asked == [OPERATOR, RUNTIME, DELETE]
    assert json.loads(out.read_text())["messages"] == MESSAGES


@pytest.mark.parametrize("running", [False, True])
def test_a_session_no_runtime_holds_is_exported_from_the_kept_conversation(
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    running: bool,
) -> None:
    platform.listed("paused", 1)
    if not running:
        monkeypatch.setattr(command, "_session_runtime_base", _not_running)
    platform.answers[KEPT] = (
        200,
        {
            "success": True,
            "address": ADDRESS,
            "kind": "paused",
            "joinable": False,
            "messages": MESSAGES,
        },
    )
    out = tmp_path / "kept.json"
    done = runner.invoke(command.app, ["rm", ADDRESS, "--yes", "--export", str(out)])
    assert done.exit_code == 0, done.output
    assert platform.asked == [OPERATOR, *([RUNTIME] if running else []), KEPT, DELETE]
    written = json.loads(out.read_text())
    assert written["messages"] == MESSAGES and "success" not in written


@pytest.mark.parametrize("kept", [None, {"messages": MESSAGES, "joinable": True}])
def test_with_no_conversation_of_theirs_to_export_nothing_is_deleted(
    platform: Platform, tmp_path: Path, kept: Any
) -> None:
    """None kept, or another person's, which the agent's owner reads."""
    platform.listed("paused")
    if kept is not None:
        platform.answers[KEPT] = (200, kept)
    out = tmp_path / "kept.json"
    refused = runner.invoke(command.app, ["rm", ADDRESS, "--yes", "--export", str(out)])
    assert refused.exit_code == 1
    assert "was not deleted" in refused.output
    assert DELETE not in platform.asked and not out.exists()


def test_a_file_that_cannot_be_written_deletes_nothing(
    platform: Platform, tmp_path: Path
) -> None:
    platform.listed("open", 1)
    platform.answers[RUNTIME] = (200, {"address": ADDRESS, "messages": MESSAGES})
    out = tmp_path / "no-such-folder" / "kept.json"
    refused = runner.invoke(command.app, ["rm", ADDRESS, "--yes", "--export", str(out)])
    assert refused.exit_code == 1 and "was not deleted" in refused.output
    assert DELETE not in platform.asked


@pytest.mark.parametrize("turns", [0, 2])
def test_show_reads_a_session_its_runtime_does_not_hold_as_it_is_listed(
    platform: Platform, turns: int
) -> None:
    platform.listed("paused", turns)
    shown = runner.invoke(command.app, ["show", ADDRESS, "--json"])
    assert shown.exit_code == 0, shown.output
    said = json.loads(shown.stdout)
    assert (said["address"], said["state"], said["name"], said["turns"]) == (
        ADDRESS,
        "paused",
        "Drill: timing",
        turns,
    )
    assert "does not hold it" in said["why"]
    # With no turn there is nothing to give back.
    assert said.get("resume") == (f"agent sessions resume {ADDRESS}" if turns else None)


def test_show_of_a_session_nobody_has_is_refused(platform: Platform) -> None:
    refused = runner.invoke(command.app, ["show", ADDRESS])
    assert refused.exit_code == 1
