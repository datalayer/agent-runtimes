# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent --resume` of one's own session of another person's deployment
shared with one: the welcome lists it, so it is joined on the deployment's
runtime (`agent sessions join`), never refused and never started here.
"""

from typing import Any

import pytest
import typer

from agent_runtimes.agent.paused import ON_DATALAYER, paused_of
from agent_runtimes.chat import cli
from agent_runtimes.commands import sessions

ADDRESS = "01MAVTJ536ESQ995ENYBKW7ENX:01MAWE4RN8G19V38NH3E99NNXX"


def _theirs() -> Any:
    [row] = paused_of(
        [
            {
                "uid": ADDRESS.split(":")[1],
                "agent_uid": ADDRESS.split(":")[0],
                "address": ADDRESS,
                "state": "open",
                "agentspec_uid": "app-9",
                "deployment_uid": "dep-of-the-owner",
                "agent": "bills-reviewer",
                "runs_on": {"kind": "runtime", "uid": "theirs"},
            }
        ],
        ON_DATALAYER,
        {},
        {},
        ("open",),
    )
    return row


@pytest.fixture
def signed_in(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    execs: list[list[str]] = []
    monkeypatch.setattr(sessions, "_token", lambda: "token")
    monkeypatch.setattr(sessions, "sessions_named", lambda token, uid: [_theirs()])
    monkeypatch.setattr(sessions, "agent_program", lambda: "agent")

    def _exec(program: str, argv: list[str]) -> None:
        execs.append(argv)
        raise SystemExit(0)

    monkeypatch.setattr(cli.os, "execvp", _exec)
    return execs


def test_own_session_of_a_shared_deployment_is_joined(
    signed_in: list[list[str]],
) -> None:
    with pytest.raises(SystemExit):
        cli._session_named(ADDRESS, False, None, local=False, cloud=False)
    assert signed_in == [["agent", "sessions", "join", ADDRESS]]


def test_with_prompt_the_join_is_said(
    signed_in: list[list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit) as left:
        cli._session_named(ADDRESS, False, None, local=False, cloud=False, joins=False)
    assert left.value.exit_code == 2
    assert f"agent sessions join {ADDRESS} --say" in capsys.readouterr().err
    assert signed_in == []
