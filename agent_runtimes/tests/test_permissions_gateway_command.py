# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The gateway's tools and permissions from the terminal: ``agent permissions tools|set|approve``,
and its receipts with ``agent conformance aarm receipts|verify --cloud``, read
from Agent Server (ai-agents).
"""

from __future__ import annotations

import base64
import json
from typing import Any, Dict, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import aarm
from agent_runtimes.commands import permissions as command

PERSON = "01PERSON"


def _jwt(uid: str) -> str:
    claims = base64.urlsafe_b64encode(json.dumps({"user": {"uid": uid}}).encode())
    return f"e30.{claims.decode().rstrip('=')}.sig"


INVENTORY = {
    "items": [
        {
            "name": "search_gmail",
            "server": "google-workspace",
            "actionClass": "read",
            "fingerprint": "f" * 64,
            "changedSinceApproved": False,
            "decision": {"decision": "allow", "layer": "platform", "rule": "default"},
        },
        {
            "name": "send_gmail",
            "server": "google-workspace",
            "actionClass": "send",
            "fingerprint": "e" * 64,
            "changedSinceApproved": True,
            "decision": {
                "decision": "ask",
                "layer": "organization",
                "rule": "approvalPolicy",
            },
        },
    ],
    "sourcesError": None,
}


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, Any]]:
    """The gateway, answering as its routes do; each call kept."""
    calls: List[Dict[str, Any]] = []
    monkeypatch.setattr(
        "agent_runtimes.agent.launch.make_client", lambda: (object(), _jwt(PERSON))
    )
    monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", "https://mcp.example/mcp")
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "https://agents.example")

    def answer(method: str):
        def call(url: str, **options: Any) -> httpx.Response:
            calls.append({"method": method, "url": url, **options})
            path = url.removeprefix("https://agents.example/api/ai-agents/v1/server")
            if path == "/tools":
                return httpx.Response(200, json=INVENTORY)
            if path == "/permissions":
                return httpx.Response(
                    200,
                    json={
                        "level": "organization",
                        "subject": "01ORG",
                        "version": 4,
                        "tools": [
                            {
                                "tool": "send_gmail",
                                "decision": "deny",
                                "rule": "toolDenylist",
                            }
                        ],
                        "allowlist": None,
                        "mayChange": False,
                    },
                )
            if path.startswith("/permissions/team/"):
                return httpx.Response(
                    403, json={"detail": "A team's tools are set by its owner."}
                )
            if path.startswith("/permissions/"):
                return httpx.Response(
                    200,
                    json={
                        "version": 7,
                        "applied": True,
                        "effectiveWithinSeconds": 30,
                        "effective": "applied; every gateway decides with it within 30 s",
                    },
                )
            if path.endswith("/approve"):
                return httpx.Response(
                    200,
                    json={
                        "tool": "send_gmail",
                        "server": "google-workspace",
                        "approvalSubject": f"user:{PERSON}",
                        "fingerprint": options["json"]["digest"],
                        "approvedBy": PERSON,
                    },
                )
            if url == "https://agents.example/api/ai-agents/v1/server/receipts":
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "seq": 3,
                                "at": "2026-12-09T10:00:00Z",
                                "session": "s-1",
                                "decision": "DENY",
                                "actionClass": "send",
                                "tool": "send_gmail",
                                "reason": "organization: toolDenylist",
                            }
                        ]
                    },
                )
            if url == "https://agents.example/api/ai-agents/v1/server/receipts/verify":
                return httpx.Response(
                    200,
                    json={
                        "ok": False,
                        "receipts": 2,
                        "keys": [],
                        "problems": ["seq 2: bad signature"],
                    },
                )
            return httpx.Response(404, json={"detail": f"no route {path}"})

        return call

    for method in ("get", "put", "post"):
        monkeypatch.setattr(httpx, method, answer(method.upper()))
    return calls


def test_tools_lists_each_with_its_server_class_decision_and_level(
    gateway: List[Dict[str, Any]],
) -> None:
    result = CliRunner().invoke(command.app, ["tools"])
    assert result.exit_code == 0, result.output
    # Listed by Agent Server (ai-agents), never by the gateway, which decides each call.
    assert gateway[0]["url"] == "https://agents.example/api/ai-agents/v1/server/tools"
    assert gateway[0]["headers"] == {"Authorization": f"Bearer {_jwt(PERSON)}"}
    lines = result.output.splitlines()
    assert "search_gmail" in lines[0] and "google-workspace" in lines[0]
    assert (
        "read" in lines[0]
        and "allow" in lines[0]
        and "by platform (default)" in lines[0]
    )
    assert "by organization (approvalPolicy)" in lines[1]
    assert "agent permissions approve send_gmail" in lines[1]
    as_json = json.loads(CliRunner().invoke(command.app, ["tools", "--json"]).output)
    assert as_json["items"][1]["name"] == "send_gmail"


def test_tools_at_one_level_says_that_levels_own_words(
    gateway: List[Dict[str, Any]],
) -> None:
    result = CliRunner().invoke(
        command.app, ["tools", "--level", "organization", "--org", "01ORG"]
    )
    assert result.exit_code == 0, result.output
    assert gateway[0]["params"] == {"level": "organization", "subject": "01ORG"}
    assert "send_gmail: deny (toolDenylist)" in result.output
    assert "which you may not change" in result.output
    unnamed = CliRunner().invoke(command.app, ["tools", "--level", "team"])
    assert unnamed.exit_code == 2 and "--team" in unnamed.output


def test_set_writes_a_decision_at_a_level_and_says_a_refusal_in_the_gateways_words(
    gateway: List[Dict[str, Any]],
) -> None:
    mine = CliRunner().invoke(command.app, ["set", "send_gmail", "deny"])
    assert mine.exit_code == 0, mine.output
    assert gateway[-1]["method"] == "PUT"
    assert gateway[-1]["url"] == (
        f"https://agents.example/api/ai-agents/v1/server/permissions/personal/{PERSON}/send_gmail"
    )
    assert gateway[-1]["json"] == {"decision": "deny"}
    assert "send_gmail: deny at the personal level" in mine.output
    assert (
        "(version 7); applied; every gateway decides with it within 30 s."
        in mine.output
    )
    refused = CliRunner().invoke(
        command.app,
        ["set", "send_gmail", "inherit", "--level", "team", "--team", "01TEAM"],
    )
    assert refused.exit_code == 1
    assert (
        "Agent Server refused (403): A team's tools are set by its owner."
        in refused.output
    )
    wrong = CliRunner().invoke(command.app, ["set", "send_gmail", "maybe"])
    assert wrong.exit_code == 2


def test_approve_approves_the_definition_the_gateway_serves_now(
    gateway: List[Dict[str, Any]],
) -> None:
    result = CliRunner().invoke(command.app, ["approve", "send_gmail"])
    assert result.exit_code == 0, result.output
    assert (
        gateway[-1]["url"]
        == "https://agents.example/api/ai-agents/v1/server/tools/send_gmail/approve"
    )
    assert gateway[-1]["json"] == {"digest": "e" * 64}
    assert f"approved for user:{PERSON} by {PERSON}" in result.output
    missing = CliRunner().invoke(command.app, ["approve", "no_such_tool"])
    assert missing.exit_code == 1 and "no tool 'no_such_tool'" in missing.output


def test_the_gateways_receipts_and_their_verification_are_conformance_aarms(
    gateway: List[Dict[str, Any]],
) -> None:
    listed = CliRunner().invoke(
        aarm.app, ["receipts", "--cloud", "--session", "s-1", "-n", "5"]
    )
    assert listed.exit_code == 0, listed.output
    # Read from Agent Server (ai-agents), never from the gateway, which writes them.
    assert (
        gateway[-1]["url"] == "https://agents.example/api/ai-agents/v1/server/receipts"
    )
    assert gateway[-1]["params"] == {"level": "personal", "session": "s-1", "limit": 5}
    assert "send_gmail: organization: toolDenylist" in listed.output
    verified = CliRunner().invoke(aarm.app, ["verify", "--cloud", "--session", "s-1"])
    assert verified.exit_code == 1
    assert (
        gateway[-1]["url"]
        == "https://agents.example/api/ai-agents/v1/server/receipts/verify"
    )
    assert gateway[-1]["json"]["session"] == "s-1"
    assert "seq 2: bad signature" in verified.output
    unnamed = CliRunner().invoke(aarm.app, ["verify", "--cloud"])
    assert unnamed.exit_code == 2
