# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The waiting indicator: one pulse for every wait, steps checked once done."""

from __future__ import annotations

import io

import pytest
from rich.console import Console

from agent_runtimes.chat.activity import PULSE_FRAMES, Activity, pulse_frame


def _console(terminal: bool) -> tuple[Console, io.StringIO]:
    out = io.StringIO()
    return Console(file=out, force_terminal=terminal, width=100, color_system=None), out


def test_the_pulse_cycles_through_its_frames() -> None:
    glyphs = [pulse_frame(i * 0.12 + 0.01).plain for i in range(len(PULSE_FRAMES))]
    assert glyphs == [glyph for glyph, _ in PULSE_FRAMES]


def test_each_finished_step_is_checked_off_a_terminal() -> None:
    console, out = _console(terminal=False)
    with Activity(console) as activity:
        activity.step("Waiting for runtime r1…")
        activity.step("Waiting for Datalayer to set up r1…")
    assert out.getvalue().splitlines() == [
        "✓ Waiting for runtime r1…",
        "✓ Waiting for Datalayer to set up r1…",
    ]


def test_a_failed_wait_marks_its_last_step() -> None:
    console, out = _console(terminal=False)
    with pytest.raises(RuntimeError), Activity(console) as activity:
        activity.step("Waiting for runtime r1…")
        raise RuntimeError("no answer")
    assert out.getvalue().splitlines() == ["✗ Waiting for runtime r1…"]


def test_a_note_stops_the_animation_until_the_next_step() -> None:
    console, out = _console(terminal=True)
    activity = Activity(console)
    activity.step("Reconnecting to r1…")
    assert activity._live is not None
    activity.note("r1 does not answer: launching a new agent.")
    assert activity._live is None
    activity.step("Launching…")
    assert activity._live is not None
    activity.stop()
    text = out.getvalue()
    assert "· Reconnecting to r1…" in text
    assert "r1 does not answer" in text
    assert "✓ Launching…" in text
