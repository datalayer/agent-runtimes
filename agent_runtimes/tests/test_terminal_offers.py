# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What the terminal offers, and what it is built with.

Two things the terminal got wrong once and should not get wrong again: the
models it says may be picked, and the attributes its own constructor sets.
"""

from __future__ import annotations

import re
from pathlib import Path

from rich.text import Text

import agent_runtimes
from agent_runtimes.chat.banner import (
    AGENT_VERSION,
    AGENT_WORDMARK,
    AGENT_WORDMARK_VERB,
    GOODBYE_MESSAGE,
    TOKENS_DOWN,
    TOKENS_UP,
)
from agent_runtimes.chat.cli import _available_model_ids_by_env, _quiet_the_logs
from agent_runtimes.chat.tux import CliTux
from agent_runtimes.specs.models import is_chat_model, list_models

CHAT_DIR = Path(__file__).resolve().parent.parent / "chat"


class TestModelsOffered:
    def test_a_model_switched_off_in_the_catalogue_is_not_offered(self) -> None:
        offered_ids, lines, total = _available_model_ids_by_env()
        # The terminal is a chat: it offers the chat models the catalogue has
        # available, and leaves the typed-decision models (Jev) out.
        enabled = {
            model.id
            for model in list_models()
            if model.available and is_chat_model(model)
        }
        disabled = {model.id for model in list_models() if not model.available}
        decision = {model.id for model in list_models() if not is_chat_model(model)}

        assert total == len(enabled)
        assert offered_ids <= enabled
        # The line the terminal prints names none of the switched-off ones.
        printed = " ".join(lines)
        for model_id in disabled | decision:
            assert model_id not in offered_ids
            assert model_id not in printed

    def test_the_catalogue_has_something_switched_off_to_check_against(self) -> None:
        # Otherwise the test above passes by having nothing to exclude.
        assert any(not model.available for model in list_models())

    def test_an_embedding_model_is_neither_a_chat_nor_a_decision_model(self) -> None:
        # Titan turns texts into vectors (what memories are embedded with
        # through ai-inference): no chat runs on it, and no decision asks it.
        from agent_runtimes.models.offered import _catalogue_ids, decision_refusal
        from agent_runtimes.specs.models import get_model, is_decision_model

        for model_id in (
            "bedrock:amazon.titan-embed-text-v1",
            "bedrock:amazon.titan-embed-text-v2:0",
        ):
            spec = get_model(model_id)
            assert spec is not None and spec.pricing is not None
            assert not is_chat_model(spec)
            assert not is_decision_model(spec)
            assert decision_refusal(model_id, switch=False) is None
            assert _catalogue_ids([model_id], decisions=False) == []
            assert _catalogue_ids([model_id], decisions=True) == []
            offered_ids, _, _ = _available_model_ids_by_env()
            assert model_id not in offered_ids


class TestTerminalConstruction:
    def test_the_terminal_carries_its_prompt_session(self) -> None:
        # The tail of `__init__` once fell inside a property, under its own
        # `return`, so these were never set and the first keystroke raised
        # `'CliTux' object has no attribute 'prompt_session'`.
        tux = CliTux(
            agent_url="http://127.0.0.1:1/agent",
            server_url="http://127.0.0.1:1",
            agent_id="chat",
        )
        assert tux.prompt_session is None  # built on first use, but present
        assert tux.prompt_style is not None

    def test_no_statement_sits_after_a_return_in_the_terminal(self) -> None:
        # How that happened: an insertion split the constructor in two. Dead
        # code after a `return` is the shape of the bug, not just its cause.
        source = (CHAT_DIR / "tux.py").read_text()
        for block in re.findall(
            r"\n        return .*\n((?:        [^\n]*\n|\n)*)", source
        ):
            assert not [
                line
                for line in block.splitlines()
                if line.strip() and not line.strip().startswith("#")
            ], block


class TestWordmark:
    def test_the_terminal_writes_the_librarys_name(self) -> None:
        assert AGENT_WORDMARK == "Agent Runtimes"

    def test_the_title_is_the_first_line_of_the_welcome_and_bare_in_about(
        self,
    ) -> None:
        from io import StringIO

        from rich.console import Console

        from agent_runtimes.chat.animations.about import _about_panel, about_tagline
        from agent_runtimes.chat.welcome import draw

        out = StringIO()
        console = Console(file=out, width=120, color_system=None)
        draw(console, ["Welcome!"], "~/here")
        lines = out.getvalue().splitlines()
        # No box: the greeting beside the mark's second row, the title (written as
        # the library's name) a row below it, beside the mark's last row.
        assert lines[0].strip() == ""
        assert lines[1].strip() == "▄▄▄▄▄▄"
        assert "Welcome!" in lines[2]
        assert lines[3].strip() == "▄▄▄▄▄▄"
        assert lines[4].startswith("  ▀    ▀")
        assert f"Agent Runtimes {AGENT_VERSION} by Datalayer" in lines[4]
        # What it is and where it runs come under the mark.
        assert lines[6].strip() == "AI agents for teams · https://datalayer.ai"
        # A thin rule between what it is (or what is resumed) and the folder.
        assert set(lines[7].strip()) == {"─"}
        assert lines[8].strip() == "~/here"

        # Going on with a session: the line under the mark says which, in place of what Datalayer is.
        out = StringIO()
        draw(
            Console(file=out, width=120, color_system=None),
            ["Welcome!"],
            "~/here",
            "",
            "01MAEJFMZ6YVEHK2002G189BVZ:01MAEJVXP47T85SPFMJAQX1EM3",
        )
        resumed = out.getvalue().splitlines()
        # A session that runs is connected to; only a paused one is resumed.
        assert resumed[6].strip() == "↻ Connecting session …QX1EM3 of agent …189BVZ"
        from agent_runtimes.chat.welcome import resumes, resuming_words

        assert resuming_words("A:B", paused=True)[0] == "Resuming"
        assert resuming_words("A:B")[0] == "Connecting"
        assert resumes(["--resume", "A:B"]) and resumes(["--resume=A:B"])
        assert not resumes(["--connect", "A:B"]) and not resumes(["--local"])
        assert "Collaborative AI agents" not in out.getvalue()
        out = StringIO()
        draw(
            Console(file=out, width=120, color_system=None),
            ["Welcome!"],
            "~/here",
            "",
            "01MAEJFMZ6YVEHK2002G189BVZ",
        )
        assert "↻ Opening a new session on agent …189BVZ" in out.getvalue()
        lines = out.getvalue().splitlines()
        assert "AGENT RUNTIMES" not in out.getvalue()
        # No box: the one line of ─ is the thin rule above the folder.
        assert not any(set(line) & set("╭╮╰╯│") for line in lines)
        assert sum(1 for line in lines if "─" in line) == 1

        out = StringIO()
        Console(file=out, width=80, color_system=None).print(
            _about_panel(Text.from_markup(about_tagline()))
        )
        lines = out.getvalue().splitlines()
        # The about page has no box: its name and version come after
        # "Work with your team in the same agent session with a policy" and a blank line.
        at = lines.index("Work with your team in the same agent session with a policy")
        assert lines[at + 1] == ""
        assert lines[at + 2] == f"Agent Runtimes {AGENT_VERSION}"
        assert lines[0] == "AI agents for teams"
        assert not any(set(line) & set("╭╮╰╯│") for line in lines)

    def test_the_wordmark_is_written_in_one_place(self) -> None:
        for path in CHAT_DIR.rglob("*.py"):
            assert "AGENT ⟳" not in path.read_text(), path

    def test_no_boxed_banner_is_left(self) -> None:
        # The start draws the welcome panel alone: the boxed banner, its
        # "Powered by" line and its flags are gone.
        from agent_runtimes.chat import banner

        for gone in (
            "BANNER",
            "show_banner",
            "matrix_rain_banner",
            "spinning_animation",
        ):
            assert not hasattr(banner, gone), gone
        assert "Powered by Datalayer" not in (CHAT_DIR / "banner.py").read_text()
        for path in CHAT_DIR.rglob("*.py"):
            source = path.read_text()
            assert '"--banner' not in source and '"--splash"' not in source, path


class TestWelcomeAnimations:
    def test_matrix_and_gif_play_under_the_welcome_panel(self, monkeypatch) -> None:
        import sys

        from agent_runtimes.chat import animations
        from agent_runtimes.chat.tux import CliTux

        played: list[str] = []

        async def rain(console) -> None:
            played.append("matrix")

        async def hole(console) -> None:
            played.append("gif")

        monkeypatch.setattr(animations, "rain_animation", rain)
        monkeypatch.setattr(animations, "gif_animation", hole)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
        monkeypatch.setattr(CliTux, "_welcome_drawn", False)
        monkeypatch.setattr(CliTux, "welcome_animations", ("matrix", "gif"))
        tux = CliTux.__new__(CliTux)
        tux.console = None
        tux.output = "markdown"
        drawn: list[str] = []
        monkeypatch.setattr(CliTux, "_draw_welcome", lambda self: drawn.append("panel"))
        tux.show_welcome()
        assert drawn == ["panel"] and played == ["matrix", "gif"]
        # Once: a second welcome draws and plays nothing.
        tux.show_welcome()
        assert drawn == ["panel"] and played == ["matrix", "gif"]

    def test_nothing_plays_unasked(self, monkeypatch) -> None:
        from agent_runtimes.chat.tux import CliTux

        assert CliTux.welcome_animations == ()

    def test_the_flags_are_preamble_matrix_and_preamble_gif(self) -> None:
        # --preamble-matrix and --preamble-gif, not --matrix and --gif (the user, 5 December 2026).
        for path in (CHAT_DIR / "cli.py", CHAT_DIR.parent / "__main__.py"):
            source = path.read_text()
            assert '"--preamble-matrix"' in source and '"--preamble-gif"' in source
            assert '"--matrix"' not in source and '"--gif"' not in source


class TestVersionShown:
    def test_the_terminal_shows_the_version_of_the_library_it_is_part_of(self) -> None:
        assert AGENT_VERSION == agent_runtimes.__version__

    def test_no_version_is_typed_into_a_panel_title(self) -> None:
        for path in CHAT_DIR.rglob("*.py"):
            source = path.read_text()
            assert "0.0.2" not in source, path
            assert "{AGENT_WORDMARK} 0." not in source, path


class TestGoodbye:
    def test_it_keeps_going(self) -> None:
        assert AGENT_WORDMARK_VERB == "GOING"
        assert AGENT_WORDMARK_VERB in GOODBYE_MESSAGE
        assert "\u27f3" not in GOODBYE_MESSAGE
        assert "looping" not in GOODBYE_MESSAGE
        # The bars sit with the name at the end, not in front of the line.
        assert GOODBYE_MESSAGE.startswith("Keep ")
        assert GOODBYE_MESSAGE.endswith("\u2630 Datalayer")


class TestUsageDirection:
    def test_the_token_counts_say_which_way_they_went(self) -> None:
        assert (TOKENS_UP, TOKENS_DOWN) == ("\u25b2", "\u25bc")
        for name in ("tux.py", "commands/status.py"):
            source = (CHAT_DIR / name).read_text()
            assert "TOKENS_UP" in source and "TOKENS_DOWN" in source, name
            # The words the arrows replaced are gone from the counts.
            assert " in / " not in source, name
            assert " out)" not in source and " out · " not in source, name


class TestShortcuts:
    def test_no_two_commands_claim_the_same_key(self) -> None:
        # Three of them claimed `escape l`, so two were never bound at all
        # and the terminal warned about it on every start.
        tux = CliTux(
            agent_url="http://127.0.0.1:1/agent",
            server_url="http://127.0.0.1:1",
            agent_id="chat",
        )
        claimed: dict[str, list[str]] = {}
        for spec in tux.command_registry:
            shortcut = getattr(spec, "shortcut", None)
            if shortcut:
                claimed.setdefault(shortcut, []).append(spec.name)
        clashes = {key: names for key, names in claimed.items() if len(names) > 1}
        assert not clashes, clashes


class TestQuietTerminal:
    def test_library_logging_stays_out_of_the_conversation(self) -> None:
        import logging

        before = {
            name: logging.getLogger(name).level for name in ("", "httpx", "httpcore")
        }
        try:
            logging.getLogger().setLevel(logging.INFO)
            _quiet_the_logs(debug=False)
            assert logging.getLogger("httpx").getEffectiveLevel() >= logging.ERROR
            assert logging.getLogger().getEffectiveLevel() >= logging.ERROR

            _quiet_the_logs(debug=True)
            assert logging.getLogger().getEffectiveLevel() == logging.DEBUG
        finally:
            for name, level in before.items():
                logging.getLogger(name).setLevel(level)


class TestNoEchoOfItsOwnTurn:
    def test_the_terminal_tells_the_sync_about_the_reply_it_showed(self) -> None:
        # The sync reads the shared history back; a reply this end already
        # printed would otherwise be announced again as news from the browser.
        source = (CHAT_DIR / "tux.py").read_text()
        assert "self.sync.note_local(response_text)" in source


def test_the_easter_eggs_say_they_are_eggs() -> None:
    """/egg-matrix plays the Matrix rain and /egg-gif the black hole: no /matrix,
    /gif or /rain."""
    from agent_runtimes.chat.commands import gif, matrix
    from agent_runtimes.chat.tux import RUNS_WITHOUT_RUNTIME

    assert matrix.NAME == "egg-matrix" and matrix.ALIASES == []
    assert gif.NAME == "egg-gif" and gif.ALIASES == []
    assert {"egg-matrix", "egg-gif"} <= RUNS_WITHOUT_RUNTIME
    assert not {"matrix", "gif"} & RUNS_WITHOUT_RUNTIME
    assert not (CHAT_DIR / "commands" / "rain.py").exists()


class TestResumedSession:
    def test_the_word_after_resume_is_what_is_gone_on_with(self) -> None:
        from agent_runtimes.chat.welcome import resuming_of

        assert resuming_of(["--cloud", "--resume", "A:B"]) == "A:B"
        assert resuming_of(["--resume=A:B"]) == "A:B"
        assert resuming_of(["--connect", "A:B"]) == "A:B"
        assert resuming_of(["--connect=A"]) == "A"
        # The picker (`--resume` with nothing after it) and a plain start resume nothing.
        assert resuming_of(["--resume", ""]) == ""
        assert resuming_of(["--local"]) == ""

    def test_the_session_is_said_on_one_line_once_read(self) -> None:
        from datetime import datetime, timedelta, timezone
        from io import StringIO

        from rich.console import Console

        from agent_runtimes.agent.paused import Paused
        from agent_runtimes.chat.welcome import say_session, session_card

        now = datetime.now(timezone.utc)
        row = Paused(
            uid="01S",
            kind="agent",
            agent="bills-reviewer",
            name="les sociétés\nsont disponibles ?",
            where="cloud",
            started_at=(now - timedelta(hours=4)).isoformat(),
            turns=1,
            agentspec_name="Bills Reviewer",
            state="open",
        )
        assert [said for said, _ in session_card(row, now)] == [
            "les sociétés sont disponibles ?",
            "open",
            "4h",
            "1 turn",
            "Bills Reviewer",
            "on Datalayer",
        ]
        out = StringIO()
        say_session(Console(file=out, width=120, color_system=None), row)
        assert out.getvalue().splitlines()[0].strip() == (
            "● les sociétés sont disponibles ? · open · 4h · 1 turn · Bills Reviewer · on Datalayer"
        )
