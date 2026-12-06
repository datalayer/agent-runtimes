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
    DOTS,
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


def test_the_spinners_by_name() -> None:
    assert glyphs(BLOCKS) == ("▖", "▘", "▝", "▗")
    assert glyphs(DOTS)[0] == "⠋"
    assert "⬤" in glyphs(PULSE)


def test_an_unknown_spinner_name_fails_at_once() -> None:
    with pytest.raises(KeyError):
        Spin(name="spiral")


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


def test_one_spinner_for_every_wait_pulse_until_another_is_chosen(
    tmp_path, monkeypatch
) -> None:
    from agent_runtimes.chat import spinners

    settings = tmp_path / ".datalayer" / "settings.json"
    assert spinners.chosen_spinner(settings) == spinners.DEFAULT_SPINNER == PULSE

    monkeypatch.setattr(spinners, "_current", None)
    spinners.set_spinner("dots", settings)
    # Kept for the next sessions, beside what else the file holds.
    assert spinners.chosen_spinner(settings) == "dots"
    assert spinners.current_spinner() == "dots"
    settings.write_text('{"other": 1, "spinner": "dots"}')
    spinners.set_spinner("circle", settings)
    assert '"other": 1' in settings.read_text()
    # Every wait draws the session's spinner, the steps of a launch too.
    assert Spin().name is None and Activity(_console(True)[0])._spin.name is None
    assert spinner_frame("circle", 0.01).plain == "◐"

    with pytest.raises(KeyError):
        spinners.set_spinner("spiral", settings)
    settings.write_text('{"spinner": "spiral"}')
    with pytest.raises(ValueError, match="spiral"):
        spinners.chosen_spinner(settings)


def test_the_spinner_command_shows_them_all_and_chooses_one(
    tmp_path, monkeypatch
) -> None:
    import asyncio

    from agent_runtimes.chat import spinners
    from agent_runtimes.chat.commands import spinner

    monkeypatch.setattr(spinners, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(spinners, "_current", None)
    console, out = _console(terminal=False)
    tux = type("Tux", (), {"console": console})()

    asyncio.run(spinner.execute(tux))
    shown = out.getvalue()
    for name in SPINNERS:
        assert name in shown
    assert "pulse    (in use)" in shown

    asyncio.run(spinner.execute(tux, "growing"))
    assert spinners.current_spinner() == "growing"
    assert '"spinner": "growing"' in (tmp_path / "settings.json").read_text()
    asyncio.run(spinner.execute(tux, "spiral"))
    assert "There is no spinner 'spiral'" in out.getvalue()
