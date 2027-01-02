# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session's board from a terminal: `agent sessions board`, and a task that waits.

The MCP server is a stand-in for `hosted_client.connect`: it counts the
sessions opened and the tools called, and answers what the team tools
answer. Each command opens one session and calls one tool; `ls` calls
`team_members` too only when an item names a member. A refusal of the
server is its sentence, exit 1. A message whose task is `input_required`
is said with who has to answer, by `agent sessions request` and by
`agent sessions join --say` while it waits. `agent sessions stop` is one
call, `team_stop`; `join --say` counts the agents it was told were not run.
"""

from __future__ import annotations

import json
import queue
import re
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, Iterator, List, Tuple

import anyio
import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import session_board, sessions
from agent_runtimes.mcp.hosted_client import MCPConnectError, MCPHeldError, MCPToolError

runner = CliRunner()

ADDRESS = "01JAGENT000000000000000000:01JSESSION0000000000000000"
RESEARCHER = "01JRESEARCHER0000000000000"
ITEM = {
    "item_id": "item-1",
    "seq": 1,
    "title": "Read the report",
    "state": "in_progress",
    "assignee": RESEARCHER,
    "holder": RESEARCHER,
    "blocked_by": [],
    "labels": ["q3"],
    "lease_s": 900,
}
FREE = {"item_id": "item-2", "seq": 2, "title": "Write the summary", "state": "ready"}
MEMBERS = {
    "members": [
        {"agent_uid": RESEARCHER, "name": "Researcher", "mention": "researcher"}
    ]
}


class Server:
    """What stands for the MCP server: its answers by tool, and what was asked."""

    def __init__(self, answers: Dict[str, Any]) -> None:
        self.answers = answers
        self.opened: List[Dict[str, Any]] = []
        self.calls: List[Tuple[str, Dict[str, Any]]] = []

    async def call(self, tool: str, /, **arguments: Any) -> List[Any]:
        self.calls.append((tool, arguments))
        answer = self.answers[tool]
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            answer = answer(arguments)
        return [answer]

    @asynccontextmanager
    async def connect(self, url: Any = None, **how: Any) -> AsyncIterator["Server"]:
        self.opened.append(how)
        if "unreachable" in self.answers:
            raise MCPConnectError("no answer at the address", status=None, attempts=1)
        yield self


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    made = Server({})
    monkeypatch.setattr(sessions, "_token", lambda: "a-token")
    session_board.use_connect(made.connect)
    yield made
    session_board.use_connect(None)


def test_sessions_help_names_stop() -> None:
    result = runner.invoke(sessions.app, ["stop", "--help"])
    assert result.exit_code == 0
    assert "--wake-ups" in re.sub(r"\x1b\[[0-9;]*m", "", result.output)


def test_help_names_the_five_verbs() -> None:
    result = runner.invoke(sessions.app, ["board", "--help"])
    assert result.exit_code == 0
    for verb in ("ls", "add", "assign", "release", "cancel"):
        assert verb in result.output


def test_ls_is_one_session_and_one_call_when_no_item_names_a_member(
    server: Server,
) -> None:
    server.answers["team_board_list"] = {"items": [FREE], "cursor": 2, "more": False}
    result = runner.invoke(sessions.app, ["board", ADDRESS])
    assert result.exit_code == 0, result.output
    assert len(server.opened) == 1
    assert server.opened[0] == {"toolsets": ["teams"], "only": True, "token": "a-token"}
    assert [tool for tool, _ in server.calls] == ["team_board_list"]
    assert server.calls[0][1] == {
        "session": ADDRESS,
        "state": "",
        "assignee": "",
        "label": "",
        "after": 0,
    }
    assert "#2" in result.output and "Write the summary" in result.output
    assert "item-2" in result.output


def test_ls_names_members_with_one_more_call_and_says_the_next_page(
    server: Server,
) -> None:
    server.answers["team_board_list"] = {
        "items": [ITEM, FREE],
        "cursor": 50,
        "more": True,
    }
    server.answers["team_members"] = MEMBERS
    result = runner.invoke(
        sessions.app,
        [
            "board",
            "ls",
            ADDRESS,
            "--state",
            "in_progress",
            "--label",
            "q3",
            "--after",
            "7",
        ],
    )
    assert result.exit_code == 0, result.output
    assert len(server.opened) == 1
    assert [tool for tool, _ in server.calls] == ["team_board_list", "team_members"]
    assert server.calls[0][1]["state"] == "in_progress"
    assert server.calls[0][1]["label"] == "q3"
    assert server.calls[0][1]["after"] == 7
    assert "for @researcher" in result.output
    assert "held by @researcher (15 min left)" in result.output
    assert RESEARCHER not in result.output
    assert f"More: agent sessions board ls {ADDRESS} --after 50" in result.output


def test_ls_json_is_the_servers_answer_in_one_call(server: Server) -> None:
    page = {"items": [ITEM], "cursor": 1, "more": False}
    server.answers["team_board_list"] = page
    result = runner.invoke(sessions.app, ["board", "ls", ADDRESS, "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == page
    assert [tool for tool, _ in server.calls] == ["team_board_list"]


def test_ls_refuses_a_state_that_is_none_before_any_call(server: Server) -> None:
    result = runner.invoke(sessions.app, ["board", "ls", ADDRESS, "--state", "open"])
    assert result.exit_code == 1
    assert server.opened == [] and server.calls == []


def test_add_is_one_call_with_what_was_said(server: Server) -> None:
    server.answers["team_board_add"] = {**FREE, "assignee": RESEARCHER}
    result = runner.invoke(
        sessions.app,
        [
            "board", "add", ADDRESS, "Write the summary",
            "--text", "Two pages.", "--assign", "researcher",
            "--blocked-by", "item-1", "--label", "q3", "--label", "draft",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert len(server.opened) == 1
    assert server.calls == [
        (
            "team_board_add",
            {
                "session": ADDRESS,
                "title": "Write the summary",
                "text": "Two pages.",
                "assignee": "researcher",
                "blocked_by": ["item-1"],
                "labels": ["q3", "draft"],
                "message_id": "",
            },
        )
    ]
    assert result.output.startswith("Added: #2")
    # The assignee is said as it was typed, never by its id, and no call reads it.
    assert "for @researcher" in result.output and RESEARCHER not in result.output


def test_a_mention_the_server_says_with_its_at_is_said_once(server: Server) -> None:
    server.answers["team_board_list"] = {"items": [ITEM], "more": False, "cursor": 0}
    server.answers["team_members"] = {
        "members": [
            {"agent_uid": RESEARCHER, "name": "Researcher", "mention": "@researcher"}
        ]
    }
    result = runner.invoke(sessions.app, ["board", ADDRESS])
    assert result.exit_code == 0, result.output
    assert "for @researcher" in result.output and "@@" not in result.output


def test_add_and_assign_say_the_name_the_answer_carries(server: Server) -> None:
    carried = {**FREE, "assignee": RESEARCHER, "assignee_name": "@researcher-2"}
    server.answers["team_board_add"] = carried
    server.answers["team_board_update"] = carried
    added = runner.invoke(
        sessions.app, ["board", "add", ADDRESS, "Write", "--assign", RESEARCHER]
    )
    assigned = runner.invoke(
        sessions.app, ["board", "assign", ADDRESS, "item-2", "@researcher"]
    )
    for result in (added, assigned):
        assert result.exit_code == 0, result.output
        assert "for @researcher-2" in result.output
        assert RESEARCHER not in result.output
    # One call each: no name is read for them.
    assert [tool for tool, _ in server.calls] == ["team_board_add", "team_board_update"]


def test_an_id_typed_with_no_name_carried_stays_an_id(server: Server) -> None:
    server.answers["team_board_add"] = {**FREE, "assignee": RESEARCHER}
    result = runner.invoke(
        sessions.app,
        ["board", "add", ADDRESS, "Write", "--assign", RESEARCHER.lower()],
    )
    assert f"for {RESEARCHER}" in result.output and "@" not in result.output


def test_an_item_that_ended_says_no_note_of_who_gave_it_back() -> None:
    given_back = {**FREE, "note": "Released by Ann."}
    assert "(Released by Ann.)" in session_board.item_line(given_back, {})
    for outcome in ("cancelled", "done"):
        ended = {**given_back, "state": "done", "outcome": outcome}
        line = session_board.item_line(ended, {})
        assert "Released by" not in line and outcome in line


def test_assign_release_and_cancel_are_one_call_each(server: Server) -> None:
    server.answers["team_board_update"] = {**FREE, "assignee": RESEARCHER}
    server.answers["team_board_finish"] = lambda said: {
        **FREE,
        "state": "ready" if said["outcome"] == "released" else "done",
        "outcome": "" if said["outcome"] == "released" else said["outcome"],
    }
    assigned = runner.invoke(
        sessions.app, ["board", "assign", ADDRESS, "item-2", "@researcher"]
    )
    unassigned = runner.invoke(
        sessions.app, ["board", "assign", ADDRESS, "item-2", "--nobody"]
    )
    released = runner.invoke(sessions.app, ["board", "release", ADDRESS, "item-2"])
    cancelled = runner.invoke(
        sessions.app,
        ["board", "cancel", ADDRESS, "item-2", "--reason", "No longer needed"],
    )
    for result in (assigned, unassigned, released, cancelled):
        assert result.exit_code == 0, result.output
    assert len(server.opened) == 4
    assert server.calls == [
        (
            "team_board_update",
            {"session": ADDRESS, "item_id": "item-2", "assignee": "researcher"},
        ),
        (
            "team_board_update",
            {"session": ADDRESS, "item_id": "item-2", "assignee": ""},
        ),
        (
            "team_board_finish",
            {
                "session": ADDRESS,
                "item_id": "item-2",
                "outcome": "released",
                "result": "",
            },
        ),
        (
            "team_board_finish",
            {
                "session": ADDRESS,
                "item_id": "item-2",
                "outcome": "cancelled",
                "result": "No longer needed",
            },
        ),
    ]
    assert assigned.output.startswith("Assigned: ")
    assert unassigned.output.startswith("Unassigned: ")
    assert released.output.startswith("Released: ")
    assert (
        cancelled.output.startswith("Cancelled: ") and "cancelled" in cancelled.output
    )


def test_assign_takes_a_member_or_nobody_not_both_nor_neither(server: Server) -> None:
    neither = runner.invoke(sessions.app, ["board", "assign", ADDRESS, "item-2"])
    both = runner.invoke(
        sessions.app, ["board", "assign", ADDRESS, "item-2", "researcher", "--nobody"]
    )
    assert neither.exit_code == 1 and both.exit_code == 1
    assert server.calls == []


def test_a_refusal_is_the_servers_sentence_and_exits_1(server: Server) -> None:
    sentence = "This item is held by another member: only its holder ends it."
    server.answers["team_board_finish"] = MCPToolError("team_board_finish", sentence)
    result = runner.invoke(sessions.app, ["board", "release", ADDRESS, "item-1"])
    assert result.exit_code == 1
    assert sentence in result.output
    assert "team_board_finish:" not in result.output


def test_a_call_that_waits_for_an_approval_is_said_in_one_sentence(
    server: Server,
) -> None:
    held = MCPHeldError("team_board_finish", {"text": "It waits for your approval."})
    server.answers["team_board_finish"] = held
    result = runner.invoke(sessions.app, ["board", "release", ADDRESS, "item-1"])
    assert result.exit_code == 1
    assert "It waits for your approval." in result.output
    assert "Traceback" not in result.output


def test_an_unreached_server_is_one_line_and_exits_1(server: Server) -> None:
    server.answers["unreachable"] = True
    result = runner.invoke(sessions.app, ["board", ADDRESS])
    assert result.exit_code == 1
    assert "The MCP server was not reached: no answer at the address" in result.output


@pytest.mark.parametrize(
    "lost",
    [
        httpx.ReadTimeout("timed out"),
        httpx.RemoteProtocolError("Server disconnected"),
        anyio.ClosedResourceError(),
        TimeoutError(),
    ],
)
def test_a_request_not_answered_is_one_sentence_and_exits_1(
    server: Server, lost: Exception
) -> None:
    server.answers["team_board_list"] = lost
    result = runner.invoke(sessions.app, ["board", ADDRESS])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert (
        f"The MCP server did not answer the request ({type(lost).__name__}"
        in result.output
    )
    assert "Traceback" not in result.output


def test_a_refusal_with_brackets_is_printed_as_it_was_said(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import typer

    sentence = "No session [red]01JS[/red] of yours: see [the list]."
    with pytest.raises(typer.Exit):
        sessions._exit(sessions.SessionsRefused(sentence))
    assert sentence in " ".join(capsys.readouterr().err.split())


def test_signed_out_opens_no_session(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sessions, "_token", lambda: "")
    result = runner.invoke(sessions.app, ["board", ADDRESS])
    assert result.exit_code == 1
    assert "Sign in first" in result.output
    assert server.opened == []


# --- a task that waits for a person ---------------------------------------------------


def test_task_line_says_who_has_to_answer() -> None:
    waiting = {
        "request_id": "r1",
        "state": "read",
        "task": "input_required",
        "waits_for": "Ann  (owner)",
    }
    assert session_board.task_line(waiting, "@researcher") == (
        "@researcher waits for Ann (owner) to answer an approval (input_required): "
        "its time to answer does not run meanwhile."
    )
    assert "waits for a person" in session_board.task_line({**waiting, "waits_for": ""})
    assert session_board.task_line(waiting).startswith("Message r1 waits for")
    assert session_board.task_line(
        {"request_id": "r1", "state": "read", "task": "working"}
    ) == ("Message r1 is working on it.")
    assert session_board.task_line(
        {
            "request_id": "r1",
            "state": "refused",
            "task": "failed",
            "refusal": "It is away.",
        }
    ) == ("Message r1 was refused: It is away.")


def test_request_is_one_call_and_says_the_wait(server: Server) -> None:
    server.answers["team_request_status"] = {
        "request_id": "r1",
        "state": "read",
        "task": "input_required",
        "waits_for": "Ann",
    }
    result = runner.invoke(sessions.app, ["request", ADDRESS, "r1"])
    assert result.exit_code == 0, result.output
    assert len(server.opened) == 1
    assert server.calls == [
        ("team_request_status", {"session": ADDRESS, "request_id": "r1"})
    ]
    assert "waits for Ann to answer an approval (input_required)" in result.output


def test_request_refused_exits_1(server: Server) -> None:
    server.answers["team_request_status"] = {
        "request_id": "r1",
        "state": "refused",
        "task": "failed",
        "refusal": "Researcher is not running now.",
    }
    result = runner.invoke(sessions.app, ["request", ADDRESS, "r1"])
    assert result.exit_code == 1
    assert "was refused: Researcher is not running now." in result.output


def test_stop_is_one_call_and_says_what_was_stopped(server: Server) -> None:
    server.answers["team_stop"] = {"stopped": 2, "wake_ups": 0}
    result = runner.invoke(sessions.app, ["stop", ADDRESS])
    assert result.exit_code == 0, result.output
    assert len(server.opened) == 1
    assert server.opened[0]["toolsets"] == ["teams"] and server.opened[0]["only"]
    assert server.calls == [("team_stop", {"session": ADDRESS, "wake_ups": False})]
    assert "Stopped 2 chains: a turn that is running finishes" in result.output
    assert "wake-up" not in result.output


def test_stop_ends_the_wake_ups_when_asked_and_says_nothing_was_running(
    server: Server,
) -> None:
    server.answers["team_stop"] = {"stopped": 0, "wake_ups": 1}
    result = runner.invoke(sessions.app, ["stop", ADDRESS, "--wake-ups"])
    assert result.exit_code == 0, result.output
    assert server.calls == [("team_stop", {"session": ADDRESS, "wake_ups": True})]
    assert "No chain was running in this session. Ended 1 wake-up." in result.output


def test_stop_refused_is_the_servers_sentence_and_exits_1(server: Server) -> None:
    sentence = "You do not write in that session."
    server.answers["team_stop"] = MCPToolError("team_stop", sentence)
    result = runner.invoke(sessions.app, ["stop", ADDRESS])
    assert result.exit_code == 1
    assert sentence in result.output
    assert "team_stop:" not in result.output and "Traceback" not in result.output


def _told(content: str) -> Dict[str, Any]:
    """A sentence told to the poster alone, as the session's socket yields it."""
    return {
        "said": {"id": "n1", "role": "assistant", "content": content},
        "by": "bob",
        "only_for": "bob",
    }


def test_join_counts_the_agents_it_was_told_were_not_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    heard: Any = queue.Queue()
    heard.put(_told("The agents you mention were not run: no scope teams:read."))
    assert sessions.told_refusals(heard, "bob", quiet_s=0.2) == 1
    assert "were not run: no scope teams:read." in capsys.readouterr().out
    # An agent that was run and is still to answer is no refusal.
    heard.put(_told("@researcher has not answered yet: it waits for Ann."))
    assert sessions.told_refusals(heard, "bob", quiet_s=0.2) == 0
    assert sessions.told_refusals(queue.Queue(), "bob", quiet_s=0.1) == 0
    followed = Followed()
    followed.working = set()
    heard.put(_told("@researcher is not running."))
    assert sessions.await_mentions(heard, followed, ADDRESS, quiet_s=0.2) == 1
    assert sessions.await_mentions(queue.Queue(), followed, ADDRESS, quiet_s=0.1) == 0


class Followed:
    """`MentionsFollowed`, as `await_mentions` reads it: one agent waited for, at work."""

    def __init__(self) -> None:
        self.waited = {RESEARCHER: "researcher"}
        self.working = {RESEARCHER}

    @property
    def settled(self) -> bool:
        return not self.waited and not self.working

    def heard(self, body: Any) -> Tuple[Any, bool]:
        return None, False


def _task(status: str, waits_for: str, to: str = RESEARCHER) -> Dict[str, Any]:
    """A message's task, as the session's socket tells it (``mcp_task``)."""
    return {
        "mcp_task": {
            "task_id": "t1",
            "server": "datalayer-teams",
            "status": status,
            "message": f"waits for {waits_for}" if waits_for else "",
            "waits_for": waits_for,
            "to": to,
        }
    }


def test_join_says_once_that_a_named_agent_waits_for_a_person(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def statuses(*_: Any, **__: Any) -> Any:
        raise AssertionError("nothing is read at the MCP server while following")

    monkeypatch.setattr(session_board, "request_statuses", statuses)
    heard: Any = queue.Queue()
    # Told as the task changes: at work, waiting (twice), and another agent's.
    # What the socket replays is an earlier message's task: not said.
    heard.put({**_task("input_required", "Zed"), "replayed": True})
    heard.put(_task("working", ""))
    heard.put(_task("working", "Ann"))
    heard.put(_task("input_required", "Ann"))
    heard.put(_task("input_required", "Bob", to="01MSOMEBODYELSE00000000000"))
    sessions.await_mentions(heard, Followed(), ADDRESS, limit_s=0.9)
    said = capsys.readouterr()
    assert (
        said.out.count(
            "@researcher waits for Ann to answer an approval (input_required)"
        )
        == 1
    )
    assert "Bob" not in said.out and "Zed" not in said.out
    assert "No word of @researcher" not in said.err


def test_join_says_no_word_of_an_agent_nothing_is_heard_of(
    capsys: pytest.CaptureFixture[str],
) -> None:
    followed = Followed()
    followed.working = set()
    sessions.await_mentions(queue.Queue(), followed, ADDRESS, quiet_s=0.3)
    assert "No word of @researcher yet" in capsys.readouterr().err
