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
    assert f"| {UID} | Assistant | paused" in printed
