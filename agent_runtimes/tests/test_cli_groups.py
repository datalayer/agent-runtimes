# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent`'s groups load as they run (`cli_groups`), and read as if all were loaded.

The table names each group and heavy root command with its module and the
line `agent --help` lists it with: held here to the modules themselves.
"""

from __future__ import annotations

import subprocess
import sys

from typer.core import TyperGroup
from typer.testing import CliRunner

from agent_runtimes.cli_groups import COMMAND_GROUPS, LAZY, built, listed_line


def test_each_lazy_name_is_its_module_s_command_with_the_line_listed() -> None:
    """Every name builds to a command of that name, whose help starts with the line listed."""
    for name, (module, attribute, line) in LAZY.items():
        command = built(name)
        assert command.name == name, (name, module)
        assert listed_line(command) == line, name
        # Typer's group, whichever Click it drives: Click's own up to 0.2x, its
        # copy (`typer._click`) after.
        assert isinstance(command, TyperGroup) == (attribute == "app"), name


def test_the_datalayer_plugin_carries_the_same_groups() -> None:
    """`COMMAND_GROUPS` is the groups of the table, one list for both CLIs."""
    from agent_runtimes import reactor_extension

    assert reactor_extension.COMMAND_GROUPS is COMMAND_GROUPS
    assert set(COMMAND_GROUPS) == {
        module for module, attribute, _ in LAZY.values() if attribute == "app"
    }


def test_help_lists_every_name_and_runs_the_one_asked() -> None:
    """`agent --help` lists each name; `agent sessions --help` builds the sessions alone."""
    from agent_runtimes.__main__ import app

    runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})
    listed = runner.invoke(app, ["--help"])
    assert listed.exit_code == 0, listed.output
    for name, (_, _, line) in LAZY.items():
        assert f" {name} " in listed.output and line[:40] in listed.output, name
    sessions = runner.invoke(app, ["sessions", "--help"])
    assert sessions.exit_code == 0 and "attach" in sessions.output
    refused = runner.invoke(app, ["sesions"])
    assert refused.exit_code == 2 and "sessions" in refused.output


def test_a_group_run_imports_no_other_group() -> None:
    """`agent sessions attach --help` imports the sessions, and none of the other groups."""
    others = sorted(
        module
        for module, _, _ in LAZY.values()
        if module != "agent_runtimes.commands.sessions"
    )
    probe = (
        "import sys\n"
        "sys.argv = ['agent', 'sessions', 'attach', '--help']\n"
        "from agent_runtimes.__main__ import app\n"
        "try:\n"
        "    app()\n"
        "except SystemExit:\n"
        "    pass\n"
        f"print(sorted(m for m in {others!r} if m in sys.modules))\n"
    )
    ran = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=120
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip().splitlines()[-1] == "[]"


def test_completion_reaches_a_lazy_group() -> None:
    """Completion lists the lazy names and completes within one, as bash asks it."""
    from agent_runtimes.__main__ import app

    runner = CliRunner()

    def completed(line: str) -> list[str]:
        words = line.split(" ")
        ran = runner.invoke(
            app,
            [],
            prog_name="agent",
            env={
                "_AGENT_COMPLETE": "complete_bash",
                "COMP_WORDS": line,
                "COMP_CWORD": str(len(words) - 1),
            },
        )
        assert ran.exit_code == 0, ran.output
        return ran.output.split()

    assert completed("agent sess") == ["sessions"]
    assert "attach" in completed("agent sessions att")
