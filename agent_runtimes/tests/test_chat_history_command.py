# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""/history: every message of the prompt's session, in order — who said
each, tool calls one line each, the last ones unless all are asked, one
whole by its number, credentials withheld — read from the session's
conversation on its runtime.
"""

from __future__ import annotations

from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.chat.commands import _BUILTIN_GROUPS, history
from agent_runtimes.chat.commands.history import (
    LAST,
    entry_line,
    entry_whole,
    listed,
    tool_summary,
    who_of,
)
from agent_runtimes.chat.commands.sessions_shared import NOT_A_SESSION
from agent_runtimes.commands.sessions import said_turns
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    remote,
    runtime,
)
from agent_runtimes.tests.test_chat_session_commands import (  # noqa: F401 - fixtures
    _prompt,
    _run,
    _say,
    marketer,
    wired,
)

ADA = {"kind": "person", "uid": "ada", "name": "Ada Lovelace", "handle": "ada"}
#: A key as a provider issues one: withheld wherever it is printed.
KEY = "sk-ant-api03-" + "a1B2c3D4" * 6

#: A conversation as a session's export keeps it: a question, a tool call
#: and what it answered, the answer, then a call that failed.
EXPORTED: List[Dict[str, Any]] = [
    {
        "kind": "request",
        "metadata": {"author": ADA},
        "parts": [{"part_kind": "user-prompt", "content": "Which companies?"}],
    },
    {
        "kind": "response",
        "parts": [
            {"part_kind": "text", "content": "Let me look."},
            {
                "part_kind": "tool-call",
                "tool_name": "odoo_search",
                "tool_call_id": "c1",
                "args": '{"model": "res.company", "limit": 5}',
            },
        ],
    },
    {
        "kind": "request",
        "parts": [
            {
                "part_kind": "tool-return",
                "tool_name": "odoo_search",
                "tool_call_id": "c1",
                "outcome": "success",
                "content": [{"id": 1, "name": "Acme"}, {"id": 2, "name": "Bayart"}],
            }
        ],
    },
    {
        "kind": "response",
        "parts": [{"part_kind": "text", "content": "Two: Acme\nand Bayart."}],
    },
    {
        "kind": "request",
        "parts": [{"part_kind": "user-prompt", "content": "Use " + KEY}],
    },
    {
        "kind": "response",
        "parts": [
            {
                "part_kind": "tool-call",
                "tool_name": "fetch",
                "tool_call_id": "c2",
                "args": {"url": "https://example.org", "key": KEY},
            },
            {
                "part_kind": "tool-call",
                "tool_name": "wait",
                "tool_call_id": "c3",
                "args": {},
            },
        ],
    },
    {
        "kind": "request",
        "parts": [
            {
                "part_kind": "retry-prompt",
                "tool_name": "fetch",
                "tool_call_id": "c2",
                "content": "Refused: " + KEY,
            }
        ],
    },
]


def test_it_is_one_of_the_sessions_commands() -> None:
    assert "history" in dict(_BUILTIN_GROUPS)["Sessions"]
    assert history.NAME == "history" and history.GROUP == "Sessions"
    assert "/history all" in history.DESCRIPTION


def test_an_export_says_its_tool_calls_where_they_were_made() -> None:
    entries = said_turns(EXPORTED, tools=True)
    assert [entry["role"] for entry in entries] == [
        "user",
        "assistant",
        "tool",
        "assistant",
        "user",
        "tool",
        "tool",
    ]
    searched, fetched, waited = entries[2], entries[5], entries[6]
    assert (searched["name"], searched["failed"]) == ("odoo_search", False)
    assert searched["result"][1]["name"] == "Bayart"
    assert (fetched["name"], fetched["failed"]) == ("fetch", True)
    # Called, not answered yet.
    assert (waited["name"], waited["result"]) == ("wait", None)
    # Without them: the words only, as before.
    assert [entry["role"] for entry in said_turns(EXPORTED)] == [
        "user",
        "assistant",
        "assistant",
        "user",
    ]


def test_each_entry_is_a_line_who_said_it_first() -> None:
    entries = said_turns(EXPORTED, tools=True)
    assert who_of(entries[0]) == "@ada"
    assert entry_line(1, entries[0]) == "  1  @ada: Which companies?"
    assert entry_line(2, entries[1], digits=2) == "   2  agent: Let me look."
    # A message of several lines is one line in the list.
    assert entry_line(4, entries[3]) == "  4  agent: Two: Acme and Bayart."
    # A message with no author says somebody wrote it.
    assert entry_line(5, entries[4]).startswith("  5  someone: Use ")
    long = {"role": "assistant", "author": None, "text": "word " * 200}
    line = entry_line(1, long)
    assert line.endswith("…") and len(line) < 220


def test_a_tool_call_is_one_line_its_name_and_a_short_summary() -> None:
    entries = said_turns(EXPORTED, tools=True)
    assert tool_summary(entries[2]) == (
        "odoo_search(model=res.company, limit=5) → "
        '[{"id": 1, "name": "Acme"}, {"id": 2, "name": "Bayart"}]'
    )
    assert entry_line(3, entries[2]).startswith("  3  ⚙ odoo_search(")
    assert tool_summary(entries[6]) == "wait()"
    big = {
        "role": "tool",
        "name": "read",
        "args": {"path": "p" * 500},
        "result": "r" * 5000,
        "failed": False,
    }
    assert len(tool_summary(big)) < 200 and tool_summary(big).endswith("…")


def test_credentials_are_withheld_in_the_list_and_in_one_whole() -> None:
    entries = said_turns(EXPORTED, tools=True)
    printed = "\n".join(
        [
            *listed(entries, every=True)[1],
            *entry_whole(5, entries[4]),
            *entry_whole(6, entries[5]),
        ]
    )
    assert KEY not in printed
    assert "✗ Refused:" in entry_line(6, entries[5])


def test_one_entry_is_said_whole() -> None:
    entries = said_turns(EXPORTED, tools=True)
    assert entry_whole(4, entries[3]) == [
        "  4  agent:",
        "      Two: Acme",
        "      and Bayart.",
    ]
    whole = entry_whole(3, entries[2])
    assert whole[:2] == ["  3  ⚙ odoo_search", "      given:"]
    assert '          "model": "res.company",' in whole
    assert "      answered:" in whole
    assert entry_whole(7, entries[6])[-1] == "      It has not answered."
    assert "      failed with:" in entry_whole(6, entries[5])


def test_the_last_ones_are_listed_unless_all_are_asked() -> None:
    entries = [
        {"role": "user", "author": ADA, "text": f"message {index}"}
        for index in range(1, LAST + 6)
    ]
    heading, lines = listed(entries)
    assert heading.startswith(f"The last {LAST} of {LAST + 5} entries")
    assert "/history all" in heading
    assert len(lines) == LAST
    # Numbered from the session's first message, whatever is listed.
    assert lines[0] == "   6  @ada: message 6"
    assert lines[-1] == f"  {LAST + 5}  @ada: message {LAST + 5}"
    heading, lines = listed(entries, every=True)
    assert len(lines) == LAST + 5 and "/history all" not in heading
    assert listed(entries[:1])[0].startswith("1 entry:")


def test_a_conversation_that_is_no_session_yet_says_so(wired: TestClient) -> None:  # noqa: F811
    assert _run(history, _prompt()) == [NOT_A_SESSION]


def test_history_reads_the_sessions_conversation_on_its_runtime(
    wired: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tux = _prompt()
    _say(wired, tux, "I sell tea.")
    _say(wired, tux, "To whom?")
    said = _run(history, tux)
    listing = [line for line in said if line.strip()]
    assert listing[0].startswith("● 4 entries")
    assert listing[1].endswith(": I sell tea.")
    assert listing[2].startswith("  2  agent: ")
    assert listing[3].endswith(": To whom?")
    # One whole, by its number; a number it has not is said.
    whole = [line for line in _run(history, tux, "3") if line.strip()]
    assert whole[0].startswith("  3  ") and whole[1] == "      To whom?"
    assert _run(history, tux, "9") == ["There is no entry 9 in this session: it has 4."]
    assert _run(history, tux, "everything") == ["  /history [all | <n>]"]
    assert [line for line in _run(history, tux, "all") if line.strip()] == listing

    # Its export is read once while its messages have not grown.
    from agent_runtimes.chat.commands import history as command
    from agent_runtimes.chat.commands import sessions_shared

    asked: List[str] = []
    real = sessions_shared.ask

    def counting(tux: Any, method: str, path: str, **kwargs: Any) -> Any:
        asked.append(path.rpartition("/")[2])
        return real(tux, method, path, **kwargs)

    monkeypatch.setattr(command, "ask", counting)
    _run(history, tux)
    assert asked == ["messages"]
    _say(wired, tux, "And coffee?")
    asked.clear()
    assert [line for line in _run(history, tux) if line.strip()][0].startswith(
        "● 6 entries"
    )
    assert asked == ["messages", "conversation"]


def test_an_export_refused_lists_the_messages_and_says_why(
    wired: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.chat.commands import history as command
    from agent_runtimes.chat.commands import sessions_shared

    tux = _prompt()
    _say(wired, tux, "I sell tea.")
    real = sessions_shared.ask

    def refusing(tux: Any, method: str, path: str, **kwargs: Any) -> Any:
        if path.endswith("/conversation"):
            raise RuntimeError("20 exports an hour: the next one at 10:00.")
        return real(tux, method, path, **kwargs)

    monkeypatch.setattr(command, "ask", refusing)
    said = [line for line in _run(history, tux) if line.strip()]
    assert said[0].startswith("● 2 entries")
    assert said[1].endswith(": I sell tea.")
    assert said[-1] == (
        "  Its tool calls are not listed: 20 exports an hour: the next one at 10:00."
    )
