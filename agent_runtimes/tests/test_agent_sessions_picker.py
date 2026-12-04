# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent sessions`: the picker's model, the two places a session lives, the
sessions folder of this machine, a session transferred both ways under one
session uid, and a new session's uid.
"""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.agent import picker, transfer
from agent_runtimes.agent.paused import (
    MANAGED,
    MANAGED_BY_PLACE,
    ON_DATALAYER,
    ON_THIS_MACHINE,
    STATES,
    Paused,
    paused_sessions,
)
from agent_runtimes.agent.picker import Picker, listing_json, listing_lines, why_not
from agent_runtimes.agent.transfer import TransferRefused
from agent_runtimes.sessions import LOCAL, SessionsCapability, local_store
from agent_runtimes.sessions.agents import kept_agent_uid
from agent_runtimes.sessions.places import LocalPlace
from agent_runtimes.tests.test_app_sessions import UIDS, uid
from agent_runtimes.utils.ulid import is_ulid, new_ulid

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)


def _answer(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
    return ModelResponse(parts=[TextPart("Hello Ada.")])


def _kept(
    root: Path,
    name: str,
    state: str = "paused",
    agent: str = "conversationalist",
    **details: Any,
) -> str:
    """A session of a local agent in its files, one turn said; its address."""
    agent_uid = kept_agent_uid(agent, root)
    sessions = SessionsCapability(
        agent_uid,
        store=local_store(agent_uid, root),
        locality=LOCAL,
        agent_spec_id=agent,
    )
    Agent(FunctionModel(_answer), capabilities=[sessions])
    opened = asyncio.run(
        sessions.open(scope="local", title=f"Title of {name}", session_uid=uid(name))
    )
    asyncio.run(sessions.run(opened.address, "My name is Ada."))
    asyncio.run(
        sessions.set_details(
            uid(name),
            **{
                "state": state,
                "agent": agent,
                "kind": "runtime-agent",
                "instance": {"agentspec_uid": f"agent:{agent}"},
                "runs_on": {"kind": "runtime", "uid": "local"},
                **details,
            },
        )
    )
    return opened.address


def named(rows: List[Paused]) -> Dict[str, Paused]:
    """The rows by the names the test gave their uids."""
    names = {value: key for key, value in UIDS.items()}
    return {names.get(row.uid, row.uid): row for row in rows}


@pytest.fixture()
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "sessions"
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(root))
    return root


# --- the sessions folder of this machine ---------------------------------------------


def test_the_default_place_is_the_home_folder_and_a_variable_names_another(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from agent_runtimes.sessions import stores

    assert (
        stores.DEFAULT_SESSIONS_PATH
        == Path.home() / ".datalayer" / "agent-runtimes" / "sessions"
    )
    monkeypatch.setenv(stores.SESSIONS_PATH_VARIABLE, str(tmp_path / "other"))
    assert stores.sessions_root() == tmp_path / "other"
    # A local agent's sessions: one folder, named by its ULID.
    assert local_store(uid("an-agent")).folder == tmp_path / "other" / uid("an-agent")
    monkeypatch.delenv(stores.SESSIONS_PATH_VARIABLE)
    assert stores.sessions_root() == stores.DEFAULT_SESSIONS_PATH


# --- the picker ------------------------------------------------------------------


def _rows(files: Path) -> List[Paused]:
    _kept(files, "local-paused", "paused")
    _kept(files, "local-open", "open", agent="marketer")

    def cloud(token: str) -> Dict[str, Any]:
        return {
            "deployments": [
                {
                    "uid": "dep-1",
                    "agentspec_uid": "app-1",
                    "agentspec_name": "Exchange Desk",
                    "slug": "desk",
                    "target": "hosted",
                }
            ],
            "sessions": [
                {
                    "uid": uid("cloud-agent"),
                    "agent_uid": uid("the-cloud-agent"),
                    "agentspec_uid": "agent:marketer",
                    "state": "paused",
                    "agent": "default",
                    "title": "The autumn campaign",
                    "turns": 4,
                    "started_at": "2026-11-11T09:00:00+00:00",
                },
                {
                    "uid": uid("cloud-deployed"),
                    "agent_uid": uid("the-desk-agent"),
                    "agentspec_uid": "app-1",
                    "deployment_uid": "dep-1",
                    "state": "open",
                    "agent": "desk",
                    "title": "Hi",
                    "started_at": "2026-11-10T09:00:00+00:00",
                },
            ],
        }

    return paused_sessions(
        token="the-token",
        root=files,
        asker=cloud,
        say=lambda line: None,
        names={},
        states=STATES,
    )


def test_two_groups_every_state_and_a_filter(files: Path) -> None:
    rows = _rows(files)
    model = Picker(rows, now=NOW)
    groups = dict(model.groups())
    assert set(named(groups["local"])) == {"local-paused", "local-open"}
    assert list(named(groups["cloud"])) == ["cloud-agent", "cloud-deployed"]
    drawn = [line for _, line in model.lines()]
    # What is typed first, then each place with its count and, under its
    # title, how it keeps its sessions — the place not named again.
    assert drawn[0] == "Type to filter."
    assert "On this machine (2)" in drawn and "On Datalayer (2)" in drawn
    assert drawn.index("On this machine (2)") < drawn.index("On Datalayer (2)")
    for place, title in (
        (ON_THIS_MACHINE, "On this machine (2)"),
        (ON_DATALAYER, "On Datalayer (2)"),
    ):
        under = drawn[drawn.index(title) + 1 :]
        table = next(index for index, line in enumerate(under) if line[2:3] == "|")
        assert (
            " ".join(line.strip() for line in under[:table]) == MANAGED_BY_PLACE[place]
        )
        assert not MANAGED_BY_PLACE[place].startswith("On ")
    # Said with its place where no title stands above it (`/sessions`, --help).
    assert [line.split(": ", 1)[0] for line in MANAGED] == [
        "On this machine",
        "On Datalayer",
    ]
    assert picker.LEGEND in " ".join(drawn)
    for word in (
        "Enter: resume",
        "Ctrl-F: fork",
        "Ctrl-X: export",
        "Ctrl-D: delete",
        "Ctrl-N: start over (a new session of the same agent",
    ):
        assert word in picker.LEGEND
    # A row says its uid, state, name, turns, when and title.
    line = picker.row_line(groups["cloud"][0], NOW)
    assert line == (
        f"{groups['cloud'][0].session_address}  paused  default  4 turns  3 hours ago  — The autumn campaign"
    )
    # Typing filters; a number chooses a row; arrows move.
    model.type("autumn")
    assert list(named(model.visible())) == ["cloud-agent"]
    model.erase()
    for _ in "autum":
        model.erase()
    assert len(model.visible()) == 4
    model.type("3")
    assert model.highlighted() is model.visible()[2]
    model.erase()
    model.move(1)
    assert model.highlighted() is model.visible()[1]
    model.move(-2)
    assert model.highlighted() is model.visible()[-1]


def test_an_action_applies_or_says_why_not(files: Path) -> None:
    by_uid = named(_rows(files))
    paused_here, open_here = by_uid["local-paused"], by_uid["local-open"]
    cloud, deployed = by_uid["cloud-agent"], by_uid["cloud-deployed"]
    for action in ("resume", "fork", "export", "delete", "start_over"):
        assert why_not(action, paused_here) == ""
    assert "pause it there first (/pause)" in why_not("delete", open_here)
    assert "forked where it runs" in why_not("fork", deployed)
    # A session on Datalayer is deleted signed in, and acted on while a runtime
    # runs it; one of a deployment starts over at its address.
    assert (
        why_not("delete", cloud) == ""
        if cloud.state == "open"
        else "no runtime running it" in why_not("delete", cloud)
    )
    assert "deleted signed in" in why_not("delete", cloud, signed_in=False)
    assert "opened at its address" in why_not("start_over", deployed)
    assert why_not("start_over", cloud) == ""
    # The model says why, and answers nothing to do.
    model = Picker([open_here])
    assert model.act("delete") is None and "pause it there first" in model.said
    assert Picker([paused_here]).act("resume") == ("resume", paused_here)


def test_without_a_terminal_the_two_groups_are_printed(files: Path) -> None:
    rows = _rows(files)
    lines = listing_lines(rows, signed_in=True, now=NOW)
    assert lines[0] == "On this machine (2)" and "On Datalayer (2)" in lines
    # Each group is a markdown table: a header, its separator, one line a session.
    assert (
        lines[3].split()
        == "| # | Agent UID | Session UID | State | Agent | Turns | Age | Title |".split()
    )
    assert set(lines[4]) <= set("|-: ")
    # Under each title, how the place keeps its sessions, in one line.
    assert lines[1] == MANAGED_BY_PLACE[ON_THIS_MACHINE]
    assert lines[lines.index("On Datalayer (2)") + 1] == MANAGED_BY_PLACE[ON_DATALAYER]
    said = listing_json(rows, signed_in=True)
    assert [row["uid"] for row in said["cloud"]] == [
        uid("cloud-agent"),
        uid("cloud-deployed"),
    ]
    assert {
        "uid",
        "state",
        "kind",
        "name",
        "title",
        "turns",
        "started_at",
        "where",
        "resumable",
    } <= set(said["local"][0])
    # Signed out: this machine's only, and it says so.
    local = [row for row in rows if row.where == "local"]
    assert listing_json(local, signed_in=False)["cloud"] is None
    assert picker.NOT_SIGNED_IN in listing_lines(local, signed_in=False)
    assert picker.NOT_SIGNED_IN in Picker(local, signed_in=False).header()


def test_the_picker_in_a_terminal_answers_the_key_pressed(
    files: Path,
) -> None:
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    rows = [
        row
        for row in _rows(files)
        if row.uid in (uid("local-paused"), uid("cloud-agent"))
    ]
    # As drawn: this machine's first.
    rows = Picker(rows).visible()
    assert list(named(rows)) == ["local-paused", "cloud-agent"]
    with create_pipe_input() as keys:
        # Down to the second row, then Enter: it is resumed.
        keys.send_text("\x1b[B\r")
        assert picker.pick(Picker(rows), input=keys, output=DummyOutput()) == (
            "resume",
            rows[1],
        )
    with create_pipe_input() as keys:
        # Its number, then Ctrl-F: the first is forked.
        keys.send_text("1\x06")
        assert picker.pick(Picker(rows), input=keys, output=DummyOutput()) == (
            "fork",
            rows[0],
        )
    with create_pipe_input() as keys:
        keys.send_text("\x03")
        assert picker.pick(Picker(rows), input=keys, output=DummyOutput()) is None


def _many(here: int, there: int) -> List[Paused]:
    return [
        Paused(
            f"here-{n}", "runtime-agent", "conversationalist", "T", ON_THIS_MACHINE, ""
        )
        for n in range(here)
    ] + [
        Paused(
            f"there-{n}", "runtime-agent", "conversationalist", "T", ON_DATALAYER, ""
        )
        for n in range(there)
    ]


@pytest.fixture
def no_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A terminal that does not say its size: whatever is asked is the fallback."""
    monkeypatch.setattr(
        picker.shutil, "get_terminal_size", lambda fallback: os.terminal_size(fallback)
    )


def test_a_page_moves_by_ten_rows_unknown_height_and_stops_at_the_ends(
    no_terminal: None,
) -> None:
    # 3 rows on this machine, 20 on Datalayer; a terminal whose height is not
    # known pages by ten.
    model = Picker(_many(3, 20), width=100)
    assert model.page_size() == picker.PAGE == 10
    assert model.highlighted().uid == "here-0"  # type: ignore[union-attr]
    # A page down crosses from this machine's rows into Datalayer's.
    model.page(1)
    assert model.index == 10 and model.highlighted().uid == "there-7"  # type: ignore[union-attr]
    model.page(1)
    assert model.index == 20
    # It stops at the last row, and does not go around as an arrow does.
    model.page(1)
    assert model.index == 22 and model.highlighted().uid == "there-19"  # type: ignore[union-attr]
    model.page(1)
    assert model.index == 22
    model.move(1)
    assert model.index == 0
    model.move(-1)
    assert model.index == 22
    # And back up, across the two places, to the first.
    model.page(-2)
    assert model.index == 2 and model.highlighted().uid == "here-2"  # type: ignore[union-attr]
    model.page(-1)
    assert model.index == 0
    model.page(-1)
    assert model.index == 0
    model.last()
    assert model.index == 22
    model.first()
    assert model.index == 0
    # With no row, nothing moves and nothing fails.
    empty = Picker([], width=100)
    empty.page(1)
    empty.last()
    assert empty.index == 0 and empty.highlighted() is None


def test_a_page_is_the_rows_the_terminal_shows() -> None:
    model = Picker(_many(3, 20), width=100, height=30)
    drawn = model.lines()
    rows = [line for style, line in drawn if style in ("row", "on")]
    assert len(rows) == 23
    # The titles, the sentences, the table heads and the legend take lines too.
    assert model.page_size() == 30 - (len(drawn) - 23) > 1
    # A terminal shorter than what is said still moves by one row.
    assert Picker(_many(3, 20), width=100, height=5).page_size() == 1
    # The highlighted row's line is what the terminal keeps in sight.
    model.page(1)
    style, line = model.lines()[model.cursor_line()]
    assert style == "on" and model.highlighted().uid in line  # type: ignore[union-attr]
    assert Picker([], width=100).cursor_line() == 0


def test_a_sentence_is_wrapped_between_words() -> None:
    model = Picker(_many(1, 1), width=60)
    drawn = [line for style, line in model.lines() if style == "dim"]
    assert all(len(line) <= 60 for line in drawn if line[2:3] != "|")
    said = " ".join(line.strip() for line in drawn)
    # Every word whole: none cut at the terminal's edge.
    for text in (*MANAGED_BY_PLACE.values(), picker.LEGEND):
        assert text in said
    for word in ("PgUp/PgDn: a page", "Home/End: first, last"):
        assert word in picker.LEGEND


def test_page_and_home_and_end_keys_in_a_terminal(no_terminal: None) -> None:
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    rows = Picker(_many(3, 20)).visible()

    def pressed(keys_sent: str) -> Any:
        with create_pipe_input() as keys:
            keys.send_text(keys_sent + "\r")
            chosen = picker.pick(Picker(rows), input=keys, output=DummyOutput())
        assert chosen is not None and chosen[0] == "resume"
        row = chosen[1]
        assert row is not None
        return row.uid

    assert pressed("\x1b[6~") == "there-7"  # Page Down
    assert pressed("\x1b[6~\x1b[6~\x1b[6~") == "there-19"
    assert pressed("\x1b[6~\x1b[6~\x1b[5~") == "there-7"  # then Page Up
    assert pressed("\x1b[F") == "there-19"  # End
    assert pressed("\x1b[F\x1b[H") == "here-0"  # then Home


def test_what_resumes_and_what_starts_over() -> None:
    from agent_runtimes.commands.sessions import resume_command, start_over_command

    agent = Paused(
        uid("a-session"),
        "runtime-agent",
        "default",
        "T",
        "cloud",
        "",
        agent_uid=uid("an-agent"),
        agentspec_uid="agent:marketer",
    )
    # Resumed by its address.
    assert resume_command(agent) == [
        "--resume",
        f"{uid('an-agent')}:{uid('a-session')}",
    ]
    assert start_over_command(
        Paused("u", "runtime-agent", "conversationalist", "T", "local", "")
    ) == ["-a", "conversationalist", "--local"]
    assert start_over_command(
        Paused("u", "agent", "decide", "T", "cloud", "", agentspec_uid="decide")
    ) == ["agentspecs", "run", "decide", "--cloud"]


def test_resume_alone_opens_the_picker_and_a_uid_names_a_session() -> None:
    from agent_runtimes.main import resume_alone

    assert resume_alone(["--resume"]) == ["--resume", ""]
    assert resume_alone(["--resume", "--cloud"]) == ["--resume", "", "--cloud"]
    assert resume_alone(["--resume", "01M7ABC"]) == ["--resume", "01M7ABC"]
    assert resume_alone(["-c"]) == ["-c"]


# --- a session transferred, both ways, under one session uid -------------------------


def _datalayer() -> LocalPlace:
    """The agent of the same agentspec on Datalayer: a place of its own."""
    return LocalPlace(
        uid("the-cloud-agent"), agent_spec_id="conversationalist", where="cloud"
    )


def _move(address: str, source: Any, destination: Any, **more: Any) -> Any:
    return asyncio.run(
        transfer.transfer(address, source=source, destination=destination, **more)
    )


def test_a_session_uid_stays_the_same_from_this_machine_to_datalayer_and_back(
    files: Path,
) -> None:
    address = _kept(files, "to-and-fro")
    here = LocalPlace(
        kept_agent_uid("conversationalist", files), agent_spec_id="conversationalist"
    )
    there = _datalayer()
    asked: List[str] = []

    def yes(question: str) -> bool:
        asked.append(question)
        return True

    done = _move(address, here, there, confirm=yes)
    to_address = f"{uid('the-cloud-agent')}:{uid('to-and-fro')}"
    assert (done.uid, done.to, done.turns, done.messages) == (
        uid("to-and-fro"),
        "cloud",
        1,
        2,
    )
    assert (done.from_address, done.to_address) == (address, to_address)
    # Asked once, naming what is sent.
    assert len(asked) == 1 and f"Transfer session {address} to Datalayer?" in asked[0]
    assert "its conversation (1 turn, 2 messages)" in asked[0]
    assert done.said == (
        f"Transferred {address} to Datalayer as {to_address}: 1 turn, 2 messages. "
        "It lives on Datalayer now, under the same session uid, and is gone from this machine."
    )
    # There under the same session uid, paused, its conversation with it; gone from here.
    kept = asyncio.run(there.get(uid("to-and-fro")))
    assert (kept["state"], kept["turns"], kept["title"]) == (
        "paused",
        1,
        "Title of to-and-fro",
    )
    with pytest.raises(TransferRefused, match="is kept here"):
        _move(address, here, there)
    # And back: the same session uid, under this machine's agent again.
    back = _move(to_address, there, here)
    assert (back.uid, back.to, back.to_address) == (uid("to-and-fro"), "local", address)
    assert asyncio.run(here.get(uid("to-and-fro")))["turns"] == 1
    assert asyncio.run(there.list()) == []


def test_a_transfer_is_refused_in_a_sentence(files: Path) -> None:
    here = LocalPlace(
        kept_agent_uid("conversationalist", files), agent_spec_id="conversationalist"
    )
    there = _datalayer()
    with pytest.raises(TransferRefused, match="is kept here"):
        _move(f"{here.agent_uid}:{uid('nowhere')}", here, there)
    with pytest.raises(TransferRefused, match="is not a session of agent"):
        _move(f"{new_ulid()}:{uid('nowhere')}", here, there)
    opened = _kept(files, "is-open", "open")
    with pytest.raises(TransferRefused, match="is open: pause it first"):
        _move(opened, here, there)
    # A session the other place keeps already under its session uid.
    taken = _kept(files, "taken")
    asyncio.run(there.import_(uid("taken"), asyncio.run(here.export(uid("taken")))))
    with pytest.raises(TransferRefused, match="was not transferred to Datalayer"):
        _move(taken, here, there)
    # A deployment's session belongs to its deployment.
    deployed = _kept(
        files,
        "deployed",
        instance={"agentspec_uid": "app-1", "deployment_uid": "dep-1"},
    )
    with pytest.raises(TransferRefused, match="belongs to its deployment"):
        _move(deployed, here, there)
    # A seat of a team run goes on with its run.
    seat = _kept(files, "seat", runs_on={"kind": "team_run", "execution_id": "exec_1"})
    with pytest.raises(TransferRefused, match="a seat of a team run"):
        _move(seat, here, there)
    # Declined when asked: nothing is written.
    declined = _kept(files, "declined")
    with pytest.raises(TransferRefused, match="nothing was sent"):
        _move(declined, here, there, confirm=lambda question: False)
    assert asyncio.run(there.list()) == [asyncio.run(there.get(uid("taken")))]
    assert asyncio.run(here.get(uid("declined")))["state"] == "paused"


# --- a new session's uid ---------------------------------------------------------------


def test_a_new_sessions_uid_is_a_ulid_wherever_it_is_minted() -> None:
    from agent_runtimes.agents.sessions import new_session_uid
    from agent_runtimes.transports.clients.ag_ui_client import AGUIConversation

    first, second = new_session_uid(), new_session_uid()
    assert is_ulid(first) and len(first) == 26 and first != second
    # Time-ordered: one minted later sorts after.
    assert sorted([new_ulid() for _ in range(3)])[0][:8] <= new_ulid()[:8]
    # The prompt's thread is its session.
    conversation = AGUIConversation()
    assert is_ulid(conversation.thread_id)
    conversation.clear()
    assert is_ulid(conversation.thread_id)
    # Nothing else is a session uid: the shapes minted before are refused.
    for before in (
        "f857341d" * 4,
        "79787ffc-4685-4915-b511-23b9b9c3525d",
        "session-0001",
    ):
        assert not is_ulid(before)


# --- delete, on this machine and on Datalayer ----------------------------------------


def test_a_session_is_deleted_where_it_is_kept(
    files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from agent_runtimes.agent import cloud_sessions
    from agent_runtimes.commands import sessions as command

    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "http://runtimes.test")
    address = _kept(files, "here-1")
    asked: List[Any] = []

    def runtimes(request: httpx.Request) -> httpx.Response:
        asked.append(
            (request.method, request.url.path, request.headers["authorization"])
        )
        session_uid = request.url.path.rsplit("/", 1)[-1]
        if session_uid == uid("somebody-elses"):
            return httpx.Response(404, json={"detail": "No such session."})
        return httpx.Response(
            200,
            json={
                "session": {
                    "session_uid": session_uid,
                    "agent_uid": uid("the-cloud-agent"),
                    "state": "paused",
                }
            },
        )

    cloud_sessions.use_operator_transport(httpx.MockTransport(runtimes))
    try:
        # This machine's: in its agent's files, nothing asked of Datalayer.
        said = command.delete_session(address, "the-token")
        assert said == f"Deleted {address}: nothing of it is kept."
        assert not list(
            local_store(kept_agent_uid("conversationalist", files)).folder.glob(
                f"*{uid('here-1')}*"
            )
        )
        assert asked == []
        with pytest.raises(command.SessionsRefused, match="is kept here"):
            command.delete_session(address, "the-token")
        # Signed out, nothing on Datalayer is asked.
        elsewhere = f"{uid('the-cloud-agent')}:{uid('cloud-1')}"
        with pytest.raises(command.SessionsRefused, match="datalayer sign in"):
            command.delete_session(elsewhere, "")
        # On Datalayer: asked of the Operator, as the person; a paused one is
        # acted on from its page, or resumed first.
        with pytest.raises(command.SessionsRefused, match="is paused on Datalayer"):
            command.delete_session(elsewhere, "the-token")
        assert asked == [
            ("GET", f"/api/runtimes/v1/sessions/{uid('cloud-1')}", "Bearer the-token")
        ]
        with pytest.raises(command.SessionsRefused, match="No session .* of yours"):
            command.delete_session(
                f"{uid('the-cloud-agent')}:{uid('somebody-elses')}", "the-token"
            )
    finally:
        cloud_sessions.use_operator_transport(None)


# --- delete with no address: every session, asked of in turn ------------------------


def test_delete_without_an_address_goes_through_every_session_and_asks_each() -> None:
    from agent_runtimes.agent.paused import ON_DATALAYER, ON_THIS_MACHINE
    from agent_runtimes.commands import sessions as command

    rows = [
        Paused(
            "01-a", "runtime-agent", "conversationalist", "A", ON_THIS_MACHINE, "", "AG"
        ),
        Paused(
            "01-b", "runtime-agent", "conversationalist", "B", ON_DATALAYER, "", "AG"
        ),
        Paused(
            "01-c", "runtime-agent", "conversationalist", "C", ON_DATALAYER, "", "AG"
        ),
        Paused(
            "01-d", "runtime-agent", "conversationalist", "D", ON_THIS_MACHINE, "", "AG"
        ),
    ]
    answers = {
        "01-a": command.DELETE_YES,
        "01-b": command.DELETE_KEEP,
        "01-c": command.DELETE_YES,
        "01-d": command.DELETE_YES,
    }
    asked: List[str] = []
    deleted: List[Any] = []
    said: List[str] = []

    def ask(row: Paused) -> str:
        asked.append(row.uid)
        return answers[row.uid]

    def delete(address: str, token: str) -> str:
        if address == "AG:01-c":
            raise command.SessionsRefused(f"Session {address} is open: pause it first.")
        deleted.append((address, token))
        return f"Deleted {address}."

    counts = command.delete_across(rows, "the-token", ask, said.append, delete)
    # Every session is asked of; each is deleted by its address.
    assert asked == ["01-a", "01-b", "01-c", "01-d"]
    assert deleted == [("AG:01-a", "the-token"), ("AG:01-d", "the-token")]
    # A refused delete is said, and the walk goes on.
    assert any(line.startswith("Not deleted: Session AG:01-c is open") for line in said)
    assert counts == (2, 2)


def test_stop_ends_the_walk_and_deletes_nothing_more() -> None:
    from agent_runtimes.agent.paused import ON_THIS_MACHINE
    from agent_runtimes.commands import sessions as command

    rows = [
        Paused(
            f"01-{n}", "runtime-agent", "conversationalist", "T", ON_THIS_MACHINE, ""
        )
        for n in range(3)
    ]
    replies = iter([command.DELETE_YES, command.DELETE_STOP, command.DELETE_YES])
    deleted: List[str] = []

    def delete(address: str, token: str) -> str:
        deleted.append(address)
        return "ok"

    counts = command.delete_across(
        rows,
        "",
        lambda row: next(replies),
        lambda line: None,
        delete,
    )
    assert deleted == ["01-0"] and counts == (1, 0)


def test_yes_without_an_address_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from agent_runtimes.commands import sessions as command

    walked: List[bool] = []
    monkeypatch.setattr(command, "_delete_each", lambda: walked.append(True))
    result = CliRunner().invoke(command.app, ["delete", "--yes"])
    assert result.exit_code != 0 and walked == []
    assert "never all" in result.output
