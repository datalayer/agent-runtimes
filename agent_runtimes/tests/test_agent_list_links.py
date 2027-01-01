# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent ls`: each UID opens the agent's run page; piped, the table is plain."""

from __future__ import annotations

import io

from rich.console import Console

from agent_runtimes.commands import agent_list

UID = "01M93E92K198J98AAYM6NA832J"
ROWS = [
    {
        "uid": UID,
        "name": "Assistant",
        "phase": "paused",
        "engine": "datalayer",
        "billed_to": "eric (user)",
        "address": "",
        "shared_with": "private",
    }
]


def test_the_page_is_the_agents_run(monkeypatch) -> None:
    monkeypatch.delenv("DATALAYER_UI_URL", raising=False)
    assert agent_list.page_of(UID) == f"https://datalayer.ai/agents/my/{UID}/run"
    monkeypatch.setenv("DATALAYER_UI_URL", "https://example.test/")
    assert agent_list.page_of("U1") == "https://example.test/agents/my/U1/run"


def _printed(monkeypatch, *, terminal: bool) -> str:
    monkeypatch.delenv("DATALAYER_UI_URL", raising=False)
    out = io.StringIO()
    monkeypatch.setattr(
        agent_list, "console", Console(file=out, force_terminal=terminal, width=200)
    )
    agent_list.print_rows(ROWS)
    return out.getvalue()


def test_a_terminal_links_the_uid_to_its_page(monkeypatch) -> None:
    printed = _printed(monkeypatch, terminal=True)
    assert "\x1b]8;id=" in printed or "\x1b]8;;" in printed
    assert f"https://datalayer.ai/agents/my/{UID}/run" in printed


def test_piped_the_table_is_plain_text(monkeypatch) -> None:
    printed = _printed(monkeypatch, terminal=False)
    assert "\x1b" not in printed
    line = next(line for line in printed.splitlines() if UID in line)
    assert [cell.strip() for cell in line.split("│")[1:4]] == [
        UID,
        "Assistant",
        "paused",
    ]
    # A rich table, at its full width: no cell is cut.
    assert printed.startswith("╭")
    assert "…" not in printed


def test_the_reason_is_under_the_table(monkeypatch) -> None:
    why = "Its runtime ended (expired) without a pause: its conversation could not be kept."
    out = io.StringIO()
    monkeypatch.setattr(agent_list, "console", Console(file=out, width=80))
    agent_list.print_rows(
        [
            {**ROWS[0], "reason": why},
            {**ROWS[0], "uid": "U2", "phase": "running", "reason": ""},
        ]
    )
    lines = out.getvalue().splitlines()
    first = next(at for at, line in enumerate(lines) if UID in line)
    assert "Assistant" in lines[first]
    assert "U2" in lines[first + 1]
    assert [line for line in lines if why in line] == [lines[-1]]


def test_a_row_carries_the_operators_reason() -> None:
    row = agent_list.row_of(
        {"uid": "U1", "phase": "failed", "reason": "Its image could not be pulled."}
    )
    assert (row["phase"], row["reason"]) == ("failed", "Its image could not be pulled.")
    assert agent_list.row_of({"uid": "U2", "phase": "running"})["reason"] == ""


def test_agent_get_says_why_an_always_on_agent_does_not_run() -> None:
    """`agent get` of an always-on agent that spent its limit: its phase says
    ``starting`` with no reason, its always-on record says it waits and why.
    Seen in the Team Sessions drill: the session's agent stayed "starting"
    for hours with nothing said."""
    from agent_runtimes.commands.agent_list import always_on_says

    why = (
        "It has spent 61.36 of its 50.00 credits for today: its computer is "
        "started again tomorrow (UTC), or when you raise its limit."
    )
    assert always_on_says(True, 50.0, {"state": "waiting", "why": why}) == (
        f"yes, at most 50.0 credits a day (waiting: {why})"
    )
    assert always_on_says(True, 50.0, {"state": "paused", "why": ""}) == (
        "yes, at most 50.0 credits a day (paused)"
    )


def test_agent_get_says_only_the_limit_of_an_always_on_agent_that_runs() -> None:
    from agent_runtimes.commands.agent_list import always_on_says

    assert always_on_says(True, 10.0, {"state": "running", "why": ""}) == (
        "yes, at most 10.0 credits a day"
    )
    assert always_on_says(True, 10.0, None) == "yes, at most 10.0 credits a day"
    assert always_on_says(False, None, {"state": "waiting", "why": "x"}) == "no"


def test_an_always_on_agent_its_keeper_holds_is_waiting() -> None:
    """Held by its keeper it has a runtime with no pod, which the Operator says starting."""
    from agent_runtimes.commands import runtimes
    from agent_runtimes.commands.agent_list import row_of

    agent = {"uid": "01A", "name": "Drill", "phase": "starting"}
    held = {
        "always_on_record": {"state": "waiting", "why": "It spent its limit for today."}
    }
    row = row_of(agent, held)
    assert (row["phase"], row["reason"]) == ("waiting", "It spent its limit for today.")
    assert (
        row_of(agent, {"always_on_record": {"state": "starting"}})["phase"]
        == "starting"
    )
    assert row_of({**agent, "phase": "running"}, held)["phase"] == "running"

    kept = {
        "uid": "r1",
        "phase": "pending",
        "always_on": True,
        "waiting": "It spent its limit for today.",
    }
    assert runtimes.phase_said(runtimes.row_of(kept)) == "waiting"
    # A pod with no node yet is pending, in the scheduler's words.
    assert (
        runtimes.phase_said(runtimes.row_of({**kept, "always_on": False})) == "pending"
    )
    assert runtimes.phase_said(runtimes.row_of({**kept, "waiting": ""})) == "pending"


def test_agent_get_says_since_when_the_spend_of_the_day_counts() -> None:
    from agent_runtimes.commands.agent_list import spent_says

    assert spent_says({"spent_today": 12.3456, "spend_counted_from": None}) == (
        "12.35 credits"
    )
    # 14:05 UTC on 31 December 2026: the moment its limit was lowered.
    assert spent_says({"spent_today": 2.1, "spend_counted_from": 1798725900.0}) == (
        "2.10 credits since 14:05 UTC"
    )
