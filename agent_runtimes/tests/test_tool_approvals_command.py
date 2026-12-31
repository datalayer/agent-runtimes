# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent approvals``: list, approve and reject against ai-agents (mocked)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import tool_approvals as command
from agent_runtimes.commands.tool_approvals import ApprovalsClient, ApprovalsError

PENDING: list[dict[str, Any]] = [
    {
        "uid": "01M6Y0SQ973NCAYB7QWRWDQMAQ",
        "status": "pending",
        "tool_name": "tavily_search",
        "agent_id": "default",
        "runtime_name": "01m6y0drdskpa1am2vq83qne3w",
        "tool_args": {"query": "Datalayer"},
        "created_at": "2026-11-08T16:45:22Z",
    },
    {
        "uid": "01M6Y1AAAAAAAAAAAAAAAAAAAA",
        "status": "pending",
        "tool_name": "write_file",
        "agent_id": "default",
        "created_at": "2026-11-08T16:46:00Z",
    },
]


class FakeAiAgents:
    """The approvals routes of ai-agents, as they answer (one person's approvals)."""

    def __init__(self) -> None:
        self.records = {r["uid"]: dict(r) for r in PENDING}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["Authorization"] == "Bearer TOKEN"
        if request.url.path.endswith("/memberships"):
            # IAM: this person belongs to no organization.
            return httpx.Response(200, json={"memberships": []})
        if request.url.path.endswith("/server/approvals"):
            # The gateway holds no call of theirs.
            return httpx.Response(200, json={"items": []})
        path = request.url.path.removeprefix("/api/ai-agents/v1/tool-approvals")
        if request.method == "GET" and path == "":
            status = request.url.params.get("status")
            tool = request.url.params.get("tool_name")
            rows = [
                r
                for r in self.records.values()
                if (status is None or r["status"] == status)
                and (tool is None or r["tool_name"] == tool)
            ]
            return httpx.Response(
                200, json={"success": True, "total": len(rows), "approvals": rows}
            )
        if request.method == "POST":
            approval_id, verb = path.strip("/").split("/")
            record = self.records.get(approval_id)
            if record is None:
                return httpx.Response(404, json={"detail": "Tool approval not found"})
            if record["status"] != "pending":
                return httpx.Response(
                    409, json={"detail": f"Approval is already '{record['status']}'"}
                )
            record["status"] = "approved" if verb == "approve" else "rejected"
            record["note"] = json.loads(request.content or b"{}").get("note")
            return httpx.Response(200, json={"success": True, "approval": record})
        return httpx.Response(405)


@pytest.fixture
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> FakeAiAgents:
    fake = FakeAiAgents()

    def client(api_key: Any, ai_agents_url: Any) -> ApprovalsClient:
        return ApprovalsClient(
            "https://ai-agents.test", "TOKEN", transport=httpx.MockTransport(fake)
        )

    monkeypatch.setattr(command, "_client", client)
    return fake


runner = CliRunner()


def test_list_shows_the_pending_approvals(ai_agents: FakeAiAgents) -> None:
    result = runner.invoke(command.app, ["ls", "--json"])

    assert result.exit_code == 0, result.output
    assert [r["uid"] for r in json.loads(result.output)] == [r["uid"] for r in PENDING]
    assert ai_agents.requests[0].url.params["status"] == "pending"


def test_the_list_reads_in_a_narrow_terminal(
    ai_agents: FakeAiAgents, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    result = runner.invoke(command.app, ["ls"])

    assert result.exit_code == 0, result.output
    # Every id whole on one line: it is what the person copies to decide.
    for record in PENDING:
        assert str(record["uid"]) in result.output
    # Nothing is pending but what is listed, so no status column; and how to decide.
    assert "Status" not in result.output
    assert "agent approvals approve <id>" in result.output
    assert "agent approvals reject <id>" in result.output


def test_list_all_asks_for_every_status(ai_agents: FakeAiAgents) -> None:
    runner.invoke(command.app, ["ls", "--status", "all", "--tool", "tavily_search"])

    params = ai_agents.requests[0].url.params
    assert "status" not in params
    assert params["tool_name"] == "tavily_search"


def test_approve_by_the_start_of_an_id(ai_agents: FakeAiAgents) -> None:
    result = runner.invoke(command.app, ["approve", "01M6Y0SQ", "--note", "drill"])

    assert result.exit_code == 0, result.output
    assert "Approved tavily_search" in result.output
    record = ai_agents.records["01M6Y0SQ973NCAYB7QWRWDQMAQ"]
    assert record["status"] == "approved"
    assert record["note"] == "drill"


def test_reject(ai_agents: FakeAiAgents) -> None:
    result = runner.invoke(command.app, ["reject", "01M6Y1AAAAAAAAAAAAAAAAAAAA"])

    assert result.exit_code == 0, result.output
    assert ai_agents.records["01M6Y1AAAAAAAAAAAAAAAAAAAA"]["status"] == "rejected"


def test_a_prefix_of_several_is_refused(ai_agents: FakeAiAgents) -> None:
    result = runner.invoke(command.app, ["approve", "01M6Y"])

    assert result.exit_code == 1
    assert "starts 2 pending approvals" in result.output
    assert all(r["status"] == "pending" for r in ai_agents.records.values())


def test_a_decided_approval_says_so(ai_agents: FakeAiAgents) -> None:
    ai_agents.records["01M6Y0SQ973NCAYB7QWRWDQMAQ"]["status"] = "approved"

    result = runner.invoke(command.app, ["reject", "01M6Y0SQ973NCAYB7QWRWDQMAQ"])

    assert result.exit_code == 1
    assert "already 'approved'" in result.output


def test_no_token_is_refused() -> None:
    with pytest.raises(ApprovalsError, match="Not signed in"):
        ApprovalsClient("https://ai-agents.test", "")


def test_watch_writes_each_event_out_as_it_is_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Piped, the output is block-buffered: unflushed, a follower reads nothing while calls wait."""
    import io
    from types import SimpleNamespace

    from rich.console import Console

    class Piped(io.StringIO):
        flushed_with: list[str] = []

        def flush(self) -> None:
            Piped.flushed_with.append(self.getvalue())

    async def watch(client: Any, feed: Any, emit: Any, **_: Any) -> None:
        emit("note", "The live line is lost.", None)
        assert Piped.flushed_with[-1].endswith("The live line is lost.\n")

    monkeypatch.setattr(command, "console", Console(file=Piped(), width=200))
    monkeypatch.setattr(command, "watch", watch)
    monkeypatch.setattr(
        command,
        "_client",
        lambda *_: SimpleNamespace(
            me="01ME", base_url="https://x.test", token="t", owned_organizations=list
        ),
    )
    result = CliRunner().invoke(command.app, ["watch"])
    assert result.exit_code == 0, result.output
    assert Piped.flushed_with
