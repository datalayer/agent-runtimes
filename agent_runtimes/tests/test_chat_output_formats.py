# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent`'s answers: Markdown drawn, the tools' displays drawn, and -o plain/json/yaml."""

from __future__ import annotations

import io
import json
import re
from datetime import date, timedelta
from typing import Any

import pytest
import yaml
from ag_ui.core import EventType
from rich.console import Console

from agent_runtimes.chat.output import OUTPUT_FORMATS, output_format
from agent_runtimes.chat.tux import CliTux
from agent_runtimes.displays.tool_displays import (
    ToolDisplay,
    display_of,
    render_display,
)
from agent_runtimes.transports.clients.ag_ui_client import AGUIEvent

TODAY = date.today()
LATE = (TODAY - timedelta(days=12)).isoformat()
LATER = (TODAY + timedelta(days=20)).isoformat()

#: What the gateway's `odoo_accounting_show_invoices` answers: Odoo's own rows.
INVOICES = {
    "shown": "invoices",
    "which": "open",
    "company": "Sample Pharmacy",
    "as_of": TODAY.isoformat(),
    "invoices": [
        {
            "id": 41,
            "name": "BILL/2026/0041",
            "move_type": "in_invoice",
            "partner_id": [7, "Sample Wholesaler"],
            "invoice_date": "2026-11-02",
            "invoice_date_due": LATE,
            "currency_id": [1, "EUR"],
            "amount_total": 1250.5,
            "amount_residual": 1250.5,
            "state": "posted",
            "payment_state": "not_paid",
        },
        {
            "id": 42,
            "name": "/",
            "move_type": "in_invoice",
            "partner_id": [8, "Sample Distributor"],
            "invoice_date": False,
            "invoice_date_due": LATER,
            "currency_id": [1, "EUR"],
            "amount_total": 300.0,
            "amount_residual": 300.0,
            "state": "draft",
            "payment_state": "not_paid",
        },
    ],
    "more": False,
}

ANSWER = (
    "Voici les factures ouvertes :\n\n"
    "| Numéro | Fournisseur | Montant |\n|---|---|---|\n"
    "| BILL/2026/0041 | **Sample Wholesaler** | 1 250,50 € |\n\n"
    "Une facture est en **retard**.\n"
)


def _console(terminal: bool) -> Console:
    return Console(
        file=io.StringIO(),
        force_terminal=terminal,
        width=140,
        height=40,
        color_system=None,
        soft_wrap=not terminal,
    )


def _drawn(renderable: Any) -> str:
    console = _console(terminal=False)
    console.print(renderable)
    assert isinstance(console.file, io.StringIO)
    return console.file.getvalue()


def _tux(output: str | None, terminal: bool = True) -> CliTux:
    made = CliTux(
        agent_url="http://runtime/api/v1/ag-ui/chat/",
        server_url="http://runtime",
        agent_id="chat",
        output=output,
    )
    made.console = _console(terminal)
    made._stderr_console = _console(False)
    return made


def _out(console: Console) -> str:
    assert isinstance(console.file, io.StringIO)
    return console.file.getvalue()


class RecordedTurn:
    """The AG-UI client, as `send_message` runs it: a recorded turn, streamed."""

    def __init__(self, events: list[tuple[EventType, dict[str, Any]]]) -> None:
        self.events = events

    async def run(self, message: str, **kwargs: Any):
        for kind, data in self.events:
            yield AGUIEvent(type=kind, data=data)


def _turn() -> RecordedTurn:
    """A call of the invoices card, then an answer with a Markdown table."""
    return RecordedTurn(
        [
            (EventType.RUN_STARTED, {}),
            (
                EventType.TOOL_CALL_START,
                {"toolCallId": "c1", "toolCallName": "odoo_accounting_show_invoices"},
            ),
            (EventType.TOOL_CALL_ARGS, {"toolCallId": "c1", "delta": '{"which": '}),
            (EventType.TOOL_CALL_ARGS, {"toolCallId": "c1", "delta": '"open"}'}),
            (EventType.TOOL_CALL_END, {"toolCallId": "c1"}),
            (
                EventType.TOOL_CALL_RESULT,
                {"toolCallId": "c1", "content": json.dumps(INVOICES)},
            ),
            *(
                (EventType.TEXT_MESSAGE_CONTENT, {"delta": ANSWER[i : i + 9]})
                for i in range(0, len(ANSWER), 9)
            ),
            (EventType.RUN_FINISHED, {}),
            (EventType.CUSTOM, {"inputTokens": 1200, "outputTokens": 80}),
        ]
    )


# ---- The displays ----------------------------------------------------------


def test_the_ag_ui_result_is_read_from_its_content():
    event = AGUIEvent(
        type=EventType.TOOL_CALL_RESULT, data={"toolCallId": "c1", "content": "42"}
    )
    assert event.tool_result == "42"


def test_an_invoices_card_is_drawn_as_a_table_with_its_totals():
    shown = display_of(json.dumps(INVOICES))
    assert shown is not None and shown.kind == "invoices"
    drawn = _drawn(render_display(shown))
    assert "Invoices · Sample Pharmacy · open" in drawn
    for heading in ("Number", "Partner", "Due", "Total", "Still due", "State", "Late"):
        assert heading in drawn
    assert "BILL/2026/0041" in drawn and "Sample Wholesaler" in drawn
    assert "1,250.50 EUR" in drawn and "12 d" in drawn
    # Odoo's unnumbered draft, and the totals summed here.
    assert "(draft)" in drawn and "Draft" in drawn
    assert "2 invoices" in drawn
    assert "still due 1,250.50 EUR" in drawn
    assert "1 overdue (1,250.50 EUR)" in drawn
    assert "1 draft to approve (300.00 EUR)" in drawn
    # The overdue bill comes first.
    assert drawn.index("BILL/2026/0041") < drawn.index("Sample Distributor")


def test_a_card_of_another_kind_is_a_panel_of_its_fields_and_tables():
    shown = display_of(
        json.dumps(
            {
                "shown": "trial-balance",
                "currency": "EUR",
                "balanced": True,
                "accounts": [
                    {"code": "400000", "name": "Suppliers", "debit": 0, "credit": 50.0},
                    {"code": "604000", "name": "Purchases", "debit": 50.0, "credit": 0},
                ],
            }
        )
    )
    assert shown is not None
    drawn = _drawn(render_display(shown))
    assert "Trial balance" in drawn and "Currency" in drawn and "EUR" in drawn
    assert "Balanced" in drawn and "yes" in drawn
    assert "Code" in drawn and "604000" in drawn and "Purchases" in drawn


def test_a_reactor_display_draws_its_text_and_data():
    result = {
        "type": "pap-sign-in",
        "text": "Sign in at the page to go on.",
        "_meta": {
            "reactor.ui/display": {
                "type": "pap-sign-in",
                "version": 1,
                "id": "d1",
                "text": "Sign in at the **page** to go on.",
                "data": {"page": "https://example.test/device", "code": "ABCD-EFGH"},
            }
        },
    }
    shown = display_of(json.dumps(result))
    assert shown is not None and shown.kind == "pap-sign-in"
    drawn = _drawn(render_display(shown))
    assert "Sign in at the page to go on." in drawn
    assert "https://example.test/device" in drawn and "ABCD-EFGH" in drawn


def test_a_display_with_nothing_to_show_says_so_and_a_refused_card_is_still_drawn():
    assert "Nothing to show." in _drawn(render_display(ToolDisplay(kind="scenes")))
    # Invoices the card cannot read (another company's) fall back to the panel.
    other = display_of(
        json.dumps(
            {
                **INVOICES,
                "invoices": [{**INVOICES["invoices"][0], "company": "Another Company"}],
            }
        )
    )
    assert other is not None
    drawn = _drawn(render_display(other))
    assert "Invoices" in drawn and "Another" in drawn and "1,250.50" in drawn
    # An empty list of invoices is said.
    empty = {**INVOICES, "invoices": []}
    assert "No invoices to show." in _drawn(
        render_display(ToolDisplay(kind="invoices", data=empty))
    )


def test_an_answer_that_shows_nothing_is_no_display():
    assert display_of("Refused: the invoices were not shown (…).") is None
    assert display_of(json.dumps({"rows": [1, 2]})) is None
    assert display_of(json.dumps([1, 2])) is None


# ---- A turn, in each output ------------------------------------------------


@pytest.mark.asyncio
async def test_markdown_draws_the_answer_s_table_and_the_card():
    made = _tux("markdown")
    made._agui_client = _turn()
    await made.send_message("liste les factures ouvertes en tableau")
    drawn = _out(made.console)
    # The card, under its tool's line.
    assert "✓ shown: invoices" in drawn
    assert "Invoices · Sample Pharmacy" in drawn and "1 draft to approve" in drawn
    # The answer's Markdown drawn: no pipes-and-dashes row, no asterisks.
    answer = drawn[drawn.index("Voici") :]
    assert "|---|" not in answer and "**" not in answer
    assert "Sample Wholesaler" in answer and "retard" in answer
    assert "1/1 tools executed" in drawn


@pytest.mark.asyncio
async def test_plain_writes_the_text_as_it_comes_and_draws_the_card():
    made = _tux("plain")
    made._agui_client = _turn()
    await made.send_message("open invoices")
    drawn = _out(made.console)
    assert ANSWER.strip() in drawn
    assert "Invoices · Sample Pharmacy" in drawn


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ["json", "yaml"])
async def test_json_and_yaml_say_each_turn_whole_and_alone(output: str):
    made = _tux(output, terminal=False)
    made._agui_client = _turn()
    await made.send_message("open invoices")
    await made.send_message("again")
    said = _out(made.console)
    if output == "json":
        turns = [json.loads(line) for line in said.splitlines() if line.strip()]
    else:
        turns = list(yaml.safe_load_all(said))
    assert len(turns) == 2
    turn = turns[0]
    assert turn["message"] == "open invoices"
    assert turn["text"] == ANSWER
    [call] = turn["tool_calls"]
    assert call["name"] == "odoo_accounting_show_invoices"
    assert call["args"] == {"which": "open"}
    assert call["result"]["company"] == "Sample Pharmacy"
    assert call["status"] == "complete"
    [display] = turn["displays"]
    assert display["kind"] == "invoices" and display["tool_call_id"] == "c1"
    assert display["data"]["invoices"][0]["name"] == "BILL/2026/0041"
    assert turn["usage"]["input_tokens"] == 1200
    assert turn["usage"]["output_tokens"] == 80
    assert turn["error"] is None
    # Progress went to standard error, never between the objects.
    assert "tools executed" in _out(made._stderr_console)
    assert "tools executed" not in said


def test_the_default_is_markdown_on_a_terminal_and_plain_elsewhere(monkeypatch):
    monkeypatch.setattr("sys.stdout.isatty", lambda: False)
    assert _tux(None).output == "plain"
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    assert _tux(None).output == "markdown"


def test_an_unknown_format_is_refused_in_a_sentence():
    assert output_format(" JSON ") == "json"
    with pytest.raises(ValueError, match="no output format 'xml'"):
        output_format("xml")
    with pytest.raises(ValueError, match="markdown, plain, json, yaml"):
        CliTux(agent_url="http://runtime/api/v1/ag-ui/chat/", output="md")


@pytest.mark.asyncio
async def test_slash_output_switches_and_refuses():
    made = _tux("markdown")
    assert await made.run_line("/output json")
    assert made.output == "json"
    assert "● Output: json" in _out(made.console)
    assert not await made.run_line("/output xml")
    assert made.output == "json"
    assert made.last_error is not None
    assert "There is no output format 'xml'" in made.last_error
    assert "markdown, plain, json, yaml" in made.last_error
    assert await made.run_line("/output")
    assert "/output <format> switches" in _out(made.console)


def test_output_is_offered_in_help_with_its_formats():
    made = _tux("markdown")
    spec = made.commands["output"]
    assert spec.group == "Session"
    assert [arg.resolve_choices() for arg in spec.args] == [OUTPUT_FORMATS]


def test_agent_output_refuses_an_unknown_format_and_a_query_before_anything_starts():
    from typer.testing import CliRunner

    from agent_runtimes.chat.cli import app

    def said(output: str) -> str:
        # As read: without the colours CI forces, nor the error panel's borders.
        return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", output).replace("│", " ").split())

    refused = CliRunner().invoke(app, ["-o", "xml"])
    assert refused.exit_code == 2
    assert "There is no output format 'xml'" in said(refused.output)
    query = CliRunner().invoke(app, ["--output", "json", "hello"])
    assert query.exit_code == 2
    assert "give the line with --prompt" in said(query.output)


# ---- The review of the outputs (agent-runtimes#194) ------------------------


def _read(text: str) -> str:
    """What a person reads: without the colours CI forces (FORCE_COLOR=1)."""
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)


def _coloured(terminal: bool = True) -> Console:
    return Console(
        file=io.StringIO(),
        force_terminal=terminal,
        width=140,
        height=40,
        color_system="truecolor",
    )


@pytest.fixture
def welcome_undrawn(monkeypatch):
    """The welcome not drawn yet in this process, its greeting asked of nobody."""
    from agent_runtimes.chat import welcome

    monkeypatch.setattr(CliTux, "_welcome_drawn", False)
    monkeypatch.setattr(welcome, "drawn", False)
    monkeypatch.setattr(CliTux, "_get_display_name", lambda self: "Tester")


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ["json", "yaml"])
async def test_json_and_yaml_draw_the_welcome_and_the_start_on_standard_error(
    output: str, welcome_undrawn, monkeypatch
):
    from agent_runtimes.chat.commands import models

    async def nothing(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(models, "prefetch", nothing)
    made = _tux(output, terminal=False)
    made.startup_message = "● Agent Sample is started and ready"
    monkeypatch.setattr(made, "chat_loop", nothing)
    await made.run()
    assert _out(made.console) == ""
    said = _read(_out(made._stderr_console))
    assert "AI agents for teams" in said
    assert "Agent Sample is started and ready" in said


@pytest.mark.asyncio
async def test_markdown_still_draws_the_welcome_and_the_start_on_standard_output(
    welcome_undrawn, monkeypatch
):
    from agent_runtimes.chat.commands import models

    async def nothing(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(models, "prefetch", nothing)
    made = _tux("markdown")
    made.startup_message = "● Agent Sample is started and ready"
    monkeypatch.setattr(made, "chat_loop", nothing)
    await made.run()
    said = _read(_out(made.console))
    assert "AI agents for teams" in said and "started and ready" in said
    assert _out(made._stderr_console) == ""


def test_agent_o_json_writes_nothing_but_the_turns_on_standard_output(
    welcome_undrawn, monkeypatch
):
    from typer.testing import CliRunner

    from agent_runtimes.agent import session
    from agent_runtimes.chat import cli, tux

    ran: dict[str, Any] = {}

    async def run_tux(*args: Any, **kwargs: Any) -> None:
        ran.update(kwargs)

    monkeypatch.setattr(cli, "_choose_where_at_start", lambda local, cloud: "local")
    monkeypatch.setattr(
        cli, "_start_agent_runtime_server", lambda *a, **k: (object(), 4321)
    )
    monkeypatch.setattr(cli, "_wait_for_server", lambda *a, **k: True)
    monkeypatch.setattr(cli, "_available_model_ids_by_env", lambda: (set(), [], 0))
    monkeypatch.setattr(cli, "_fetch_startup_info", lambda host, port: {})
    monkeypatch.setattr(cli, "runtime_headers", lambda: {})
    monkeypatch.setattr(cli, "_cleanup_subprocess_with_spinner", lambda **k: None)
    monkeypatch.setattr(
        session, "conversation_url", lambda *a, **k: "http://127.0.0.1:4321/chat/"
    )
    monkeypatch.setattr(tux, "run_tux", run_tux)
    result = CliRunner().invoke(cli.app, ["-o", "json", "--local", "-a", "sample"])
    assert result.exit_code == 0, result.output
    assert ran["output"] == "json"
    # The welcome and the start's lines went to standard error.
    assert result.stdout.strip() == ""
    said = _read(result.stderr)
    assert "AI agents for teams" in said
    assert "http://127.0.0.1:4321" in said


def test_agent_resume_of_an_agent_session_keeps_the_output(monkeypatch):
    from types import SimpleNamespace

    from typer.testing import CliRunner

    from agent_runtimes.agent import paused as paused_module
    from agent_runtimes.chat import cli, welcome
    from agent_runtimes.commands import agentspecs

    resumed: dict[str, Any] = {}
    monkeypatch.setattr(CliTux, "show_welcome", lambda self: None)
    monkeypatch.setattr(cli, "_session_named", lambda *a, **k: object())
    monkeypatch.setattr(cli, "_joined_runtime", lambda row: "")
    monkeypatch.setattr(welcome, "say_session", lambda console, row: None)
    monkeypatch.setattr(
        paused_module,
        "resume_plan",
        lambda row: SimpleNamespace(
            team_run="",
            agentspec_uid="01AGENTSPEC",
            uid="01AGENT:01SESSION",
            cloud=False,
            deployment="",
            agent="sample",
        ),
    )
    monkeypatch.setattr(
        agentspecs,
        "resume_agent_session",
        lambda *args, **kwargs: resumed.update(kwargs),
    )
    result = CliRunner().invoke(
        cli.app, ["-o", "yaml", "--resume", "01AGENT:01SESSION"]
    )
    assert result.exit_code == 0, result.output
    assert resumed["output"] == "yaml"


def test_resume_agent_session_runs_the_chat_with_the_output(monkeypatch, capsys):
    from types import SimpleNamespace

    from agent_runtimes.agent import launch
    from agent_runtimes.agents.application import Agent
    from agent_runtimes.chat import cli, tux
    from agent_runtimes.commands import agentspecs

    ran: dict[str, Any] = {}

    async def run_tux(*args: Any, **kwargs: Any) -> None:
        ran.update(kwargs)

    class Process:
        def terminate(self) -> None:
            pass

        def join(self, timeout: float = 0.0) -> None:
            pass

    monkeypatch.setattr(
        agentspecs, "resumed_application", lambda uid: ({"name": "Sample"}, "")
    )
    monkeypatch.setattr(
        Agent,
        "from_spec",
        classmethod(
            lambda cls, document: SimpleNamespace(
                spec=SimpleNamespace(emoji="", name="Sample", suggestions=[])
            )
        ),
    )
    monkeypatch.setattr(
        cli, "_start_agent_runtime_server", lambda *a, **k: (Process(), 4321)
    )
    monkeypatch.setattr(cli, "_wait_for_server", lambda *a, **k: True)
    monkeypatch.setattr(agentspecs, "configure_on", lambda *a, **k: None)
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url: True)
    monkeypatch.setattr(tux, "run_tux", run_tux)
    agentspecs.resume_agent_session("01AGENTSPEC", "01AGENT:01SESSION", output="json")
    assert ran["output"] == "json"
    # The agent stopped at the end is said on standard error.
    said = capsys.readouterr()
    assert said.out == "" and "stopped" in _read(said.err).lower()


@pytest.mark.asyncio
async def test_slash_output_runs_when_the_cloud_runtime_does_not_answer(monkeypatch):
    made = _tux("markdown")
    made.where = "on Datalayer (sample-runtime)"

    async def down() -> str:
        return "on Datalayer (sample-runtime) does not answer (status 503)."

    monkeypatch.setattr(made, "runtime_problem", down)
    assert await made.run_line("/output json")
    assert made.output == "json"
    assert made.last_error is None


@pytest.mark.asyncio
@pytest.mark.parametrize("switched", [False, True])
async def test_plain_draws_the_card_without_colour_on_a_colour_terminal(
    switched: bool,
):
    made = _tux("markdown" if switched else "plain")
    made.console = _coloured()
    if switched:
        # Switched mid-chat: the card is drawn as the format is now.
        assert await made.run_line("/output plain")
    made._agui_client = _turn()
    await made.send_message("open invoices")
    drawn = _out(made.console)
    card = drawn[drawn.index("Invoices · Sample Pharmacy") : drawn.index("to approve")]
    assert "BILL/2026/0041" in card
    assert "\x1b[" not in card


@pytest.mark.asyncio
async def test_markdown_still_draws_the_card_in_colour():
    made = _tux("markdown")
    made.console = _coloured()
    made._agui_client = _turn()
    await made.send_message("open invoices")
    drawn = _out(made.console)
    card = drawn[drawn.index("Invoices") : drawn.index("to approve")]
    assert "\x1b[" in card
    assert "Invoices · Sample Pharmacy" in _read(drawn)


class FailingTurn:
    """A turn whose stream breaks: some text came, then the HTTP error."""

    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def run(self, message: str, **kwargs: Any):
        yield AGUIEvent(type=EventType.RUN_STARTED, data={})
        yield AGUIEvent(
            type=EventType.TEXT_MESSAGE_CONTENT, data={"delta": "Voici les fact"}
        )
        raise self.error


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ["json", "yaml"])
async def test_a_turn_that_fails_is_said_with_its_text_and_its_error(output: str):
    import httpx

    made = _tux(output, terminal=False)
    made._agui_client = FailingTurn(httpx.ReadTimeout("The read timed out"))
    await made.send_message("open invoices")
    said = _out(made.console)
    turns = (
        [json.loads(line) for line in said.splitlines() if line.strip()]
        if output == "json"
        else list(yaml.safe_load_all(said))
    )
    [turn] = turns
    assert turn["message"] == "open invoices"
    assert turn["text"] == "Voici les fact"
    assert turn["error"] == "The read timed out"
    assert made.last_error is not None and "timed out" in made.last_error
    assert "timed out" in _out(made._stderr_console)


@pytest.mark.asyncio
async def test_a_connection_that_fails_is_a_turn_said_with_its_error(monkeypatch):
    import httpx

    from agent_runtimes.transports import clients

    class Unreachable:
        def __init__(self, url: str, headers: Any = None) -> None:
            self.thread_id = "t1"

        async def connect(self) -> None:
            raise httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(clients, "AGUIClient", Unreachable)
    made = _tux("json", terminal=False)
    await made.send_message("hello")
    [turn] = [json.loads(line) for line in _out(made.console).splitlines() if line]
    assert turn["message"] == "hello" and turn["text"] == ""
    assert turn["error"] == "All connection attempts failed"
    assert turn["tool_calls"] == [] and turn["displays"] == []


def test_an_invoices_card_is_read_on_the_day_it_was_made():
    made_on = "2026-11-15"
    card = {
        **INVOICES,
        "as_of": made_on,
        "invoices": [
            {**INVOICES["invoices"][0], "invoice_date_due": "2026-11-10"},
        ],
    }
    drawn = _read(_drawn(render_display(ToolDisplay(kind="invoices", data=card))))
    assert f"Invoices · Sample Pharmacy · open · {made_on}" in drawn
    # Five days late on the day it was made, whatever day it is read.
    assert "5 d" in drawn
    assert "1 overdue (1,250.50 EUR)" in drawn


def _row_of(drawn: str, number: str) -> str:
    [line] = [line for line in drawn.splitlines() if number in line]
    return line


def test_an_unpaid_invoice_without_its_balance_is_still_due_in_full():
    unpaid = {**INVOICES["invoices"][0], "name": "BILL/2026/0050"}
    del unpaid["amount_residual"]
    partial = {
        **INVOICES["invoices"][0],
        "id": 51,
        "name": "BILL/2026/0051",
        "amount_total": 77.0,
        "payment_state": "partial",
    }
    del partial["amount_residual"]
    card = {**INVOICES, "invoices": [unpaid, partial]}
    drawn = _read(_drawn(render_display(ToolDisplay(kind="invoices", data=card))))
    # Its total, then the same still due.
    assert _row_of(drawn, "BILL/2026/0050").count("1,250.50 EUR") == 2
    # A partial payment's balance not given is not known: left blank.
    assert _row_of(drawn, "BILL/2026/0051").count("77.00 EUR") == 1


def test_what_a_tool_says_is_drawn_as_it_is_never_as_rich_markup():
    invoice = {
        **INVOICES["invoices"][0],
        "name": "BILL/[/x]",
        "partner_id": [7, "[red]Acme[/red]"],
    }
    drawn = _read(
        _drawn(
            render_display(
                ToolDisplay(
                    kind="invoices",
                    data={**INVOICES, "company": "[b]Co[/b]", "invoices": [invoice]},
                )
            )
        )
    )
    assert "BILL/[/x]" in drawn and "[red]Acme[/red]" in drawn
    assert "[b]Co[/b]" in drawn
    other = ToolDisplay(
        kind="[i]scenes[/i]",
        data={
            "note": "[/closing] alone",
            "details": {"[bold]key": "[link=x]value"},
            "rows": [{"[name]": "[bold]Scene[/bold]", "take": "[/]"}],
        },
    )
    drawn = _read(_drawn(render_display(other)))
    for literal in (
        "[/closing] alone",
        "[link=x]value",
        "[bold]Scene[/bold]",
        "[/]",
        "[name]",
        "[i]scenes[/i]",
    ):
        assert literal in drawn, literal
