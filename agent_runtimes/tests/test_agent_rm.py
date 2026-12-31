# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent rm`: deletes the caller's own agents, by uid or by phase, never one shared with them."""

from __future__ import annotations

from typing import Any, Optional

from typer.testing import CliRunner

from agent_runtimes.__main__ import app
from agent_runtimes.commands import agent_list

AGENTS = [
    {
        "uid": "01AAAAAAAAAAAAAAAAAAAAAAAA",
        "name": "Draft one",
        "phase": "draft",
        "access": "owner",
    },
    {
        "uid": "01BBBBBBBBBBBBBBBBBBBBBBBB",
        "name": "Paused one",
        "phase": "paused",
        "access": "owner",
    },
    {
        "uid": "01CCCCCCCCCCCCCCCCCCCCCCCC",
        "name": "Shared draft",
        "phase": "draft",
        "access": "use",
    },
]


class FakeClient:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def list_agents(self, phase: Optional[str] = None) -> list[dict[str, Any]]:
        return [a for a in AGENTS if not phase or a["phase"] == phase]

    def delete_agent(self, uid: str) -> None:
        self.deleted.append(uid)


def _run(monkeypatch, *args: str) -> tuple[Any, FakeClient]:
    client = FakeClient()
    monkeypatch.setattr(agent_list, "_make_client", lambda **_: client)
    return CliRunner().invoke(app, ["rm", *args]), client


def test_to_remove_takes_own_agents_only() -> None:
    chosen, unknown = agent_list.to_remove(AGENTS, [], "draft")
    assert [a["uid"] for a in chosen] == ["01AAAAAAAAAAAAAAAAAAAAAAAA"]
    chosen, unknown = agent_list.to_remove(
        AGENTS, ["01bbbbbbbbbbbbbbbbbbbbbbbb", "01CCCCCCCCCCCCCCCCCCCCCCCC"], None
    )
    assert [a["uid"] for a in chosen] == ["01BBBBBBBBBBBBBBBBBBBBBBBB"]
    assert unknown == ["01CCCCCCCCCCCCCCCCCCCCCCCC"]


def test_removes_every_draft_with_yes(monkeypatch) -> None:
    result, client = _run(monkeypatch, "--phase", "draft", "--yes")
    assert result.exit_code == 0, result.output
    assert client.deleted == ["01AAAAAAAAAAAAAAAAAAAAAAAA"]
    assert "Deleted Draft one (01AAAAAAAAAAAAAAAAAAAAAAAA)." in result.output


def test_asks_first_and_deletes_nothing_on_no(monkeypatch) -> None:
    client = FakeClient()
    monkeypatch.setattr(agent_list, "_make_client", lambda **_: client)
    result = CliRunner().invoke(app, ["rm", "--phase", "draft"], input="n\n")
    assert result.exit_code == 1
    assert client.deleted == []


def test_refuses_an_uid_not_its_own_and_deletes_nothing(monkeypatch) -> None:
    result, client = _run(monkeypatch, "01CCCCCCCCCCCCCCCCCCCCCCCC", "--yes")
    assert result.exit_code == 1
    assert client.deleted == []


def test_needs_uids_or_a_phase_not_both(monkeypatch) -> None:
    assert _run(monkeypatch, "--yes")[0].exit_code == 1
    assert (
        _run(monkeypatch, "01AAAAAAAAAAAAAAAAAAAAAAAA", "--phase", "draft", "--yes")[
            0
        ].exit_code
        == 1
    )


def test_a_delete_runtimes_did_not_confirm_is_read_once(monkeypatch) -> None:
    """Runtimes answered 502 with no reason while the Operator went on and
    deleted the agent: read once, the agent is gone, and that is said."""
    from agent_runtimes.client.agent_client import AgentRefusedError

    class Unconfirmed(FakeClient):
        gone = True

        def list_agents(self, phase: Optional[str] = None) -> list[dict[str, Any]]:
            rows = super().list_agents(phase)
            if self.deleted and self.gone:
                rows = [a for a in rows if a["uid"] not in self.deleted]
            return rows

        def delete_agent(self, uid: str) -> None:
            self.deleted.append(uid)
            raise AgentRefusedError(502, "The Operator could not be asked: ")

    client = Unconfirmed()
    monkeypatch.setattr(agent_list, "_make_client", lambda **_: client)
    result = CliRunner().invoke(app, ["rm", "01AAAAAAAAAAAAAAAAAAAAAAAA", "--yes"])
    said = " ".join(result.output.split())
    assert result.exit_code == 0, result.output
    assert "Deleted Draft one (01AAAAAAAAAAAAAAAAAAAAAAAA); Runtimes did not" in said
    assert "The Operator could not be asked: no reason was given" in said
    # Still there: it was not deleted, and the missing reason is said as such.
    client = Unconfirmed()
    client.gone = False
    monkeypatch.setattr(agent_list, "_make_client", lambda **_: client)
    result = CliRunner().invoke(app, ["rm", "01AAAAAAAAAAAAAAAAAAAAAAAA", "--yes"])
    said = " ".join(result.output.split())
    assert result.exit_code == 1
    assert "could not be deleted: The Operator could not be asked: no reason" in said


def test_a_deleted_agent_s_deployment_left_behind_is_taken_down(monkeypatch) -> None:
    """The agent is gone and a deployment of the caller still names it, holding
    its address: named by the agent's uid, the delete is asked again."""
    from types import SimpleNamespace

    gone = "01DDDDDDDDDDDDDDDDDDDDDDDD"
    records = [
        {"uid": "01DEP", "agent_uid": gone, "slug": "drill-cloud"},
        {"uid": "01OTHER", "agent_uid": "01AAAAAAAAAAAAAAAAAAAAAAAA", "slug": "one"},
    ]
    monkeypatch.setattr(
        agent_list,
        "_hosted_by",
        lambda client: SimpleNamespace(records=lambda: records),
    )
    result, client = _run(monkeypatch, gone, "--yes")
    assert result.exit_code == 0, result.output
    assert client.deleted == [gone]
    assert "Took down a deleted agent's deployment drill-cloud" in result.output
    assert "its address is free" in result.output


def test_a_uid_that_names_nothing_of_the_caller_s_is_still_refused(monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        agent_list, "_hosted_by", lambda client: SimpleNamespace(records=lambda: [])
    )
    result, client = _run(monkeypatch, "01EEEEEEEEEEEEEEEEEEEEEEEE", "--yes")
    assert result.exit_code == 1 and client.deleted == []
    # An agent shared with the caller is never taken for one left behind.
    shared = [{"uid": "01DEP", "agent_uid": "01CCCCCCCCCCCCCCCCCCCCCCCC", "slug": "s"}]
    monkeypatch.setattr(
        agent_list, "_hosted_by", lambda client: SimpleNamespace(records=lambda: shared)
    )
    result, client = _run(monkeypatch, "01CCCCCCCCCCCCCCCCCCCCCCCC", "--yes")
    assert result.exit_code == 1 and client.deleted == []
