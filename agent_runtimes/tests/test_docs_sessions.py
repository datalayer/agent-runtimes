# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The sessions documentation holds to the code.

Each verb `agent sessions --help` offers has its row on the CLI page, the
REPL's commands and `agent plugins` are named, the Python page shows the
capability on an Agent, the harness capabilities page says each catalogue
harness's table as the catalogue does, the pages name nothing private, and
the sidebar lists them.
"""

from __future__ import annotations

import re
from pathlib import Path

from typer.testing import CliRunner

from agent_runtimes.commands.sessions import app as sessions_app
from agent_runtimes.specs.harnesses import HARNESS_CATALOGUE

DOCS = Path(__file__).resolve().parents[2] / "docs"
PAGES = DOCS / "docs" / "sessions"


def _text(name: str) -> str:
    return (PAGES / name).read_text(encoding="utf-8")


def test_every_cli_verb_has_its_row_on_the_page() -> None:
    result = CliRunner().invoke(sessions_app, ["--help"])
    assert result.exit_code == 0, result.output
    verbs = [command.name for command in sessions_app.registered_commands]
    assert set(verbs) == {
        "ls",
        "show",
        "messages",
        "join",
        "new",
        "rename",
        "pause",
        "resume",
        "rm",
        "fork",
        "export",
        "share",
        "who",
        "import",
        "info",
        "invite",
        "attach",
        "setup",
        "end",
        "request",
        "stop",
    }
    # The two groups of the board and the wake-ups, each with its row.
    groups = {
        group.typer_instance.info.name for group in sessions_app.registered_groups
    }
    assert {"board", "wakeups"} <= groups
    for group in ("board", "wakeups"):
        assert group in result.output, group
        assert f"`agent sessions {group} <address>" in _text("cli.mdx"), group
    for verb in verbs:
        assert verb in result.output, verb
    page = _text("cli.mdx")
    for verb in verbs:
        assert f"`agent sessions {verb}" in page, verb
    for command in (
        "/sessions",
        "/sessions new",
        "/sessions fork",
        "/sessions rename <name>",
        "/sessions rm",
        "/sessions export [file]",
        "/pause",
        "/resume <n or address>",
        "/transfer",
        "/swap <agent>",
    ):
        assert command in page, command
    assert "`agent plugins [<name>]`" in page


def test_the_python_page_shows_the_capability_on_an_agent() -> None:
    page = _text("python.mdx")
    for said in (
        "SessionsCapability(",
        "capabilities=[sessions]",
        "await sessions.run(",
        "FileConversationStore(",
        "MemoryConversationStore(",
        "sessions.conversation(",
        "sessions.export(",
        "sessions.import_(",
        "sessions.fork(",
    ):
        assert said in page, said


def test_the_capabilities_page_says_the_catalogue() -> None:
    page = _text("harnesses.mdx")
    for spec in HARNESS_CATALOGUE.values():
        table = spec.capabilities
        row = re.search(
            rf"^\| `{re.escape(spec.id)}` \| (\w+) \| (\w+) \| (\w+) \| (\w+) \| (\w+) \| (\w+) \| ([\w—]+) \| (\d+) \|",
            page,
            re.M,
        )
        assert row is not None, spec.id
        assert row.group(1) == table.resume and row.group(2) == table.fork_history, (
            spec.id
        )
        assert row.group(3) == ("yes" if table.interrupt else "no") and row.group(
            4
        ) == ("yes" if table.steering else "no")
        assert (
            row.group(5) == ("yes" if table.images else "no")
            and row.group(6) == table.compaction
        )
        assert row.group(7) == (spec.acp.native_session if spec.acp else "—")
        assert int(row.group(8)) == len(table.auto_run), spec.id


def test_the_pages_are_in_the_sidebar_and_name_nothing_private() -> None:
    sidebar = (DOCS / "sidebars.js").read_text(encoding="utf-8")
    for page in (
        "sessions/index",
        "sessions/python",
        "sessions/cli",
        "sessions/plugins",
        "sessions/harnesses",
    ):
        assert f"'{page}'" in sidebar, page
    for path in PAGES.glob("*.mdx"):
        text = path.read_text(encoding="utf-8")
        assert "plans/" not in text and "datalayer/ui" not in text, path.name
        for stale in (
            "session.store",
            "session.format",
            "datalayer-session/1",
            "clone",
        ):
            assert stale not in text, (path.name, stale)


def test_sessions_alone_is_ls(monkeypatch) -> None:
    """`agent sessions` with nothing else lists, as `agent sessions ls` does (the user, 5 December 2026)."""
    from agent_runtimes.commands import sessions

    asked: list[tuple] = []

    def listed_rows(*args):
        asked.append(args)
        return []

    monkeypatch.setattr(sessions, "_listed_rows", listed_rows)
    monkeypatch.setattr(sessions, "_quiet", lambda: None)
    result = CliRunner().invoke(sessions_app, [])
    assert result.exit_code == 0, result.output
    assert asked == [(False, False, "", None)]
    assert "No session to go on with." in result.output
