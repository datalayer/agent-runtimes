# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""/status shows the status, and nothing it hits ends the chat.

It read the version from a module the v2 migration removed: the ImportError
ended the chat, whose leaving asked to pause the cloud agent.
"""

from __future__ import annotations

import asyncio

from agent_runtimes.chat.banner import AGENT_VERSION
from agent_runtimes.chat.commands import status
from agent_runtimes.chat.tux import CliTux


def test_status_says_the_version_without_failing() -> None:
    tux = CliTux(agent_url="http://127.0.0.1:1/agent", server_url="http://127.0.0.1:1")
    with tux.console.capture() as captured:
        asyncio.run(status.execute(tux))
    said = captured.get()
    assert "Agent Status" in said
    assert f"Version: {AGENT_VERSION}" in said


def test_a_command_that_fails_is_said_and_the_chat_goes_on() -> None:
    tux = CliTux(agent_url="http://127.0.0.1:1/agent")
    tux.running = True
    lines = iter(["/broken", "/exit"])
    ran: list[str] = []

    async def prompt() -> str:
        return next(lines)

    async def run_line(line: str) -> bool:
        ran.append(line)
        if line == "/broken":
            raise ImportError("cannot import name 'x'")
        tux.running = False
        return True

    tux.show_prompt = prompt  # type: ignore[method-assign]
    tux.run_line = run_line  # type: ignore[method-assign]
    tux._show_foreign_turns = lambda: asyncio.sleep(0)  # type: ignore[method-assign]
    with tux.console.capture() as captured:
        asyncio.run(tux.chat_loop())
    assert ran == ["/broken", "/exit"]
    assert "cannot import name 'x'" in captured.get()
