# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The table sessions are listed in: `agent sessions ls`, the picker's two
groups, and the listing printed where nobody is at the terminal.

One row a session, one line a row: its number, its agent's uid, its uid,
its state, its mode, its agent, its turns, its age and its name. `agent sessions ls`
lists the sessions of one agent together (`grouped_by_agent`), the agent
said on its first row alone in a terminal (`ditto_agents`). It is a markdown
table (`table_lines`) wherever it is drawn:

- in a terminal — `agent sessions ls`, and the picker, where a row can be
  highlighted — with the terminal's width: each uid column is as wide as
  its longest uid up to 32 characters (a ULID and a hexadecimal uid whole,
  never cut; a longer one cut in its middle with an ellipsis), the agent's
  up to 28, and the name takes the rest, cut with an ellipsis at its end;
  in a narrow terminal the agent's name gives first, then the name. Two
  whole ULIDs make a row about 120 columns at least: in a narrower terminal
  a row is longer than the width (it wraps) rather than a uid being cut.
  Under 80 columns Turns is left out when a row would not fit with it;
- piped, with no width: pipes and a header separator, nothing cut — it
  pastes as markdown, every uid whole.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, List, Mapping, Optional, Sequence

from agent_runtimes.agent.paused import Paused, _ago

#: The columns, in order: the agent's name first, then its uid. The name is the last, and the one that is cut.
#: The agent's ULID and the session's, each whole in a column of its own (their
#: address is ``<agent uid>:<session uid>``).
COLUMNS = (
    "#",
    "Agent",
    "Agent UID",
    "Session UID",
    "State",
    "Mode",
    "Turns",
    "Age",
    "Name",
)

#: The columns whose numbers are set to the right.
RIGHT_COLUMNS = ("#", "Turns")

ELLIPSIS = "…"

#: The least a name is cut to, however narrow the terminal.
NAME_MIN = 8

#: What a name is left with before another column gives.
NAME_WANT = 20

#: The most a uid's column takes: a ULID (26 characters) and a hexadecimal uid
#: (32) are whole; a longer uid (a scheduled run's) is cut in its middle.
UID_CAP = 32

#: The characters of a uid's end kept when it is cut in its middle.
UID_TAIL = 9

#: The uid columns, never cut but past :data:`UID_CAP`.
UID_COLUMNS = ("Agent UID", "Session UID")

#: The most the agent's column takes in a terminal, and the least it is cut to.
AGENT_CAP = 28
AGENT_MIN = 10

#: Under this many columns Turns is left out when a row does not fit.
NARROW = 80

NO_NAME = "(unnamed)"


def age(moment: str, now: Optional[datetime] = None) -> str:
    """How old, short enough for a column: ``5m``, ``3h``, ``14d``, ``now``."""
    said = _ago(moment, now)
    if not said or said == "just now":
        return "now" if said else ""
    count, unit = said.split()[:2]
    return f"{count}{unit[0]}"


def _one_line(text: str) -> str:
    """A cell on one line that cannot break its table: no newline, no bare pipe."""
    return " ".join(str(text).split()).replace("|", "\\|")


def cells_of_row(row: Paused, number: int, now: Optional[datetime] = None) -> List[str]:
    """A session of the picker as the table's cells."""
    return [
        str(number),
        _one_line(
            row.agent
            if row.kind == "runtime-agent"
            else (row.agentspec_name or row.agentspec_uid)
        ),
        row.agent_uid,
        row.uid,
        # The session's state alone: a paused deployment is asked about
        # when the session is resumed, not marked here.
        f"{row.state}, {row.locality}" if row.locality else row.state,
        row.mode,
        str(row.turns),
        age(row.started_at, now),
        _one_line(row.name) or NO_NAME,
    ]


def cells_of_session(
    session: Mapping[str, Any], number: int, now: Optional[datetime] = None
) -> List[str]:
    """A session as a runtime's API lists it, as the table's cells: its
    address, its state and locality, its mode, its agent, its turns, its age
    and its name.
    """
    state = str(session.get("state") or "")
    locality = str(session.get("locality") or "")
    address = str(session.get("address") or "")
    head, colon, tail = address.rpartition(":")
    agent_uid = str(session.get("agent_uid") or (head if colon else ""))
    session_uid = str(
        session.get("session_uid") or session.get("uid") or (tail if colon else address)
    )
    return [
        str(number),
        _one_line(str(session.get("agent") or session.get("agent_spec_id") or "")),
        agent_uid,
        session_uid,
        f"{state}, {locality}" if locality else state,
        str(session.get("mode") or ""),
        str(int(session.get("turns") or 0)),
        age(str(session.get("started_at") or session.get("opened_at") or ""), now),
        _one_line(str(session.get("name") or "")) or NO_NAME,
    ]


def _agent_of(session: Mapping[str, Any]) -> str:
    """The agent a session is of: its uid, else the head of its address."""
    head, colon, _ = str(session.get("address") or "").rpartition(":")
    return str(session.get("agent_uid") or (head if colon else "")).upper()


def grouped_by_agent(sessions: Sequence[Mapping[str, Any]]) -> List[Any]:
    """The sessions, those of one agent together: the agents in the order of
    their first session (the newest first, as the sessions are given), each
    agent's sessions in the order given.
    """
    groups: dict[str, List[Any]] = {}
    for session in sessions:
        groups.setdefault(_agent_of(session), []).append(session)
    return [session for group in groups.values() for session in group]


def ditto_agents(rows: Sequence[Sequence[str]]) -> List[List[str]]:
    """The rows of a grouped table with an agent said once: the agent's uid
    and name are left empty on the rows after its first, so each group
    reads as one block. For a terminal; a piped table keeps every cell.
    """
    uid, name = COLUMNS.index("Agent UID"), COLUMNS.index("Agent")
    drawn: List[List[str]] = []
    before = None
    for row in rows:
        cells = list(row)
        if before is not None and cells[uid] and cells[uid] == before:
            cells[uid], cells[name] = "", ""
        else:
            before = cells[uid]
        drawn.append(cells)
    return drawn


def cut(text: str, width: int) -> str:
    """A text cut to a width, its last character an ellipsis when it was."""
    if len(text) <= width:
        return text
    return text[: max(0, width - 1)].rstrip() + ELLIPSIS


def cut_middle(text: str, width: int) -> str:
    """A uid cut to a width in its middle: its start and its end are what
    tell one from another (``scheduled-e63f…-20261111``).
    """
    if len(text) <= width:
        return text
    tail = min(UID_TAIL, max(1, (width - 1) // 2))
    return text[: max(1, width - 1 - tail)] + ELLIPSIS + text[-tail:]


def _fit(natural: List[int], names: List[str], width: int, floor: int) -> List[int]:
    """The widths of the columns named, for a terminal ``width`` columns wide.

    Each uid takes its length up to :data:`UID_CAP` (a ULID whole, always),
    the agent's name up to :data:`AGENT_CAP`, and the name what is left —
    it alone takes up the slack. When that is under :data:`NAME_WANT`, the
    agent's name gives first, then the name down to ``floor``.
    """
    widths = dict(zip(names, natural))
    for name in UID_COLUMNS:
        widths[name] = min(widths[name], UID_CAP)
    widths["Agent"] = min(widths["Agent"], AGENT_CAP)
    name_width = widths.pop("Name")
    # "| " + cells joined by " | " + " |".
    borders = 3 * (len(names) - 1) + 4

    def left() -> int:
        return width - borders - sum(widths.values())

    want = min(name_width, NAME_WANT)
    if left() < want:
        widths["Agent"] = max(
            min(AGENT_MIN, widths["Agent"]), widths["Agent"] - (want - left())
        )
    widths["Name"] = max(floor, min(name_width, left()))
    return [widths[name] for name in names]


def table_lines(
    rows: Sequence[Sequence[str]], width: Optional[int] = None
) -> List[str]:
    """The table as markdown lines: the header, its separator, one line a row.

    With no ``width`` (piped), nothing is cut and nothing padded but to
    align: a GitHub-flavoured markdown table. With a ``width`` (a terminal's
    columns), a row is one line no longer than it: see :func:`_fit` for what
    each column takes; Mode is left out when a row does not fit, and under
    :data:`NARROW` columns Turns too.
    """
    names = list(COLUMNS)

    def natural() -> List[int]:
        # A markdown separator is three dashes at least.
        return [
            max(len(name), 3, *(len(row[COLUMNS.index(name)]) for row in rows))
            for name in names
        ]

    widths = natural()
    if width is not None:
        # "(unnamed)" is said whole, as any name that short is.
        said_names = [row[COLUMNS.index("Name")] for row in rows]
        floor = max(NAME_MIN, len(NO_NAME) if NO_NAME in said_names else 0)
        floor = min(floor, widths[-1])

        def overflows() -> bool:
            return sum(widths) + 3 * (len(names) - 1) + 4 > width

        widths = _fit(natural(), names, width, floor)
        if overflows():
            # The mode is fixed and said by `show` and `/info`: it gives first.
            names.remove("Mode")
            widths = _fit(natural(), names, width, floor)
        if width < NARROW and overflows():
            names.remove("Turns")
            widths = _fit(natural(), names, width, floor)
    right = [index for index, name in enumerate(names) if name in RIGHT_COLUMNS]

    def line(cells: Sequence[str]) -> str:
        drawn = []
        for index, name in enumerate(names):
            cell = cells[COLUMNS.index(name)]
            if name in UID_COLUMNS:
                cell = cut_middle(cell, widths[index])
            elif name in ("Agent", "Name"):
                cell = cut(cell, widths[index])
            drawn.append(
                cell.rjust(widths[index])
                if index in right
                else cell.ljust(widths[index])
            )
        return "| " + " | ".join(drawn) + " |"

    separator = (
        "| "
        + " | ".join(
            "-" * (widths[index] - 1) + ":" if index in right else "-" * widths[index]
            for index in range(len(names))
        )
        + " |"
    )
    return [line(COLUMNS), separator, *(line(row) for row in rows)]


__all__ = [
    "COLUMNS",
    "age",
    "cells_of_row",
    "cells_of_session",
    "cut",
    "cut_middle",
    "ditto_agents",
    "grouped_by_agent",
    "table_lines",
]
