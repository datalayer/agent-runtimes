# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Ctrl+C while the agent thinks stops the turn, and the chat goes on.

At the prompt Ctrl+C still leaves (`test_agent_leave_goodbye`); during a turn
it cancels the turn, says so, and the process's leave handler is back after.
"""

from __future__ import annotations

import asyncio
import os
import signal

import pytest

from agent_runtimes.chat import cli
from agent_runtimes.chat.tux import CliTux


@pytest.mark.skipif(
    not hasattr(signal, "SIGINT") or os.name == "nt", reason="loop signal handlers"
)
def test_ctrl_c_during_a_turn_stops_it_and_keeps_the_chat() -> None:
    tux = CliTux(agent_url="http://127.0.0.1:1/agent")
    ran: list[str] = []

    async def thinking(line: str) -> bool:
        ran.append(line)
        os.kill(os.getpid(), signal.SIGINT)
        await asyncio.sleep(5)
        ran.append("answered")
        return True

    tux.run_line = thinking  # type: ignore[method-assign]
    with tux.console.capture() as captured:
        result = asyncio.run(tux.run_turn("a long question"))
    assert result is False
    assert ran == ["a long question"]
    assert "Stopped" in captured.get()
    assert signal.getsignal(signal.SIGINT) is cli._leave_handler


def test_a_turn_that_ends_keeps_its_answer_and_the_leave_handler() -> None:
    tux = CliTux(agent_url="http://127.0.0.1:1/agent")

    async def quick(line: str) -> bool:
        return True

    tux.run_line = quick  # type: ignore[method-assign]
    assert asyncio.run(tux.run_turn("hi")) is True
    assert signal.getsignal(signal.SIGINT) is cli._leave_handler
