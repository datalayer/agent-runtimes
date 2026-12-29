# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Tests for the Agent slash command registry, discovery and entry points."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
import typer

from agent_runtimes.agent import (
    AgentSession,
    CommandArgSpec,
    CommandCollisionError,
    SlashCommandRegistry,
    SlashCommandSpec,
    discover_slash_commands,
    invoked_name,
    opens_workspace,
    spec_from_module,
)

if TYPE_CHECKING:
    from agent_runtimes.chat.tux import CliTux


def _spec(name: str, **kwargs: object) -> SlashCommandSpec:
    return SlashCommandSpec(name=name, **kwargs)


class TestRegistry:
    def test_resolves_by_name_and_alias_with_or_without_slash(self) -> None:
        registry = SlashCommandRegistry()
        registry.register(_spec("mcp-servers", aliases=("mcp",)))

        assert registry.resolve("mcp-servers") is registry.resolve("mcp")
        assert registry.resolve("/mcp") is registry.resolve("mcp")
        assert registry.resolve("/MCP ") is registry.resolve("mcp")
        assert registry.resolve("nope") is None
        assert "mcp" in registry
        assert "nope" not in registry

    def test_refuses_to_shadow_an_existing_name(self) -> None:
        registry = SlashCommandRegistry()
        registry.register(_spec("help", source="builtin"))

        with pytest.raises(CommandCollisionError, match="builtin"):
            registry.register(_spec("help", source="plugin:evil"))

        # An alias may not shadow another command's primary name either.
        with pytest.raises(CommandCollisionError):
            registry.register(_spec("assist", aliases=("help",)))

    def test_try_register_skips_a_collision_instead_of_raising(self) -> None:
        registry = SlashCommandRegistry()
        registry.register(_spec("help"))

        assert registry.try_register(_spec("help", source="plugin:evil")) is False
        assert registry.try_register(_spec("deploy", source="plugin:ok")) is True
        assert registry.names() == ("deploy", "help")
        # The original owner kept the name.
        assert registry.resolve("help").source == "builtin"

    def test_iterates_primary_commands_only(self) -> None:
        registry = SlashCommandRegistry()
        registry.register(_spec("beta", aliases=("b",)))
        registry.register(_spec("alpha", aliases=("a",)))

        assert [spec.name for spec in registry] == ["alpha", "beta"]
        assert len(registry) == 2
        # The mapping keeps aliases: that is what the terminal UI consumes.
        assert set(registry.as_mapping()) == {"alpha", "a", "beta", "b"}

    def test_groups_commands_for_help(self) -> None:
        registry = SlashCommandRegistry()
        registry.register(_spec("status", group="Session"))
        registry.register(_spec("clear", group="Session"))
        registry.register(_spec("mcp", group="Capabilities"))
        registry.register(_spec("stray"))

        grouped = registry.by_group()
        assert list(grouped) == ["Capabilities", "General", "Session"]
        assert [spec.name for spec in grouped["Session"]] == ["clear", "status"]
        assert [spec.name for spec in grouped["General"]] == ["stray"]


class TestArgSpec:
    def test_static_and_callable_choices(self) -> None:
        assert CommandArgSpec(name="server", choices=("a", "b")).resolve_choices() == (
            "a",
            "b",
        )
        assert CommandArgSpec(
            name="model", choices=lambda: ["openai:gpt-4o"]
        ).resolve_choices() == ("openai:gpt-4o",)

    def test_failing_choices_do_not_break_the_prompt(self) -> None:
        def explode() -> list[str]:
            raise RuntimeError("the server is down")

        # Completion runs on every keystroke: a live lookup that fails must
        # produce no completions, not an exception in the terminal.
        assert CommandArgSpec(name="server", choices=explode).resolve_choices() == ()


class TestModuleAdapter:
    def test_adapts_the_one_file_per_command_contract(self) -> None:
        async def execute(_tux: object) -> None:
            return None

        module = SimpleNamespace(
            NAME="skills",
            ALIASES=["sk"],
            DESCRIPTION="List available skills",
            SHORTCUT="escape k",
            execute=execute,
        )

        async def handler() -> None:
            return None

        spec = spec_from_module(module, handler)
        assert spec.name == "skills"
        assert spec.aliases == ("sk",)
        assert spec.shortcut == "escape k"
        assert spec.group == "General"
        assert spec.args == ()


class TestDiscovery:
    def test_a_plugin_registers_its_commands(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class Plugin:
            def provide_slash_commands(self, registry: SlashCommandRegistry) -> None:
                registry.try_register(
                    SlashCommandSpec(name="deploy", source="plugin:acme")
                )

        entry_point = SimpleNamespace(name="acme", load=lambda: (object(), Plugin()))
        monkeypatch.setattr(
            "reactor.repl._entry_points",
            lambda group: (entry_point,),
        )

        registry = SlashCommandRegistry()
        contributed = discover_slash_commands(registry)

        assert contributed == ("acme",)
        assert registry.resolve("deploy").source == "plugin:acme"

    def test_a_broken_plugin_is_skipped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def explode() -> object:
            raise ImportError("no module named 'nope'")

        working = SimpleNamespace(
            name="fine",
            load=lambda: SimpleNamespace(
                provide_slash_commands=lambda registry: registry.try_register(
                    SlashCommandSpec(name="fine", source="plugin:fine")
                )
            ),
        )
        broken = SimpleNamespace(name="broken", load=explode)
        monkeypatch.setattr(
            "reactor.repl._entry_points",
            lambda group: (broken, working),
        )

        registry = SlashCommandRegistry()
        contributed = discover_slash_commands(registry)

        # One bad plugin costs a warning, not a prompt that refuses to open.
        assert contributed == ("fine",)
        assert "fine" in registry

    def test_a_plugin_without_the_hook_is_ignored(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        entry_point = SimpleNamespace(name="cli-only", load=lambda: object())
        monkeypatch.setattr(
            "reactor.repl._entry_points",
            lambda group: (entry_point,),
        )

        assert discover_slash_commands(SlashCommandRegistry()) == ()


class TestEntryPointDispatch:
    @pytest.mark.parametrize(
        ("argv0", "expected"),
        [
            ("/usr/local/bin/agent", True),
            ("agent", True),
            ("a", True),
            ("AGENT.EXE", True),
            ("agent-runtimes", False),
            ("/usr/local/bin/datalayer-agents", False),
            ("/src/agent_runtimes/__main__.py", False),
            ("", False),
        ],
    )
    def test_only_agent_and_a_open_the_workspace(
        self, argv0: str, expected: bool
    ) -> None:
        assert opens_workspace(argv0) is expected

    def test_invoked_name_strips_path_and_suffixes(self) -> None:
        assert invoked_name("/usr/bin/agent") == "agent"
        assert invoked_name("C:\\tools\\agent.exe").endswith("agent")
        assert invoked_name("/src/agent_runtimes/__main__.py") == "__main__"


class TestBuiltins:
    def test_builtin_commands_register_without_collisions(self) -> None:
        from agent_runtimes.chat.commands import build_registry

        registry = build_registry(
            cast("CliTux", SimpleNamespace()), eggs=True, discover=False
        )

        names = registry.names()
        for expected in ("help", "status", "agents", "mcp", "skills", "browser"):
            assert expected in names
        # Aliases resolve to their command.
        assert registry.resolve("mcp-servers").name == "mcp"
        # /sandbox, not /code-sandbox.
        assert registry.resolve("sandbox").name == "sandbox"
        assert "code-sandbox" not in names
        assert registry.resolve("chat").name == "browser"

    def test_help_groups_are_populated(self) -> None:
        from agent_runtimes.chat.commands import build_registry

        grouped = build_registry(
            cast("CliTux", SimpleNamespace()), discover=False
        ).by_group()
        assert "Session" in grouped
        assert "Capabilities" in grouped
        assert all(specs for specs in grouped.values())
        # Nothing should be left ungrouped now that groups are declared centrally.
        assert "General" not in grouped

    def test_handlers_are_bound_to_the_session_ui(self) -> None:
        from agent_runtimes.chat.commands import build_registry

        seen: list[object] = []

        async def fake_execute(tux: object) -> str:
            seen.append(tux)
            return "done"

        tux = SimpleNamespace()
        registry = build_registry(cast("CliTux", tux), discover=False)
        spec = registry.resolve("help")
        assert spec is not None and spec.handler is not None

        # Swap in a probe to prove the closure carries the right instance.
        probe = spec_from_module(
            SimpleNamespace(NAME="probe", execute=fake_execute),
            lambda: fake_execute(tux),
        )
        assert asyncio.run(probe.handler()) == "done"
        assert seen == [tux]

    def test_build_commands_still_returns_the_name_and_alias_mapping(self) -> None:
        from agent_runtimes.chat.commands import build_commands

        mapping = build_commands(cast("CliTux", SimpleNamespace()))
        assert mapping["mcp-servers"].name == "mcp"
        assert mapping["mcp-servers"] is mapping["mcp"]


class TestAgentSession:
    def test_api_base_is_versioned(self) -> None:
        assert (
            AgentSession(server_url="http://127.0.0.1:8765/").api_base
            == "http://127.0.0.1:8765/api/v1"
        )

    def test_jupyter_sandbox_counts_as_running_when_connected(self) -> None:
        session = AgentSession(
            server_url="http://x",
            sandbox={"variant": "jupyter-server", "jupyter_connected": True},
        )
        assert session.sandbox_running is True
        assert session.sandbox_variant == "jupyter-server"

    def test_no_sandbox_is_not_running(self) -> None:
        assert AgentSession(server_url="http://x").sandbox_running is False


class TestPrograms:
    """`agents` is a program of its own; the runtime CRUD group is `agent runtimes`."""

    def test_agents_is_a_program_and_agent_agents_is_gone(self) -> None:
        import tomllib
        from pathlib import Path

        from typer.testing import CliRunner

        from agent_runtimes.__main__ import app

        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        scripts = tomllib.loads(pyproject.read_text())["project"]["scripts"]
        assert scripts["agents"] == "agent_runtimes.main:agents"
        runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb"})
        runtimes = runner.invoke(app, ["runtimes", "--help"])
        assert runtimes.exit_code == 0
        for verb in ("ls", "create", "pause", "rm", "inspect"):
            assert verb in runtimes.output
        # No alias: `agent agents` is no command.
        assert runner.invoke(app, ["agents", "--help"]).exit_code != 0

    def test_connect_is_a_command_of_agent_and_chat_is_gone(self) -> None:
        from typer.testing import CliRunner

        from agent_runtimes.__main__ import app

        runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb"})
        connect = runner.invoke(app, ["connect", "--help"])
        assert connect.exit_code == 0, connect.output
        assert "--transport" in connect.output
        # `agent` is the chat: no `agent chat`, nor an alias of it.
        assert runner.invoke(app, ["chat", "--help"]).exit_code != 0

    def test_the_agents_entry_runs_the_picker(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import sys

        from agent_runtimes import main
        from agent_runtimes.commands import agents

        called: list = []
        monkeypatch.setattr(
            agents, "pick_or_start", lambda *args, **kwargs: called.append(args)
        )
        monkeypatch.setattr(sys, "argv", ["agents", "--json"])
        with pytest.raises(SystemExit) as done:
            main.agents()
        assert done.value.code == 0 and called == [(True, False)]

    def test_the_datalayer_cli_carries_the_runtimes_group(self) -> None:
        from agent_runtimes.reactor_extension import COMMAND_GROUPS

        assert "agent_runtimes.commands.runtimes" in COMMAND_GROUPS
        assert "agent_runtimes.commands.sessions" in COMMAND_GROUPS
        assert "agent_runtimes.commands.agents" not in COMMAND_GROUPS

    def test_snapshots_holds_sandboxes_and_agents(self) -> None:
        from typer.main import get_command

        from agent_runtimes.commands.snapshots import app as snapshots
        from agent_runtimes.reactor_extension import COMMAND_GROUPS

        assert "agent_runtimes.commands.snapshots" in COMMAND_GROUPS
        # No group of their own left: they are `snapshots sandboxes|agents`.
        assert "agent_runtimes.commands.sandbox_snapshots" not in COMMAND_GROUPS
        assert "agent_runtimes.commands.checkpoints" not in COMMAND_GROUPS
        group = get_command(snapshots)
        assert sorted(group.commands) == ["agents", "sandboxes"]
        assert sorted(group.commands["sandboxes"].commands) == [
            "create",
            "ls",
            "rm",
        ]
        assert sorted(group.commands["agents"].commands) == ["ls"]

    def test_the_datalayer_cli_carries_every_group_of_the_agent_cli(self) -> None:
        from typer.main import get_command

        from agent_runtimes.__main__ import app
        from agent_runtimes.reactor_extension import (
            plugin,
            register_agent_cli_plugins,
        )

        host = typer.Typer(name="datalayer")
        plugin()[1].provide_cli(host)
        hosted = set(get_command(host).commands)
        # What other distributions add to `agent` (`agent shield`, `agent
        # ready`) they add to `datalayer` themselves: not this plugin's to carry.
        others = typer.Typer(name="others")
        others.command("placeholder")(lambda: None)
        register_agent_cli_plugins(others)
        brought = set(get_command(others).commands) - {"placeholder"}
        from agent_runtimes.cli_groups import LAZY

        # The groups `agent` loads as they run, and any it holds at once.
        agent_groups = {
            name for name, (_, attribute, _) in LAZY.items() if attribute == "app"
        } | {
            name
            for name, command in get_command(app).commands.items()
            if hasattr(command, "commands") and name != "chat"
        }
        assert agent_groups - hosted - brought == set()


def test_about_is_a_built_in_command_without_the_eggs() -> None:
    """`/about` shows the animation `agent about` does, eggs or not."""
    from agent_runtimes.chat.commands import build_registry

    registry = build_registry(
        cast("CliTux", SimpleNamespace()), eggs=False, discover=False
    )
    assert "about" in registry.names()


def test_codemode_is_its_command_name() -> None:
    """/codemode toggles codemode; /codemode-toggle is no command."""
    from agent_runtimes.chat.commands import codemode

    assert codemode.NAME == "codemode"
    assert codemode.ALIASES == []
    assert codemode.SHORTCUT == "escape o"


def test_export_is_its_command_name() -> None:
    """/export exports the context; /context-export is no command."""
    from agent_runtimes.chat.commands import export

    assert export.NAME == "export"
    assert export.ALIASES == []


def test_snapshots_agents_ls_lists_the_runtimes_held_by_a_criu_pause(
    monkeypatch,
) -> None:
    """`snapshots agents ls` reads `GET /runtimes` (no `/runtime-checkpoints` route exists) and keeps the runtimes
    whose `pause` is a CRIU one."""
    from typer.testing import CliRunner

    from agent_runtimes.commands import checkpoints

    asked: list[str] = []
    runtimes = [
        {
            "uid": "01JCRIU",
            "phase": "paused",
            "pause": {"mode": "criu", "checkpointUid": "01CKPT"},
        },
        {"uid": "01JLIGHT", "phase": "paused", "pause": {"mode": "light"}},
        {"uid": "01JRUNNING", "phase": "running", "pause": {}},
    ]

    def fetch(path: str, **_: object) -> dict:
        asked.append(path)
        return {"runtimes": runtimes}

    monkeypatch.setattr(checkpoints, "_fetch_api", fetch)
    result = CliRunner().invoke(checkpoints.app, ["ls"], terminal_width=200)

    assert result.exit_code == 0, result.output
    assert asked == ["/runtimes"]
    assert "01JCRIU" in result.output and "01CKPT" in result.output
    assert "01JLIGHT" not in result.output and "01JRUNNING" not in result.output
