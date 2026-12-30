# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What the others in a session say, read live in a terminal.

`agent sessions join` and the `agent` prompt on a session read the
session's ui socket (`sessions.said.listen`): each message another person's
turn added, led by their emoji (else their handle), and the agent's answer
to them; the reader's own turns, and what was said before they connected,
left out.
"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import jwt
import pytest

from agent_runtimes.sessions.said import (
    SaidRefused,
    lead_of,
    listen,
    said_line,
    ui_socket_url,
    uid_of_token,
)

ADA = {
    "kind": "person",
    "uid": "ada",
    "name": "Ada Lovelace",
    "handle": "ada",
    "emoji": "🦊",
}
CAROL = {
    "kind": "person",
    "uid": "carol",
    "name": "Carol Jones",
    "handle": "carol",
    "emoji": "",
}


def _said(message_id: str, role: str, content: str, by: str, **more: Any) -> Dict:
    return {
        "said": {"id": message_id, "role": role, "content": content, **more},
        "by": by,
    }


def test_a_persons_message_is_led_by_their_emoji_else_their_handle() -> None:
    assert lead_of(ADA) == "🦊 ada"
    assert lead_of(CAROL) == "@carol"
    assert lead_of({"uid": "x", "name": "Xavier", "emoji": ""}) == "Xavier"
    assert lead_of(None) == "someone"
    assert (
        said_line(_said("u2", "user", "Ada joins in", "ada", author=ADA), "bob")
        == "🦊 ada: Ada joins in"
    )
    assert (
        said_line(_said("u3", "user", "Me too\nand this", "carol", author=CAROL), "bob")
        == "@carol: Me too\n    and this"
    )
    assert (
        said_line(_said("a2", "assistant", "Hello Ada", "ada"), "bob")
        == "agent: Hello Ada"
    )


def test_the_readers_own_turn_and_an_empty_message_are_not_printed() -> None:
    assert said_line(_said("u2", "user", "Mine", "bob", author=ADA), "bob") is None
    assert said_line(_said("a2", "assistant", "  ", "ada"), "bob") is None
    assert said_line({"by": "ada"}, "bob") is None


def test_the_reader_is_whom_their_token_names() -> None:
    token = jwt.encode(
        {"sub": "bob", "exp": int(time.time()) + 60}, "s" * 32, algorithm="HS256"
    )
    assert uid_of_token(token) == "bob"
    assert uid_of_token("an-api-key") == ""
    assert uid_of_token("") == ""


def test_the_socket_is_the_runtimes_ui_route() -> None:
    assert (
        ui_socket_url("https://r.example/rt/") == "wss://r.example/rt/api/v1/agents/ui"
    )
    assert (
        ui_socket_url("http://127.0.0.1:8765") == "ws://127.0.0.1:8765/api/v1/agents/ui"
    )


class Socket:
    """The session's ui socket: welcomes the hello, then sends its frames."""

    def __init__(self, seq: int, frames: List[Dict[str, Any]], closing: Any = None):
        self.seq = seq
        self.frames = [json.dumps(frame) for frame in frames]
        self.closing = closing
        self.sent: List[Dict[str, Any]] = []
        self.close_code = 1000

    async def __aenter__(self) -> "Socket":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def recv(self) -> str:
        hello = self.sent[0]
        return json.dumps(
            {"t": "welcome", "v": 1, "scope": hello["scope"], "seq": self.seq}
        )

    def __aiter__(self) -> "Socket":
        return self

    async def __anext__(self) -> str:
        if self.frames:
            return self.frames.pop(0)
        if self.closing is not None:
            raise self.closing
        raise StopAsyncIteration


def _op(seq: int, body: Dict[str, Any], op: str = "meta") -> Dict[str, Any]:
    return {
        "t": "op",
        "seq": seq,
        "op": {"v": 1, "op": op, "scope": "S1", "id": "x", "body": body},
    }


def _read(sockets: List[Socket]) -> List[Dict[str, Any]]:
    opened: List[Dict[str, Any]] = []

    def connect(url: str, subprotocols: Optional[List[str]] = None) -> Socket:
        opened.append({"url": url, "subprotocols": subprotocols})
        return sockets[len(opened) - 1]

    async def gather() -> List[Dict[str, Any]]:
        return [
            body async for body in listen("http://rt", "tok", "S1", connect=connect)
        ]

    bodies = asyncio.run(gather())
    assert opened[0] == {
        "url": "ws://rt/api/v1/agents/ui?channel=cli",
        "subprotocols": ["reactor.ui.v1"],
    }
    return bodies


def test_what_was_said_before_is_passed_over_and_what_comes_is_read() -> None:
    before = _said("u1", "user", "Earlier", "bob", author=ADA)
    now = _said("u2", "user", "Ada joins in", "ada", author=ADA)
    socket = Socket(
        2,
        [
            _op(1, before),
            _op(2, {"author": "Researcher"}),
            {"t": "ping"},
            _op(3, {"author": "Researcher"}),
            _op(4, now),
            _op(5, {"path": "/x"}, op="window"),
        ],
    )
    assert _read([socket]) == [now]
    assert socket.sent[0] == {
        "t": "hello",
        "token": "tok",
        "scope": "S1",
        "since": None,
    }
    # A ping is answered.
    assert {"t": "pong"} in socket.sent


def test_a_reader_too_slow_goes_on_from_its_last_op() -> None:
    first = _said("u2", "user", "One", "ada", author=ADA)
    second = _said("a2", "assistant", "Two", "ada")
    slow = SimpleNamespace(rcvd=SimpleNamespace(code=4429))
    closed = type("ConnectionClosedError", (Exception,), {})()
    closed.rcvd = slow.rcvd
    sockets = [
        Socket(0, [_op(1, first)], closing=closed),
        Socket(1, [_op(2, second)]),
    ]
    assert _read(sockets) == [first, second]
    assert sockets[1].sent[0]["since"] == 1


def test_a_socket_that_refuses_says_why() -> None:
    refused = type("ConnectionClosedError", (Exception,), {})("4403 not yours")
    refused.rcvd = SimpleNamespace(code=4403)
    with pytest.raises(SaidRefused, match="live messages stopped"):
        _read([Socket(0, [], closing=refused)])


def test_join_prints_what_the_others_say_as_they_say_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from agent_runtimes.commands import sessions as command
    from agent_runtimes.sessions import said as said_module

    token = jwt.encode(
        {"sub": "bob", "exp": int(time.time()) + 60}, "s" * 32, algorithm="HS256"
    )
    told = [
        _said("u1", "user", "Mine", "bob", author={**ADA, "uid": "bob"}),
        _said("u2", "user", "Ada joins in", "ada", author=ADA),
        _said("a2", "assistant", "Hello Ada", "ada"),
    ]

    async def listening(base: str, bearer: str, session_uid: str, **_: Any) -> Any:
        assert (base, bearer, session_uid) == ("http://rt", token, "S1")
        for body in told:
            yield body

    monkeypatch.setattr(said_module, "listen", listening)
    command.follow_said("http://rt", token, "S1").join(timeout=5)
    printed = capsys.readouterr().out.splitlines()
    assert printed == ["🦊 ada: Ada joins in", "agent: Hello Ada"]


CODEX = {
    "agent_uid": "01CODEX",
    "name": "team-codex",
    "mention": "@team-codex",
    "emoji": "",
}
LOCAL = {
    "agent_uid": "01LOCAL",
    "name": "team-local",
    "mention": "@team-local",
    "emoji": "",
}


def _agent_said(uid: str, name: str, content: str) -> Dict:
    return _said(
        f"m-{uid}",
        "user",
        content,
        uid,
        author={"kind": "agent", "uid": uid, "name": name, "emoji": ""},
    )


def test_a_post_that_names_agents_hears_each_work_answer_or_be_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`agent sessions join --say "@a @b …"`: an agent at work is said in a
    quiet line, its answer printed, and why another was not run — told to
    the poster alone — printed too; then it ends."""
    import queue

    from agent_runtimes.commands import sessions as command
    from agent_runtimes.sessions.said import MentionsFollowed

    heard: Any = queue.Queue()
    for body in [
        # Still at work on an earlier mention as the socket connected: waited for, not said again.
        {"agent_working": {"uid": "01OTHER", "name": "other"}, "replayed": True},
        _said(
            "u1",
            "user",
            "@team-codex @team-local hi",
            "bob",
            author={**ADA, "uid": "bob"},
        ),
        _said("a1", "assistant", "The session's own answer", "bob"),
        {"agent_working": {"uid": "01CODEX", "name": "team-codex"}, "uid": ""},
        {
            **_said(
                "n1",
                "assistant",
                "@team-local is not attached now: it was not run.",
                "bob",
            ),
            "only_for": "bob",
        },
        {"agent_working": None, "uid": "01CODEX"},
        _agent_said("01CODEX", "team-codex", "Hi from Codex."),
        _said("late", "user", "Never read", "ada", author=ADA),
    ]:
        heard.put(body)
    followed = MentionsFollowed([CODEX, LOCAL], "bob")
    started = time.monotonic()
    command.await_mentions(heard, followed, "A1:S1", quiet_s=30)
    assert time.monotonic() - started < 5, "it ends with the last outcome, no wait"
    said = capsys.readouterr()
    assert said.out.splitlines() == [
        "… team-codex (agent) is working",
        "agent: @team-local is not attached now: it was not run.",
        "team-codex (agent) › Hi from Codex.",
    ]
    assert said.err == ""
    assert followed.settled and heard.qsize() == 1


def test_an_agent_named_that_says_nothing_is_said_so_after_a_bounded_wait(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import queue

    from agent_runtimes.commands import sessions as command
    from agent_runtimes.sessions.said import MentionsFollowed

    heard: Any = queue.Queue()
    heard.put(_agent_said("01CODEX", "team-codex", "Hi from Codex."))
    followed = MentionsFollowed([CODEX, LOCAL], "bob")
    started = time.monotonic()
    command.await_mentions(heard, followed, "A1:S1", quiet_s=0.3)
    assert time.monotonic() - started < 3
    said = capsys.readouterr()
    assert said.out.splitlines() == ["team-codex (agent) › Hi from Codex."]
    assert (
        "No word of @team-local yet" in said.err
        and "agent sessions messages A1:S1" in said.err
    )

    # One at work is waited for past the quiet time, up to the limit.
    heard.put({"agent_working": {"uid": "01LOCAL", "name": "team-local"}, "uid": ""})
    followed = MentionsFollowed([LOCAL], "bob")
    started = time.monotonic()
    command.await_mentions(heard, followed, "A1:S1", quiet_s=0.2, limit_s=1.0)
    assert 1.0 <= time.monotonic() - started < 3
    assert followed.working == {"01LOCAL"}


def test_a_refusal_that_names_no_agent_speaks_of_them_all() -> None:
    from agent_runtimes.sessions.said import MentionsFollowed

    followed = MentionsFollowed([CODEX, LOCAL], "bob")
    line, quiet = followed.heard(
        {
            **_said("n", "assistant", "Mentions are off in this session.", "bob"),
            "only_for": "bob",
        }
    )
    assert (line, quiet) == ("agent: Mentions are off in this session.", False)
    assert followed.settled


def test_a_threads_authors_lead_with_their_emoji() -> None:
    from agent_runtimes.commands.sessions import author_said

    assert author_said(ADA) == "🦊 Ada Lovelace (ada)"
    assert author_said(CAROL) == "Carol Jones (carol)"
    assert author_said(None) == "(author unsaid)"


def test_the_prompt_on_a_session_reads_what_the_others_say(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The `agent` prompt follows its session once its uid is known, one
    reader per session, and prints each line above the prompt."""
    import prompt_toolkit.application as application

    from agent_runtimes.chat.tux import CliTux
    from agent_runtimes.sessions import said as said_module

    told = [
        # Who is there as it connects: said once, at the chat's head.
        {"presence": [{"uid": "ada", "handle": "ada"}], "replayed": True},
        _said("u2", "user", "Ada joins in", "ada", author=ADA),
        _said("a2", "assistant", "Hello Ada", "ada"),
    ]
    heard: List[Any] = []

    async def listening(base: str, bearer: str, session_uid: str, **_: Any) -> Any:
        heard.append((base, bearer, session_uid))
        for body in told:
            yield body

    async def in_terminal(show: Any) -> None:
        show()

    monkeypatch.setattr(said_module, "listen", listening)
    monkeypatch.setattr(application, "run_in_terminal", in_terminal)
    printed: List[str] = []
    tux: Any = SimpleNamespace(
        agent_url="http://rt/api/v1/agents/agents/my-agent/ag-ui/",
        session=SimpleNamespace(session_uid=None, token="tok"),
        console=SimpleNamespace(print=lambda line, **_: printed.append(line)),
        status_console=SimpleNamespace(print=lambda *_, **__: None),
        output="markdown",
        _said_follower=None,
        _said_follower_of="",
    )
    tux.agent_session = tux.session
    tux._follow_said = lambda *args: CliTux._follow_said(tux, *args)
    mentionable: List[str] = []

    async def read_mentionable(session_uid: str, headers: Any) -> str:
        # The agents `@` mentions are read once, beside the socket.
        mentionable.append(session_uid)
        return ""

    tux._read_mentionable = read_mentionable

    async def run() -> None:
        # No session yet: nothing is read.
        CliTux.follow_session_said(tux)
        none_yet: Any = tux._said_follower
        assert none_yet is None
        tux.session.session_uid = "S1"
        CliTux.follow_session_said(tux)
        first = tux._said_follower
        CliTux.follow_session_said(tux)
        assert tux._said_follower is first
        await first

    asyncio.run(run())
    assert heard == [("http://rt", "tok", "S1")]
    assert printed == ["🦊 ada: Ada joins in", "agent: Hello Ada"]
    assert mentionable == ["S1"]


def test_a_name_on_no_list_is_what_an_away_attached_agent_is_named() -> None:
    """`agent sessions join --say "@team-local …"` while team-local is away:
    it is on no list of who may be mentioned, so it is no agent the post
    waits an answer of; it is a name whose refusal is listened for."""
    from agent_runtimes.commands import sessions as command

    assert command.unlisted_names("@team-codex and @Team-Local, hi", [CODEX]) == [
        "team-local"
    ]
    assert command.unlisted_names("@team-codex hi", [CODEX, LOCAL]) == []
    assert command.unlisted_names("no name here", [CODEX]) == []


def test_a_post_naming_an_away_attached_agent_prints_why_it_was_not_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The runtime tells the poster alone, at once, that an attached agent
    that is away was not run: `join --say` prints that sentence, nothing
    else of what the socket yields, and waits no longer than its quiet."""
    import queue

    from agent_runtimes.commands import sessions as command

    heard: Any = queue.Queue()
    for body in [
        _said("u1", "user", "@team-local hi", "bob", author={**ADA, "uid": "bob"}),
        {
            **_said(
                "n1",
                "assistant",
                "@team-local is not attached now: it was not run.",
                "bob",
            ),
            "only_for": "bob",
        },
        _said("o1", "user", "Another person's words", "ada", author=ADA),
    ]:
        heard.put(body)
    started = time.monotonic()
    command.told_refusals(heard, "bob", quiet_s=0.3)
    assert time.monotonic() - started < 3
    assert capsys.readouterr().out.splitlines() == [
        "agent: @team-local is not attached now: it was not run."
    ]


def test_a_post_naming_nobody_known_waits_its_quiet_and_says_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A plain `@word` is refused by nobody: the wait ends by itself."""
    import queue

    from agent_runtimes.commands import sessions as command

    started = time.monotonic()
    command.told_refusals(queue.Queue(), "bob", quiet_s=0.2)
    assert 0.2 <= time.monotonic() - started < 2
    assert capsys.readouterr().out == ""
