# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The waiting indicator: one pulse for every wait, steps checked once done."""

from __future__ import annotations

import io

import pytest
from rich.console import Console

from agent_runtimes.chat.activity import Activity
from agent_runtimes.chat.spinners import (
    BLOCKS,
    FRAME_SECONDS,
    PULSE,
    SPINNERS,
    Spin,
    glyphs,
    spinner_frame,
)


def _console(terminal: bool) -> tuple[Console, io.StringIO]:
    out = io.StringIO()
    return Console(file=out, force_terminal=terminal, width=100, color_system=None), out


@pytest.mark.parametrize("name", sorted(SPINNERS))
def test_each_spinner_cycles_through_its_frames(name: str) -> None:
    drawn = [
        spinner_frame(name, i * FRAME_SECONDS + 0.01).plain
        for i in range(len(SPINNERS[name]))
    ]
    assert tuple(drawn) == glyphs(name)


def test_the_start_spins_blocks_and_the_answer_pulses() -> None:
    # The waits at the start turn a block; the model's answer pulses.
    assert glyphs(BLOCKS) == ("▖", "▘", "▝", "▗")
    assert Activity(_console(terminal=True)[0])._spin.name == BLOCKS
    assert "⬤" in glyphs(PULSE)


def test_an_unknown_spinner_name_fails_at_once() -> None:
    with pytest.raises(KeyError):
        Spin("spiral")


def test_each_finished_step_is_checked_off_a_terminal() -> None:
    console, out = _console(terminal=False)
    with Activity(console) as activity:
        activity.step("Starting Assistant…")
        activity.step("Setting up Assistant…")
    assert out.getvalue().splitlines() == [
        "✓ Starting Assistant…",
        "✓ Setting up Assistant…",
    ]


def test_a_failed_wait_marks_its_last_step() -> None:
    console, out = _console(terminal=False)
    with pytest.raises(RuntimeError), Activity(console) as activity:
        activity.step("Starting Assistant…")
        raise RuntimeError("no answer")
    assert out.getvalue().splitlines() == ["✗ Starting Assistant…"]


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


def test_a_wait_pulses_and_leaves_no_line() -> None:
    """Reading the credits, looking for the running agents: pulsed, gone once
    what follows is printed."""
    console, out = _console(terminal=True)
    activity = Activity(console)
    activity.wait("Reading your credits…")
    assert activity._live is not None
    activity.clear()
    assert activity._live is None
    console.print("Credits: 1.00 left.")
    activity.wait("Looking for your running agents…")
    activity.step("Starting Assistant…")
    activity.stop()
    lines = [line for line in out.getvalue().splitlines() if line.strip()]
    assert not any("Reading your credits" in line for line in lines[-2:])
    assert lines[-1].endswith("✓ Starting Assistant…")
    assert not any(line.startswith("✓ Looking") for line in lines)


def test_a_question_stops_the_pulse_first() -> None:
    from agent_runtimes.agent import launch

    quieted: list[int] = []
    with launch.asking_quiets(lambda: quieted.append(1)):
        assert launch._BEFORE_ASKING
    assert not launch._BEFORE_ASKING


def test_the_start_pulse_stops_before_anything_is_said() -> None:
    from agent_runtimes.chat import welcome

    console, out = _console(terminal=True)
    welcome.wait_under(console)
    assert welcome._waiting is not None
    welcome.stop_waiting()
    assert welcome._waiting is None
    welcome.stop_waiting()  # once is enough
    off, _ = _console(terminal=False)
    welcome.wait_under(off)
    assert welcome._waiting is None
