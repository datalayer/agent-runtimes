# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`coder` is `agent --spec coder --eggs`."""

from __future__ import annotations

import sys
from pathlib import Path

from agent_runtimes import main as entry
from agent_runtimes.specs.agents import get_agent_spec

ROOT = Path(__file__).resolve().parents[2]


def test_coder_launches_agent_with_the_coder_spec(monkeypatch) -> None:
    ran: list[list[str]] = []
    monkeypatch.setattr(sys, "argv", ["coder", "--local"])
    monkeypatch.setattr(entry, "main", lambda: ran.append(sys.argv[1:]))
    entry.coder()
    assert ran == [["--spec", "coder", "--eggs", "--local"]]


def test_coder_alone_opens_the_workspace_not_the_commands(monkeypatch) -> None:
    """`coder` alone is `agent --spec coder --eggs`: the welcome and the coder agent,
    not the list of commands `agent-runtimes` prints."""
    from agent_runtimes.agent.entrypoint import opens_workspace

    assert opens_workspace("/usr/local/bin/coder")
    monkeypatch.setattr(sys, "argv", ["/usr/local/bin/coder"])
    shown: list[list[str]] = []
    monkeypatch.setattr(entry, "main", lambda: shown.append(sys.argv[1:]))
    entry.coder()
    assert shown == [["--spec", "coder", "--eggs"]]
    assert entry.draws_banner_first(shown[0])


def test_the_coder_program_is_installed_and_its_spec_exists() -> None:
    assert (
        'coder = "agent_runtimes.main:coder"' in (ROOT / "pyproject.toml").read_text()
    )
    spec = get_agent_spec(entry.CODER_SPEC)
    assert spec is not None and spec.name == "Coder"
