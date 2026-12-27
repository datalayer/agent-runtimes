# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent` draws its welcome before the heavy imports, with nothing asked of the network."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from agent_runtimes.chat import welcome
from agent_runtimes.main import draws_banner_first


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--local"],
        ["--cloud", "--env", "ai-agents-env", "-m", "30"],
        ["--runtime=01m93"],
        ["--resume", ""],
        ["-c", "--keep"],
        ["-a", "crawler"],
        ["--spec=crawler", "--local"],
        ["--resume", "01AGENT:01SESSION", "--welcomed", "--offered"],
        ["--welcomed"],
    ],
)
def test_the_interactive_start_draws_the_banner_first(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["/usr/bin/agent"])
    assert draws_banner_first(arguments)


@pytest.mark.parametrize(
    "arguments",
    [
        ["sessions"],
        ["--help"],
        ["--version"],
        ["--prompt", "/models"],
        ["--harness", "codex"],
        ["What is Python?"],
        ["--env"],
        ["--iam-url", "https://x"],
        ["--preamble-matrix"],
    ],
)
def test_anything_else_goes_the_long_way(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["/usr/bin/agent"])
    assert not draws_banner_first(arguments)


def test_agent_runtimes_prints_help_and_draws_no_banner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "argv", ["/usr/bin/agent-runtimes"])
    assert not draws_banner_first([])


def test_the_iam_is_the_one_the_client_resolves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datalayer_core.utils.urls import DatalayerURLs

    monkeypatch.delenv("DATALAYER_IAM_URL", raising=False)
    assert welcome.iam_url() == DatalayerURLs.from_environment().iam_url
    monkeypatch.setenv("DATALAYER_IAM_URL", "https://iam.example/")
    assert welcome.iam_url() == DatalayerURLs.from_environment().iam_url


def test_the_name_is_remembered_for_its_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(welcome, "remembered_path", lambda: tmp_path / "welcome.json")
    assert welcome.remembered_name("key-1") is None
    welcome.remember_name("key-1", "Eric Charles")
    assert welcome.remembered_name("key-1") == "Eric Charles"
    # Another key (another person signed in): looked up again.
    assert welcome.remembered_name("key-2") is None
    assert "key-1" not in (tmp_path / "welcome.json").read_text()


def test_the_banner_is_drawn_from_what_is_remembered(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from io import StringIO

    from rich.console import Console

    out = StringIO()
    monkeypatch.setattr(welcome, "remembered_path", lambda: tmp_path / "welcome.json")
    monkeypatch.setattr(welcome, "key", lambda: "key-1")
    monkeypatch.setattr(welcome, "drawn", False)
    refreshed: list[str] = []
    monkeypatch.setattr(welcome, "refresh_name_later", refreshed.append)
    monkeypatch.setattr(
        "rich.console.Console", lambda: Console(file=out, width=120, color_system=None)
    )
    # Never greeted with this key: the long way, which looks the name up.
    assert welcome.draw_first() is False and out.getvalue() == ""
    welcome.remember_name("key-1", "Eric Charles")
    assert welcome.draw_first() is True and welcome.drawn
    drawn = out.getvalue()
    assert "Welcome back Eric Charles!" in drawn
    assert "/context context usage" in drawn and "/ all commands" in drawn
    # No box around it.
    assert not set(drawn) & set("╭╮╰╯│")
    assert "AI agents for teams" in drawn
    # Looked up again behind the start, for the next one.
    assert refreshed == ["key-1"]


def test_gone_on_with_from_a_pick_the_banner_is_not_drawn_a_second_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from io import StringIO

    from rich.console import Console

    def never(*args: object) -> str:
        raise AssertionError("nothing is read for a welcome already on the screen")

    out = StringIO()
    address = "01MAVTJ536ESQ995ENYBKW7ENX:01MAVV7J2ZE8EYTS0GP0Z21XBB"
    monkeypatch.setattr(welcome, "key", never)
    monkeypatch.setattr(welcome, "remembered_name", never)
    monkeypatch.setattr(welcome, "refresh_name_later", never)
    monkeypatch.setattr(welcome, "drawn", False)
    monkeypatch.setattr(
        "rich.console.Console", lambda: Console(file=out, width=120, color_system=None)
    )
    monkeypatch.setattr(sys, "argv", ["agent", "--resume", address, "--welcomed"])
    assert welcome.draw_first(welcomed=True) is True and welcome.drawn
    # Only what is new: what is gone on with, then a blank line.
    assert [line.rstrip() for line in out.getvalue().splitlines()] == [
        "  ↻ Resuming session …Z21XBB of agent …KW7ENX",
        "",
    ]
    # Once in this process: the chat, told the same, adds nothing.
    welcome.draw_gone_on(Console(file=out, width=120, color_system=None), address)
    assert out.getvalue().count("Resuming") == 1


def test_gone_on_with_nothing_resumed_nothing_is_drawn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from io import StringIO

    from rich.console import Console

    out = StringIO()
    console = Console(file=out, width=120, color_system=None)
    monkeypatch.setattr(welcome, "drawn", False)
    welcome.draw_gone_on(console)
    assert out.getvalue() == "" and welcome.drawn
    # An agent alone: a new session on it.
    monkeypatch.setattr(welcome, "drawn", False)
    welcome.draw_gone_on(console, "01MAVTJ536ESQ995ENYBKW7ENX")
    assert [line.rstrip() for line in out.getvalue().splitlines()] == [
        "  ↻ Opening a new session on agent …KW7ENX",
        "",
    ]


def test_the_entry_point_tells_the_banner_it_is_on_the_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import agent_runtimes.main as entry

    drawn: list[bool] = []
    monkeypatch.setattr(
        welcome, "draw_first", lambda welcomed=False: drawn.append(welcomed)
    )
    monkeypatch.setitem(
        sys.modules, "agent_runtimes.__main__", type(sys)("agent_runtimes.__main__")
    )
    sys.modules["agent_runtimes.__main__"].app = lambda: None  # type: ignore[attr-defined]
    monkeypatch.setattr(sys, "argv", ["/usr/bin/agent", "--resume", "01A:01S"])
    entry.main()
    monkeypatch.setattr(
        sys, "argv", ["/usr/bin/agent", "--resume", "01A:01S", "--welcomed"]
    )
    entry.main()
    # From the shell the banner is drawn; from a pick it is not drawn again.
    assert drawn == [False, True]


def test_signed_out_the_banner_says_sign_in() -> None:
    # The welcome greets; how to sign in is said under it.
    assert welcome.welcome_lines(False, "eric") == ["Welcome!"]
    from io import StringIO

    from rich.console import Console

    out = StringIO()
    console = Console(file=out, width=140, color_system=None)
    welcome.draw(console, ["Welcome!"], "~/here", welcome.SIGN_IN_NOTE)
    said = [line.strip() for line in out.getvalue().splitlines() if line.strip()]
    # The greeting beside the mark; how to sign in is the last line, under the commands.
    assert any(line.endswith("Welcome!") for line in said[:4])
    assert said[-1] == welcome.SIGN_IN_NOTE
    assert "/ all commands" in said[-2]


def test_the_entry_point_imports_nothing_heavy() -> None:
    probe = (
        "import sys; sys.argv = ['agent']; import agent_runtimes.main, "
        "agent_runtimes.chat.welcome; heavy = [m for m in ('pydantic_ai', "
        "'datalayer_core', 'boto3', 'httpx', 'agent_runtimes.__main__', "
        "'agent_runtimes.transports') if m in sys.modules]; print(heavy)"
    )
    done = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == "[]"
