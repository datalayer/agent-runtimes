# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A local agent's session, as the prompt leaves: kept to resume, or deleted."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, List

import pytest

from agent_runtimes.agent import launch
from agent_runtimes.chat.commands import exit as exit_command
from agent_runtimes.chat.commands import pause, sessions_shared


def _local(printed: List[str]) -> Any:
    return SimpleNamespace(
        console=SimpleNamespace(
            print=lambda *a, **k: printed.append(" ".join(map(str, a)))
        ),
        session=SimpleNamespace(session_uid="01SESSION"),
        cloud_runtime=None,
        _agui_client=None,
        running=True,
    )


@pytest.fixture
def at_a_terminal(monkeypatch: pytest.MonkeyPatch) -> List[str]:
    asked: List[str] = []
    monkeypatch.setattr(launch, "interactive", lambda: True)
    return asked


def test_kept_it_is_paused_as_pause_does(at_a_terminal, monkeypatch) -> None:
    paused: List[Any] = []
    monkeypatch.setattr(
        launch, "_confirm", lambda q, d: at_a_terminal.append(q) or True
    )

    async def pause_it(tux: Any, argv: str = "") -> None:
        paused.append(tux)

    monkeypatch.setattr(pause, "execute", pause_it)
    printed: List[str] = []
    asyncio.run(exit_command.execute(_local(printed)))  # type: ignore[arg-type]
    assert at_a_terminal == [exit_command.KEEP_QUESTION] and len(paused) == 1


def test_not_kept_it_is_deleted(at_a_terminal, monkeypatch) -> None:
    called: List[tuple] = []
    monkeypatch.setattr(launch, "_confirm", lambda q, d: False)
    monkeypatch.setattr(
        sessions_shared,
        "ask",
        lambda tux, method, path, **k: called.append((method, path)),
    )
    printed: List[str] = []
    asyncio.run(exit_command.execute(_local(printed)))  # type: ignore[arg-type]
    assert called == [("DELETE", "/01SESSION")]
    assert "Session 01SESSION deleted." in printed
