# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Another agent's message in a session, read in a terminal.

An agent mentioned in a session posts its answer there under an agent
author: the terminal prints it as ``🔬 Researcher (agent) › …``, says it at
work meanwhile, lists it among who is in the session, and the machine
outputs carry its author unchanged.
"""

from __future__ import annotations

import asyncio
import io
import json
from typing import Any, Dict, List, cast

import yaml
from agent_teams.mentions.contract import Mentionable, agent_author
from rich.console import Console

from agent_runtimes.chat.output import dump_turn
from agent_runtimes.chat.welcome import SessionRoster
from agent_runtimes.commands.sessions import said_turns, turn_lines
from agent_runtimes.sessions.said import (
    TASK_KEY,
    lead_of,
    listen,
    said_line,
    said_record,
    working_line,
)
from agent_runtimes.tests.test_sessions_said_live import ADA, Socket, _op

AGENT_UID = "01JAGENT0000000000000000AA"
OTHER_SESSION = "01JSESSION0000000000000000"

RESEARCHER = agent_author(
    AGENT_UID,
    "Researcher",
    "🔬",
    OTHER_SESSION,
    {"kind": "user", "handle": "ada"},
)


def _agent_said(text: str, role: str = "assistant") -> Dict[str, Any]:
    """Agent said."""
    return {
        "said": {"id": "m9", "role": role, "content": text, "author": RESEARCHER},
        "by": "ada",
    }


def test_an_agents_message_is_led_by_its_emoji_and_name() -> None:
    """An agents message is led by its emoji and name."""
    assert (
        said_line(_agent_said("Found it\nthree papers"), "bob")
        == "🔬 Researcher (agent) › Found it\n    three papers"
    )
    # Whatever role it was posted under.
    assert (
        said_line(_agent_said("Done", role="user"), "bob")
        == "🔬 Researcher (agent) › Done"
    )
    assert lead_of(RESEARCHER) == "🔬 Researcher (agent)"
    bare = {
        "said": {
            "role": "assistant",
            "content": "Hi",
            "author": {**RESEARCHER, "emoji": ""},
        },
        "by": "ada",
    }
    assert said_line(bare, "bob") == "Researcher (agent) › Hi"


def test_a_persons_message_and_the_sessions_agent_are_said_as_before() -> None:
    """A persons message and the sessions agent are said as before."""
    person = {"said": {"role": "user", "content": "Hi", "author": ADA}, "by": "ada"}
    assert said_line(person, "bob") == "🦊 ada: Hi"
    own = {"said": {"role": "assistant", "content": "Hello"}, "by": "ada"}
    assert said_line(own, "bob") == "agent: Hello"


def test_a_refusal_told_to_the_reader_alone_is_said_though_by_them() -> None:
    """A refusal told to the reader alone is said, though it is ``by`` them."""
    from agent_teams.mentions.relay import ONLY_FOR

    from agent_runtimes.sessions.said import said_record

    refused = {
        "said": {"role": "assistant", "content": "@reviewer is not yours."},
        "by": "bob",
        ONLY_FOR: "person:bob",
    }
    assert said_line(refused, "bob") == "agent: @reviewer is not yours."
    assert said_record(refused)[ONLY_FOR] == "person:bob"
    # Their own turn, told to everybody, is still theirs to have from their run.
    assert said_line({**refused, ONLY_FOR: ""}, "bob") is None


def test_the_working_line_says_the_agent_at_work_and_nothing_once_done() -> None:
    """The working line says the agent at work and nothing once done."""
    working = {
        "agent_working": {
            "uid": AGENT_UID,
            "name": "Researcher",
            "emoji": "🔬",
            "session": OTHER_SESSION,
            "since": "2026-01-01T00:00:00Z",
        }
    }
    assert working_line(working) == "… 🔬 Researcher (agent) is working"
    assert working_line({"agent_working": None, "uid": AGENT_UID}) is None


def test_listen_yields_working_ops_replayed_or_not() -> None:
    """Listen yields working ops replayed or not."""
    started = {"agent_working": {"uid": AGENT_UID, "name": "Researcher", "emoji": "🔬"}}
    done = {"agent_working": None, "uid": AGENT_UID}
    said = _agent_said("Found it")
    socket = Socket(1, [_op(1, started), _op(2, done), _op(3, said)])

    async def gather() -> List[Dict[str, Any]]:
        """Gather."""
        return [
            body
            async for body in listen(
                "http://rt", "tok", "S1", connect=lambda *a, **k: socket
            )
        ]

    assert asyncio.run(gather()) == [
        {**started, "uid": "", "replayed": True},
        {**done, "replayed": False},
        said,
    ]


def test_the_machine_outputs_carry_the_author_unchanged() -> None:
    """The machine outputs carry the author unchanged."""
    record = said_record(_agent_said("Found it"))
    assert record["said"]["author"] == RESEARCHER
    assert json.loads(dump_turn(record, "json"))["said"]["author"] == RESEARCHER
    assert yaml.safe_load(dump_turn(record, "yaml"))["said"]["author"] == RESEARCHER


def test_a_joined_sessions_thread_prints_the_agents_message() -> None:
    """A joined sessions thread prints the agents message."""
    messages = [
        {"role": "user", "content": "@researcher look", "author": ADA},
        {"role": "assistant", "content": "On it", "author": RESEARCHER},
        {"role": "assistant", "content": "Mine", "author": ADA},
    ]
    turns = said_turns(messages)
    # The agent's author kept; a person's author on the session's own answer is not.
    assert turns[1]["author"] == RESEARCHER
    assert turns[2]["author"] is None
    assert turn_lines(turns) == [
        "🦊 Ada Lovelace (ada): @researcher look",
        "🔬 Researcher (agent) › On it",
        "agent: Mine",
    ]


def _render(roster: SessionRoster, plain: bool) -> str:
    """Render."""
    out = io.StringIO()
    console = Console(
        file=out,
        width=200,
        color_system=None if plain else "truecolor",
        force_terminal=not plain,
    )
    roster.say(console, plain=plain)
    return out.getvalue()


def test_the_head_lists_people_and_agents_present_ones_bright() -> None:
    """The head lists people and agents present ones bright."""
    roster = SessionRoster("bob")
    roster.heard(
        {
            "presence": [
                {"uid": "bob", "handle": "bob", "emoji": "🐻", "channels": ["cli"]},
                {"uid": "ada", "handle": "ada", "emoji": "🦊", "channels": ["web"]},
            ]
        }
    )
    roster.saw({"kind": "person", "uid": "carol", "handle": "carol", "emoji": ""})
    roster.heard(_agent_said("Found it"))
    roster.heard(
        {"agent_working": {"uid": "01JWRITER", "name": "Writer", "emoji": "✍️"}}
    )
    # Only what the roster reads of a mentionable agent.
    roster.mentionable = [
        cast(
            Mentionable,
            {"agent_uid": AGENT_UID, "name": "Researcher", "mention": "researcher"},
        )
    ]
    said = [(m["said"], m["present"], m["you"], m["working"]) for m in roster.members()]
    assert said == [
        ("🐻 @bob", True, True, False),
        ("🦊 @ada", True, False, False),
        ("@carol", False, False, False),
        ("✍️ Writer (agent)", True, False, True),
        ("🔬 Researcher (agent)", False, False, False),
    ]
    plain = _render(roster, plain=True)
    assert "In this session  ● 🐻 @bob (you) · ● 🦊 @ada · ○ @carol" in plain
    assert "● ✍️ Writer (agent) working · ○ 🔬 Researcher (agent)" in plain
    assert "@ to mention  @researcher" in plain
    assert "\x1b[" not in plain
    assert "\x1b[" in _render(roster, plain=False)
    roster.heard({"agent_working": None, "uid": "01JWRITER"})
    assert roster.working == {}


def test_an_empty_session_says_nobody_else() -> None:
    """An empty session says nobody else."""
    assert "nobody else yet" in _render(SessionRoster("bob"), plain=True)


def _task(
    task_id: str, status: str, waits_for: str = "", to: str = AGENT_UID, **more: Any
) -> Dict[str, Any]:
    """A message's task, as the session's socket tells it."""
    return {
        TASK_KEY: {
            "task_id": task_id,
            "server": "datalayer-teams",
            "status": status,
            "message": f"waits for {waits_for}" if waits_for else "",
            "waits_for": waits_for,
            **({"to": to} if to else {}),
            **more,
        }
    }


def test_listen_yields_a_task_s_changes_replayed_or_not() -> None:
    """Listen yields a task's changes, replayed or not: the op the runtime tells."""
    from agent_runtimes.mcp.displays import TASK_OP

    assert TASK_KEY == TASK_OP
    waits = _task("T1", "input_required", "Ann")
    goes_on = _task("T1", "working")
    socket = Socket(1, [_op(1, waits), _op(2, goes_on)])

    async def gather() -> List[Dict[str, Any]]:
        """Gather."""
        return [
            body
            async for body in listen(
                "http://rt", "tok", "S1", connect=lambda *a, **k: socket
            )
        ]

    assert asyncio.run(gather()) == [
        {**waits, "replayed": True},
        {**goes_on, "replayed": False},
    ]


def test_the_roster_keeps_the_messages_that_wait_and_says_each_in_a_line() -> None:
    """The roster keeps the messages that wait, and says each in a line."""
    now = 1_900_000_000.0
    roster = SessionRoster("bob")
    roster.mentionable = [
        cast(
            Mentionable,
            {"agent_uid": AGENT_UID, "name": "Researcher", "mention": "researcher"},
        )
    ]
    assert roster.waiting_lines(now) == []
    since = "2030-03-17T17:34:40+00:00"  # twelve minutes before ``now``
    roster.heard(_task("T1", "working"))
    roster.heard(
        {**_task("T1", "input_required", "Ann", since=since), "replayed": True}
    )
    # Told again, it is the same message: its latest word is kept.
    roster.heard(_task("T1", "input_required", "Ann", since=since))
    # A member nobody may mention here is named as the session told it, else by its uid.
    roster.heard(
        {"agent_working": {"uid": "01JWRITER", "name": "Writer", "emoji": "✍️"}}
    )
    roster.heard(_task("T2", "input_required", "", to="01jwriter"))
    roster.heard(_task("T3", "input_required", "Bob", to="01JNOBODY"))
    # A task that is no message to an agent is not one of them.
    roster.heard(_task("T4", "input_required", "Ann", to=""))
    assert roster.waiting_lines(now) == [
        "@researcher waits for Ann to answer an approval (input_required): "
        "its time to answer does not run meanwhile. For 12m.",
        "✍️ Writer (agent) waits for a person to answer an approval (input_required): "
        "its time to answer does not run meanwhile.",
        "01JNOBODY waits for Bob to answer an approval (input_required): "
        "its time to answer does not run meanwhile.",
    ]
    # One that goes on, and one that ended, leave.
    roster.heard(_task("T1", "working"))
    roster.heard(_task("T2", "completed"))
    roster.heard(_task("T3", "cancelled"))
    assert roster.waiting == {}
