# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The screen of `agents` is `agent sessions`' screen.

One function (`run_picker`) draws both, and `pick_or_start` is both: its
launch rows come first — *Start a new session on Datalayer* with the default
agentspec, highlighted, then *on this machine* — and under them the sessions
exactly as `agent sessions` draws them. Enter on a launch row starts a new
session (`agent`, or `agent --local`); on a session, resumes it as
`agent --resume <address>` does. A session is listed once, and only when it can
be gone on with.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional, Tuple

import pytest

from agent_runtimes.agent import launch, picker
from agent_runtimes.agent.launch import CLOUD, LOCAL, start_choices
from agent_runtimes.agent.paused import (
    DEPLOYMENT_WHY_NOT,
    ON_DATALAYER,
    ON_THIS_MACHINE,
    Paused,
    listed,
    paused_of,
)
from agent_runtimes.agent.picker import Launch, Picker
from agent_runtimes.agent.session_table import cells_of_row, table_lines
from agent_runtimes.commands import sessions

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)

#: The terminal's picker, before a test stands in for it.
PICK = picker.pick


def _rows() -> List[Paused]:
    return [
        Paused(
            "01M75JVX5C26R21YXGM1Q0W204",
            "runtime-agent",
            "assistant",
            "List my GitHub repositories, names only.",
            ON_THIS_MACHINE,
            "2026-11-11T11:00:00Z",
            agent_uid="01M75JVX5C26R21YXGM1Q0W2AA",
            turns=2,
            agentspec_uid="agent:assistant",
        ),
        Paused(
            "01M75JVX5C26R21YXGM1Q0W2BB",
            "runtime-agent",
            "marketer",
            "The autumn campaign",
            ON_DATALAYER,
            "2026-11-11T09:00:00Z",
            agent_uid="01M75JVX5C26R21YXGM1Q0W2CC",
            turns=4,
            agentspec_uid="agent:marketer",
        ),
    ]


def _launch(tmp_path: Path) -> Tuple[Launch, ...]:
    rows, _ = start_choices(preferences=tmp_path / "agent.json")
    return tuple(Launch(key, label) for key, label in rows)


def test_the_launch_rows_come_first_and_the_sessions_part_is_the_same(
    tmp_path: Path,
) -> None:
    rows = _rows()
    start = Picker(rows, launch=_launch(tmp_path), now=NOW, width=120)
    alone = Picker(rows, now=NOW, width=120)
    drawn = start.lines()
    # A new session on Datalayer first, highlighted: Enter starts it.
    assert drawn[0] == (
        "on",
        "❯ Start a new session on Datalayer with assistant — a cloud runtime with "
        "Datalayer's models, billed by the second",
    )
    assert drawn[1] == (
        "row",
        "  Start a new session on this machine — a local server, with your own model keys",
    )
    assert start.highlighted() is None and start.highlighted_launch() is not None
    # Under them, byte for byte what `agent sessions` draws, the same session
    # highlighted in both.
    start.move(2)
    assert start.highlighted() is alone.highlighted() is rows[0]
    assert start.lines()[2:] == alone.lines()
    assert start.session_lines() == alone.session_lines()
    # Rows numbered from 1 under the launch rows: a number picks the session.
    start.type("2")
    assert start.highlighted() is rows[1]


def test_the_cloud_row_names_the_default_and_signed_out_only_here(
    tmp_path: Path,
) -> None:
    prefs = tmp_path / "agent.json"
    rows, highlighted = start_choices(preferences=prefs)
    assert [key for key, _ in rows] == [CLOUD, LOCAL] and highlighted == CLOUD
    launch.set_default_agentspec("crawler", prefs)
    rows, _ = start_choices(preferences=prefs)
    assert "on Datalayer with crawler" in rows[0][1]
    # Signed out: Datalayer is not offered.
    rows, highlighted = start_choices(cloud_offered=False, preferences=prefs)
    assert [key for key, _ in rows] == [LOCAL] and highlighted == LOCAL


def test_enter_on_a_launch_row_starts_and_a_sessions_key_says_why_not(
    tmp_path: Path,
) -> None:
    start = Picker(_rows(), launch=_launch(tmp_path), now=NOW)
    assert start.act("transfer") is None and start.said == picker.ON_A_LAUNCH_ROW
    assert start.act("resume") == (CLOUD, None)
    start.move(1)
    assert start.act("resume") == (LOCAL, None)
    start.move(1)
    assert start.act("resume") == ("resume", _rows()[0])


def test_filtering_highlights_the_first_session_that_matches(tmp_path: Path) -> None:
    start = Picker(_rows(), launch=_launch(tmp_path), now=NOW)
    start.type("marketer")
    highlighted = start.highlighted()
    assert highlighted is not None
    assert highlighted.uid == "01M75JVX5C26R21YXGM1Q0W2BB"
    start.erase()
    for _ in "markete":
        start.erase()
    assert start.highlighted_launch() is not None


def _screen(monkeypatch: pytest.MonkeyPatch, rows: List[Paused], keys_sent: str) -> Any:
    """`run_picker` in a terminal, the keys pressed."""
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    monkeypatch.setattr(sessions, "_token", lambda: "the-token")
    monkeypatch.setattr(sessions, "listed_sessions", lambda token: list(rows))
    monkeypatch.setattr(launch, "interactive", lambda: True)
    with create_pipe_input() as keys:
        keys.send_text(keys_sent)
        monkeypatch.setattr(
            picker,
            "pick",
            lambda model: PICK(model, input=keys, output=DummyOutput()),
        )
        return sessions.run_picker(
            launch=[
                (LOCAL, "Start a new session on this machine"),
                (CLOUD, "On Datalayer"),
            ],
            highlighted=LOCAL,
        )


def test_the_start_screen_in_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = _rows()
    # Enter: the new session highlighted by default.
    assert _screen(monkeypatch, rows, "\r") == (LOCAL, None)
    # Down past the launch rows, Enter: the first session, answered to
    # `agent`, which resumes it as `agent --resume <address>` does, nothing run here.
    assert _screen(monkeypatch, rows, "\x1b[B\x1b[B\r") == ("resume", rows[0])
    # End: the last session.
    assert _screen(monkeypatch, rows, "\x1b[F\r") == ("resume", rows[1])
    # Esc: nothing chosen; `agent` leaves.
    assert _screen(monkeypatch, rows, "\x1b") is None
    # No session listed: nothing drawn, the highlighted launch row answered.
    assert _screen(monkeypatch, [], "") == (LOCAL, None)


def test_agents_starts_what_is_picked(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_runtimes.commands import agents

    asked: List[Any] = []

    def screen(*args: Any, **kwargs: Any) -> Optional[Tuple[str, Any]]:
        asked.append(kwargs)
        return answers.pop(0)

    monkeypatch.setattr(launch, "interactive", lambda: True)
    monkeypatch.setattr(sessions, "_token", lambda: "the-token")
    monkeypatch.setattr(sessions, "run_picker", screen)
    row = _rows()[1]
    answers: List[Any] = [(CLOUD, None), ("resume", row), (LOCAL, None), None]
    ran: List[List[str]] = []
    # A new session on Datalayer: `agent` alone, the default agentspec there.
    agents.pick_or_start(run=ran.append)
    assert ran == [[]]
    assert [key for key, _ in asked[0]["launch"]] == [CLOUD, LOCAL]
    assert asked[0]["highlighted"] == CLOUD
    # A session: joined where it lives, by its address.
    agents.pick_or_start(run=ran.append)
    assert ran[-1] == ["--resume", row.session_address]
    assert row.session_address == f"{row.agent_uid}:{row.uid}"
    # On this machine.
    agents.pick_or_start(run=ran.append)
    assert ran[-1] == ["--local"]
    # Esc: nothing.
    agents.pick_or_start(run=ran.append)
    assert len(ran) == 3
    # Signed out: this machine only.
    monkeypatch.setattr(sessions, "_token", lambda: "")
    answers.append((LOCAL, None))
    agents.pick_or_start(run=ran.append)
    assert [key for key, _ in asked[-1]["launch"]] == [LOCAL]


def test_agents_alone_draws_the_picker_and_agent_sessions_alone_lists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`agents` alone draws the picker; `agent sessions` alone is `agent sessions ls`."""
    from typer.testing import CliRunner

    from agent_runtimes.__main__ import app
    from agent_runtimes.commands import agents

    called: List[Any] = []
    listed: List[Any] = []
    monkeypatch.setattr(
        agents, "pick_or_start", lambda *args, **kwargs: called.append(args)
    )
    monkeypatch.setattr(sessions, "ls", lambda **kwargs: listed.append(kwargs))
    assert CliRunner().invoke(agents.app, ["--json"]).exit_code == 0
    assert CliRunner().invoke(app, ["sessions"]).exit_code == 0
    assert called == [(True, False)]
    assert listed == [
        {
            "local": False,
            "cloud": False,
            "agent": "",
            "everyone": False,
            "shared": False,
            "ended": False,
            "as_json": False,
            "server": None,
        }
    ]


def test_a_picked_row_goes_on_as_the_agent_program(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """From `agents`, the process becomes `agent` (beside it), never `agents` again."""
    import os
    import sys

    agents_program = tmp_path / "agents"
    agent_program = tmp_path / "agent"
    agents_program.write_text("")
    agent_program.write_text("")
    monkeypatch.setattr(sys, "argv", [str(agents_program)])
    assert sessions.agent_program() == str(agent_program)
    became: List[Any] = []
    monkeypatch.setattr(os, "execvp", lambda file, argv: became.append((file, argv)))
    address = "01M75JVX5C26R21YXGM1Q0W2CC:01M75JVX5C26R21YXGM1Q0W2BB"
    sessions._run_loop(["--resume", address])
    assert became == [(str(agent_program), [str(agent_program), "--resume", address])]


def test_a_pick_under_a_welcome_goes_on_without_a_second_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """The `agent` gone on with is told what is on the screen; the command said is the one to type."""
    import io
    import os

    from rich.console import Console

    said = io.StringIO()
    became: List[Any] = []
    monkeypatch.setattr(sessions, "console", Console(file=said, width=200))
    monkeypatch.setattr(sessions, "agent_program", lambda: "agent")
    monkeypatch.setattr(os, "execvp", lambda file, argv: became.append(argv))
    address = "01M75JVX5C26R21YXGM1Q0W2CC:01M75JVX5C26R21YXGM1Q0W2BB"
    sessions._run_loop(["--resume", address], welcomed=True, offered=True)
    sessions._run_loop(["connect", "https://books.agent.datalayer.ai"], welcomed=True)
    sessions._run_loop(["--resume"], welcomed=True)
    assert became == [
        ["agent", "--resume", address, "--welcomed", "--offered"],
        ["agent", "connect", "https://books.agent.datalayer.ai", "--welcomed"],
        ["agent", "--resume", "--welcomed"],
    ]
    # The direct form, as it is typed in a shell.
    assert said.getvalue().splitlines() == [
        f"agent --resume {address}",
        "agent connect https://books.agent.datalayer.ai",
        "agent --resume",
    ]
    # `--resume` alone, before an option, still opens the picker.
    from agent_runtimes.main import draws_banner_first, resume_alone

    assert resume_alone(["--resume", "--welcomed"]) == ["--resume", "", "--welcomed"]
    monkeypatch.setattr("sys.argv", ["/usr/bin/agent"])
    assert draws_banner_first(["--resume", "", "--welcomed"])


def test_the_sessions_picker_of_resume_alone_goes_on_under_its_welcome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import typer

    from agent_runtimes.chat import cli
    from agent_runtimes.commands import agents

    gone: List[Any] = []
    monkeypatch.setattr(
        sessions,
        "_run_loop",
        lambda arguments, welcomed=False, offered=False: gone.append(
            (arguments, welcomed, offered)
        ),
    )
    monkeypatch.setattr(agents, "pick_or_start", lambda run: run(["--resume", "A:S"]))
    for offered in (False, True):
        with pytest.raises(typer.Exit):
            cli._session_named(
                "",
                False,
                None,
                local=False,
                cloud=False,
                welcomed=True,
                offered=offered,
            )
    assert gone == [
        (["--resume", "A:S"], True, False),
        (["--resume", "A:S"], True, True),
    ]


def _operator_session(uid: str, deployment_uid: str, title: str) -> dict:
    return {
        "uid": uid,
        "agent_uid": "01M4DF584YAF36ACJRTYG341AA",
        "agentspec_uid": "01M4DF584YAF36ACJRTYG341E5",
        "deployment_uid": deployment_uid,
        "state": "paused",
        "agent": "accounting",
        "title": title,
        "started_at": f"2026-10-15T13:00:{uid[-2:]}Z",
        "turns": 1,
    }


def test_a_session_is_listed_once_and_only_when_it_can_be_gone_on_with() -> None:
    same = "What is seven times six? Answer with the number only."
    described = [
        # Sessions of a deployment the person does not have (somebody
        # else's, or taken down), with no address to open: drawn greyed at
        # the start before, never resumable; not listed.
        _operator_session(f"01M4DF584YAF36ACJRTYG3410{n}", "dep-gone", same)
        for n in range(3)
    ] + [
        _operator_session("01M4DF584YAF36ACJRTYG34199", "dep-mine", "Mine"),
        # A session answered twice: listed once.
        _operator_session("01M4DF584YAF36ACJRTYG34199", "dep-mine", "Mine"),
    ]
    rows = paused_of(
        described,
        ON_DATALAYER,
        {"dep-mine": {"uid": "dep-mine", "agentspec_name": "Books"}},
        {},
    )
    assert [row.why_not for row in rows[:3]] == [DEPLOYMENT_WHY_NOT] * 3
    shown = listed(rows)
    assert [row.uid for row in shown] == ["01M4DF584YAF36ACJRTYG34199"]
    assert all(row.resumable for row in shown)
    drawn = "\n".join(line for _, line in Picker(shown, now=NOW, width=120).lines())
    assert drawn.count("01M4DF584YAF36ACJRTYG34199") == 1
    assert "01M4DF584YAF36ACJRTYG3410" not in drawn


def test_a_paused_deployments_session_says_paused_and_gives_the_width_back() -> None:
    row = Paused(
        "72a52412b51f401ab91555394f4ef82c",
        "agent",
        "mh49-pi",
        "Which coding agent are you?",
        ON_DATALAYER,
        "2026-10-28T09:00:00Z",
        agentspec_uid="app-1",
        agentspec_name="shield-mv-guardian",
        deployment_uid="dep-1",
        deployment_paused=True,
    )
    lines = table_lines([cells_of_row(row, 1, NOW)], 130)
    assert "| paused |" in lines[2] and "deployment" not in lines[2]
    # The uid whole, and the agent's name, beside the Agent UID column.
    assert "| 72a52412b51f401ab91555394f4ef82c |" in lines[2]
    assert "| shield-mv-guardian |" in lines[2]
    # Piped too.
    assert "| paused |" in table_lines([cells_of_row(row, 1, NOW)])[2]
