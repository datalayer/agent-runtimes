# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent specs ls` and `agent specs search`: the catalogue of agent specs as a table."""

from __future__ import annotations

import json
import re
from typing import Iterator

import pytest
from typer.testing import CliRunner

import agent_runtimes.specs.agents as specs_module
from agent_runtimes.__main__ import app
from agent_runtimes.commands import specs as specs_cli
from agent_runtimes.types import Agentspec

runner = CliRunner(
    env={
        "NO_COLOR": "1",
        "TERM": "dumb",
        "COLUMNS": "200",
        "_TYPER_STANDARD_TRACEBACK": "1",
    }
)

CATALOGUE = [
    Agentspec(
        id="zeta-writer",
        name="Writer",
        emoji="✍️",
        description="Drafts posts from notes.",
        tags=["writing"],
        enabled=False,
    ),
    Agentspec(
        id="books",
        name="Bookkeeper",
        emoji="🧮",
        description="Reconciles invoices in Odoo.",
        tags=["accounting", "finance"],
        enabled=True,
    ),
    Agentspec(
        id="analyst",
        name="Analyst",
        description="Reads a dataset and charts it.",
        tags=["data"],
        tagline="Charts what you have",
        goal="Find the trend in the quarterly numbers.",
        skills=["plotting"],
        enabled=False,
    ),
    Agentspec(
        id="auditor",
        name="Auditor",
        description="Checks the books before the close.",
        tags=["accounting", "audit"],
        enabled=True,
    ),
]


@pytest.fixture(autouse=True)
def _catalogue(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(
        specs_module, "list_agentspecs", lambda prefix=None: list(CATALOGUE)
    )
    monkeypatch.setattr(specs_cli.console, "_width", 200)
    yield


def _ids(output: str) -> list[str]:
    known = {spec.id for spec in CATALOGUE}
    found = []
    for line in output.splitlines():
        cells = [cell.strip() for cell in line.split("│") if cell.strip()]
        if cells and cells[0] in known:
            found.append(cells[0])
    return found


def test_list_puts_the_enabled_first_then_orders_by_name() -> None:
    result = runner.invoke(app, ["specs", "ls"])
    assert result.exit_code == 0, result.output
    assert _ids(result.output) == ["auditor", "books", "analyst", "zeta-writer"]


def test_list_shows_id_name_with_emoji_mark_description_tags_and_count() -> None:
    result = runner.invoke(app, ["specs", "ls"])
    out = result.output
    for header in ("ID", "Name", "Enabled", "Description", "Tags"):
        assert header in out
    books = next(line for line in out.splitlines() if "│ books" in line)
    assert "🧮 Bookkeeper" in books
    assert "✓" in books
    assert "Reconciles invoices in Odoo." in books
    assert "accounting, finance" in books
    writer = next(line for line in out.splitlines() if "│ zeta-writer" in line)
    assert "–" in writer and "✓" not in writer
    assert "4 agent spec(s), 2 enabled." in out


def test_list_enabled_only() -> None:
    result = runner.invoke(app, ["specs", "ls", "--enabled-only"])
    assert _ids(result.output) == ["auditor", "books"]
    assert "2 agent spec(s), 2 enabled." in result.output


def test_list_json() -> None:
    result = runner.invoke(app, ["specs", "ls", "--json"])
    assert result.exit_code == 0, result.output
    records = json.loads(result.output)
    assert [r["id"] for r in records] == ["auditor", "books", "analyst", "zeta-writer"]
    books = records[1]
    assert books["name"] == "Bookkeeper"
    assert books["emoji"] == "🧮"
    assert books["enabled"] is True
    assert books["tags"] == ["accounting", "finance"]


def test_description_is_cut_to_the_terminal_width() -> None:
    specs_cli.console._width = 80
    long = Agentspec(id="long", name="Long", description="word " * 60, enabled=True)
    with specs_cli.console.capture() as captured:
        specs_cli.print_specs([long])
    lines = captured.get().splitlines()
    assert all(len(line) <= 80 for line in lines)
    assert any("…" in line for line in lines)


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("BOOKS", ["auditor", "books"]),  # id of one, description of the other
        ("bookkeeper", ["books"]),  # name
        ("odoo", ["books"]),  # description
        ("finance", ["books"]),  # tag
        ("charts what", ["analyst"]),  # tagline, as one word
        ("quarterly", ["analyst"]),  # goal
        ("plotting", ["analyst"]),  # skill
    ],
)
def test_search_reads_every_descriptive_field_whatever_the_case(
    word: str, expected: list[str]
) -> None:
    result = runner.invoke(app, ["specs", "search", word])
    assert result.exit_code == 0, result.output
    assert _ids(result.output) == expected


def test_search_needs_every_word() -> None:
    both = runner.invoke(app, ["specs", "search", "accounting", "close"])
    assert _ids(both.output) == ["auditor"]
    assert "1 agent spec(s), 1 enabled." in both.output
    either = runner.invoke(app, ["specs", "search", "accounting"])
    assert _ids(either.output) == ["auditor", "books"]


def test_search_keeps_the_catalogue_order() -> None:
    result = runner.invoke(app, ["specs", "search", "s"])
    assert _ids(result.output) == ["auditor", "books", "analyst", "zeta-writer"]


def test_search_finding_nothing_says_so_and_exits_zero() -> None:
    result = runner.invoke(app, ["specs", "search", "odoo", "writing"])
    assert result.exit_code == 0
    assert "No agent spec says 'odoo' and 'writing'." in result.output
    assert _ids(result.output) == []


def test_search_json_names_the_fields_matched() -> None:
    result = runner.invoke(app, ["specs", "search", "accounting", "--json"])
    records = json.loads(result.output)
    assert [r["id"] for r in records] == ["auditor", "books"]
    assert records[1]["matched"] == ["tags"]
    assert records[0]["matched"] == ["tags"]
    nothing = runner.invoke(app, ["specs", "search", "zzz", "--json"])
    assert json.loads(nothing.output) == []


def test_search_enabled_only() -> None:
    result = runner.invoke(app, ["specs", "search", "a", "--enabled-only"])
    assert _ids(result.output) == ["auditor", "books"]


def test_specs_without_a_subcommand_shows_its_help() -> None:
    result = runner.invoke(app, ["specs"])
    assert result.exit_code == 0
    assert re.search(r"\bls\b", result.output) and "search" in result.output


# --- the default agentspec ------------------------------------------------------


def test_get_default_shows_the_shipped_one_until_set_default_sets_another(
    tmp_path,
) -> None:
    from agent_runtimes.agent import launch

    # This catalogue holds no assistant: the shipped default is said missing.
    result = runner.invoke(app, ["specs", "get-default"])
    assert result.exit_code == 1
    assert (
        "assistant (the shipped one), which the catalogue does not hold"
        in result.output
    )
    result = runner.invoke(app, ["specs", "set-default", "books"])
    assert result.exit_code == 0, result.output
    assert "Your default agentspec is now books." in result.output
    assert json.loads(launch.PREFERENCES.read_text()) == {"default_agentspec": "books"}
    result = runner.invoke(app, ["specs", "get-default"])
    assert "(books), set by you" in result.output
    # Its details, not only its id.
    assert "Description:" in result.output


def test_set_default_refuses_a_spec_the_catalogue_does_not_have() -> None:
    from agent_runtimes.agent import launch

    result = runner.invoke(app, ["specs", "set-default", "nobody"])
    assert result.exit_code == 1
    assert "There is no agentspec nobody in the catalogue" in result.output
    assert not launch.PREFERENCES.exists()


def test_set_default_needs_an_id_and_default_is_gone() -> None:
    assert runner.invoke(app, ["specs", "set-default"]).exit_code != 0
    assert runner.invoke(app, ["specs", "default"]).exit_code != 0


def test_default_says_when_it_cannot_be_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_runtimes.agent import launch

    def refuse(*args: object, **kwargs: object) -> None:
        raise PermissionError("read-only")

    monkeypatch.setattr(launch, "set_default_agentspec", refuse)
    result = runner.invoke(app, ["specs", "set-default", "books"])
    assert result.exit_code == 1 and "could not be kept" in result.output


def test_no_default_forgets_the_default_and_says_when_none_was_set() -> None:
    from agent_runtimes.agent import launch

    result = runner.invoke(app, ["specs", "no-default"])
    assert result.exit_code == 0, result.output
    assert "You have no default agentspec set" in result.output
    assert runner.invoke(app, ["specs", "set-default", "books"]).exit_code == 0
    result = runner.invoke(app, ["specs", "no-default"])
    assert result.exit_code == 0, result.output
    assert "Your default agentspec books is forgotten" in result.output
    assert not launch.default_agentspec_is_set()
    assert json.loads(launch.PREFERENCES.read_text()) == {}
    # The shipped one again, for what does not ask.
    assert launch.default_agentspec() == launch.SHIPPED_AGENTSPEC
