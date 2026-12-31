# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What the members of a session's agent team post in it, read as it is posted.

ai-agents tells each post to whoever reads the session, on its WebSocket
(channel ``session:<address>``, event ``team_post``). A terminal on the
session subscribes once and prints each post as any agent's message; the
answer its runtime tells too is said once. Nothing is polled.

Launch the tests:

```
$ pytest agent_runtimes/tests/test_session_posts.py -v
```
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Dict, List

import pytest
from agent_teams.mentions.contract import agent_author

from agent_runtimes.sessions import said as said_module
from agent_runtimes.sessions.said import (
    POST_EVENT,
    listen,
    listen_posts,
    posts_of,
    said_line,
    said_of_post,
)
from agent_runtimes.tests.test_sessions_said_live import Socket, _op

AGENT = "01JAGENT0000000000000000AA"
SESSION = "01JSESSION0000000000000000"
ADDRESS = f"{AGENT}:{SESSION}"
CHANNEL = f"session:{ADDRESS}"
RESEARCHER = agent_author(
    "01JAGENT0000000000000000BB",
    "Researcher",
    "🔬",
    "01JSESSION0000000000000001",
    {"kind": "user", "handle": "ada"},
)


def _post(text: str, **marks: Any) -> Dict[str, Any]:
    return {
        "session": ADDRESS,
        "author": dict(RESEARCHER),
        "text": text,
        "message_id": "m-2",
        "reply_to": "m-1",
        "late": False,
        "progress": False,
        **marks,
    }


def _told(data: Any, event: str = POST_EVENT, channel: str = CHANNEL) -> str:
    return json.dumps({"channel": channel, "event": event, "data": data})


class Line:
    """ai-agents' WebSocket: what it was sent, and what it says."""

    def __init__(self, says: List[str]) -> None:
        self.says = list(says)
        self.sent: List[Dict[str, Any]] = []
        self.opened: List[tuple[str, str]] = []

    def open(self, url: str, token: str) -> "Line":
        self.opened.append((url, token))
        return self

    async def __aenter__(self) -> "Line":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def recv(self) -> str:
        if not self.says:
            await asyncio.sleep(3600)
        return self.says.pop(0)


def test_a_post_is_said_as_any_agents_message() -> None:
    body = said_of_post(_post("Found it\nin the logs", progress=True))
    assert body is not None
    assert body["post"] == {
        "message_id": "m-2",
        "reply_to": "m-1",
        "late": False,
        "progress": True,
    }
    assert said_line(body, "ada") == "🔬 Researcher (agent) › Found it\n    in the logs"
    # What is no agent's post, or says nothing, is none.
    assert said_of_post(_post("  ")) is None
    assert said_of_post({**_post("x"), "author": {"kind": "user", "uid": "u"}}) is None
    assert said_of_post("x") is None


def test_one_subscription_and_each_post_as_it_comes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    line = Line(
        [
            "not json",
            _told(_post("another's"), channel="session:OTHER"),
            _told({"id": 1}, event="tool_approval_requested"),
            _told(_post("Found it")),
            _told(_post("Half way", progress=True)),
        ]
    )

    async def gather() -> List[Dict[str, Any]]:
        heard: List[Dict[str, Any]] = []
        async for body in listen_posts(
            "https://ai.test/api/ai-agents/v1", "tok", ADDRESS.lower(), opener=line.open
        ):
            heard.append(body)
            if len(heard) == 2:
                break
        return heard

    heard = asyncio.run(gather())
    assert [body["said"]["content"] for body in heard] == ["Found it", "Half way"]
    assert line.opened == [("wss://ai.test/api/ai-agents/v1/ws", "tok")]
    assert line.sent == [{"subscribe": {"channels": [CHANNEL]}}]


def test_a_channel_not_heard_is_asked_again_then_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(said_module, "POST_AGAIN_SECONDS", (0.0, 0.0))
    refused = json.dumps(
        {
            "type": "subscribe_refused",
            "channel": CHANNEL,
            "error": "Who reads this session changed: subscribe again.",
            "status": 403,
        }
    )
    line = Line([refused, _told(_post("Back")), refused, refused, refused])

    async def gather() -> List[str]:
        return [
            body["said"]["content"]
            async for body in listen_posts(
                "https://ai.test", "tok", ADDRESS, opener=line.open
            )
        ]

    # Asked again after the first refusal and heard; refused for good, it ends.
    assert asyncio.run(gather()) == ["Back"]
    assert line.sent == [{"subscribe": {"channels": [CHANNEL]}}] * 4
    assert len(line.opened) == 1


def test_an_answer_told_by_both_ways_is_said_once() -> None:
    answer = {
        "said": {
            "id": "m9",
            "role": "assistant",
            "content": "Found  it",
            "author": RESEARCHER,
        },
        "by": "ada",
    }

    class Later(Socket):
        """The runtime tells the answer after ai-agents told the post."""

        async def __anext__(self) -> str:
            await asyncio.sleep(0.01)
            return await super().__anext__()

    socket = Later(0, [_op(1, answer), _op(2, answer)])

    async def posts() -> AsyncIterator[Dict[str, Any]]:
        for data in (_post("Half way", progress=True), _post("Found it")):
            body = said_of_post(data)
            assert body is not None
            yield body

    async def gather() -> List[Dict[str, Any]]:
        return [
            body
            async for body in listen(
                "http://rt",
                "tok",
                SESSION,
                connect=lambda *a, **k: socket,
                posts=posts(),
            )
        ]

    heard = asyncio.run(gather())
    # The progress post, the answer once by its first way, then the agent's
    # same words again by the socket: a second message of its own.
    assert [body["said"]["content"] for body in heard] == [
        "Half way",
        "Found it",
        "Found  it",
    ]


def test_only_a_session_of_the_platforms_has_posts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "https://ai.test")
    assert posts_of("http://127.0.0.1:8765", "tok", AGENT, SESSION) is None
    assert posts_of("https://rt.test", "tok", "", SESSION) is None
    assert posts_of("https://rt.test", "", AGENT, SESSION) is None
    followed = posts_of("https://rt.test", "tok", AGENT, SESSION)
    assert followed is not None
    asyncio.run(followed.aclose())  # type: ignore[attr-defined]
