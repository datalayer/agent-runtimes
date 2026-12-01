# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent specs validate`: the instant checks of an agent spec, in a terminal and in CI."""

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from agent_runtimes.commands.agentspecs import (
    NEEDS_ATTENTION,
    NOT_READY,
    PASSES,
    app,
    validate_file,
)

runner = CliRunner()

pytest.importorskip("agentspecs.agents")

#: The agents of the agentspecs installed — the package carries them.
CATALOGUE = Path(pytest.importorskip("agentspecs.agents").__file__).parent


def write(tmp_path: Path, data: dict, name: str = "app.yaml") -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


BASE = {
    "schema": "agent/v1",
    "id": "desk",
    "name": "Desk",
    "kind": "chat",
    # An agent with nothing of its own: what a test says is all it reaches.
    "extends": "blank:0.0.1",
}


def test_an_application_that_only_reads_passes_and_is_told_its_tests_decide(
    tmp_path: Path,
) -> None:
    path = write(tmp_path, {**BASE, "mcp_servers": [{"server": "tavily:0.0.1"}]})
    report = validate_file(path)
    assert (report.verdict, report.problems, report.attention) == (PASSES, [], [])
    result = runner.invoke(app, ["validate", str(path)])
    assert result.exit_code == 0
    assert "Passes the instant checks" in result.output
    assert "Its tests decide whether it is ready." in result.output


def test_what_is_wrong_makes_it_not_ready_and_fails_the_command(tmp_path: Path) -> None:
    path = write(tmp_path, {**BASE, "extends": "no-such-agent", "colour": "red"})
    report = validate_file(path)
    assert report.verdict == NOT_READY
    assert any("colour is not a field" in line for line in report.problems)
    result = runner.invoke(app, ["validate", str(path)])
    assert result.exit_code == 1
    reference = write(tmp_path, {**BASE, "extends": "no-such-agent"}, "ref.yaml")
    [problem] = validate_file(reference).problems
    assert "Parent spec 'no-such-agent' is not defined" in problem


def test_what_it_can_do_without_a_rule_needs_attention(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        {**BASE, "mcp_servers": [{"server": "slack:0.0.1", "access": "write"}]},
    )
    report = validate_file(path)
    assert report.verdict == NEEDS_ATTENTION
    assert any(line.startswith("It can send (slack.") for line in report.attention)
    assert any("with its builder's account" in line for line in report.attention)
    assert runner.invoke(app, ["validate", str(path)]).exit_code == 0
    assert runner.invoke(app, ["validate", "--strict", str(path)]).exit_code == 2
    ruled = write(
        tmp_path,
        {
            **BASE,
            "mcp_servers": [{"server": "slack:0.0.1", "access": "write", "as": "user"}],
            "rules": [
                {
                    "action": "Post a message",
                    "applies_to": "send",
                    "behaviour": "ask_first",
                }
            ],
        },
        "ruled.yaml",
    )
    assert validate_file(ruled).verdict == PASSES


def test_a_file_that_is_not_an_application_is_not_ready(tmp_path: Path) -> None:
    broken = tmp_path / "broken.yaml"
    broken.write_text("kind: [chat\n")
    assert validate_file(broken).verdict == NOT_READY
    listed = tmp_path / "list.yaml"
    listed.write_text("- a\n- b\n")
    assert validate_file(listed).problems == ["The file is not an agent."]


def test_every_agent_of_the_catalogue_is_valid_and_says_its_setup() -> None:
    reports = {
        path.stem: validate_file(path) for path in sorted(CATALOGUE.glob("*.yaml"))
    }
    # Every agent: the former applications among them (agentspecs, 1 December 2026).
    assert {
        "accounting",
        "customer-interview",
        "exchange-desk",
        "inbox-triage",
        "marketer-campaigns",
        "shop-at-online-shop",
        "online-shop",
        "web-research",
        "crawler",
        "chat-agent",
    } <= set(reports)
    assert all(report.verdict != NOT_READY for report in reports.values()), [
        (name, report.problems)
        for name, report in reports.items()
        if report.verdict == NOT_READY
    ]
    def setup(name: str) -> list:
        # Every step but the memory agentspecs says ephemeral and not enabled.
        return [
            step
            for step in reports[name].setup
            if step != "The memory 'ephemeral' is not enabled."
        ]

    assert setup("web-research") == []
    # The public pages' demos run on the seven agents the catalogue enables.
    for demo in (
        "marketer",
        "shopper",
        "accountant",
        "traveller",
        "terra",
        "aws-steward",
        "data-analyst",
    ):
        assert setup(f"{demo}-anonymous-shared") == [], demo
    # The team over A2A: sales-pipeline-board-report is enabled since agentspecs 0.1.6.
    assert setup("sales") == []
    # odoo-accounting is enabled since agentspecs 0.0.162: it is no setup step any more.
    assert not any("odoo-accounting" in step for step in reports["accounting"].setup)


def test_json_for_ci(tmp_path: Path) -> None:
    path = write(tmp_path, {**BASE, "mcp_servers": [{"server": "tavily:0.0.1"}]})
    result = runner.invoke(app, ["validate", "--json", str(path)])
    assert result.exit_code == 0
    [report] = json.loads(result.output)
    assert report["verdict"] == PASSES and report["path"] == str(path)
