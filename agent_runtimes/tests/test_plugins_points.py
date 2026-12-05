# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The session's contribution points and `agent plugins`.

The five points of the `agent-runtimes` reactor extension, the built-in
plugin contributing today's implementations, a malformed or duplicate
contribution refused at the seam naming the plugin while the host runs
with the rest, and `agent plugins [<name>]` listing every extension, its
contributions and what was refused — one name given, that one alone, a
failed entry point with its entry point and error.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Iterator

import pytest
from reactor import PluginManifest, PluginPlatform, hookimpl
from typer.testing import CliRunner

from agent_runtimes.plugins import host, points
from agent_runtimes.plugins.extension import extension
from agent_runtimes.plugins.harnesses import harness_plugin_name
from agent_runtimes.plugins.points import (
    HARNESSES,
    POINTS,
    SESSION_CARRY,
    SESSION_HOOKS,
    HarnessContribution,
)
from agent_runtimes.specs.harnesses import HARNESS_CATALOGUE

TEST_GROUP = "agent-runtimes.tests.extensions"


@pytest.fixture()
def platform() -> PluginPlatform:
    made = PluginPlatform(extension_group=TEST_GROUP)
    host.session_platform(made, discover_installed=False)
    return made


class Contributing:
    """A test plugin contributing what it is told."""

    def __init__(self, *entries: tuple[Any, Any, str]) -> None:
        self.entries = entries

    @hookimpl
    def provide_contributions(self, contributions: Any) -> None:
        for point, value, cid in self.entries:
            contributions.contribute(point, value, contribution_id=cid, order=50)


def _register(
    platform: PluginPlatform, name: str, *entries: tuple[Any, Any, str]
) -> None:
    platform.register_plugin(
        PluginManifest(name=name, version="0.0.1", description="a test plugin"),
        Contributing(*entries),
    )


def test_the_points_are_registered_at_start(platform: PluginPlatform) -> None:
    assert [point.id for point in POINTS] == [
        "harness",
        "session.carry",
        "session.hook",
        "runtime.target",
        "identity.provider",
    ]
    [held] = [e for e in platform.list_extensions() if e["name"] == host.EXTENSION]
    assert held["plugins"] == [
        host.BUILTIN_PLUGIN,
        *(harness_plugin_name(harness) for harness in HARNESS_CATALOGUE),
        "agent-runtimes.organization-harnesses",
    ]
    [manifest] = [
        p for p in platform.list_plugins() if p["name"] == host.BUILTIN_PLUGIN
    ]
    assert manifest["contribution_points"] == [point.id for point in POINTS]
    # The catalogue contributes itself, each harness under its id, by its own plugin.
    harnesses = host.accepted(platform, HARNESSES)
    assert {c.id for c in harnesses} == set(HARNESS_CATALOGUE)
    assert all(
        isinstance(c.value, HarnessContribution)
        and c.plugin == harness_plugin_name(c.id)
        for c in harnesses
    )
    # Registered twice: once.
    assert host.session_platform(platform, discover_installed=False) is platform
    assert (
        len([e for e in platform.list_extensions() if e["name"] == host.EXTENSION]) == 1
    )


def test_a_malformed_contribution_is_refused_naming_the_plugin_and_the_host_runs(
    platform: PluginPlatform,
) -> None:
    good = HarnessContribution(
        spec=HARNESS_CATALOGUE["codex"], adapter=lambda *a, **k: None
    )
    _register(
        platform,
        "broken-one",
        (HARNESSES, "not a harness", "aider"),
        (
            HARNESSES,
            HarnessContribution(
                spec=HARNESS_CATALOGUE["goose"], adapter=lambda *a, **k: None
            ),
            "aider",
        ),
        (HARNESSES, good, "codex"),
        (SESSION_CARRY, object(), "stricter"),
        (SESSION_HOOKS, object(), "silent"),
    )
    refused = {(r.point, r.contribution_id): r.reason for r in host.refusals(platform)}
    assert refused[("harness", "aider")].startswith(
        "broken-one contributes harness 'aider'"
    )
    assert (
        "a harness is contributed under its own id" in refused[("harness", "aider")]
        or "not a HarnessContribution" in refused[("harness", "aider")]
    )
    assert refused[("harness", "codex")] == (
        "broken-one contributes harness 'codex', which agent-runtimes.harnesses.codex contributed first: one harness per id."
    )
    assert "not a SessionCarry" in refused[("session.carry", "stricter")]
    assert refused[("session.hook", "silent")].endswith(
        "that hooks nothing: one of on_open, on_resume, on_swap, on_fork, on_export, on_import, on_end."
    )
    # The host runs with the rest: the catalogue's codex is the one read.
    [codex] = [c for c in host.accepted(platform, HARNESSES) if c.id == "codex"]
    assert codex.plugin == harness_plugin_name("codex")
    assert "aider" not in {c.id for c in host.accepted(platform, HARNESSES)}


def test_a_duplicate_harness_from_a_second_plugin_is_refused_by_name(
    platform: PluginPlatform,
) -> None:
    aider = HarnessContribution(
        spec=HARNESS_CATALOGUE["goose"].model_copy(update={"id": "aider"}),
        adapter=lambda *a, **k: None,
    )
    _register(platform, "aider-harness", (HARNESSES, aider, "aider"))
    _register(platform, "aider-again", (HARNESSES, aider, "aider"))
    assert [
        c.plugin for c in host.accepted(platform, HARNESSES) if c.id == "aider"
    ] == ["aider-harness"]
    [refusal] = host.refusals(platform)
    assert refusal.line() == (
        "aider-again: harness 'aider' refused — aider-again contributes harness 'aider', "
        "which aider-harness contributed first: one harness per id."
    )


def _broken_distribution(where: Path) -> None:
    """A distribution whose entry point names a module that does not import."""
    info = where / "broken_one-0.0.1.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: broken-one\nVersion: 0.0.1\n"
    )
    (info / "entry_points.txt").write_text(
        f"[{TEST_GROUP}]\nbroken-one = broken_one:extension\n"
    )
    (where / "broken_one.py").write_text(
        "raise ImportError('aider is not installed')\n"
    )


@pytest.fixture()
def broken(tmp_path: Path) -> Iterator[Path]:
    _broken_distribution(tmp_path)
    sys.path.insert(0, str(tmp_path))
    import importlib

    importlib.invalidate_caches()
    try:
        yield tmp_path
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("broken_one", None)
        importlib.invalidate_caches()


#: The command-line plugins the listing is given, in place of what is installed here.
CLI_PLUGINS = [
    {
        "name": "agent-shield",
        "version": "0.2.26",
        "description": "Agent Shield for the Datalayer CLI.",
        "emoji": "🛡️",
        "commands": ["agent-shield"],
        "error": "",
    },
    {
        "name": "decks-cli",
        "version": "1.0.7",
        "description": "",
        "emoji": "",
        "commands": ["decks"],
        "error": "",
    },
]


def test_agent_plugins_lists_extensions_contributions_and_what_was_refused(
    platform: PluginPlatform, broken: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(host, "describe_cli_plugins", lambda: CLI_PLUGINS)
    assert host.discover(platform, TEST_GROUP) == []
    described = host.describe_plugins(platform)
    assert [e["name"] for e in described["extensions"]] == [host.EXTENSION]
    plugin, *harnesses, organization = described["extensions"][0]["plugins"]
    assert plugin["name"] == host.BUILTIN_PLUGIN and plugin["enabled"]
    assert organization["contributions"] == []
    assert {
        (c["point"], c["id"]) for each in harnesses for c in each["contributions"]
    } >= {
        ("harness", "claude-code"),
        ("harness", "codex"),
    }
    assert described["failed"] == [
        {
            "name": "broken-one",
            "entry_point": "broken_one:extension",
            "error": "ImportError: aider is not installed",
        }
    ]
    lines = host.plugins_lines(described)
    # Two sections; the extensions first, each with its emoji, name and
    # version, its description under it.
    assert lines[:3] == ["Extensions", "", "🤖 agent-runtimes 1.0.0"]
    assert lines[3].startswith("   The session as the unit of agent-runtimes")
    # Each plugin with its emoji, its name padded, its contributions grouped by point.
    assert lines[4].split()[:3] == ["💬", host.BUILTIN_PLUGIN, "session.carry"]
    assert "session.hook (audit, otel)" in lines[4]
    assert lines[5].split() == [
        "🧰",
        "agent-runtimes.harnesses.claude-code",
        "harness",
        "(claude-code)",
    ]
    assert lines[4].index("session.carry") == lines[5].index("harness (claude-code)")
    # Then the plugins that add commands to the Datalayer CLI (agent-shield among them).
    cli = lines[lines.index("Command-line plugins") :]
    assert cli[:6] == [
        "Command-line plugins",
        "",
        "🛡️ agent-shield 0.2.26",
        "   Agent Shield for the Datalayer CLI.",
        "   datalayer commands: agent-shield",
        "",
    ]
    # One that declares no emoji shows the command-line plugins' own.
    assert cli[6:8] == [
        f"{host.CLI_PLUGIN_EMOJI} decks-cli 1.0.7",
        "   datalayer commands: decks",
    ]
    # The command-line plugins by name, whatever order they are given in.
    monkeypatch.setattr(
        host, "describe_cli_plugins", lambda: list(reversed(CLI_PLUGINS))
    )
    again = host.plugins_lines(host.describe_plugins(platform))
    shield, decks = (
        again.index("🛡️ agent-shield 0.2.26"),
        again.index(f"{host.CLI_PLUGIN_EMOJI} decks-cli 1.0.7"),
    )
    assert shield < decks
    # Styled for a terminal: the headings bold, the descriptions dim.
    styled = host.plugins_lines(described, styled=True)
    assert styled[0] == "[bold]Extensions[/bold]"
    assert styled[3].startswith("   [dim]The session as the unit of agent-runtimes")
    assert lines[-2:] == [
        "Refused:",
        "  broken-one (entry point broken_one:extension): ImportError: aider is not installed",
    ]
    # One name: that one alone — the failed entry point with its entry point and error.
    one = host.plugins_lines(host.describe_plugins(platform, "broken-one"))
    assert one == [
        "Refused:",
        "  broken-one (entry point broken_one:extension): ImportError: aider is not installed",
    ]
    assert host.plugins_lines(host.describe_plugins(platform, "nope")) == [
        f"There is no extension named 'nope': one of {host.EXTENSION}, agent-shield, decks-cli."
    ]


def test_the_command_prints_the_entry_point_and_the_error(
    monkeypatch: pytest.MonkeyPatch, broken: Path
) -> None:
    from agent_runtimes.agents import plugins as runtime_plugins
    from agent_runtimes.commands.plugins import app

    fresh = PluginPlatform(extension_group=TEST_GROUP)
    monkeypatch.setattr(runtime_plugins, "PLATFORM", fresh)
    result = CliRunner().invoke(app, ["broken-one"])
    assert result.exit_code == 0, result.output
    assert (
        "broken-one (entry point broken_one:extension): ImportError: aider is not installed"
        in result.output
    )
    missing = CliRunner().invoke(app, ["nope"])
    assert (
        missing.exit_code == 1
        and "There is no extension named 'nope'" in missing.output
    )
    everything = CliRunner().invoke(app, [])
    assert everything.exit_code == 0 and "agent-runtimes 1.0.0" in everything.output


def test_a_contribution_is_its_extension_s_when_registered_through_it() -> None:
    delivered = extension()
    assert delivered.name == host.EXTENSION
    assert [manifest.name for manifest, _ in delivered.plugins] == [
        host.BUILTIN_PLUGIN,
        *(harness_plugin_name(harness) for harness in HARNESS_CATALOGUE),
        "agent-runtimes.organization-harnesses",
    ]
    assert points.HOOK_EVENTS == (
        "open",
        "resume",
        "swap",
        "fork",
        "export",
        "import",
        "end",
    )


# --- the catalogue behind the point ------------------------------------------


def test_a_plugins_harness_is_listed_by_agent_harnesses_and_resolved_by_harness_agent(
    platform: PluginPlatform,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from agent_runtimes.adapters.acp_agent import HarnessRefused, harness_agent
    from agent_runtimes.agents import plugins as runtime_plugins
    from agent_runtimes.chat.cli import harnesses

    monkeypatch.setattr(runtime_plugins, "PLATFORM", platform)
    made: list[Any] = []

    def adapter(agent_id: str, spec: Any, **facts: Any) -> str:
        made.append((agent_id, spec.id, facts["organization_uid"]))
        return f"an agent on {spec.id}"

    aider = HarnessContribution(
        spec=HARNESS_CATALOGUE["goose"].model_copy(
            update={
                "id": "aider",
                "name": "Aider",
                "enabled": True,
                "unavailable_because": "",
            }
        ),
        adapter=adapter,
    )
    _register(platform, "aider-harness", (HARNESSES, aider, "aider"))
    _register(
        platform,
        "aider-again",
        (
            HARNESSES,
            HarnessContribution(spec=HARNESS_CATALOGUE["claude-code"], adapter=adapter),
            "claude-code",
        ),
    )
    harnesses()
    import re

    out = re.sub(r"\x1b\[[0-9;]*m", "", capsys.readouterr().out)
    assert (
        "Aider" in out
        and "agent --harness aider" in out
        and "Contributed by: aider-harness" in out
    )
    assert (
        "Capabilities: resume none, fork history replay, interrupt yes, steering no, images false".replace(
            "images false", "images no"
        )
        in out
    )
    assert "vendor session id none" in out
    # Resolved through the registry: the contribution's adapter makes the agent.
    assert harness_agent("a1", "aider", workspace=Path("/tmp")) == "an agent on aider"
    assert made == [("a1", "aider", "")]
    # A second claude-code is refused by name; the catalogue's stands.
    [refusal] = host.refusals(platform)
    assert refusal.plugin == "aider-again" and refusal.contribution_id == "claude-code"
    [claude] = [c for c in host.accepted(platform, HARNESSES) if c.id == "claude-code"]
    assert claude.plugin == harness_plugin_name("claude-code")
    with pytest.raises(
        HarnessRefused,
        match="There is no harness named 'nope': one of aider, claude-code, codex",
    ):
        harness_agent("a1", "nope", workspace=Path("/tmp"))


def test_an_organizations_harness_is_contributed_for_its_organization_alone(
    platform: PluginPlatform, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.adapters.acp_agent import HarnessRefused, harness_agent
    from agent_runtimes.agents import plugins as runtime_plugins
    from agent_runtimes.guardrails import organization_harnesses as org

    monkeypatch.setattr(runtime_plugins, "PLATFORM", platform)
    spec = HARNESS_CATALOGUE["goose"].model_dump(mode="json")
    spec.update(
        {
            "id": "org-acme-coder",
            "name": "Acme Coder",
            # The organization's own is offered to it: the catalogue template's
            # (goose's) not-offered sentence is not its own.
            "enabled": True,
            "unavailable_because": "",
            "acp": {
                **spec["acp"],
                "command": "acme-coder",
                "args": ["acp", "--pinned", "2.4.1"],
            },
        }
    )
    spec["terms"] = {
        "served_to_third_parties": "organizations_own",
        "licence": "Proprietary (Acme)",
        "tier_restrictions": None,
    }
    spec.pop("registered", None)
    entry = {
        "adapter": "acme-coder",
        "version": "2.4.1",
        "licence": "Proprietary (Acme)",
        "licence_source": "https://acme.example/licence",
        "terms_source": "https://acme.example/terms",
        "credential": "Acme's own key",
        "served_to_third_parties": "organizations_own",
    }
    reads: list[str] = []

    def read(uid: str) -> dict[str, Any]:
        reads.append(uid)
        return (
            {"org-acme-coder": {"spec": spec, "register": entry}}
            if uid == "org-1"
            else {}
        )

    admitted = org.admit_organization(platform, "org-1", read)
    assert (
        list(admitted) == ["org-acme-coder"]
        and admitted["org-acme-coder"].id == "org-acme-coder@org-1"
    )
    assert {
        c.id
        for c in host.accepted(platform, HARNESSES)
        if c.plugin == org.ORGANIZATION_PLUGIN
    } == {"org-acme-coder@org-1"}
    # Read again: the earlier contribution is taken back, not doubled.
    org.admit_organization(platform, "org-1", read)
    assert (
        len(
            [
                c
                for c in host.accepted(platform, HARNESSES)
                if c.plugin == org.ORGANIZATION_PLUGIN
            ]
        )
        == 1
    )
    # Another organization sees nothing of it; no organization at all is refused.
    with pytest.raises(
        HarnessRefused, match="Organization org-2 has no harness named 'org-acme-coder'"
    ):
        harness_agent(
            "a1",
            "org-acme-coder",
            organization_uid="org-2",
            read_organization=read,
            workspace=Path("/tmp"),
        )
    with pytest.raises(HarnessRefused, match="belongs to no organization"):
        harness_agent(
            "a1", "org-acme-coder", read_organization=read, workspace=Path("/tmp")
        )
    assert reads == ["org-1", "org-1", "org-2"]
