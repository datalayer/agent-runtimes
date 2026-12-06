# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""On this machine, with no agentspec named: the default, or a pick."""

from __future__ import annotations

from typing import Any, List

import pytest

from agent_runtimes.agent import launch
from agent_runtimes.chat import cli


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> List[Any]:
    said: List[Any] = []
    monkeypatch.setattr(launch, "interactive", lambda: True)
    monkeypatch.setattr(launch, "default_agentspec", lambda: "blank")
    monkeypatch.setattr(launch, "default_agentspec_is_set", lambda: True)
    return said


def _answering(asked: List[Any], answer: str):  # type: ignore[no-untyped-def]
    def select(question: str, choices: list, default: str) -> str:
        asked.append((question, [label for label, _ in choices]))
        return answer

    return select


def test_the_default_or_a_pick_is_asked(asked, monkeypatch) -> None:
    monkeypatch.setattr(launch, "_select", _answering(asked, launch.LAUNCH_DEFAULT))
    assert cli._local_start(query=False) == "blank"
    question, labels = asked[0]
    assert question == "Which agent do you launch?"
    assert labels[0].startswith("Launch default agent (") and "Blank" in labels[0]
    assert labels[1] == "Launch a new agent"

    monkeypatch.setattr(launch, "_select", _answering(asked, launch.LAUNCH_NEW))
    # None: the agentspecs are listed next.
    assert cli._local_start(query=False) is None


def test_nobody_to_ask_or_a_query_takes_the_default_set(asked, monkeypatch) -> None:
    monkeypatch.setattr(launch, "_select", lambda *a: pytest.fail("asked"))
    assert cli._local_start(query=True) == "blank"
    monkeypatch.setattr(launch, "interactive", lambda: False)
    assert cli._local_start(query=False) == "blank"
    monkeypatch.setattr(launch, "default_agentspec_is_set", lambda: False)
    assert cli._local_start(query=False) is None
