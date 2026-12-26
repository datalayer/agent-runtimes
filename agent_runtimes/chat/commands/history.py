# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /history — every message of this session, in order.

``/history`` lists the last `LAST` entries of the session this conversation
is, numbered from its first: each message with who said it — a person by
their emoji and handle, else their name (`sessions.said.lead_of`), the
agent — cut to a line, and each tool call as one line, its name with a
short summary of what it was given and what it answered. ``/history all``
lists every one; ``/history <n>`` says entry ``n`` whole.

The messages are read from where the session's conversation is kept, on
its runtime, on this machine or on Datalayer: its export (``GET
…/sessions/<uid>/conversation``, as ``/sessions export`` and ``agent
sessions export`` read it), which says the tool calls, read again only when
the session's messages (``GET …/sessions/<uid>/messages``, what ``/resume``
loads) have grown. When the export is refused — a runtime counts them, 20
an hour — the messages alone are listed and the refusal said. Credentials
are withheld in everything printed (`guardrails.credentials.redact`).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

from reactor.slash import CommandArgSpec

from .sessions_shared import NOT_A_SESSION, ask, current_uid, session_of

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "history"
ALIASES: list[str] = []
DESCRIPTION = (
    "This session's messages in order, who said each, tool calls one line each: "
    "the last 20; `/history all` lists every one, `/history <n>` says one whole"
)
SHORTCUT = None
GROUP = "Sessions"
ARGS = (
    CommandArgSpec(
        name="what",
        description="all for every entry, or an entry's number to read it whole",
    ),
)

#: How many entries `/history` lists: the last ones.
LAST = 20
#: A message is cut to this many characters in the list.
WIDTH = 200
#: What a tool call was given, and what it answered, are cut to these.
ARGS_WIDTH = 80
RESULT_WIDTH = 80
#: One value of what a tool call was given is cut to this.
VALUE_WIDTH = 30
#: Where the last listing is kept on the session (`AgentSession.extras`).
KEPT = "history"


def _withheld(text: str) -> str:
    """A text with its credentials withheld."""
    from agent_runtimes.guardrails.credentials import redact

    return redact(text)


def _cut(text: str, width: int) -> str:
    """A text on one line, cut at ``width`` characters with an ellipsis."""
    line = " ".join(str(text).split())
    return line if len(line) <= width else line[: width - 1].rstrip() + "…"


def _text_of(value: Any) -> str:
    """A tool's value in words: a text as it is, anything else as JSON."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


def _args_of(entry: Dict[str, Any]) -> Any:
    """What a tool call was given: a mapping when it reads as one."""
    given = entry.get("args")
    if isinstance(given, str):
        try:
            return json.loads(given)
        except ValueError:
            return given
    return given


def who_of(entry: Dict[str, Any]) -> str:
    """Who said an entry: the person as `sessions.said.lead_of` leads their
    messages, the agent, or the tool called.
    """
    if entry["role"] == "user":
        from agent_runtimes.sessions.said import lead_of

        return lead_of(entry.get("author"))
    if entry["role"] == "tool":
        return str(entry.get("name") or "tool")
    return "agent"


def tool_summary(entry: Dict[str, Any]) -> str:
    """A tool call in one line: ``name(key=value, …) → what it answered``,
    each side cut, ``✗`` for one that failed and nothing after the call for
    one that has not answered.
    """
    given = _args_of(entry)
    if isinstance(given, dict):
        said = ", ".join(
            f"{key}={_cut(_text_of(value), VALUE_WIDTH)}"
            for key, value in given.items()
        )
    else:
        said = _text_of(given)
    line = f"{who_of(entry)}({_cut(_withheld(said), ARGS_WIDTH)})"
    if entry.get("result") is None:
        return line
    mark = "✗" if entry.get("failed") else "→"
    answered = _cut(_withheld(_text_of(entry["result"])), RESULT_WIDTH)
    return f"{line} {mark} {answered}"


def entry_line(number: int, entry: Dict[str, Any], digits: int = 1) -> str:
    """An entry in the list: its number, who, and its words cut to a line; a
    tool call as `tool_summary` says it.
    """
    lead = f"  {number:>{digits}}  "
    if entry["role"] == "tool":
        return f"{lead}⚙ {tool_summary(entry)}"
    return f"{lead}{who_of(entry)}: {_cut(_withheld(str(entry['text'])), WIDTH)}"


def entry_whole(number: int, entry: Dict[str, Any]) -> List[str]:
    """An entry whole: a message's every line under who said it; a tool
    call's name, what it was given and what it answered.
    """
    if entry["role"] != "tool":
        return [
            f"  {number}  {who_of(entry)}:",
            *(f"      {line}" for line in _withheld(str(entry["text"])).splitlines()),
        ]
    given = _args_of(entry)
    said = (
        json.dumps(given, ensure_ascii=False, indent=2, default=str)
        if isinstance(given, (dict, list))
        else _text_of(given)
    )
    lines = [f"  {number}  ⚙ {who_of(entry)}", "      given:"]
    lines += [f"        {line}" for line in _withheld(said).splitlines() or ["nothing"]]
    if entry.get("result") is None:
        return [*lines, "      It has not answered."]
    lines.append("      failed with:" if entry.get("failed") else "      answered:")
    answered = _withheld(_text_of(entry["result"]))
    return [*lines, *(f"        {line}" for line in answered.splitlines() or [""])]


def listed(
    entries: Sequence[Dict[str, Any]], *, every: bool = False
) -> Tuple[str, List[str]]:
    """The list `/history` prints: its heading — how many are listed of how
    many — and a line per entry, the last `LAST` unless ``every``.
    """
    total = len(entries)
    first = 0 if every or total <= LAST else total - LAST
    digits = len(str(total))
    lines = [
        entry_line(index + 1, entry, digits)
        for index, entry in enumerate(entries)
        if index >= first
    ]
    if first:
        heading = (
            f"The last {LAST} of {total} entries: `/history all` lists every one, "
            "`/history <n>` says one whole."
        )
    else:
        heading = (
            f"{total} entr{'y' if total == 1 else 'ies'}: "
            "`/history <n>` says one whole."
        )
    return heading, lines


def read_entries(tux: "CliTux", uid: str) -> Tuple[List[Dict[str, Any]], str]:
    """The session's entries (`commands.sessions.said_turns`, its tool calls
    with them), and why its tool calls are left out, ``""`` when they are
    not.

    Its messages are read each time (as ``/resume`` reads them); its export,
    which says the tool calls and which a runtime counts, only when they
    have grown since the last listing.

    Raises
    ------
    RuntimeError
        The runtime's refusal to say the session's messages, in its sentence.
    """
    from agent_runtimes.commands.sessions import said_turns

    thread = ask(tux, "GET", f"/{uid}/messages").json()
    messages = list(thread.get("messages") or [])
    session = session_of(tux)
    extras = getattr(session, "extras", None)
    kept = extras.get(KEPT) if isinstance(extras, dict) else None
    key = (uid, len(messages))
    if isinstance(kept, dict) and kept.get("key") == key:
        return list(kept["entries"]), str(kept["left_out"])
    left_out = ""
    try:
        exported = ask(tux, "GET", f"/{uid}/conversation").json()
        entries = said_turns(list(exported.get("messages") or []), tools=True)
    except (RuntimeError, OSError, ValueError) as refused:
        entries = said_turns(messages)
        left_out = str(refused)
    if isinstance(extras, dict) and not left_out:
        extras[KEPT] = {"key": key, "entries": entries, "left_out": left_out}
    return entries, left_out


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """List the session's entries, or say one whole."""
    from ..tux import STYLE_ERROR, STYLE_MUTED, STYLE_PRIMARY, STYLE_WARNING

    def say(text: str, style: Any = None) -> None:
        tux.console.print(text, style=style, markup=False, highlight=False)

    asked = (argv or "").strip().split()
    what = asked[0].lower() if asked else ""
    if len(asked) > 1 or (what and what != "all" and not what.isdigit()):
        say("  /history [all | <n>]")
        return None
    uid = current_uid(tux)
    if not uid:
        say(NOT_A_SESSION)
        return None
    try:
        entries, left_out = read_entries(tux, uid)
    except (RuntimeError, OSError, ValueError) as refused:
        say(str(refused), STYLE_ERROR)
        return None
    if not entries:
        say("No message yet in this session.", STYLE_MUTED)
        return None
    if what.isdigit():
        number = int(what)
        if not 1 <= number <= len(entries):
            say(
                f"There is no entry {number} in this session: it has {len(entries)}.",
                STYLE_WARNING,
            )
            return None
        tux.console.print()
        for line in entry_whole(number, entries[number - 1]):
            say(line)
        tux.console.print()
        return None
    heading, lines = listed(entries, every=what == "all")
    tux.console.print()
    say(f"● {heading}", STYLE_PRIMARY)
    for line, entry in zip(lines, entries[len(entries) - len(lines) :]):
        say(line, STYLE_MUTED if entry["role"] == "tool" else None)
    if left_out:
        say(f"  Its tool calls are not listed: {left_out}", STYLE_WARNING)
    tux.console.print()
    return None
