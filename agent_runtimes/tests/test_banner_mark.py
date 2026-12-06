# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The welcome and the about box end at their right border wherever the mark is drawn in one cell.

The tables say the mark (☰) takes two cells; most terminals draw it in one, and
a box laid out with it ended a cell short on its title's line (`agent about`).
"""

from __future__ import annotations

import io

import pytest
from rich.console import Console
from rich.text import Text

from agent_runtimes.chat import banner
from agent_runtimes.chat.animations.about import _about_panel


def _drawn(text: str) -> list[int]:
    """Each line's width as a one-cell-mark terminal draws it."""
    from rich.cells import cell_len

    return [
        cell_len(line.replace(banner.DATALAYER_MARK, banner.DATALAYER_MARK_STAND_IN))
        for line in text.splitlines()
        if line
    ]


@pytest.fixture
def one_cell_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(banner._drawn_cells, banner.DATALAYER_MARK, 1)


def test_the_about_box_ends_at_its_border(one_cell_mark: None) -> None:
    out = io.StringIO()
    console = Console(file=out, force_terminal=True, width=60, color_system=None)
    console.print(_about_panel(Text("AI Agents for Data Analysis")))
    drawn = out.getvalue()
    assert f"{banner.DATALAYER_MARK} Agent Runtimes" in drawn
    assert banner.DATALAYER_MARK_STAND_IN not in drawn
    assert set(_drawn(drawn)) == {60}


def test_away_from_a_terminal_the_mark_is_written_too(one_cell_mark: None) -> None:
    out = io.StringIO()
    Console(file=out, force_terminal=False, width=60, color_system=None).print(
        _about_panel(Text("x"))
    )
    drawn = out.getvalue()
    assert f"{banner.DATALAYER_MARK} Agent Runtimes" in drawn
    assert banner.DATALAYER_MARK_STAND_IN not in drawn
    assert set(_drawn(drawn)) == {60}


def test_a_terminal_drawing_the_mark_in_two_cells_lays_it_out_as_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(banner._drawn_cells, banner.DATALAYER_MARK, 2)
    assert banner.mark_to_lay_out() == banner.DATALAYER_MARK
