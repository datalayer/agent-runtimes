# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`!command` runs in the agent's sandbox: through its Python, with the exit code read back."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys

from agent_runtimes.chat.execution import (
    SHELL_PROGRAM,
    SandboxExecutionResult,
    TuxExecutionGateway,
    _exit_code_of,
)


def _sandbox_running_here(code: str) -> SandboxExecutionResult:
    """What the sandbox answers, with this interpreter standing in for its kernel."""
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    return SandboxExecutionResult(
        code=code,
        success=ran.returncode == 0,
        execution_ok=True,
        stdout=ran.stdout,
        stderr=ran.stderr,
    )


def _gateway(answer) -> tuple[TuxExecutionGateway, list[str]]:
    gateway = TuxExecutionGateway(agent_id="a1")
    sent: list[str] = []

    async def run_sandbox_python(code: str) -> SandboxExecutionResult:
        sent.append(code)
        return answer(code)

    gateway.run_sandbox_python = run_sandbox_python  # type: ignore[method-assign]
    return gateway, sent


def test_the_command_runs_in_the_sandbox_with_its_output_errors_and_exit_code() -> None:
    gateway, sent = _gateway(_sandbox_running_here)
    result = asyncio.run(gateway.run_sandbox_shell("echo hi; echo oops >&2; exit 3"))
    assert sent and "/bin/bash" in sent[0]
    assert result.stdout == "hi\n"
    assert result.stderr == "oops\n"
    assert result.exit_code == 3
    assert not result.success


def test_a_command_with_quotes_reaches_bash_whole() -> None:
    gateway, _ = _gateway(_sandbox_running_here)
    result = asyncio.run(gateway.run_sandbox_shell("""printf '%s' "a 'b' \\"c\\"" """))
    assert result.stdout == """a 'b' "c\""""
    assert result.success


def test_an_unreached_sandbox_is_a_failure_with_its_reason() -> None:
    gateway, _ = _gateway(
        lambda code: SandboxExecutionResult(
            code=code,
            success=False,
            execution_ok=False,
            stdout="",
            stderr="Failed to reach sandbox on server",
        )
    )
    result = asyncio.run(gateway.run_sandbox_shell("ls"))
    assert result.exit_code == -1
    assert result.stderr == "Failed to reach sandbox on server"


def test_the_exit_line_is_read_and_taken_off() -> None:
    assert _exit_code_of("a\nb\n\n__agent_shell_exit__=0\n") == ("a\nb\n", 0)
    assert _exit_code_of("no mark") == ("no mark", None)
    assert json.dumps("x") in SHELL_PROGRAM.format(command=json.dumps("x"))
