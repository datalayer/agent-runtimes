# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent sessions invite --setup`` and ``agent sessions setup``: the config written, not pasted."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any, Dict, List

import pytest
import typer
from agent_teams.mentions import invites
from typer.testing import CliRunner

from agent_runtimes.commands import session_attach
from agent_runtimes.commands import sessions as sessions_module

ADDRESS = "01JLEAD000000000000000000A:01JSESSION0000000000000000"
CODE = "dlai_x7Q2"


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Dict[str, Any]:
    """The commands on an app of their own, on a machine with an empty home and folder."""
    home, work = tmp_path / "home", tmp_path / "work"
    home.mkdir()
    work.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(work)
    monkeypatch.setattr(sessions_module, "_token", lambda: "tok")
    monkeypatch.setattr(sessions_module, "_quiet", lambda: None)
    monkeypatch.setattr(sessions_module, "agent_program", lambda: "/opt/agent")
    made: List[Dict[str, Any]] = []

    async def invite(token: str, address: str, **said: Any) -> Dict[str, Any]:
        made.append({"address": address, **said})
        return {
            "invite": {
                "uid": "01JINVITE00000000000000000",
                "sponsor": {"uid": "ann", "name": "Ann"},
                "expires": "2027-01-02T18:00:00+00:00",
            },
            "code": CODE,
        }

    monkeypatch.setattr(invites, "invite", invite)
    app = typer.Typer()
    session_attach.register(app)
    return {"app": app, "home": home, "work": work, "made": made}


def test_invite_setup_writes_codex_config_and_prints_no_block(
    cli: Dict[str, Any],
) -> None:
    config = cli["home"] / ".codex" / "config.toml"
    config.parent.mkdir()
    config.write_text('model = "gpt-5"  # mine\n', encoding="utf-8")
    result = CliRunner().invoke(
        cli["app"], ["invite", ADDRESS, "-c", "codex", "--setup"]
    )
    assert result.exit_code == 0, result.stderr
    assert cli["made"] == [
        {"address": ADDRESS, "client": "codex", "sponsor_uid": "", "hours": None}
    ]
    text = config.read_text(encoding="utf-8")
    assert text.startswith('model = "gpt-5"  # mine\n')
    assert tomllib.loads(text)["mcp_servers"]["datalayer_session"] == {
        "command": "/opt/agent",
        "args": ["sessions", "attach", CODE],
        "tool_timeout_sec": 120,
    }
    assert "is added, nothing else changed" in result.stdout
    assert "Revoke: agent sessions invite" in result.stdout
    assert "[mcp_servers" not in result.stdout


def test_setup_writes_the_folders_mcp_json_for_a_code_made_elsewhere(
    cli: Dict[str, Any],
) -> None:
    result = CliRunner().invoke(cli["app"], ["setup", CODE, "--client", "copilot"])
    assert result.exit_code == 0, result.stderr
    assert cli["made"] == []
    written = json.loads(
        (cli["work"] / ".vscode" / "mcp.json").read_text(encoding="utf-8")
    )
    assert written["servers"]["datalayer-session"]["args"] == [
        "sessions",
        "attach",
        CODE,
    ]
    again = CliRunner().invoke(cli["app"], ["setup", CODE, "--client", "copilot"])
    assert "is unchanged" in again.stdout


def test_setup_runs_claude_codes_own_commands(
    cli: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: List[List[str]] = []

    class Done:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(session_attach.shutil, "which", lambda name: f"/bin/{name}")

    def run(argv: List[str], **_: Any) -> Done:
        ran.append(argv)
        return Done()

    monkeypatch.setattr(session_attach.subprocess, "run", run)
    result = CliRunner().invoke(cli["app"], ["setup", CODE])
    assert result.exit_code == 0, result.stderr
    assert [argv[:3] for argv in ran] == [
        ["claude", "mcp", "remove"],
        ["claude", "mcp", "add-json"],
    ]
    assert json.loads(ran[1][-1])["args"] == ["sessions", "attach", CODE]
    assert (
        "--dangerously-load-development-channels server:datalayer-session"
        in result.stdout
    )


def test_a_config_that_cannot_be_merged_is_left_and_the_block_printed(
    cli: Dict[str, Any],
) -> None:
    held = '{\n  // mine\n  "servers": {}\n}'
    path = cli["work"] / ".vscode" / "mcp.json"
    path.parent.mkdir()
    path.write_text(held, encoding="utf-8")
    result = CliRunner().invoke(
        cli["app"], ["invite", ADDRESS, "-c", "copilot", "--setup"]
    )
    assert result.exit_code == 0
    assert path.read_text(encoding="utf-8") == held
    assert "Paste it yourself" in result.stderr
    assert f"Code (once, 10 minutes): {CODE}" in result.stdout
    assert '"datalayer-session"' in result.stdout
    refused = CliRunner().invoke(cli["app"], ["setup", CODE, "--client", "copilot"])
    assert refused.exit_code == 1 and "comments" in refused.stderr


def test_setup_is_refused_before_an_invite_is_made(cli: Dict[str, Any]) -> None:
    for extra, why in (
        (["-c", "other"], "claude-code, codex, copilot"),
        (["--for", "bob"], "your own agent"),
        (["--json"], "without --json"),
    ):
        result = CliRunner().invoke(cli["app"], ["invite", ADDRESS, "--setup", *extra])
        assert result.exit_code == 1 and why in result.stderr
    assert cli["made"] == []
