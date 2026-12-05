# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Execution helpers for the TUX: shell commands and Python in the agent's sandbox."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass
class ShellExecutionResult:
    """Normalized result for a shell command run in the agent's sandbox."""

    command: str
    exit_code: int
    stdout: str
    stderr: str

    @property
    def success(self) -> bool:
        return self.exit_code == 0


@dataclass
class SandboxExecutionResult:
    """Normalized result for sandbox python execution."""

    code: str
    success: bool
    execution_ok: bool
    stdout: str
    stderr: str
    result: Any | None = None


#: The last line of a shell command's output in the sandbox: its exit code.
EXIT_MARK = "__agent_shell_exit__="

#: The Python program the sandbox runs for a shell command.
SHELL_PROGRAM = (
    "import subprocess as _s, sys as _y\n"
    "_p = _s.run(['/bin/bash', '-lc', {command}], capture_output=True, text=True)\n"
    "_y.stdout.write(_p.stdout)\n"
    "_y.stderr.write(_p.stderr)\n"
    "print('\\n' + %r + str(_p.returncode))\n" % EXIT_MARK
)


def _exit_code_of(stdout: str) -> tuple[str, int | None]:
    """The output without its exit-code line, and the exit code (None without one)."""
    head, mark, tail = stdout.rpartition(EXIT_MARK)
    if not mark:
        return stdout, None
    try:
        code = int(tail.strip())
    except ValueError:
        return stdout, None
    return head[:-1] if head.endswith("\n") else head, code


class TuxExecutionGateway:
    """High-level execution abstraction for TUX.

    Provides two stable operations used by TUX input prefixes:
    - ``!``: a shell command in the agent's sandbox (``!ls`` lists the
      sandbox's working directory, not this machine's)
    - ``!!``: python execution in the agent's *existing* server-side sandbox

    Because the TUX runs in a separate OS process from the agent-runtimes
    server, both are executed by POSTing to the server's
    ``/sandbox/execute`` endpoint. This reuses the sandbox the server already
    created for the agent (e.g. the per-agent Jupyter kernel) instead of
    spinning up a fresh sandbox inside the TUX process.
    """

    def __init__(
        self,
        agent_id: str,
        server_url: str = "http://127.0.0.1:8000",
        api_prefix: str = "/api/v1",
    ) -> None:
        self.agent_id = agent_id
        self.server_url = server_url.rstrip("/")
        self.api_prefix = api_prefix.rstrip("/")

    async def run_sandbox_shell(self, command: str) -> ShellExecutionResult:
        """Run a shell command in the agent's sandbox, with its exit code.

        The sandbox runs Python, so the command goes through ``bash -lc`` from
        a short Python program: its output and errors come back as the
        sandbox's, and its exit code on a last line of its own, read here and
        taken off the output.
        """
        program = SHELL_PROGRAM.format(command=json.dumps(command))
        ran = await self.run_sandbox_python(program)
        stdout, exit_code = _exit_code_of(ran.stdout)
        if exit_code is None:
            # The program did not finish: the sandbox was not reached, or failed.
            return ShellExecutionResult(
                command=command,
                exit_code=-1,
                stdout=stdout,
                stderr=ran.stderr or "The sandbox did not run the command.",
            )
        return ShellExecutionResult(
            command=command,
            exit_code=exit_code,
            stdout=stdout,
            stderr=ran.stderr,
        )

    async def run_sandbox_python(self, code: str) -> SandboxExecutionResult:
        """Execute Python code in the agent's server-side sandbox.

        Routes the code to the running agent-runtimes server so the existing
        sandbox (e.g. the per-agent Jupyter kernel) is reused rather than
        creating a new one in the TUX process.
        """
        import httpx

        from .runtime_auth import runtime_headers

        url = f"{self.server_url}{self.api_prefix}/sandbox/execute"
        payload = {
            "code": code,
            "agent_id": self.agent_id,
            "language": "python",
        }

        try:
            async with httpx.AsyncClient(
                timeout=120.0, headers=runtime_headers()
            ) as client:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            return SandboxExecutionResult(
                code=code,
                success=False,
                execution_ok=False,
                stdout="",
                stderr=f"Failed to reach sandbox on server ({url}): {exc}",
                result=None,
            )

        return SandboxExecutionResult(
            code=code,
            success=bool(data.get("success", False)),
            execution_ok=bool(data.get("execution_ok", False)),
            stdout=data.get("stdout", "") or "",
            stderr=data.get("stderr", "") or "",
            result=data.get("results") or None,
        )
