# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent sessions invite --setup`` and ``agent sessions setup``: the machine's key approved and the config written, not pasted."""

from __future__ import annotations

import base64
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

ADDRESS = "01M8P53TTBQCWPW690WYN6S5HM:01M8NTK3FQCP9VVBF92A2ZXVAH"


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
                "mode": "session",
            },
        }

    approved: List[str] = []

    async def ask_to_join(key: Any, address: str, client: str) -> Dict[str, Any]:
        approved.append(f"asked {client} {address}")
        return {"approval_code": "ABCD-EFGH", "expires_in": 600}

    async def asked(token: str, code: str) -> Dict[str, Any]:
        return {"session": ADDRESS, "client": "codex", "label": "ann-laptop"}

    async def approve(token: str, code: str) -> Dict[str, Any]:
        approved.append(f"approved {token} {code}")
        return {"invite": {"expires": "2027-01-02T18:00:00+00:00"}}

    monkeypatch.setattr(invites, "invite", invite)
    monkeypatch.setattr(invites, "ask_to_join", ask_to_join)
    monkeypatch.setattr(invites, "asked", asked)
    monkeypatch.setattr(invites, "approve", approve)
    app = typer.Typer()
    session_attach.register(app)
    return {
        "app": app,
        "home": home,
        "work": work,
        "made": made,
        "approved": approved,
    }


def test_an_invite_that_says_no_mode_is_refused_in_a_sentence(
    cli: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the invited agent reads is said by the session's mode: none is not read as team."""
    from agent_teams.mentions import invites

    async def unsaid(token: str, address: str, **said: Any) -> Dict[str, Any]:
        return {"invite": {"uid": "01JINVITE00000000000000000"}}

    monkeypatch.setattr(invites, "invite", unsaid)
    result = CliRunner().invoke(cli["app"], ["invite", ADDRESS, "-c", "codex"])
    assert result.exit_code == 1
    assert "says no mode (None)" in " ".join(result.stderr.split())
    assert not (cli["home"] / ".codex").exists()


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
        "args": ["sessions", "attach", ADDRESS, "--client", "codex"],
        "tool_timeout_sec": 120,
    }
    # The config holds the address and nothing secret; this machine's key,
    # made in a file only its owner reads, was approved by the person signed in.
    assert cli["approved"] == [
        f"asked codex {ADDRESS}",
        "approved tok ABCD-EFGH",
    ]
    key = cli["home"] / ".datalayer/agent-runtimes/attached/keys/codex.key"
    assert key.stat().st_mode & 0o777 == 0o600
    assert key.parent.stat().st_mode & 0o777 == 0o700
    secret = key.read_bytes()
    for written in (
        secret.hex(),
        base64.urlsafe_b64encode(secret).decode().rstrip("="),
    ):
        assert written not in text + result.stdout + result.stderr
    assert "is added, nothing else changed" in result.stdout
    assert "Revoke: agent sessions invite" in result.stdout
    assert "[mcp_servers" not in result.stdout


def test_setup_writes_the_folders_mcp_json_for_an_invite_made_elsewhere(
    cli: Dict[str, Any],
) -> None:
    setup = ["setup", ADDRESS, "--client", "copilot", "--yes"]
    result = CliRunner().invoke(cli["app"], setup)
    assert result.exit_code == 0, result.stderr
    assert cli["made"] == []
    assert cli["approved"][-1] == "approved tok ABCD-EFGH"
    written = json.loads(
        (cli["work"] / ".vscode" / "mcp.json").read_text(encoding="utf-8")
    )
    assert written["servers"]["datalayer-session"]["args"] == [
        "sessions",
        "attach",
        ADDRESS,
        "--client",
        "copilot",
    ]
    again = CliRunner().invoke(cli["app"], setup)
    assert "is unchanged" in again.stdout
    # The key alone, no config: --no-config.
    only = CliRunner().invoke(cli["app"], [*setup, "--no-config"])
    assert only.exit_code == 0 and "unchanged" not in only.stdout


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
    result = CliRunner().invoke(cli["app"], ["setup", ADDRESS, "--yes"])
    assert result.exit_code == 0, result.stderr
    assert [argv[:3] for argv in ran] == [
        ["claude", "mcp", "remove"],
        ["claude", "mcp", "add-json"],
    ]
    assert json.loads(ran[1][-1])["args"] == [
        "sessions",
        "attach",
        ADDRESS,
        "--client",
        "claude-code",
    ]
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
    assert "Code (once" not in result.stdout
    assert '"datalayer-session"' in result.stdout
    refused = CliRunner().invoke(
        cli["app"], ["setup", ADDRESS, "--client", "copilot", "--yes"]
    )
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
