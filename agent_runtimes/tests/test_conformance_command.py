# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent conformance``: one group per standard, its controls and its report."""

from __future__ import annotations

import json
from typing import Any

import httpx
from typer.testing import CliRunner

from agent_runtimes.commands import conformance
from agent_runtimes.reactor_extension import COMMAND_GROUPS


def _run(*arguments: str) -> Any:
    return CliRunner().invoke(conformance.app, list(arguments))


def test_conformance_is_a_group_of_the_cli_and_aarm_is_no_longer_one() -> None:
    assert "agent_runtimes.commands.conformance" in COMMAND_GROUPS
    assert "agent_runtimes.commands.aarm" not in COMMAND_GROUPS


def test_every_standard_of_the_catalogue_is_a_group() -> None:
    result = _run("standards", "--json")
    assert result.exit_code == 0, result.output
    ids = [standard["id"] for standard in json.loads(result.output)]
    assert {"aarm", "aiuc-1", "iso-42001"} <= set(ids)
    for standard_id in ids:
        listed = _run(standard_id, "controls", "--json")
        assert listed.exit_code == 0, listed.output
        assert json.loads(listed.output)


def test_aarm_keeps_its_own_commands_under_its_group(
    tmp_path: Any, monkeypatch: Any
) -> None:
    monkeypatch.setenv("AGENT_SHIELD_HOME", str(tmp_path))
    said = _run("aarm", "--help").output
    for command in (
        "receipts",
        "verify",
        "components",
        "selftest",
        "controls",
        "report",
    ):
        assert command in said
    assert _run("aarm", "status").exit_code == 0
    # A standard with no commands of its own has the two every standard has.
    plain = _run("aiuc-1", "--help").output
    assert "controls" in plain and "report" in plain and "receipts" not in plain


def test_a_report_of_this_machine_answers_every_control(
    tmp_path: Any, monkeypatch: Any
) -> None:
    monkeypatch.setenv("AGENT_SHIELD_HOME", str(tmp_path))
    result = _run("aarm", "report", "--json")
    assert result.exit_code == 0, result.output
    found = json.loads(result.output)
    assert found["standard"] == "aarm"
    assert [control["control"] for control in found["controls"]] == [
        f"R{n}" for n in range(1, 10)
    ]
    said = _run("aarm", "report")
    assert (
        said.exit_code == 0
        and "this machine" in said.output
        and "does not certify" in said.output
    )


def test_a_report_of_a_deployment_is_read_from_datalayer(monkeypatch: Any) -> None:
    asked: dict[str, Any] = {}
    report = {
        "scope": "deployment",
        "name": "invoices",
        "assessment": {
            "standard_name": "AIUC-1",
            "version": "2026.4",
            "assessed_at": "2026-12-09",
            "version_notice": None,
            "controls": [
                {
                    "control": "A001",
                    "title": "Establish input data policy",
                    "status": "partly",
                    "status_words": "Partly met",
                    "missing": ["the organization's signed policy"],
                }
            ],
            "by_status": {"partly": 1, "met": 0},
            "disclaimer": "It does not certify.",
        },
    }

    class Urls:
        ai_agents_url = "https://agents.example/"

    class Client:
        urls = Urls()

    def get(url: str, **options: Any) -> httpx.Response:
        asked.update(url=url, **options)
        return httpx.Response(200, json={"success": True, "report": report})

    monkeypatch.setattr(
        "agent_runtimes.agent.launch.make_client", lambda: (Client(), "t0ken")
    )
    monkeypatch.setattr(httpx, "get", get)
    result = _run("aiuc-1", "report", "--deployment", "01DEP")
    assert result.exit_code == 0, result.output
    assert (
        asked["url"]
        == "https://agents.example/api/ai-agents/v1/conformance/deployments/01DEP"
    )
    assert asked["params"] == {"standard": "aiuc-1", "format": "json"}
    assert "~ A001 Establish input data policy: Partly met" in result.output
    assert "missing: the organization's signed policy" in result.output
    assert "deployment invoices" in result.output


def test_a_deployment_and_an_organization_are_not_named_together() -> None:
    result = _run("aiuc-1", "report", "--deployment", "a", "--organization", "b")
    assert result.exit_code == 2
