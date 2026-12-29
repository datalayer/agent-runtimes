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


def test_the_reason_is_under_its_name(monkeypatch) -> None:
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
    assert why in lines[first + 1]
    assert "U2" in lines[first + 2]


def test_a_row_carries_the_operators_reason() -> None:
    row = agent_list.row_of(
        {"uid": "U1", "phase": "failed", "reason": "Its image could not be pulled."}
    )
    assert (row["phase"], row["reason"]) == ("failed", "Its image could not be pulled.")
    assert agent_list.row_of({"uid": "U2", "phase": "running"})["reason"] == ""
