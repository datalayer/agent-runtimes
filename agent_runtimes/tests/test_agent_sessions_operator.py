# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your cloud sessions that are open or paused are the Operator's (WHAT_RUNS
2.6, WR-23): `agent sessions list --cloud`, the picker's "On Datalayer" group
and `agent --resume <uid>` read them from its sessions API through Runtimes,
their titles joined from the record; the ended ones are the record's. An
Operator that does not answer is a sentence, never a fallback to the record.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions, launch
from agent_runtimes.agent.paused import ON_DATALAYER, paused_sessions, session_named
from agent_runtimes.agents import callers, session_store
from agent_runtimes.agents.session_store import FileSessionStore
from agent_runtimes.commands import sessions as command

RUNTIMES = "http://runtimes.test"
AI_AGENTS = "http://ai-agents.test"

OWNER = {"userUid": "u-1", "accountUid": "u-1", "principalUid": "u-1"}

OPEN_ON_RUNTIME = {
    "session_uid": "01OPENONRUNTIME",
    "owner": OWNER,
    "runs": {"kind": "agent", "agentspecUid": "desk"},
    "placement": {"engine": "datalayer", "runtimeUid": "01rt"},
    "state": "open",
    "runtime_uid": "01rt",
    "last_activity_at": 1_764_500_000,
}
PAUSED_IN_AGENTCORE = {
    "session_uid": "01PAUSEDAGENTCORE",
    "owner": OWNER,
    "runs": {"kind": "agent", "agentSpecId": "chat-agent"},
    "placement": {
        "engine": "agentcore",
        "agentcore": {"arn": "arn:aws:bedrock:x", "region": "us-east-1"},
    },
    "state": "paused",
    "runtime_uid": "",
    "last_activity_at": 1_764_400_000,
}
ARCHIVED = {
    **OPEN_ON_RUNTIME,
    "session_uid": "01ARCHIVED",
    "last_activity_at": 1_764_300_000,
}

CONTENT = [
    {
        "uid": "01OPENONRUNTIME",
        "title": "Quarterly numbers",
        "turns": 4,
        "state": "ended",
    },
    {"uid": "01PAUSEDAGENTCORE", "title": "A plan", "turns": 2},
    {"uid": "01ARCHIVED", "title": "Old", "archived": True},
]
ENDED = [
    {
        "uid": "01ENDED",
        "state": "ended",
        "agentspec_uid": "desk",
        "title": "Done",
        "started_at": "2026-11-01T09:00:00+00:00",
    }
]


class Datalayer:
    """Runtimes (the Operator's sessions API) and ai-agents, as a test sees them."""

    def __init__(self, operator_status: int = 200) -> None:
        self.operator_status = operator_status
        self.asked: List[tuple] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(
            (request.url.host, request.url.path, dict(request.url.params))
        )
        assert request.headers["authorization"] == "Bearer the-token"
        if request.url.host == "runtimes.test":
            if self.operator_status != 200:
                return httpx.Response(
                    self.operator_status, json={"detail": "The Operator is away."}
                )
            path = request.url.path
            if path == "/api/runtimes/v1/sessions":
                state = request.url.params.get("state")
                sessions = [
                    s
                    for s in (OPEN_ON_RUNTIME, PAUSED_IN_AGENTCORE, ARCHIVED)
                    if not state or s["state"] == state
                ]
                return httpx.Response(200, json={"success": True, "sessions": sessions})
            uid = path.rsplit("/", 1)[-1]
            for one in (OPEN_ON_RUNTIME, PAUSED_IN_AGENTCORE, ARCHIVED):
                if one["session_uid"] == uid:
                    return httpx.Response(200, json={"success": True, "session": one})
            return httpx.Response(404, json={"detail": f"No session {uid}."})
        assert request.url.path == "/api/ai-agents/v1/agents/sessions"
        if request.url.params.get("state") == "ended":
            return httpx.Response(200, json={"sessions": ENDED, "has_more": False})
        assert request.url.params.get("opened_by") == "u-1"
        return httpx.Response(200, json={"sessions": CONTENT, "has_more": False})

    def of(self, host: str) -> List[tuple]:
        return [asked for asked in self.asked if asked[0] == host]


@pytest.fixture()
def datalayer(monkeypatch: pytest.MonkeyPatch) -> Iterator[Datalayer]:
    world = Datalayer()
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", RUNTIMES)
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", AI_AGENTS)
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setattr(launch, "make_client", lambda: (None, "the-token"))

    class Person:
        uid = "u-1"

    async def verify(token: str, origin: str) -> Any:
        return Person()

    monkeypatch.setattr(callers.VERIFIER, "verify", verify)
    transport = httpx.MockTransport(world)
    cloud_sessions.use_operator_transport(transport)
    session_store.use_record_transport(transport)
    try:
        yield world
    finally:
        cloud_sessions.use_operator_transport(None)
        session_store.use_record_transport(None)


def test_list_cloud_reads_the_operator_and_joins_the_titles(
    datalayer: Datalayer,
) -> None:
    result = CliRunner().invoke(command.app, ["list", "--cloud"])
    assert result.exit_code == 0, result.output
    # The Operator says which sessions exist; ai-agents only their content.
    assert datalayer.of("runtimes.test") == [
        ("runtimes.test", "/api/runtimes/v1/sessions", {})
    ]
    assert "01OPENONRUNTIME" in result.output and "Quarterly numbers" in result.output
    assert "01PAUSEDAGENTCORE" in result.output and "A plan" in result.output
    # The record's state never decides: the Operator says it open.
    [line] = [one for one in result.output.splitlines() if "01OPENONRUNTIME" in one]
    assert "| open" in line and "ended" not in line
    # Archived only when asked.
    assert "01ARCHIVED" not in result.output
    archived = CliRunner().invoke(command.app, ["list", "--cloud", "--archived"])
    assert "01ARCHIVED" in archived.output


def test_list_cloud_of_a_state_asks_the_operator_for_it(datalayer: Datalayer) -> None:
    result = CliRunner().invoke(command.app, ["list", "--cloud", "--state", "paused"])
    assert result.exit_code == 0, result.output
    assert datalayer.of("runtimes.test")[0][2] == {"state": "paused"}
    assert (
        "01PAUSEDAGENTCORE" in result.output and "01OPENONRUNTIME" not in result.output
    )


def test_ended_sessions_are_the_records(datalayer: Datalayer) -> None:
    result = CliRunner().invoke(command.app, ["list", "--cloud", "--state", "ended"])
    assert result.exit_code == 0, result.output
    assert datalayer.of("runtimes.test") == []
    assert "01ENDED" in result.output


def test_an_operator_that_does_not_answer_is_a_sentence_never_the_record(
    datalayer: Datalayer,
) -> None:
    datalayer.operator_status = 503
    result = CliRunner().invoke(command.app, ["list", "--cloud"])
    assert result.exit_code == 1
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
        store=FileSessionStore(root=tmp_path / "sessions"),
        names={"desk": "Desk"},
        states=("open", "paused", "ended"),
        say=lambda line: pytest.fail(line),
    )
    by_uid = {row.uid: row for row in rows}
    assert set(by_uid) == {"01OPENONRUNTIME", "01PAUSEDAGENTCORE", "01ENDED"}
    on_runtime = by_uid["01OPENONRUNTIME"]
    assert (on_runtime.where, on_runtime.state, on_runtime.kind) == (
        ON_DATALAYER,
        "open",
        "agent",
    )
    assert (on_runtime.runs_on, on_runtime.runs_on_id) == ("runtime", "01rt")
    assert on_runtime.title == "Quarterly numbers" and on_runtime.turns == 4
    agentcore = by_uid["01PAUSEDAGENTCORE"]
    assert agentcore.kind == "runtime-agent" and agentcore.agentspec_uid == "agent:chat-agent"
    assert (agentcore.runs_on, agentcore.runs_on_id) == (
        "agentcore",
        "arn:aws:bedrock:x",
    )
    # The ended one is the record's, never asked of the Operator by state.
    assert {asked[2].get("state") for asked in datalayer.of("runtimes.test")} == {None}


def test_the_picker_says_an_operator_away_in_a_line(
    datalayer: Datalayer, tmp_path: Path
) -> None:
    datalayer.operator_status = 502
    said: List[str] = []
    rows = paused_sessions(
        token="the-token",
        store=FileSessionStore(root=tmp_path / "sessions"),
        names={},
        states=("open", "paused"),
        say=said.append,
    )
    assert rows == []
    assert len(said) == 1 and "The Operator is away." in said[0]
    assert datalayer.of("ai-agents.test") == []


def test_resume_reads_one_session_from_the_operator_else_the_record(
    datalayer: Datalayer, tmp_path: Path
) -> None:
    files = FileSessionStore(root=tmp_path / "sessions")
    [live] = session_named("the-token", "01PAUSEDAGENTCORE", store=files, names={})
    assert live.state == "paused" and live.where == ON_DATALAYER
    assert (
        "runtimes.test",
        "/api/runtimes/v1/sessions/01PAUSEDAGENTCORE",
        {},
    ) in datalayer.asked
    [ended] = session_named("the-token", "01ENDED", store=files, names={})
    assert ended.state == "ended"
    assert session_named("the-token", "01NOBODY", store=files, names={}) == []
    datalayer.operator_status = 500
    with pytest.raises(
        cloud_sessions.CloudSessionsRefused, match="The Operator is away"
    ):
        session_named("the-token", "01PAUSEDAGENTCORE", store=files, names={})


def test_agent_resume_says_the_operator_away_in_a_sentence(
    datalayer: Datalayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.chat import cli

    datalayer.operator_status = 503
    monkeypatch.setattr(command, "_token", lambda: "the-token")
    monkeypatch.setattr("agent_runtimes.agent.paused.catalogue_names", lambda: {})
    result = CliRunner().invoke(
        cli.app, ["--resume", "01PAUSEDAGENTCORE", "--prompt", "Hi"]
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
        "last_activity_at": 0,
    }
    listed = cloud_sessions.as_listed(team)
    assert listed["runs_on"] == {"kind": "team_run", "execution_id": "ex-1"}
    assert listed["started_at"] == "1970-01-01T00:00:00+00:00"
    assert (
        cloud_sessions.as_listed({**team, "placement": {"engine": "none"}})["runs_on"]
        == {}
    )


def test_the_cli_opens_no_session_at_the_operator() -> None:
    source = Path(cloud_sessions.__file__).read_text()
    assert ".post(" not in source and ".patch(" not in source
    assert "POST /agents/records" in source


def test_signed_out_reads_nothing(tmp_path: Path) -> None:
    rows = session_named(
        "", "01X", store=FileSessionStore(root=tmp_path / "s"), names={}
    )
    assert rows == []
