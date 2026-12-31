# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your cloud sessions that are open or paused are the Operator's (WHAT_RUNS
2.6, WR-23): `agent sessions ls --cloud`, the picker's "On Datalayer" group
and `agent --resume <uid>` read them from its sessions API through Runtimes,
their titles and turns as the Operator says them. An Operator that does not
answer is a sentence.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions, launch
from agent_runtimes.agent.paused import ON_DATALAYER, paused_sessions, session_named
from agent_runtimes.agents import callers
from agent_runtimes.commands import sessions as command
from agent_runtimes.utils.ulid import new_ulid

RUNTIMES = "http://runtimes.test"
AI_AGENTS = "http://ai-agents.test"

OWNER = {"userUid": "u-1", "accountUid": "u-1", "principalUid": "u-1"}

#: The agent the sessions are of, and the sessions.
AGENT_UID = new_ulid()
OPEN_UID = new_ulid()
PAUSED_UID = new_ulid()

OPEN_ON_RUNTIME = {
    "session_uid": OPEN_UID,
    "agent_uid": AGENT_UID,
    "owner": OWNER,
    "runs": {"kind": "agent", "agentspecUid": "desk"},
    "placement": {"engine": "datalayer", "runtimeUid": "01rt"},
    "state": "open",
    "mode": "team",
    "runtime_uid": "01rt",
    "name": "Quarterly numbers",
    "turns": 4,
    "last_activity_at": 1_764_500_000,
}
PAUSED_IN_AGENTCORE = {
    "session_uid": PAUSED_UID,
    "agent_uid": AGENT_UID,
    "owner": OWNER,
    "runs": {"kind": "agent", "agentSpecId": "assistant"},
    "placement": {
        "engine": "agentcore",
        "agentcore": {"arn": "arn:aws:bedrock:x", "region": "us-east-1"},
    },
    "state": "paused",
    "mode": "team",
    "runtime_uid": "",
    "name": "A plan",
    "turns": 2,
    "last_activity_at": 1_764_400_000,
}


class Datalayer:
    """Runtimes (the Operator's sessions API), as a test sees it."""

    def __init__(self, operator_status: int = 200) -> None:
        self.operator_status = operator_status
        self.asked: List[tuple] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(
            (request.url.host, request.url.path, dict(request.url.params))
        )
        assert request.headers["authorization"] == "Bearer the-token"
        assert request.url.host == "runtimes.test"
        if self.operator_status != 200:
            return httpx.Response(
                self.operator_status, json={"detail": "The Operator is away."}
            )
        path = request.url.path
        if path == "/api/runtimes/v1/sessions":
            state = request.url.params.get("state")
            sessions = [
                s
                for s in (OPEN_ON_RUNTIME, PAUSED_IN_AGENTCORE)
                if not state or s["state"] == state
            ]
            return httpx.Response(200, json={"success": True, "sessions": sessions})
        uid = path.rsplit("/", 1)[-1]
        for one in (OPEN_ON_RUNTIME, PAUSED_IN_AGENTCORE):
            if one["session_uid"] == uid:
                return httpx.Response(200, json={"success": True, "session": one})
        return httpx.Response(404, json={"detail": f"No session {uid}."})

    def of(self, host: str) -> List[tuple]:
        return [asked for asked in self.asked if asked[0] == host]


@pytest.fixture()
def datalayer(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Datalayer]:
    world = Datalayer()
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", RUNTIMES)
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", AI_AGENTS)
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setattr(launch, "make_client", lambda: (None, "the-token"))

    class Person:
        uid = "u-1"

    async def verify(token: str, origin: str) -> Any:
        return Person()

    monkeypatch.setattr(callers.VERIFIER, "verify", verify)
    cloud_sessions.use_operator_transport(httpx.MockTransport(world))
    try:
        yield world
    finally:
        cloud_sessions.use_operator_transport(None)


def test_ls_cloud_reads_the_operator_and_its_titles(
    datalayer: Datalayer,
) -> None:
    result = CliRunner().invoke(command.app, ["ls", "--cloud"])
    assert result.exit_code == 0, result.output
    # The Operator says which sessions exist, and what each is.
    assert datalayer.of("runtimes.test") == [
        ("runtimes.test", "/api/runtimes/v1/sessions", {})
    ]
    assert OPEN_UID in result.output and "Quarterly numbers" in result.output
    assert PAUSED_UID in result.output and "A plan" in result.output
    [line] = [one for one in result.output.splitlines() if OPEN_UID in one]
    assert "open" in line


def test_an_operator_that_does_not_answer_is_a_sentence(
    datalayer: Datalayer,
) -> None:
    datalayer.operator_status = 503
    result = CliRunner().invoke(command.app, ["ls", "--cloud"])
    assert (
        "Datalayer refused to list your sessions (503): The Operator is away."
        in result.output
    )
    assert "Traceback" not in result.output
    assert datalayer.of("ai-agents.test") == []


def test_the_pickers_cloud_group_is_the_operators(
    datalayer: Datalayer, tmp_path: Path
) -> None:
    rows = paused_sessions(
        token="the-token",
        root=tmp_path / "sessions",
        names={"desk": "Desk"},
        states=("open", "paused"),
        say=lambda line: pytest.fail(line),
    )
    by_uid = {row.uid: row for row in rows}
    assert set(by_uid) == {OPEN_UID, PAUSED_UID}
    on_runtime = by_uid[OPEN_UID]
    assert (on_runtime.where, on_runtime.state, on_runtime.kind) == (
        ON_DATALAYER,
        "open",
        "agent",
    )
    assert (on_runtime.runs_on, on_runtime.runs_on_id) == ("runtime", "01rt")
    assert on_runtime.name == "Quarterly numbers" and on_runtime.turns == 4
    assert on_runtime.session_address == f"{AGENT_UID}:{OPEN_UID}"
    agentcore = by_uid[PAUSED_UID]
    assert (
        agentcore.kind == "runtime-agent"
        and agentcore.agentspec_uid == "agent:assistant"
    )
    assert (agentcore.runs_on, agentcore.runs_on_id) == (
        "agentcore",
        "arn:aws:bedrock:x",
    )
    assert {asked[2].get("state") for asked in datalayer.of("runtimes.test")} == {None}


def test_the_picker_says_an_operator_away_in_a_line(
    datalayer: Datalayer, tmp_path: Path
) -> None:
    datalayer.operator_status = 502
    said: List[str] = []
    rows = paused_sessions(
        token="the-token",
        root=tmp_path / "sessions",
        names={},
        states=("open", "paused"),
        say=said.append,
    )
    assert rows == []
    assert len(said) == 1 and "The Operator is away." in said[0]
    assert datalayer.of("ai-agents.test") == []


def test_resume_reads_one_session_from_the_operator(
    datalayer: Datalayer, tmp_path: Path
) -> None:
    files = tmp_path / "sessions"
    [live] = session_named("the-token", PAUSED_UID, root=files, names={})
    assert live.state == "paused" and live.where == ON_DATALAYER
    assert (
        "runtimes.test",
        f"/api/runtimes/v1/sessions/{PAUSED_UID}",
        {},
    ) in datalayer.asked
    # By its address too.
    [same] = session_named(
        "the-token", f"{AGENT_UID}:{PAUSED_UID}", root=files, names={}
    )
    assert same.uid == PAUSED_UID
    assert session_named("the-token", new_ulid(), root=files, names={}) == []
    datalayer.operator_status = 500
    with pytest.raises(
        cloud_sessions.CloudSessionsRefused, match="The Operator is away"
    ):
        session_named("the-token", PAUSED_UID, root=files, names={})


def test_agent_resume_says_the_operator_away_in_a_sentence(
    datalayer: Datalayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.chat import cli

    datalayer.operator_status = 503
    monkeypatch.setattr(command, "_token", lambda: "the-token")
    monkeypatch.setattr("agent_runtimes.agent.paused.catalogue_names", lambda: {})
    result = CliRunner().invoke(
        cli.app, ["--resume", f"{AGENT_UID}:{PAUSED_UID}", "--prompt", "Hi"]
    )
    assert result.exit_code == 1
    assert "Datalayer refused to list your sessions (503)" in result.output
    assert "Traceback" not in result.output


def test_placements_in_the_records_words() -> None:
    team = {
        "session_uid": "01SEAT",
        "runs": {"kind": "agent", "agentSpecId": "a"},
        "placement": {
            "engine": "team_run",
            "teamRun": {"executionId": "ex-1", "seat": "s"},
        },
        "state": "paused",
        "mode": "team",
        "last_activity_at": 0,
    }
    listed = cloud_sessions.as_listed(team)
    assert listed["runs_on"] == {"kind": "team_run", "execution_id": "ex-1"}
    assert listed["started_at"] == "1970-01-01T00:00:00+00:00"
    assert (
        cloud_sessions.as_listed({**team, "placement": {"engine": "none"}})["runs_on"]
        == {}
    )


def test_a_listed_session_carries_its_scope_usage_owner_and_opening() -> None:
    answer = {
        "session_uid": OPEN_UID,
        "agent_uid": AGENT_UID,
        "owner": {"userUid": "u-1", "accountUid": "u-1"},
        "opened_by": "u-1",
        "runs": {"kind": "agent", "agentSpecId": "desk"},
        "placement": {"engine": "datalayer", "runtimeUid": "01rt"},
        "state": "open",
        "mode": "team",
        "name": "Drill",
        "turns": 4,
        "usage": {"input_tokens": 25064, "output_tokens": 58, "requests": 14},
        "opened_at": "2026-12-22T00:10:00Z",
        "last_activity_at": 1797900000.0,
    }
    listed = cloud_sessions.as_listed(answer)
    assert listed["scope"] == "u-1" and listed["owner_uid"] == "u-1"
    assert listed["usage"] == {
        "input_tokens": 25064,
        "output_tokens": 58,
        "requests": 14,
    }
    # Opened is when it was opened, never its last activity.
    assert listed["opened_at"] == listed["started_at"] == "2026-12-22T00:10:00Z"
    assert listed["last_activity_at"] != listed["opened_at"]
    shown = "\n".join(command.show_lines(listed))
    assert (
        "scope      u-1" in shown
        and "usage      25064 in, 58 out, 14 requests" in shown
    )
    # A host's person's session is theirs; a principal's said with its kind.
    assert (
        cloud_sessions.as_listed({**answer, "opened_by": "host:u-2"})["scope"] == "u-2"
    )
    assert (
        cloud_sessions.as_listed({**answer, "opened_by": "principal:p-1"})["scope"]
        == "principal:p-1"
    )


def test_the_cli_opens_no_session_at_the_operator() -> None:
    source = Path(cloud_sessions.__file__).read_text()
    assert ".post(" not in source
    # Its one write is an ended session's name (`rename_ended_session`).
    assert source.count(".patch(") == 1 and 'json={"name": name}' in source


def test_signed_out_reads_nothing(tmp_path: Path) -> None:
    rows = session_named("", new_ulid(), root=tmp_path / "s", names={})
    assert rows == []
