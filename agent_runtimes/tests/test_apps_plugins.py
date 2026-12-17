# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Agents as Reactor plugins on the runtime."""

from __future__ import annotations

from typing import Any, Optional

from reactor import PluginManifest, PluginPlatform

from agent_runtimes.agents.enforcement import AgentRulesCapability
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.plugins import (
    APP_POINT,
    CATALOGUE_PLUGIN,
    app_plugin_name,
    find_app,
    list_apps,
    manifest_of,
    register_app,
    rules_for,
    unregister_app,
)
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE

EDITED = {
    "schema": "agent/v1",
    "id": "web-investigator",
    "name": "Web research, edited",
    "kind": "chat",
    "extends": "crawler:0.0.1",
    "emoji": "\U0001f9ed",
    "mcp_servers": [{"server": "tavily:0.0.1"}],
}


def test_the_catalogue_is_contributed_by_agent_runtimes() -> None:
    registry = PluginPlatform()
    apps = list_apps(registry)
    assert {app.id for app in apps} == set(AGENT_CATALOGUE)
    assert {c.plugin for c in registry.get_contributions(APP_POINT)} == {
        CATALOGUE_PLUGIN
    }
    assert find_app("web-investigator", registry) is AGENT_CATALOGUE["web-investigator"]
    assert find_app("no-such-app", registry) is None


def test_an_application_of_its_own_wins_over_the_catalogue_and_goes_away() -> None:
    registry = PluginPlatform()
    edited = load_agent(EDITED)
    manifest = register_app(edited, registry)
    assert (
        manifest.name
        == app_plugin_name("web-investigator")
        == "agent-app-web-investigator"
    )
    assert (manifest.display_name, manifest.emoji) == (
        "Web research, edited",
        "\U0001f9ed",
    )
    assert find_app("web-investigator", registry) is edited
    assert [app for app in list_apps(registry) if app.id == "web-investigator"] == [
        edited
    ]
    assert len(list_apps(registry)) == len(AGENT_CATALOGUE)
    # Configured again: replaced, not added.
    register_app(edited, registry)
    held = registry.get_contributions(APP_POINT)
    assert len([c for c in held if c.plugin == manifest.name]) == 1
    assert registry.has_plugin(manifest.name)
    assert unregister_app("web-investigator", registry)
    assert not registry.has_plugin(manifest.name)
    assert find_app("web-investigator", registry) is AGENT_CATALOGUE["web-investigator"]


def test_the_rules_are_an_extension_a_plugin_can_replace() -> None:
    registry = PluginPlatform()
    app = find_app("web-investigator", registry)
    assert app is not None
    rules = rules_for(app, agent_id="default", platform=registry)
    assert isinstance(rules, AgentRulesCapability)
    assert rules.agent_id == "default"

    class Stricter(AgentRulesCapability):
        pass

    def stricter(app: Any, agent_id: Optional[str]) -> AgentRulesCapability:
        return Stricter(app=app, agent_id=agent_id)

    app_id = app.id

    class StricterPolicy:
        """Another Reactor plugin, extending the agent's contribution."""

        def provide_contributions(self, contributions: Any) -> None:
            contributions.extend(APP_POINT, app_id, stricter)

    registry.register_plugin(
        PluginManifest(name="a-stricter-policy", version="1.0.0"), StricterPolicy()
    )
    assert isinstance(rules_for(app, platform=registry), Stricter)


def test_the_manifest_is_the_applications_identity() -> None:
    manifest = manifest_of(AGENT_CATALOGUE["inbox-triage"])
    assert manifest.version == AGENT_CATALOGUE["inbox-triage"].version
    assert "worker" in manifest.tags
