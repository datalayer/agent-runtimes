# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What is listed, and how: only the sessions that run or can be gone on
with, in a table.

A paused session that is listed is resumable, or opened at its address; one
nothing resumes from here (somebody else's deployment, a seat whose run is
not named) is not listed by the picker, and forking one says the command
that forks its kind. The list is a table: in a terminal it fits the width,
the title cut, the agent's ULID and the session's whole in columns of their
own (a row longer than a narrow terminal rather than a uid cut); piped, it is
a markdown table; in the picker a row stays one line.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest
from rich.console import Console

from agent_runtimes.agent import picker
from agent_runtimes.agent.paused import (
    MANAGED_BY_PLACE,
    ON_DATALAYER,
    ON_THIS_MACHINE,
    TEAM_WHY_NOT,
    Paused,
    fork_command,
    is_listed,
    listed,
    paused_of,
)
from agent_runtimes.agent.picker import Picker, listing_lines, why_not
from agent_runtimes.agent.session_table import (
    COLUMNS,
    cells_of_row,
    cells_of_session,
    table_lines,
)
from agent_runtimes.commands import sessions as command

NOW = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)
UID = "01M780EXBBXNNH629KKJJ3PR62"
#: The agent's ULID: the first half of a session's address.
AGENT = "01M780EXBBXNNH629KKJJ3PR6A"
LONG = (
    "Which native agent are you? Answer in one short sentence, then stop — and say why."
)


def _row(uid: str, state: str = "paused", **more: Any) -> Paused:
    facts: Dict[str, Any] = dict(
        uid=uid,
        kind="runtime-agent",
        agent="marketer",
        name="The autumn campaign",
        where=ON_DATALAYER,
        started_at="2026-11-12T09:00:00+00:00",
        turns=4,
        agentspec_uid="agent:marketer",
        state=state,
        agent_uid=AGENT,
        mode="team",
    )
    return Paused(**{**facts, **more})


def _described() -> List[Dict[str, Any]]:
    """Give sessions as the Operator lists them, of every kind and state."""
    base = {"agent": "an-agent", "started_at": "2026-11-12T09:00:00+00:00"}
    return [
        {
            **base,
            "uid": "agent-paused",
            "state": "paused",
            "agentspec_uid": "agent:assistant",
        },
        {
            **base,
            "uid": "agent-open",
            "state": "open",
            "agentspec_uid": "agent:assistant",
        },
        {**base, "uid": "preview-paused", "state": "paused", "agentspec_uid": "app-1"},
        {
            **base,
            "uid": "mine-paused",
            "state": "paused",
            "agentspec_uid": "app-1",
            "deployment_uid": "dep-mine",
        },
        {
            **base,
            "uid": "theirs-paused",
            "state": "paused",
            "agentspec_uid": "app-2",
            "deployment_uid": "dep-theirs",
        },
        {
            **base,
            "uid": "seat-paused",
            "state": "paused",
            "agentspec_uid": "team:crew",
            "runs_on": {"kind": "team_run", "execution_id": "exec_1", "seat": "coder"},
        },
        {
            **base,
            "uid": "seat-no-run",
            "state": "paused",
            "agentspec_uid": "team:crew",
            "runs_on": {"kind": "team_run"},
        },
    ]


DEPLOYMENTS = {
    "dep-mine": {
        "uid": "dep-mine",
        "agentspec_name": "Desk",
        "slug": "desk",
        "target": "hosted",
    }
}


def _rows() -> List[Paused]:
    return paused_of(_described(), ON_DATALAYER, DEPLOYMENTS, {}, ("open", "paused"))


# --- what is listed -----------------------------------------------------------------


def test_only_running_and_resumable_sessions_are_listed() -> None:
    rows = _rows()
    assert {row.uid for row in listed(rows)} == {
        "agent-paused",
        "agent-open",
        "preview-paused",
        "mine-paused",
        "seat-paused",
    }
    by_uid = {row.uid: row for row in rows}
    # A seat whose run nobody names: nothing resumes it.
    assert by_uid["seat-no-run"].why_not == TEAM_WHY_NOT and not is_listed(
        by_uid["seat-no-run"]
    )
    # Somebody else's deployment, at no address a terminal knows: not from here.
    assert not is_listed(by_uid["theirs-paused"])


def test_every_session_listed_as_paused_resumes() -> None:
    """The invariant: a paused row that is listed is resumed by Enter, or
    opened at the address its row says — or this test fails."""
    paused = [row for row in listed(_rows()) if row.state == "paused"]
    assert paused
    for row in paused:
        refused = why_not("resume", row)
        assert refused == "" or (row.address and row.address in refused), row.uid
        if not refused:
            assert Picker([row]).act("resume") == ("resume", row)


def test_the_picker_lists_them_and_every_session_lists_the_rest_too(
    tmp_path: Path,
) -> None:
    answered = {"sessions": _described(), "deployments": list(DEPLOYMENTS.values())}
    stubs = dict(asker=lambda token: answered, names={}, root=tmp_path / "sessions")
    assert {row.uid for row in command.listed_sessions("the-token", **stubs)} == {
        row.uid for row in listed(_rows())
    }
    assert {row.uid for row in command.every_session("the-token", **stubs)} >= {
        "theirs-paused",
        "seat-no-run",
    }


def test_forking_a_session_names_the_command_that_forks_its_kind() -> None:
    # Any session by its address, wherever it lives.
    assert fork_command(_row(UID)) == f"agent sessions fork {AGENT}:{UID}"
    assert (
        fork_command(_row(UID, where=ON_THIS_MACHINE))
        == f"agent sessions fork {AGENT}:{UID}"
    )
    # A seat of a team run is forked with its run.
    seat = _row(UID, kind="agent", agentspec_uid="team:crew")
    assert fork_command(seat).startswith("agent-teams sessions clone <run>")
    assert (
        fork_command(_row(UID, "paused", agentspec_uid="team:crew", team_run="exec_1"))
        == "agent-teams sessions clone exec_1"
    )


# --- the table ---------------------------------------------------------------------


def _cells(titles: List[str]) -> List[List[str]]:
    return [
        cells_of_row(_row(UID, name=title), number, NOW)
        for number, title in enumerate(titles, start=1)
    ]


def test_piped_the_table_is_markdown_with_nothing_cut() -> None:
    lines = table_lines(_cells([LONG, "a | b"]))
    assert [cell.strip() for cell in lines[0].strip("|").split("|")] == list(COLUMNS)
    assert all(
        set(cell.strip()) <= set("-:") for cell in lines[1].strip("|").split("|")
    )
    assert len({len(line) for line in lines}) == 1, "aligned"
    # The agent's ULID and the session's, each whole in its column.
    assert (
        f"|   1 | marketer | {AGENT} | {UID} | paused | team |     4 | 3h  | {LONG} |"
        in lines[2]
    )
    # A pipe in a title is escaped: the row keeps its cells.
    assert lines[3].rstrip().endswith("| a \\| b" + " " * (len(LONG) - 6) + " |")


HEX = "72a52412b51f401ab91555394f4ef82c"
SCHEDULED = "scheduled-e63f8642-a01b-43ec-88ac-28c74f3a5879-20261111"
#: A ULID with no agent known: its Agent UID cell is empty.
ALONE = "01M75JVX5C26R21YXGM1Q0W204"


def _mixed() -> List[List[str]]:
    """ULIDs, a 32-character hexadecimal uid, one long scheduled uid, and a
    session whose agent is not known.
    """
    rows = [
        _row(
            UID,
            name="List my GitHub repositories, names only.",
            agent="coding-agent-claude-code",
        ),
        _row(HEX, name=""),
        _row(SCHEDULED, name=LONG),
        _row(ALONE, name="Short", agent_uid=""),
    ]
    return [cells_of_row(row, number, NOW) for number, row in enumerate(rows, start=1)]


def _column(lines: List[str], name: str) -> List[str]:
    header = [cell.strip() for cell in lines[0].strip("|").split("|")]
    at = header.index(name)
    return [line.strip("|").split("|")[at].strip() for line in lines[2:]]


def _uids_are_whole(lines: List[str]) -> None:
    """The agent's ULID and the session's are whole, wherever they are drawn;
    a uid longer than 32 (a scheduled run's) is cut in its middle, its start
    and its end kept.
    """
    agents, sessions = _column(lines, "Agent UID"), _column(lines, "Session UID")
    assert agents == [AGENT, AGENT, AGENT, ""]
    assert sessions[0] == UID and sessions[1] == HEX and sessions[3] == ALONE
    assert sessions[2].startswith("scheduled-e63f8642-") and sessions[2].endswith(
        "-20261111"
    )
    assert "…" in sessions[2] and len(sessions[2]) == 32
    assert SCHEDULED not in "".join(lines)


#: Two whole ULIDs, a 32-character uid and every other column at its least:
#: no line of :func:`_mixed` is shorter.
LEAST = 125

#: The least with the Mode column: under it, Mode is left out.
WITH_MODE = LEAST + len("Mode | ")

#: The columns without Mode: what a terminal narrower than that draws.
NO_MODE = [name for name in COLUMNS if name != "Mode"]


@pytest.mark.parametrize("width", [LEAST, 128, WITH_MODE, 137, 147, 177, 207])
def test_in_a_terminal_a_row_is_one_line_and_the_title_takes_the_rest(
    width: int,
) -> None:
    lines = table_lines(_mixed(), width)
    assert {len(line) for line in lines} == {width}, "one line a row, the width taken"
    header = [cell.strip() for cell in lines[0].strip("|").split("|")]
    # The mode is drawn once a row fits with it.
    assert header == (list(COLUMNS) if width >= WITH_MODE else NO_MODE)
    _uids_are_whole(lines)
    agents, titles = _column(lines, "Agent"), _column(lines, "Name")
    # "Unnamed session" is never cut.
    assert titles[1] == "Unnamed session" and titles[3] == "Short"
    if width >= 137:
        # The title's column its 20 before the agent's name has more than its
        # least (a cut never ends on a space).
        assert len(titles[0]) >= 19 and len(titles[2]) >= 19
    if width >= 147:
        assert len(agents[0]) >= 19
    if width >= 177:
        # Nothing but the long title is cut, and the title takes all that is
        # left.
        assert agents[0] == "coding-agent-claude-code"
        assert titles[0] == "List my GitHub repositories, names only."
        assert titles[2].endswith("…") and len(titles[2]) > 40


@pytest.mark.parametrize("width", [80, 100, 117])
def test_in_a_narrower_terminal_a_row_wraps_and_no_uid_is_cut(width: int) -> None:
    """Under the least a row of two whole ULIDs takes, a row is longer than the
    width (the terminal wraps it) rather than a uid being cut."""
    lines = table_lines(_mixed(), width)
    assert {len(line) for line in lines} == {LEAST}, "aligned, longer than the width"
    assert [cell.strip() for cell in lines[0].strip("|").split("|")] == NO_MODE
    _uids_are_whole(lines)
    agents, titles = _column(lines, "Agent"), _column(lines, "Name")
    # What gives is the agent's name and the title, to their least.
    assert agents[0] == "coding-ag…" and agents[1] == "marketer"
    assert titles[0] == "List my GitHub…" and titles[1] == "Unnamed session"


def test_the_agent_gives_before_the_title_and_a_ulid_last() -> None:
    lines = table_lines(_cells([LONG, "Short"]), 120)
    assert all(len(line) == 120 for line in lines)
    assert f"| {AGENT} | {UID} |" in lines[2] and "| marketer |" in lines[2]
    assert lines[2].rstrip(" |").endswith("…") and LONG not in lines[2]
    # With room for it, nothing but the title is cut.
    wide = table_lines(_cells([LONG, "Short"]), 160)[2]
    assert f"| marketer | {AGENT} | {UID} | paused | team |     4 | 3h " in wide
    assert table_lines(_cells(["Short"]), 160)[2].rstrip().endswith("| Short |")
    # Narrower, the agent's name gives first, and no ULID is cut.
    narrow = table_lines(_cells([LONG, "Short"]), 100)[2]
    assert f"| {AGENT} | {UID} |" in narrow and "| marketer |" in narrow


def test_under_80_columns_turns_is_left_out_when_a_row_does_not_fit() -> None:
    def header(rows: List[List[str]], width: int) -> List[str]:
        return [
            cell.strip() for cell in table_lines(rows, width)[0].strip("|").split("|")
        ]

    # Two whole ULIDs never fit under 80: Turns is left out there, kept from 80.
    # Mode gives before it, at any width.
    assert header(_mixed(), 82) == NO_MODE
    assert header(_mixed(), 80) == NO_MODE
    without = [name for name in NO_MODE if name != "Turns"]
    for width in (79, 72, 64):
        lines = table_lines(_mixed(), width)
        assert header(_mixed(), width) == without
        _uids_are_whole(lines)
        assert {len(line) for line in lines} == {LEAST - len("Turns | ")}
    # A row of short uids that fits keeps Turns, and loses it once it does not.
    short = [cells_of_row(_row("local-one", agent_uid="", name=LONG), 1, NOW)]
    assert header(short, 79) == NO_MODE
    assert header(short, 90) == list(COLUMNS)
    assert all(len(line) == 79 for line in table_lines(short, 79))
    assert header(short, 72) == without
    assert all(len(line) == 72 for line in table_lines(short, 72))
    # The numbers still set to the right, whichever columns are left.
    fits = table_lines(short, 79)
    assert fits[1].split("|")[1].strip().endswith(":")
    assert fits[1].split("|")[6].strip().endswith(":")
    assert table_lines(short, 72)[1].split("|")[1].strip().endswith(":")


def test_piped_every_uid_is_whole() -> None:
    lines = table_lines(_mixed())
    assert SCHEDULED in lines[4] and HEX in lines[3] and LONG in lines[4]
    assert _column(lines, "Agent UID") == [AGENT, AGENT, AGENT, ""]
    assert _column(lines, "Session UID") == [UID, HEX, SCHEDULED, ALONE]


def test_list_in_a_terminal_fits_its_width_and_piped_cuts_nothing() -> None:
    session = {
        "address": f"{AGENT}:{UID}",
        "state": "paused",
        "kind": "runtime-agent",
        "agent": "default",
        "turns": 1,
        "name": LONG,
    }
    out = io.StringIO()
    command.print_sessions_table(
        [session], Console(file=out, width=120, force_terminal=True, color_system=None)
    )
    drawn = out.getvalue().splitlines()
    assert len(drawn) == 3 and all(len(line) <= 120 for line in drawn)
    assert f"| {AGENT} | {UID} |" in drawn[2] and drawn[2].rstrip(" |").endswith("…")
    out = io.StringIO()
    command.print_sessions_table(
        [session], Console(file=out, width=80, force_terminal=False)
    )
    piped = out.getvalue().splitlines()
    assert len(piped) == 3 and LONG in piped[2] and piped[1].startswith("| --: | ---")
    assert f"| {AGENT} | {UID} |" in piped[2]


def test_list_groups_the_sessions_by_agent_and_says_an_agent_once_in_a_terminal() -> (
    None
):
    other = "01M94TBFFKRB2B53A72QKTDTRS"

    def session(agent: str, uid: str, name: str) -> dict:
        return {
            "address": f"{agent}:{uid}",
            "state": "ended",
            "agent": name,
            "turns": 1,
            "name": uid,
        }

    listed = [
        session(AGENT, "s1", "Blank"),
        session(other, "s2", "Assistant"),
        session(AGENT, "s3", "Blank"),
    ]
    out = io.StringIO()
    command.print_sessions_table(
        listed, Console(file=out, width=160, force_terminal=True, color_system=None)
    )
    drawn = out.getvalue().splitlines()
    # The agent of the newest session first, its sessions together, said once.
    assert _column(drawn, "Session UID") == ["s1", "s3", "s2"]
    assert _column(drawn, "Agent UID") == [AGENT, "", other]
    assert _column(drawn, "Agent") == ["Blank", "", "Assistant"]
    out = io.StringIO()
    command.print_sessions_table(
        listed, Console(file=out, width=80, force_terminal=False)
    )
    piped = out.getvalue().splitlines()
    # Piped, every cell is said: a row copied alone still names its agent.
    assert _column(piped, "Agent UID") == [AGENT, AGENT, other]


def test_the_two_groups_are_two_tables_and_an_empty_group_says_so() -> None:
    here = _row("local-one", where=ON_THIS_MACHINE, name="Here")
    there = _row("cloud-one", name="There")
    lines = listing_lines([here, there], signed_in=True, now=NOW)
    first, second = lines.index("On this machine (1)"), lines.index("On Datalayer (1)")
    assert first < second
    # A title, how the place keeps its sessions, a blank line, the table, a
    # blank line: it pastes as markdown.
    assert (
        lines[first + 1] == MANAGED_BY_PLACE[ON_THIS_MACHINE]
        and lines[second + 1] == MANAGED_BY_PLACE[ON_DATALAYER]
        and lines[first + 2] == ""
        and lines[first + 3].startswith("| ")
        and lines[first + 6] == ""
    )
    assert (
        f"|   1 | marketer | {AGENT} | local-one" in lines[first + 5]
        and f"|   2 | marketer | {AGENT} | cloud-one" in lines[second + 5]
    )
    empty = listing_lines([there], signed_in=True, now=NOW)
    assert empty[:3] == [
        "On this machine (0)",
        MANAGED_BY_PLACE[ON_THIS_MACHINE],
        picker.NO_SESSION[ON_THIS_MACHINE],
    ]
    drawn = [line for _, line in Picker([there], now=NOW, width=130).lines()]
    assert f"   {picker.NO_SESSION[ON_THIS_MACHINE]}" in drawn


def test_the_picker_draws_each_group_as_a_table_a_row_one_line() -> None:
    rows = [
        _row("local-one", where=ON_THIS_MACHINE, name=LONG),
        _row(UID, name=LONG),
    ]
    model = Picker(rows, now=NOW, width=130)
    drawn = model.lines()
    table = [(style, line) for style, line in drawn if line[2:3] == "|"]
    assert all(len(line) <= 130 for _, line in table)
    # A header and its separator a group, then the rows: the highlighted one marked.
    assert [style for style, _ in table] == ["dim", "dim", "on", "dim", "dim", "row"]
    assert table[2][1].startswith(
        f"❯ |   1 | marketer | {AGENT} | local-one"
    ) and table[5][1].startswith(f"  |   2 | marketer | {AGENT} | {UID}")
    assert "…" in table[5][1]
    model.move(1)
    assert [style for style, line in model.lines() if line[2:3] == "|"][-1] == "on"


def test_a_session_of_the_api_is_a_row_of_the_same_table() -> None:
    session = {
        "address": f"{AGENT}:{UID}",
        "state": "paused",
        "kind": "runtime-agent",
        "agent": "default",
        "turns": 1,
        "started_at": "2026-11-12T11:00:00+00:00",
        "name": "",
        "mode": "session",
    }
    # Its address is split: the agent's ULID, then the session's.
    assert cells_of_session(session, 3, NOW) == [
        "3",
        "default",
        AGENT,
        UID,
        "paused",
        "session",
        "1",
        "1h",
        "Unnamed session",
    ]
    # Named by its uids, the same; with no agent known, its Agent UID is empty.
    named = {**session, "agent_uid": AGENT, "session_uid": UID}
    del named["address"]
    assert cells_of_session(named, 3, NOW) == cells_of_session(session, 3, NOW)
    alone = {**named, "agent_uid": "", "session_uid": "", "uid": UID}
    assert cells_of_session(alone, 3, NOW)[2:4] == ["", UID]
