# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent harness setup <id>`: the adapter installed where the runtime launches it from.

The install is agent-shield's (``agent_shield.cli.install_adapter``, an
``npm install --prefix`` at the register's pinned version), into the harness
home agent-runtimes owns: ``~/.datalayer/harnesses/<id>@<version>``, or
``$AGENT_RUNTIMES_HARNESS_HOME/harnesses/…``. ``launch_command`` reads the
same place, so a harness set up is a harness that launches. ``npm`` is
faked here: the test writes what it would have installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from agent_runtimes.__main__ import app
from agent_runtimes.adapters.acp_agent import (
    HARNESS_HOME_VARIABLE,
    HarnessRefused,
    harness_home,
    launch_command,
)
from agent_runtimes.specs.harnesses import get_harness

RUNNER = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty harness home, ``npm`` on the PATH and no adapter on it."""
    monkeypatch.setenv(HARNESS_HOME_VARIABLE, str(tmp_path))
    monkeypatch.setattr(
        shutil, "which", lambda name: "/usr/bin/npm" if name == "npm" else None
    )
    return tmp_path


def fake_npm(calls: list[list[str]]) -> Any:
    """``npm install --prefix <prefix> <package>@<version>``, writing the package and its bin."""

    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        prefix = Path(command[command.index("--prefix") + 1])
        package = command[command.index("--prefix") + 2].rpartition("@")[0]
        executable = package.rpartition("/")[2]
        manifest = prefix / "node_modules" / package / "package.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"bin": {executable: "dist/index.js"}}))
        bin_file = prefix / "node_modules" / ".bin" / executable
        bin_file.parent.mkdir(parents=True)
        bin_file.write_text("#!/bin/sh\n")
        return subprocess.CompletedProcess(command, 0, "", "")

    return run


def test_the_harness_home_is_under_datalayer_unless_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(HARNESS_HOME_VARIABLE, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert harness_home() == tmp_path / ".datalayer"
    monkeypatch.setenv(HARNESS_HOME_VARIABLE, "/opt/datalayer/agent-shield")
    assert harness_home() == Path("/opt/datalayer/agent-shield")


def test_setup_installs_the_pinned_adapter_where_the_harness_launches_from(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex = get_harness("codex")
    assert codex is not None
    version = codex.registered.version
    with pytest.raises(HarnessRefused, match="`agent harness setup codex`"):
        launch_command(codex)

    calls: list[list[str]] = []
    monkeypatch.setattr("agent_shield.cli.subprocess.run", fake_npm(calls))
    result = RUNNER.invoke(app, ["harness", "setup", "codex"])

    assert result.exit_code == 0, result.output
    prefix = home / "harnesses" / f"codex@{version}"
    executable = prefix / "node_modules" / ".bin" / "codex-acp"
    assert calls == [
        [
            "npm",
            "install",
            "--prefix",
            str(prefix),
            f"@agentclientprotocol/codex-acp@{version}",
            "--no-audit",
            "--no-fund",
            "--loglevel=error",
        ]
    ]
    assert f"Installing @agentclientprotocol/codex-acp@{version} into {prefix}" in (
        result.output
    )
    assert f"Installed: {executable}" in result.output
    assert "Run it: agent --harness codex" in result.output
    assert launch_command(codex)[0] == str(executable)

    # Again: said and left, npm not run.
    again = RUNNER.invoke(app, ["harness", "setup", "codex"])
    assert again.exit_code == 0, again.output
    assert f"Already installed: {executable}" in again.output
    assert len(calls) == 1


def test_a_failed_npm_install_is_said_and_exits_one(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 1, "", "npm ERR! 404 Not Found")

    monkeypatch.setattr("agent_shield.cli.subprocess.run", failing)
    result = RUNNER.invoke(app, ["harness", "setup", "codex"])
    assert result.exit_code == 1
    assert "npm install of @agentclientprotocol/codex-acp@" in result.output
    assert "404 Not Found" in result.output


def test_setup_without_npm_is_refused_in_a_sentence(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    result = RUNNER.invoke(app, ["harness", "setup", "codex"])
    assert result.exit_code == 1
    assert "Codex's adapter is an npm package: install Node" in result.output
    assert "`agent harness setup codex` again" in result.output
    assert not (home / "harnesses").exists()


@pytest.mark.parametrize(
    ("harness_id", "said"),
    [
        ("goose", "The harness 'goose' (goose) is not offered"),
        ("nope", "There is no harness named 'nope'"),
    ],
)
def test_a_harness_not_offered_is_refused_as_agent_harness_refuses_it(
    home: Path, harness_id: str, said: str
) -> None:
    result = RUNNER.invoke(app, ["harness", "setup", harness_id])
    assert result.exit_code == 1
    assert said in result.output
    assert not (home / "harnesses").exists()


def test_agent_harness_alone_still_lists_and_json_reads_as_the_route() -> None:
    from agent_runtimes.routes.harnesses import served_harnesses

    listed = RUNNER.invoke(app, ["harness"])
    assert listed.exit_code == 0, listed.output
    assert "agent --harness codex" in listed.output

    as_json = RUNNER.invoke(app, ["harness", "--json"])
    assert as_json.exit_code == 0, as_json.output
    assert json.loads(as_json.output) == {"harnesses": served_harnesses()}
