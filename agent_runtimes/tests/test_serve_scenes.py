# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``examples/sales-accounting-a2a/serve_scenes.py``: which members
it serves, on which ports — the same the Scenes example reads
(``sceneRuntimePorts``) — and what it says of a member it cannot serve.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "examples"
    / "sales-accounting-a2a"
    / "serve_scenes.py"
)


@pytest.fixture(scope="module")
def serve_scenes():
    spec = importlib.util.spec_from_file_location("serve_scenes", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_every_runtime_member_of_every_scene_is_served_once_in_order(
    serve_scenes,
) -> None:
    assert serve_scenes.runtime_members() == [
        "acctops-accountant",
        "acctops-controller",
        "acctops-treasury",
        "acctops-procurement",
        "acctops-marketing",
        "acctops-cloud-credits-vendor",
        "acctops-office-supplies-vendor",
        "acctops-coffee-roaster",
        "dataops-analyst",
        "dataops-product-manager",
        "dataops-field-researcher",
        "dataops-data-engineer",
        "dataops-statistician",
        "secops-soc-lead",
        "secops-threat-hunter",
        "secops-policy-guard",
        "secops-responder",
        "finops-cost-analyst",
        "secops-recon",
        "secops-credential-stuffer",
        "secops-escalator",
        "secops-exfiltrator",
        "online-shop-demo",
        "code-explainer",
        "crop-monitoring",
        "disaster-assessment",
        "change-detection",
        "month-end-close",
        "accounting",
    ]


def test_accounting_keeps_its_port_and_the_others_take_the_next_ones(
    serve_scenes,
) -> None:
    members = serve_scenes.runtime_members()
    assert serve_scenes.ports_of(members) == {
        "acctops-accountant": 8768,
        "acctops-controller": 8769,
        "acctops-treasury": 8770,
        "acctops-procurement": 8771,
        "acctops-marketing": 8772,
        "acctops-cloud-credits-vendor": 8773,
        "acctops-office-supplies-vendor": 8774,
        "acctops-coffee-roaster": 8775,
        "dataops-analyst": 8776,
        "dataops-product-manager": 8777,
        "dataops-field-researcher": 8778,
        "dataops-data-engineer": 8779,
        "dataops-statistician": 8780,
        "secops-soc-lead": 8781,
        "secops-threat-hunter": 8782,
        "secops-policy-guard": 8783,
        "secops-responder": 8784,
        "finops-cost-analyst": 8785,
        "secops-recon": 8786,
        "secops-credential-stuffer": 8787,
        "secops-escalator": 8788,
        "secops-exfiltrator": 8789,
        "online-shop-demo": 8790,
        "code-explainer": 8791,
        "crop-monitoring": 8792,
        "disaster-assessment": 8793,
        "change-detection": 8794,
        "month-end-close": 8795,
        "accounting": 8767,
    }
    assert serve_scenes.ports_of(
        ["accounting", "crop-monitoring"], ports_from=9000
    ) == {
        "accounting": 8767,
        "crop-monitoring": 9000,
    }
    assert (
        serve_scenes.a2a_url("http://127.0.0.1:8770/", "disaster-assessment")
        == "http://127.0.0.1:8770/api/v1/a2a/agents/disaster-assessment"
    )


def test_a_member_cast_in_the_browser_is_not_served(serve_scenes) -> None:
    from agent_runtimes.specs.scenes import SCENE_CATALOGUE

    scene = SCENE_CATALOGUE["disaster-assessment"]
    assert serve_scenes.runtime_members([scene]) == [
        "disaster-assessment",
        "change-detection",
    ]
    assert "event-response" not in serve_scenes.runtime_members()


def test_what_a_member_needs_is_its_applications_setup(serve_scenes) -> None:
    # Folded into its agent, which is enabled.
    assert serve_scenes.member_setup("change-detection") == []
    # odoo-accounting is enabled: it is no setup step.
    assert not any(
        "odoo-accounting" in step
        for step in serve_scenes.member_setup("month-end-close")
    )
    assert serve_scenes.member_setup("not-an-app") == []


def test_a_member_refused_is_said_not_raised(serve_scenes, monkeypatch, capsys) -> None:
    import agent_runtimes.commands.agentspecs as apps

    def refuse(url, document, organization=None, a2a_url=None):
        raise RuntimeError("its connection earthdata did not start (no key)")

    monkeypatch.setattr(apps, "configure_on", refuse)
    assert serve_scenes.serve("http://127.0.0.1:8770", "change-detection") is False
    out = capsys.readouterr().out
    assert "Change Detector is not served on http://127.0.0.1:8770" in out
    assert "earthdata did not start" in out
