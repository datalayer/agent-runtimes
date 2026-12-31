# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent sessions invite`` and ``agent sessions setup``: the address a native agent adds, and the key of the runner approved."""

from __future__ import annotations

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


def test_an_invite_prints_the_address_to_add_and_writes_nothing(
    cli: Dict[str, Any],
) -> None:
    """An invite says how the agent connects by itself, and how the runner is started."""
    result = CliRunner().invoke(cli["app"], ["invite", ADDRESS, "-c", "codex"])
    assert result.exit_code == 0, result.stderr
    printed = " ".join(result.stdout.split())
    assert cli["made"][0]["client"] == "codex"
    assert (
        "The session is in session mode: the agent reads the whole session" in printed
    )
    # The remote MCP server, and nothing of the session in what is pasted.
    assert (
        '[mcp_servers.datalayer_teams] url = "https://mcp.datalayer.run/mcp?only=teams"'
        in printed
    )
    assert "signs in to the MCP server by itself" in printed
    assert f"Tell it the session's address: {ADDRESS}" in printed
    # Unattended work is the runner's, said as its one command.
    assert f"agent sessions attach {ADDRESS} --drive codex" in printed
    assert "--revoke 01JINVITE00000000000000000" in printed
    # No bridge is configured, no key approved, nothing written on the machine.
    assert "--client codex" not in printed and "stdio" not in printed
    assert cli["approved"] == []
    assert list(cli["home"].iterdir()) == [] and list(cli["work"].iterdir()) == []
    # A client the runner does not start gets the address alone.
    result = CliRunner().invoke(cli["app"], ["invite", ADDRESS, "-c", "copilot"])
    assert result.exit_code == 0, result.stderr
    assert '"type": "http"' in result.stdout and "--drive" not in result.stdout
    # The invite writes no config: it has no --setup.
    refused = CliRunner().invoke(cli["app"], ["invite", ADDRESS, "--setup"])
    assert refused.exit_code == 2


def test_setup_approves_the_key_of_the_runner_and_writes_no_config(
    cli: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`agent sessions setup`: this machine's key approved for the runner, nothing else."""
    monkeypatch.setattr(invites, "machine_key", lambda client: object())
    result = CliRunner().invoke(cli["app"], ["setup", ADDRESS, "-c", "codex", "--yes"])
    assert result.exit_code == 0, result.stderr
    assert cli["approved"] == [f"asked codex {ADDRESS}", "approved tok ABCD-EFGH"]
    assert "key is approved for session" in result.stdout
    assert list(cli["home"].iterdir()) == [] and list(cli["work"].iterdir()) == []
    refused = CliRunner().invoke(cli["app"], ["setup", ADDRESS, "-c", "emacs", "--yes"])
    assert refused.exit_code == 1 and "not emacs" in refused.stderr
