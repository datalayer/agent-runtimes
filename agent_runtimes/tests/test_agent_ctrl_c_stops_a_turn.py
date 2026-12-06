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


def test_a_slash_command_keeps_the_process_s_ctrl_c() -> None:
    """`/suggestions` asks with a blocking input(): no loop handler is put in
    its way, so Ctrl+C still raises where it reads."""
    tux = CliTux(agent_url="http://127.0.0.1:1/agent")
    seen: list[object] = []

    async def command(line: str) -> bool:
        seen.append(signal.getsignal(signal.SIGINT))
        return True

    tux.run_line = command  # type: ignore[method-assign]
    assert asyncio.run(tux.run_turn("/suggestions")) is True
    assert seen == [cli._leave_handler]


def test_the_approval_question_is_read_on_the_loop_and_cancelled_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancelled with the turn, the question leaves no reader on stdin."""
    import prompt_toolkit

    closed: list[str] = []

    class Session:
        async def prompt_async(self, message: str) -> str:
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                closed.append(message)
                raise
            return "y"

    monkeypatch.setattr(prompt_toolkit, "PromptSession", Session)
    tux = CliTux(agent_url="http://127.0.0.1:1/agent")

    async def asked_then_stopped() -> None:
        question = asyncio.ensure_future(tux._ask_approve())
        await asyncio.sleep(0.05)
        question.cancel()
        with pytest.raises(asyncio.CancelledError):
            await question

    asyncio.run(asked_then_stopped())
    assert closed == ["  Approve? [y/N] "]
