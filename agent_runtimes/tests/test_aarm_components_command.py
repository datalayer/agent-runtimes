# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent conformance aarm components``: AARM's seven components, of this machine or of the gateway."""

from __future__ import annotations

import json
from typing import Any

import httpx
from typer.testing import CliRunner

from agent_runtimes.commands import aarm


def test_the_components_of_this_machine(tmp_path: Any, monkeypatch: Any) -> None:
    monkeypatch.setenv("AGENT_SHIELD_HOME", str(tmp_path))
    result = CliRunner().invoke(aarm.app, ["components", "--json"])
    assert result.exit_code == 0, result.output
    found = json.loads(result.output)
    assert [row["id"] for row in found["components"]] == [
        "mediation",
        "context",
        "policy",
        "approval",
        "deferral",
        "receipts",
        "telemetry",
    ]
    assert found["passed"] == 7


def test_the_components_of_the_gateway(monkeypatch: Any) -> None:
    asked: dict[str, Any] = {}
    row = {
        "id": "telemetry",
        "name": "Telemetry Exporter",
        "does": "Each receipt leaves as one event.",
        "requirements": ["R8"],
        "status": "pass",
        "tests": [{"req": "R8", "test": "Configure SIEM export", "status": "pass"}],
        "state": {
            "exporters": [
                {"kind": "opentelemetry", "destination": "provider", "active": True}
            ]
        },
    }

    def get(url: str, **options: Any) -> httpx.Response:
        asked.update(url=url, **options)
        return httpx.Response(
            200,
            json={
                "components": [row],
                "window": {"receipts": 3, "of": 12},
                "of": {"level": "organization"},
            },
        )

    monkeypatch.setattr(
        "agent_runtimes.agent.launch.make_client", lambda: (object(), "t0ken")
    )
    monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", "https://mcp.example/mcp")
    monkeypatch.setattr(httpx, "get", get)
    result = CliRunner().invoke(
        aarm.app, ["components", "--cloud", "--level", "organization", "--org", "01ORG"]
    )
    assert result.exit_code == 0, result.output
    assert asked["url"] == "https://mcp.example/api/mcp/v1/aarm/components"
    assert asked["params"] == {"level": "organization", "tests": "true", "org": "01ORG"}
    assert asked["headers"] == {"Authorization": "Bearer t0ken"}
    assert "✓ Telemetry Exporter (R8)" in result.output
    assert "OpenTelemetry: exporting" in result.output
    assert "latest 3 of 12 receipts at the organization level" in result.output


def test_a_refusal_of_the_gateway_is_said(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        "agent_runtimes.agent.launch.make_client", lambda: (object(), "t0ken")
    )
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **options: httpx.Response(403, json={"detail": "owners only"}),
    )
    result = CliRunner().invoke(
        aarm.app, ["components", "--cloud", "--level", "organization"]
    )
    assert result.exit_code == 1
    assert "owners only" in result.output
