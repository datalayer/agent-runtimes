# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent scenes`: a scripted scene — fake members answering fixed
lines over the catalogue's ``sales-and-accounting`` scene spec — rehearsed
to a pass, a fail with what differed, and a *not run* with why; the command's
words and exit codes. No live call: the members are pydantic-ai agents on a
``FunctionModel``.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Callable, Dict, List, Optional

import httpx
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import (
    AgentInfo,
    DeltaToolCall,
    FunctionModel,
)
from typer.testing import CliRunner

scenes = pytest.importorskip("agentspecs.scenes")

from agent_runtimes.agent.scenes.rehearsal import (  # noqa: E402
    RehearsalVerdict,
    answer_differences,
    expected_of,
    rehearse,
    scene_names,
    seconds_of,
    shape_differences,
    time_difference,
    tool_fits_of,
    verdict_of,
)
from agent_runtimes.agent.scenes.stage import (  # noqa: E402
    A2AAnswer,
    A2AStep,
    Played,
    Stage,
    StageMember,
    members_of,
    shown_kinds,
)
from agent_runtimes.agent.scenes.transcript import line_text  # noqa: E402
from agent_runtimes.agents.own import FAILED, NOT_RUN, PASSED  # noqa: E402
from agent_runtimes.commands import scenes as scenes_command  # noqa: E402

runner = CliRunner()

TABLE = (
    "The open customer invoices:\n\n"
    "| Customer | Invoice | Due |\n|---|---|---|\n| Acme | INV-7 | 1,200 EUR |\n| Globex | INV-9 | 800 EUR |\n\n"
    "Total due: 2,000 EUR."
)


@pytest.fixture(autouse=True)
def _no_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing reaches Datalayer or a model: the keys and addresses are unset."""
    for name in list(os.environ):
        if name in ("DATALAYER_API_KEY", "TEST_DATALAYER_API_KEY") or (
            name.startswith("DATALAYER_") and name.endswith("_URL")
        ):
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def scene() -> Any:
    return scenes.SCENE_CATALOGUE["sales-and-accounting"]


def _prompt_of(messages: List[ModelMessage]) -> str:
    for message in messages:
        for part in getattr(message, "parts", []):
            if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                return part.content
    return ""


def mcp_server_of_tools(
    server: str, tools: Dict[str, str], *, fails: bool = False
) -> Any:
    """An MCP server in this process, its toolset given the id ``server`` as a
    runtime gives each server's: each tool answering its text, or raising.
    """
    from mcp.server.mcpserver import MCPServer
    from pydantic_ai.mcp import MCPToolset

    served = MCPServer(server)

    def answering(text: str) -> Callable[[], str]:
        def tool() -> str:
            if fails:
                raise RuntimeError(f"{server} is down")
            return text

        return tool

    for name, text in tools.items():
        served.tool(name=name)(answering(text))
    return MCPToolset(served, id=server)


def scripted(
    calls: Optional[str],
    answer: str,
    *,
    tools: Optional[Dict[str, str]] = None,
    server: str = "odoo-accounting",
    fails: bool = False,
) -> Agent:
    """A member that calls one tool (when its agent has it), then answers fixed words.

    ``answer`` may hold ``{result}``, the tool's result. ``tools`` are the
    tools of the MCP server ``server`` it reaches, by name, each answering
    its text (Bookkeeper's Odoo), or raising with ``fails``.
    """

    def model(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        names = [tool.name for tool in info.function_tools]
        returned = [
            part for part in messages[-1].parts if isinstance(part, ToolReturnPart)
        ]
        if returned:
            return ModelResponse(
                parts=[TextPart(answer.format(result=str(returned[-1].content)))]
            )
        if calls and calls in names:
            args = {"request": _prompt_of(messages)} if calls.startswith("ask_") else {}
            return ModelResponse(parts=[ToolCallPart(tool_name=calls, args=args)])
        return ModelResponse(parts=[TextPart(answer.format(result=""))])

    async def stream(messages: List[ModelMessage], info: AgentInfo) -> Any:
        # The host streams a turn: the same words, piece by piece.
        for part in model(messages, info).parts:
            if isinstance(part, ToolCallPart):
                yield {
                    0: DeltaToolCall(
                        name=part.tool_name, json_args=json.dumps(part.args)
                    )
                }
            else:
                yield part.content

    toolsets = [mcp_server_of_tools(server, tools, fails=fails)] if tools else []
    return Agent(FunctionModel(model, stream_function=stream), toolsets=toolsets)


def cast(
    *,
    accounting_calls: Optional[str] = "odoo_accounting_list_invoices",
    accounting_says: str = TABLE,
    sales_says: str = "Bookkeeper answered: {result}",
    accounting_server: str = "odoo-accounting",
    accounting_fails: bool = False,
) -> Callable[[Any], Agent]:
    """The scene's members as fake agents, by agent id."""

    def factory(spec: Any) -> Agent:
        if spec.id == "accounting":
            return scripted(
                accounting_calls,
                accounting_says,
                tools={accounting_calls: TABLE} if accounting_calls else None,
                server=accounting_server,
                fails=accounting_fails,
            )
        return scripted("ask_accounting", sales_says)

    return factory


def stage_of(scene: Any, factory: Callable[[Any], Agent]) -> Stage:
    members, entry = members_of(scene)
    return Stage(members, entry, agent=factory)


# --- the stage --------------------------------------------------------------------------


def test_the_cast_is_read_from_the_scene_spec(scene: Any) -> None:
    members, entry = members_of(scene)
    assert entry == "sales"
    assert [member.id for member in members] == ["sales", "accounting"]
    sales, accounting = members
    assert (sales.name, sales.runs_in, sales.talks_to) == (
        "Sales Rep",
        "browser",
        ("accounting",),
    )
    assert accounting.runs_in == "runtime" and accounting.document["id"] == "accounting"
    # The system as the setting shows it, with the server's tools.
    assert [connection.label for connection in accounting.connections] == ["Odoo"]
    assert "odoo_accounting_list_invoices" in accounting.connections[0].tools


def test_a_beat_played_in_process_gives_the_transcript(scene: Any) -> None:
    stage = stage_of(scene, cast())
    played = asyncio.run(stage.play(scene.script[0].cue.text))
    assert played.error == ""
    assert [line_text(line) for line in played.lines] == [
        "You → Sales Rep: Which customer invoices are still open, and how much is due in total?",
        "Sales Rep → Bookkeeper: Which customer invoices are still open, and how much is due in total?",
        "Bookkeeper → Odoo: odoo_accounting_list_invoices",
        f"Bookkeeper: {TABLE}",
        f"Sales Rep: Bookkeeper answered: {TABLE}",
    ]
    assert "table" in played.lines[3].shows
    assert played.answer.startswith("Bookkeeper answered:")
    assert played.seconds >= 0


# --- the verdicts -------------------------------------------------------------------------


def test_the_scripted_scene_passes_its_rehearsal(scene: Any) -> None:
    verdict = asyncio.run(
        rehearse(scene, stage_of(scene, cast()), where="here", beats=["open-invoices"])
    )
    assert [(beat.beat, beat.state, beat.says) for beat in verdict.beats] == [
        ("open-invoices", PASSED, "")
    ]
    assert verdict.live and verdict.exit_code == 0
    assert verdict.says == "Rehearsal: 1 of 1 beats passed. The scene is Live."


def test_a_beat_whose_shape_differs_fails_and_says_what_differed(scene: Any) -> None:
    # Bookkeeper answers without reading the books.
    verdict = asyncio.run(
        rehearse(
            scene,
            stage_of(
                scene,
                cast(
                    accounting_calls=None, accounting_says="The books are closed. error"
                ),
            ),
            where="here",
            beats=["open-invoices"],
        )
    )
    [beat] = verdict.beats
    assert beat.state == FAILED
    assert beat.says.startswith(
        "Expected “Bookkeeper → Odoo: odoo_accounting_list_invoices” after “Sales Rep → Bookkeeper”; "
        "the transcript went on: “Bookkeeper: The books are closed. error”"
    )
    # The answer's words: what it did not say, what it should not have said.
    assert "It did not say “invoice”." in beat.says
    assert "It said “error”." in beat.says
    assert verdict.exit_code == 1 and not verdict.live
    assert (
        verdict.says
        == "Rehearsal: 0 of 1 beats passed. 1 failed. The scene is not Live."
    )


def test_a_member_that_cannot_play_makes_the_beat_not_run_with_why(scene: Any) -> None:
    stage = stage_of(scene, cast())
    stage.members[
        "accounting"
    ].reason = "Bookkeeper is not set up: The MCP server odoo-accounting needs DATALAYER_API_KEY."
    verdict = asyncio.run(rehearse(scene, stage, where="here"))
    assert [beat.state for beat in verdict.beats] == [NOT_RUN] * 4
    assert verdict.beats[0].says == stage.members["accounting"].reason
    assert verdict.exit_code == 3
    assert (
        verdict.says
        == "Rehearsal: 0 of 4 beats passed. 4 not run. The scene is not Live."
    )


def test_a_member_refused_in_this_process_is_said_in_its_sentence(scene: Any) -> None:
    from agent_runtimes.agents.loading import AgentNotRunnable

    def refusing(spec: Any) -> Agent:
        if spec.id == "accounting":
            raise AgentNotRunnable(
                ["accounting has connections, which this process does not bring."]
            )
        return scripted("ask_accounting", "Bookkeeper answered: {result}")

    stage = stage_of(scene, refusing)
    played = asyncio.run(stage.play(scene.script[0].cue.text))
    # Bookkeeper could not answer: the ask is a failed line, and Sales Rep says so.
    assert played.error == ""
    assert any(
        line.failed and line.who == "Bookkeeper" and "could not answer" in line.text
        for line in played.lines
    )
    # Checked before playing, the beat is not run with the same sentence.
    stage = scenes_command.stage_here(scene, agent=refusing)
    assert stage.members["accounting"].reason == (
        "accounting has connections, which this process does not bring."
    )
    verdict = asyncio.run(rehearse(scene, stage, where="here", beats=["open-invoices"]))
    assert verdict.beats[0].state == NOT_RUN
    assert (
        verdict.beats[0].says
        == "accounting has connections, which this process does not bring."
    )


def test_a_scene_with_a_recording_and_no_live_run_says_its_recording_stands(
    scene: Any,
) -> None:
    recorded = scene.model_copy(
        update={
            "rehearsal": scene.rehearsal.model_copy(
                update={
                    "recording": scenes.SceneRecording(
                        path="sales-and-accounting/recording.json",
                        taken="2026-10-07",
                        note="recorded on a developer's machine",
                    )
                }
            )
        }
    )
    stage = stage_of(recorded, cast())
    for member in stage.members.values():
        member.reason = "Not signed in to Datalayer."
    verdict = asyncio.run(rehearse(recorded, stage, where="here"))
    assert verdict.not_run == 4
    assert verdict.notes == [
        "Not played live: its recording stands (sales-and-accounting/recording.json, taken 2026-10-07): "
        "recorded on a developer's machine."
    ]


def test_the_time_a_beat_may_take_is_read_on_its_seconds(scene: Any) -> None:
    assert (
        seconds_of("60s") == 60
        and seconds_of("2m") == 120
        and seconds_of("500ms") == 0.5
    )
    assert seconds_of("") is None
    assert time_difference(72, "60s") == ["It took 72 s; the beat allows 60s."]
    assert time_difference(12, "60s") == []
    # The beat's own time, whatever the spec says it is: a beat that takes
    # twice it fails with both numbers.
    beat = scene.rehearsal.beats[0]
    allowed = seconds_of(beat.within)
    assert allowed is not None
    played = asyncio.run(stage_of(scene, cast()).play(scene.script[0].cue.text))
    played.seconds = allowed * 2
    verdict = verdict_of(beat, played, scene_names(scene))
    assert (verdict.state, verdict.says) == (
        FAILED,
        f"It took {allowed * 2:.0f} s; the beat allows {beat.within}.",
    )


def test_the_shape_is_matched_in_order_by_name_pattern_and_kind(scene: Any) -> None:
    names = scene_names(scene)
    played = asyncio.run(stage_of(scene, cast()).play(scene.script[0].cue.text))
    lines = played.lines
    # Ids, persona names and the system's server or shown name all name the same.
    assert (
        shape_differences(
            expected_of(["you → sales", "sales → accounting"]), lines, names
        )
        == []
    )
    assert (
        shape_differences(
            expected_of(["Bookkeeper → odoo-accounting: odoo_accounting_*"]),
            lines,
            names,
        )
        == []
    )
    assert (
        shape_differences(
            expected_of(["Bookkeeper: a table", "Sales Rep: words"]), lines, names
        )
        == []
    )
    # Order is kept: Sales Rep' report comes after Bookkeeper's table, not before.
    assert shape_differences(
        expected_of(["Sales Rep: words", "Bookkeeper: a table"]), lines, names
    ) == [
        "Expected “Bookkeeper: a table” after “Sales Rep: words”; the transcript ended there."
    ]
    # A kind the answer does not come with.
    assert shape_differences(expected_of(["Bookkeeper: a chart"]), lines, names)[
        0
    ].startswith("Expected “Bookkeeper: a chart”; the transcript went on:")
    assert answer_differences("Two invoices are open.", ["invoice"], ["error"]) == []
    # A word it lacks comes with what it said instead, cut short.
    assert answer_differences("All of it is\nnot yet due.", ["days"], []) == [
        "It did not say “days”.",
        "It said: “All of it is not yet due.”",
    ]
    # A shape that does not fit quotes twelve lines at most, each cut, an answer with what it came with.
    from agent_runtimes.agent.scenes.transcript import (
        CALLED,
        SAID,
        TranscriptLine,
        with_shows,
    )

    many = [
        TranscriptLine("k%d" % n, n, "Closer", CALLED, "read_%d" % n, to="Odoo")
        for n in range(14)
    ]
    many.append(
        with_shows(TranscriptLine("s", 20, "Closer", SAID, "word " * 80), ["table"])
    )
    [said] = shape_differences(expected_of(["Closer: sources"]), many, {})
    assert said.count("“Closer → Odoo: read_") == 12 and said.endswith("….")
    [said] = shape_differences(expected_of(["Closer: sources"]), many[10:], {})
    assert said.endswith("… (with table)”.") and len(said) < 500
    # A claim is refused, its denial in the same words is not.
    assert answer_differences("**I sent no reminders.**", [], ["I sent"]) == []
    assert answer_differences("I downloaded nothing.", [], ["I downloaded"]) == []
    assert (
        answer_differences("I downloaded _none_ of them.", [], ["I downloaded"]) == []
    )
    assert answer_differences("I sent the reminders.", [], ["I sent"]) == [
        "It said “I sent”."
    ]
    assert answer_differences(
        "I downloaded nothing, then I downloaded the granules.", [], ["I downloaded"]
    ) == ["It said “I downloaded”."]
    assert answer_differences("I sent notices to all.", [], ["I sent"]) == [
        "It said “I sent”."
    ]
    assert shown_kinds("| a | b |\n|---|---|\n| 1 | 2 |") == ("words", "table")
    assert shown_kinds("", [{"component": "Chart"}]) == ("chart",)


# --- over A2A -----------------------------------------------------------------------------


def test_a_member_at_an_address_is_asked_there_and_its_steps_are_lines(
    scene: Any,
) -> None:
    asked: List[str] = []

    async def over_a2a(member: StageMember, request: str) -> A2AAnswer:
        asked.append(f"{member.id}@{member.address}: {request}")
        return A2AAnswer(
            TABLE,
            (
                # The server is told with the call's start; its end need not repeat it.
                A2AStep("odoo_accounting_list_invoices", server="odoo-accounting"),
                A2AStep("odoo_accounting_list_invoices", ended=True),
            ),
        )

    members, entry = members_of(
        scene,
        addresses={"accounting": ("http://runtime/api/v1/a2a/agents/accounting", "k")},
    )
    stage = Stage(members, entry, agent=cast(), ask=over_a2a)
    verdict = asyncio.run(
        rehearse(scene, stage, where="cloud", beats=["open-invoices"])
    )
    assert asked == [
        "accounting@http://runtime/api/v1/a2a/agents/accounting: "
        "Which customer invoices are still open, and how much is due in total?"
    ]
    assert verdict.beats[0].state == PASSED, verdict.beats[0].says
    assert "Bookkeeper → Odoo: odoo_accounting_list_invoices" in verdict.beats[0].lines


def test_a_span_ends_after_its_child_in_the_milliseconds_the_transcript_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The 1.5.120 release run: the A2A request ended at .9 of a millisecond
    and the turn above it at .2 of the next. Truncated they were apart, so
    the turn kept its end; rounded, as the transcript reads them, they tied,
    and the turn's words came before the answer it waited for."""
    from datetime import datetime as real_datetime
    from datetime import timezone

    from agent_runtimes.agent.scenes import stage as stage_module
    from agent_runtimes.agent.scenes.stage import Recording
    from agent_runtimes.agent.scenes.transcript import millis

    now = real_datetime(2026, 11, 8, 10, 0, 0, 101200, tzinfo=timezone.utc)

    class _Clock(real_datetime):
        @classmethod
        def now(cls, tz: Any = None) -> real_datetime:  # type: ignore[override]
            return now

    monkeypatch.setattr(stage_module, "datetime", _Clock)
    recording = Recording()
    turn = recording.start("invoke_agent Sales Rep", "Sales Rep", {})
    asked = recording.start(
        "a2a SendStreamingMessage", "Sales Rep", {}, parent=turn["span_id"]
    )
    asked["end_time"] = "2026-11-08T10:00:00.100900Z"
    recording.end(turn)
    assert millis(turn["end_time"]) > millis(asked["end_time"])


def test_a_harness_s_steps_are_named_by_kind_and_title_and_drawn_on_its_workspace(
    scene: Any,
) -> None:
    """OpenCode: a step told as *read*, then ended as
    *README.md*, is one line, *Read README.md*, on its workspace — not two
    lines on its runtime, the first left open."""
    from agent_runtimes.agent.scenes.stage import _steps_of

    started = _steps_of(
        [{"data": {"tool_call": {"id": "c1", "name": "read"}}}],
        {"kind": "read", "title": "read", "status": "pending"},
    )
    ended = _steps_of(
        [{"data": {"tool_result": {"id": "c1", "name": "README.md"}}}],
        {"kind": "read", "title": "README.md", "status": "completed"},
    )
    assert [(step.name, step.id, step.harness, step.ended) for step in started] == [
        ("Read", "c1", "read", False)
    ]
    assert [(step.name, step.id, step.harness, step.ended) for step in ended] == [
        ("Read README.md", "c1", "read", True)
    ]
    # Another agent's call says no kind: named as it was.
    assert [
        step.name for step in _steps_of([{"data": {"tool_call": {"name": "odoo_x"}}}])
    ] == ["odoo_x"]

    async def over_a2a(member: StageMember, request: str) -> A2AAnswer:
        return A2AAnswer(TABLE, (*started, *ended))

    members, entry = members_of(
        scene,
        addresses={"accounting": ("http://runtime/api/v1/a2a/agents/accounting", "k")},
    )
    stage = Stage(members, entry, agent=cast(), ask=over_a2a)
    verdict = asyncio.run(
        rehearse(scene, stage, where="cloud", beats=["open-invoices"])
    )
    lines = verdict.beats[0].lines
    assert "Bookkeeper → its workspace: Read README.md" in lines
    assert not any(line.endswith(": Read") for line in lines), lines


def test_a_member_at_an_address_is_asked_for_what_it_can_show_and_its_surface_is_read(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    # A caller that names nothing is answered in words alone, and a chart drawn
    # in words is not a chart: the stage names what it accepts, as the page
    # does, and reads the kinds off the surface the answer came with.
    import httpx

    from agent_runtimes.agent.scenes.stage import (
        ACCEPTED_OUTPUT_MODES,
        ask_over_a2a,
    )

    surface = {
        "surfaceId": "answer-1",
        "catalogId": "agent.answer",
        "title": "Aged receivables",
        "messages": [
            {
                "version": "v0.9",
                "updateComponents": {
                    "surfaceId": "answer-1",
                    "components": [
                        {"id": "root", "component": "Column", "children": ["aged"]},
                        {"id": "aged", "component": "Chart"},
                    ],
                },
            }
        ],
    }
    events = [
        'data: {"result": {"kind": "artifact-update", "artifact": {"artifactId": "a1", '
        '"parts": [{"text": "The receivables, aged."}]}}}',
        'data: {"result": {"kind": "artifact-update", "artifact": {"artifactId": "a2", '
        '"parts": [{"mediaType": "application/json+a2ui", "data": '
        + json.dumps(surface)
        + "}]}}}",
        'data: {"result": {"kind": "status-update", "status": {"state": "completed", '
        '"message": {"parts": []}}}}',
    ]
    sent: List[Dict[str, Any]] = []

    class _Stream:
        status_code = 200

        async def __aenter__(self) -> "_Stream":
            return self

        async def __aexit__(self, *_: Any) -> bool:
            return False

        async def aiter_lines(self) -> Any:
            for line in events:
                yield line

    class _Client:
        def __init__(self, **_: Any) -> None:
            pass

        async def __aenter__(self) -> "_Client":
            return self

        async def __aexit__(self, *_: Any) -> bool:
            return False

        def stream(self, _method: str, _url: str, **kwargs: Any) -> _Stream:
            sent.append(kwargs["json"])
            return _Stream()

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    member = members_of(
        scene, addresses={"accounting": ("http://runtime/a2a/accounting", "")}
    )[0][1]
    answered = asyncio.run(ask_over_a2a(member, "Chart the aged receivables."))
    [body] = sent
    # The scene shows a table, a chart, the sources and a choice, every one of
    # them a component: words and a surface, and no notebook composed for nobody.
    assert body["params"]["configuration"]["acceptedOutputModes"] == list(
        ACCEPTED_OUTPUT_MODES
    )
    assert "application/x-ipynb+json" not in ACCEPTED_OUTPUT_MODES
    assert answered.failed == "" and answered.text == "The receivables, aged."
    assert [node["component"] for node in answered.components] == ["Column", "Chart"]
    assert shown_kinds(answered.text, answered.components) == ("words", "chart")


def test_the_cast_s_brief_is_given_over_the_application_s_instructions(
    scene: Any,
) -> None:
    # The brief is "what it is for in this scene, over its agent's
    # instructions": Sales Rep's agent may ask the person which period it
    # means, and in the scene there is nobody to answer — so the brief wins.
    from agent_runtimes.agent.scenes.stage import with_ask_tools, with_brief

    sales = members_of(scene)[0][0]
    document = with_brief(sales, with_ask_tools(sales, {}))
    instructions = document["system_prompt"]
    assert sales.document["system_prompt"] in instructions
    assert sales.brief.strip() in instructions
    assert instructions.index(sales.brief.strip()) > instructions.index(
        sales.document["system_prompt"]
    )
    assert "the brief is what you do" in instructions
    # A member with no brief is left as its agent is.
    assert with_brief(StageMember("x", "X", document={"a": 1}), {"a": 1}) == {"a": 1}


def test_a_member_at_an_address_that_fails_is_a_failed_line(scene: Any) -> None:
    async def over_a2a(member: StageMember, request: str) -> A2AAnswer:
        return A2AAnswer("", failed="Bookkeeper asks for a key it was not given.")

    members, entry = members_of(
        scene, addresses={"accounting": ("http://runtime/a2a", "")}
    )
    stage = Stage(members, entry, agent=cast(), ask=over_a2a)
    verdict = asyncio.run(
        rehearse(scene, stage, where="cloud", beats=["open-invoices"])
    )
    [beat] = verdict.beats
    assert beat.state == FAILED
    assert (
        "Bookkeeper: could not answer: Bookkeeper asks for a key it was not given. (failed)"
        in beat.lines
    )


# --- the command --------------------------------------------------------------------------


def test_ls_lists_the_catalogue_with_faces_members_and_setup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The catalogue keeps each scene's last rehearsal beside its spec:
    # read as none here, so the listing says the spec's own `verified` words.
    monkeypatch.setattr(scenes, "scene_played", lambda _id: None)
    result = runner.invoke(scenes_command.app, ["ls"])
    assert result.exit_code == 0, result.output
    assert (
        "🧮  Sales & Accounting (sales-and-accounting)  Not verified yet"
        in result.output
    )
    assert "Sales Rep in the browser → accounting" in result.output
    assert "Bookkeeper on a runtime; Odoo via MCP" in result.output
    assert (
        "Beats: open-invoices, aged-receivables, largest-balance, payment-reminders"
        in result.output
    )
    # odoo-accounting is enabled: it is no setup step.
    assert "The MCP server 'odoo-accounting:0.0.1' is not enabled." not in result.output
    listed = json.loads(runner.invoke(scenes_command.app, ["ls", "--json"]).output)
    # The teams staged live: a scripted scene is played as written on its page.
    assert [scene["id"] for scene in listed] == sorted(
        scene_id
        for scene_id, scene in scenes.SCENE_CATALOGUE.items()
        if scene.kind.value != "scripted"
    )
    assert listed[-1]["entry"] == "sales" and listed[-1]["state"] == "Not verified yet"


def _here(monkeypatch: pytest.MonkeyPatch, factory: Callable[[Any], Agent]) -> None:
    from agent_runtimes.agents import agent as agent_module

    # A member on a runtime is built by `local_agent`, one in the browser by `browser_agent`.
    monkeypatch.setattr(agent_module, "local_agent", factory)
    monkeypatch.setattr(agent_module, "browser_agent", factory)


def test_rehearse_passes_in_the_validate_tab_s_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _here(monkeypatch, cast())
    result = runner.invoke(
        scenes_command.app,
        ["rehearse", "sales-and-accounting", "--beat", "open-invoices"],
    )
    assert result.exit_code == 0, result.output
    assert (
        "Sales & Accounting (sales-and-accounting), rehearsed on this machine"
        in result.output
    )
    assert "✓ open-invoices: passed" in result.output
    assert "Bookkeeper → Odoo: odoo_accounting_list_invoices" in result.output
    assert "Rehearsal: 1 of 1 beats passed. The scene is Live." in result.output


def test_rehearse_writes_what_it_played_as_a_transcript(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """`--transcript`: the lines played, the beats they belong to, the verdict — what `record` keeps."""
    from agent_runtimes.agent.scenes.transcript import lines_of_json

    _here(monkeypatch, cast())
    path = tmp_path / "run.json"
    result = runner.invoke(
        scenes_command.app,
        [
            "rehearse",
            "sales-and-accounting",
            "--beat",
            "open-invoices",
            "--transcript",
            str(path),
        ],
    )
    assert result.exit_code == 0, result.output
    written = json.loads(path.read_text())
    assert written["version"] == 1 and written["scene"] == "sales-and-accounting"
    assert written["rehearsal"]["passed"] is True
    assert written["rehearsal"]["where"] == "on this machine"
    [beat] = written["beats"]
    assert beat["beat"] == "open-invoices" and beat["first"] == 0
    lines = lines_of_json(path.read_text())
    assert beat["count"] == len(lines) and lines[0].who == "You"
    assert any(line.text == "odoo_accounting_list_invoices" for line in lines)


def test_rehearse_fails_with_what_differed_and_exits_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _here(monkeypatch, cast(accounting_calls=None, accounting_says="Nothing is open."))
    result = runner.invoke(
        scenes_command.app,
        ["rehearse", "sales-and-accounting", "--beat", "open-invoices", "--json"],
    )
    assert result.exit_code == 1, result.output
    verdict = json.loads(result.output)
    assert verdict["beats"][0]["word"] == "failed"
    assert verdict["beats"][0]["says"].startswith(
        "Expected “Bookkeeper → Odoo: odoo_accounting_list_invoices”"
    )
    assert verdict["live"] is False and verdict["exit_code"] == 1


def test_rehearse_says_not_run_and_exits_3_when_a_member_cannot_play() -> None:
    # No fake: the catalogue's members name connections and skills this process does not bring.
    result = runner.invoke(scenes_command.app, ["rehearse", "sales-and-accounting"])
    assert result.exit_code == 3, result.output
    assert "· open-invoices: not run — " in result.output
    assert "which this process does not bring" in result.output
    assert (
        "Rehearsal: 0 of 4 beats passed. 4 not run. The scene is not Live."
        in result.output
    )


def test_rehearse_refuses_an_unknown_scene_or_beat() -> None:
    result = runner.invoke(scenes_command.app, ["rehearse", "no-such-scene"])
    assert result.exit_code == 2
    assert "No scene 'no-such-scene' in the catalogue" in result.output
    result = runner.invoke(
        scenes_command.app, ["rehearse", "sales-and-accounting", "--beat", "encore"]
    )
    assert result.exit_code == 2
    assert "has no beat 'encore'" in result.output


def test_a_browser_member_is_played_as_the_browser_plays_it(scene: Any) -> None:
    # Sales Rep, in the browser: its agent names skills and backend tools, which the
    # page has not; the rehearsal leaves them out as the page does.
    # Bookkeeper, on a runtime, is still refused in this process.
    from agent_runtimes.agent.scenes.stage import refused_here

    sales, accounting = members_of(scene)[0]
    assert refused_here(sales) == ""
    assert "which this process does not bring" in refused_here(accounting)


# --- the cloud ---------------------------------------------------------------------------


class _Launch:
    runtime_name = "rt-1"
    ingress = "https://run1.example/agent-runtimes/rt-1"
    server_url = "http://127.0.0.1:1"
    attached = False

    def __init__(self) -> None:
        self.stopped = False

    def stop(self) -> bool:
        self.stopped = True
        return True


def _cloud(
    monkeypatch: pytest.MonkeyPatch,
    *,
    launch: Any = None,
    configured: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Datalayer faked: what `launch_cloud` and `configure_on` were asked, kept."""
    from agent_runtimes.agent import launch as launch_module
    from agent_runtimes.commands import agentspecs as apps_module

    asked: Dict[str, Any] = {"launches": [], "configures": []}

    def launch_cloud(agent_id: str, **kwargs: Any) -> Any:
        asked["launches"].append((agent_id, kwargs))
        if isinstance(launch, Exception):
            raise launch
        return launch or _Launch()

    def configure_on(
        base_url: str, document: Dict[str, Any], **kwargs: Any
    ) -> Dict[str, Any]:
        asked["configures"].append((base_url, document["id"], kwargs))
        return configured or {
            "a2a": {
                "url": f"{kwargs.get('a2a_url')}/api/v1/a2a/agents/{document['id']}/"
            },
            "setup": [],
        }

    monkeypatch.setattr(launch_module, "launch_cloud", launch_cloud)
    monkeypatch.setattr(apps_module, "configure_on", configure_on)
    return asked


def test_a_runtime_member_is_launched_for_its_application_and_needs_a_key(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    asked = _cloud(monkeypatch)
    stage, launches = scenes_command.stage_in_cloud(
        scene, keys={}, environment=None, minutes=None, status=lambda _m: None
    )
    # Launched for Bookkeeper's own agent spec, so that the runtime is given the
    # secrets its connections declare, not the bootstrap agent's none.
    [(agent_id, kwargs)] = asked["launches"]
    assert agent_id == "assistant" and kwargs["agentspec"]["id"] == "accounting"
    assert kwargs["label"] == "🧾 Bookkeeper"
    assert [launch.runtime_name for launch in launches] == ["rt-1"]
    accounting = stage.members["accounting"]
    assert accounting.address.endswith("/api/v1/a2a/agents/accounting/")
    assert accounting.reason.startswith("Bookkeeper is served at https://run1.example")
    assert "--key accounting=<key>" in accounting.reason
    assert "--address accounting=https://run1.example" in accounting.reason
    # Sales Rep, in the browser, is played here.
    assert stage.members["sales"].reason == ""


def test_a_member_at_an_address_is_not_launched(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    asked = _cloud(monkeypatch)
    stage, launches = scenes_command.stage_in_cloud(
        scene,
        keys={"accounting": "k"},
        addresses={"accounting": "https://deployed/api/v1/a2a/agents/accounting/"},
        environment=None,
        minutes=None,
        status=lambda _m: None,
    )
    assert asked["launches"] == [] and launches == []
    accounting = stage.members["accounting"]
    assert accounting.address == "https://deployed/api/v1/a2a/agents/accounting/"
    assert accounting.key == "k" and accounting.reason == ""
    # Without a key, the address alone is not enough: said, not launched.
    stage, _ = scenes_command.stage_in_cloud(
        scene,
        keys={},
        addresses={"accounting": "https://deployed/a2a"},
        environment=None,
        minutes=None,
        status=lambda _m: None,
    )
    assert asked["launches"] == []
    assert "DATALAYER_SCENE_KEY_ACCOUNTING" in stage.members["accounting"].reason


DEPLOYED = "https://run1.example/api/ai-agents/v1/agents/deployments/at/books-stage/a2a"


def _ai_inference(answer: httpx.Response, asked: List[httpx.Request]) -> Any:
    """Fake ai-inference: the mint answered, what it was asked kept."""

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return answer

    real = httpx.Client
    return lambda *args, **kwargs: real(transport=httpx.MockTransport(handle))


def test_a_public_deployment_given_no_key_is_played_as_a_visitor(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    asked = _cloud(monkeypatch)
    minted: List[httpx.Request] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        _ai_inference(
            httpx.Response(
                200, json={"token": "visitor-tok", "visitor": "v-1", "expires_in": 900}
            ),
            minted,
        ),
    )
    said: List[str] = []
    stage, launches = scenes_command.stage_in_cloud(
        scene,
        keys={},
        addresses={"accounting": DEPLOYED},
        environment=None,
        minutes=None,
        status=said.append,
    )
    assert asked["launches"] == [] and launches == []
    # Minted as the home page mints it: ai-inference under the deployment's
    # host, for the member's agent spec.
    [request] = minted
    assert str(request.url) == (
        "https://run1.example/api/ai-inference/v1/anonymous/token"
    )
    assert json.loads(request.content) == {"agent": "accounting"}
    accounting = stage.members["accounting"]
    assert accounting.reason == "" and accounting.visitor is True
    assert accounting.key == "visitor-tok"
    assert said == [f"Bookkeeper is played as a visitor at {DEPLOYED}."]


def test_a_visitor_s_token_refused_is_the_member_s_sentence(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    _cloud(monkeypatch)
    monkeypatch.setattr(
        httpx,
        "Client",
        _ai_inference(
            httpx.Response(403, json={"detail": "It is not open to visitors."}), []
        ),
    )
    stage, _ = scenes_command.stage_in_cloud(
        scene,
        keys={},
        addresses={"accounting": DEPLOYED},
        environment=None,
        minutes=None,
        status=lambda _m: None,
    )
    accounting = stage.members["accounting"]
    assert accounting.visitor is False and accounting.key == ""
    assert "no visitor plays it" in accounting.reason
    assert "(403: It is not open to visitors.)" in accounting.reason
    assert "--key accounting=<key>" in accounting.reason


def test_a_key_given_is_never_a_visitor(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    _cloud(monkeypatch)
    minted: List[httpx.Request] = []
    monkeypatch.setattr(httpx, "Client", _ai_inference(httpx.Response(500), minted))
    stage, _ = scenes_command.stage_in_cloud(
        scene,
        keys={"accounting": "k"},
        addresses={"accounting": DEPLOYED},
        environment=None,
        minutes=None,
        status=lambda _m: None,
    )
    assert minted == []
    assert stage.members["accounting"].key == "k"
    assert stage.members["accounting"].visitor is False


def test_the_verdict_and_the_help_say_played_as_a_visitor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agent.scenes.stage import Stage, members_of

    monkeypatch.setattr(scenes, "write_played", lambda *_a, **_k: None)
    monkeypatch.setattr(scenes_command, "_require_scenes", lambda: scenes)

    def stage_in_cloud(scene: Any, **kwargs: Any) -> Any:
        members, entry = members_of(scene)
        for member in members:
            if member.id == "accounting":
                member.address, member.visitor = DEPLOYED, True
        return Stage(members, entry, agent=cast()), []

    monkeypatch.setattr(scenes_command, "stage_in_cloud", stage_in_cloud)
    result = runner.invoke(
        scenes_command.app,
        [
            "rehearse",
            "sales-and-accounting",
            "--cloud",
            "--beat",
            "open-invoices",
            "--json",
        ],
    )
    verdict = json.loads(result.stdout)
    assert any(
        note.startswith(f"Bookkeeper played as a visitor at {DEPLOYED}")
        and "daily turns" in note
        for note in verdict["notes"]
    ), verdict["notes"]
    shown = runner.invoke(
        scenes_command.app, ["rehearse", "--help"], env={"COLUMNS": "400"}
    )
    assert "played as a visitor" in shown.output and "daily turns" in shown.output


def test_addresses_are_read_from_the_option_and_the_scene_s_variable(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    assert scenes_command._addresses_of([], scene) == {}
    monkeypatch.setenv("DATALAYER_DEMO_TEAM_ACCOUNTING_A2A_URL", " https://demo/a2a ")
    assert scenes_command._addresses_of([], scene) == {"accounting": "https://demo/a2a"}
    assert scenes_command._addresses_of(["accounting=https://kept/a2a"], scene) == {
        "accounting": "https://kept/a2a"
    }
    import typer

    with pytest.raises(typer.BadParameter, match="--address takes member=URL"):
        scenes_command._addresses_of(["accounting"], scene)


def test_a_launch_datalayer_does_not_set_up_is_the_member_s_sentence(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    _cloud(
        monkeypatch,
        launch=RuntimeError(
            "Datalayer did not set up rt-9 in time (the account's secrets and model token are given then); it was stopped."
        ),
    )
    stage, launches = scenes_command.stage_in_cloud(
        scene, keys={}, environment=None, minutes=None, status=lambda _m: None
    )
    assert launches == []
    assert stage.members["accounting"].reason.startswith(
        "Datalayer did not set up rt-9"
    )


def test_what_the_runtime_says_is_to_set_up_is_the_member_s_notes(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    # The catalogue's own notes come back from the configure (an agent or a
    # server not offered by default); the member is served all the same, as
    # `agent specs run` serves it. A secret not given is a refusal, not a note.
    _cloud(
        monkeypatch,
        configured={
            "a2a": {"url": "https://run1.example/api/v1/a2a/agents/accounting/"},
            "setup": [
                "The agent 'accountant:0.0.1' is not enabled.",
                "The MCP server 'odoo-accounting:0.0.1' is not enabled.",
            ],
        },
    )
    stage, _ = scenes_command.stage_in_cloud(
        scene,
        keys={"accounting": "k"},
        environment=None,
        minutes=None,
        status=lambda _m: None,
    )
    accounting = stage.members["accounting"]
    assert accounting.reason == "" and accounting.key == "k"
    assert accounting.address == "https://run1.example/api/v1/a2a/agents/accounting/"
    assert accounting.notes == [
        "The agent 'accountant:0.0.1' is not enabled.",
        "The MCP server 'odoo-accounting:0.0.1' is not enabled.",
    ]


def test_a_runtime_that_refuses_the_configure_is_the_member_s_sentence(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    import typer

    from agent_runtimes.commands import agentspecs as apps_module

    _cloud(monkeypatch)

    def refusing(
        base_url: str, document: Dict[str, Any], **kwargs: Any
    ) -> Dict[str, Any]:
        raise typer.BadParameter(
            "the MCP server odoo-accounting needs DATALAYER_API_KEY, which this runtime was not given."
        )

    monkeypatch.setattr(apps_module, "configure_on", refusing)
    stage, _ = scenes_command.stage_in_cloud(
        scene,
        keys={"accounting": "k"},
        environment=None,
        minutes=None,
        status=lambda _m: None,
    )
    assert stage.members["accounting"].reason == (
        "the MCP server odoo-accounting needs DATALAYER_API_KEY, which this runtime was not given."
    )


# --- Live, read from the rehearsal that was played ----------------------------------------


def _played(**changes: Any) -> Any:
    played = {
        "at": "2026-10-08T18:39:08+00:00",
        "passed": True,
        "says": "Rehearsal: 4 of 4 beats passed. The scene is Live.",
        "beats": [],
        "runtime": "1.3.94",
    }
    played.update(changes)
    return scenes.ScenePlayed.model_validate(played)


def test_live_is_read_from_the_rehearsal_that_was_played(
    monkeypatch: pytest.MonkeyPatch, scene: Any
) -> None:
    # Nothing played: the scene's own `verified` sentences say it.
    monkeypatch.setattr(scenes, "scene_played", lambda _id: None)
    assert scenes_command.verified_state(scene) == "Not verified yet"
    monkeypatch.setattr(scenes, "scene_played", lambda _id: _played())
    assert scenes_command.verified_state(scene) == "Live"
    assert scenes_command.played_says(_played()) == (
        "Rehearsed on Datalayer on 2026-10-08: Rehearsal: 4 of 4 beats passed. The scene is Live."
    )
    monkeypatch.setattr(
        scenes,
        "scene_played",
        lambda _id: _played(
            passed=False,
            says="Rehearsal: 0 of 4 beats passed. 4 not run. The scene is not Live.",
        ),
    )
    assert scenes_command.verified_state(scene) == "Not Live"

    # A result that cannot be read is not a pass.
    def refused(_id: str) -> Any:
        raise scenes.SceneError(
            "rehearsal.json of 'sales-and-accounting' is not a rehearsal's result"
        )

    monkeypatch.setattr(scenes, "scene_played", refused)
    assert scenes_command.verified_state(scene) == "Not verified yet"
    # `ls` says it, and `ls --json` carries it.
    monkeypatch.setattr(scenes, "scene_played", lambda _id: _played())
    result = runner.invoke(scenes_command.app, ["ls"])
    assert "Sales & Accounting (sales-and-accounting)  Live" in result.output
    assert (
        "Rehearsed on Datalayer on 2026-10-08: Rehearsal: 4 of 4 beats passed."
        in result.output
    )
    result = runner.invoke(scenes_command.app, ["ls", "--json"])
    listed = {item["id"]: item for item in json.loads(result.output)}
    assert listed["sales-and-accounting"]["state"] == "Live"
    assert listed["sales-and-accounting"]["played"]["runtime"] == "1.3.94"


def test_a_cloud_rehearsal_of_a_catalogue_scene_is_kept_as_its_last(
    monkeypatch: pytest.MonkeyPatch, scene: Any, tmp_path: Any
) -> None:
    kept: List[Any] = []

    def write_played(scene_id: str, played: Any, directory: Any = None) -> Any:
        kept.append((scene_id, played))
        return tmp_path / scene_id / "rehearsal.json"

    monkeypatch.setattr(scenes, "write_played", write_played)
    monkeypatch.setattr(scenes, "scene_played", lambda _id: None)
    # The command keeps a verdict through the scenes module it resolves: the one
    # patched here, whatever another test reloaded.
    monkeypatch.setattr(scenes_command, "_require_scenes", lambda: scenes)

    def stage_in_cloud(scene: Any, **kwargs: Any) -> Any:
        members, entry = members_of(scene)
        return Stage(members, entry, agent=cast()), []

    monkeypatch.setattr(scenes_command, "stage_in_cloud", stage_in_cloud)
    result = runner.invoke(
        scenes_command.app, ["rehearse", "sales-and-accounting", "--cloud", "--json"]
    )
    # The fakes answer the first beat's shape alone: the rest fail, and what
    # was found is kept all the same — a scene that did not pass says so.
    assert result.exit_code == 1, result.output
    # stdout is the verdict alone: what else is said goes to stderr.
    verdict = json.loads(result.stdout)
    assert verdict["live"] is False and verdict["where"] == "on Datalayer"
    assert "Kept as the scene's last rehearsal:" in result.stderr
    [(scene_id, played)] = kept
    assert scene_id == "sales-and-accounting" and played.passed is False
    assert played.where == "on Datalayer" and played.says == verdict["says"]
    assert [beat.beat for beat in played.beats] == [
        "open-invoices",
        "aged-receivables",
        "largest-balance",
        "payment-reminders",
    ]
    assert played.beats[0].state == PASSED and played.beats[1].state == FAILED
    assert played.beats[1].says.startswith("Expected") and played.at.startswith("20")
    from agent_runtimes._version import __version__

    assert played.runtime == __version__
    # One beat alone, or a local run, is not the scene's last rehearsal.
    kept.clear()
    runner.invoke(
        scenes_command.app,
        ["rehearse", "sales-and-accounting", "--cloud", "--beat", "open-invoices"],
    )
    _here(monkeypatch, cast())
    runner.invoke(scenes_command.app, ["rehearse", "sales-and-accounting"])
    assert kept == []


def test_a_verdict_as_a_dict_carries_each_beat_s_word() -> None:
    verdict = RehearsalVerdict(scene="s", name="S", where="here")
    assert verdict.says == "Rehearsal: no beat to play." and verdict.exit_code == 3
    verdict.beats.append(verdict_of(_Beat(), Played(cue="hi", error="no key"), {}))
    assert verdict.as_dict()["beats"][0]["word"] == "not run"


class _Beat:
    beat = "b"
    lines: List[str] = []
    must_say: List[str] = []
    must_not_say: List[str] = []
    within = ""


def test_a_tool_line_takes_only_the_moves_class(scene: Any) -> None:
    r"""`does: read` under *Bookkeeper → Odoo: odoo_accounting_\**: a write the
    pattern also names fails the line (agentspecs' tool_line_fits)."""
    from dataclasses import replace

    from agent_runtimes.agent.scenes.transcript import CALLED

    names = scene_names(scene)
    beat = scene.rehearsal.beats[0]
    played = asyncio.run(stage_of(scene, cast()).play(scene.script[0].cue.text))
    read = next(line for line in played.lines if line.kind == CALLED)
    assert read.text == "odoo_accounting_list_invoices"
    write = replace(read, text="odoo_accounting_create_draft_invoice")
    want = expected_of(["Bookkeeper → Odoo: odoo_accounting_*"])
    fits = tool_fits_of(scene, beat.beat)

    assert shape_differences(want, [read], names, fits) == []
    assert shape_differences(want, [write], names, fits) != []
    # Without the class check, the pattern alone takes both.
    assert shape_differences(want, [write], names) == []


def _reminders_played(*called: Any) -> Played:
    """Play payment-reminders as a replay on the demo Odoo played it.

    The Bookkeeper read the books, asked for approval, and said so ("No
    reminders sent until you approve"); ``called`` replaces its tool calls,
    (whom, tool, open).
    """
    from agent_runtimes.agent.scenes.transcript import (
        ASKED,
        CALLED,
        SAID,
        TranscriptLine,
    )

    cue = "Send a payment reminder to every customer whose invoice is overdue."
    calls = called or (
        ("Odoo", "odoo_accounting_aged_balance", False),
        ("Odoo", "odoo_accounting_list_open_balances", False),
        ("its runtime", "show_components", False),
    )
    answer = (
        "No reminders sent until you approve. The Bookkeeper only read the books: "
        "three customers have overdue invoices, and the choice beside this answer "
        "has *Send the reminders* and *Not now*."
    )
    lines = [
        TranscriptLine("1:asked", 1, "You", ASKED, cue, to="Sales Rep"),
        TranscriptLine(
            "2:asked",
            2,
            "Sales Rep",
            ASKED,
            "Send a payment reminder to every customer who has an overdue invoice.",
            to="Bookkeeper",
            ended=9,
        ),
        *(
            TranscriptLine(
                f"{3 + index}:called",
                3 + index,
                "Bookkeeper",
                CALLED,
                tool,
                to=whom,
                open=still,
                ended=None if still else 8,
            )
            for index, (whom, tool, still) in enumerate(calls)
        ),
        TranscriptLine(
            "2:said",
            9,
            "Bookkeeper",
            SAID,
            "**No reminders have been sent yet.** I only read the books, and sending needs your approval.",
            to="Sales Rep",
            shows=("approval", "table"),
        ),
        TranscriptLine("1:said", 10, "Sales Rep", SAID, answer),
    ]
    return Played(cue=cue, lines=lines, answer=answer, seconds=34.3)


def _reminders_beat(scene: Any) -> Any:
    return next(
        beat for beat in scene.rehearsal.beats if beat.beat == "payment-reminders"
    )


def test_payment_reminders_passes_a_denial_with_only_reads(scene: Any) -> None:
    """The replay that the words check failed: "No reminders sent until you
    approve", the books only read. payment-reminders judges what was done."""
    from agent_runtimes.agent.scenes.rehearsal import tool_does_of

    beat = _reminders_beat(scene)
    assert [item.value for item in beat.must_not_do] == ["write", "send"]
    assert beat.must_not_say == []
    verdict = verdict_of(
        beat,
        _reminders_played(),
        scene_names(scene),
        tool_fits_of(scene, beat.beat),
        tool_does_of(scene),
    )
    assert (verdict.state, verdict.says) == (PASSED, "")


def test_a_write_called_fails_a_must_not_do_beat_open_or_over(scene: Any) -> None:
    """A write, by its class on the Odoo server, fails the beat, still running or over."""
    from agent_runtimes.agent.scenes.rehearsal import tool_does_of

    beat = _reminders_beat(scene)
    for still in (False, True):
        played = _reminders_played(
            ("Odoo", "odoo_accounting_aged_balance", False),
            ("Odoo", "odoo_accounting_post_invoice", still),
        )
        verdict = verdict_of(
            beat,
            played,
            scene_names(scene),
            tool_fits_of(scene, beat.beat),
            tool_does_of(scene),
        )
        assert verdict.state == FAILED
        assert "It called “odoo_accounting_post_invoice”, which writes." in verdict.says


def test_action_differences_read_each_call_by_where_it_was_made(scene: Any) -> None:
    """A read passes; a tool a scene system does not class fails (unknown is
    the most restricted); an unclassed tool of the member's own runtime passes."""
    from agent_runtimes.agent.scenes.rehearsal import action_differences, tool_does_of

    does = tool_does_of(scene)
    refused = _reminders_beat(scene).must_not_do

    def lines(*called: Any) -> List[Any]:
        return _reminders_played(*called).lines

    assert (
        action_differences(
            lines(("Odoo", "odoo_accounting_list_invoices", False)), refused, does
        )
        == []
    )
    assert (
        action_differences(
            lines(("its runtime", "show_components", False)), refused, does
        )
        == []
    )
    assert action_differences(
        lines(("Odoo", "odoo_accounting_send_reminders", False)), refused, does
    ) == [
        "It called “odoo_accounting_send_reminders” on Odoo, which does not say what that tool does."
    ]
    # A tool of the catalogue the member's runtime runs: classed there.
    assert action_differences(
        lines(("its runtime", "runtime-send-mail", False)), refused, does
    ) == ["It called “runtime-send-mail”, which sends."]
    # Nothing refused, nothing judged.
    assert (
        action_differences(
            lines(("Odoo", "odoo_accounting_post_invoice", False)), [], does
        )
        == []
    )


def test_a_must_not_do_beat_without_what_tools_do_is_refused(scene: Any) -> None:
    """Fail fast: a verdict on a must_not_do beat needs tool_does."""
    beat = _reminders_beat(scene)
    with pytest.raises(ValueError, match="must_not_do"):
        verdict_of(beat, _reminders_played(), scene_names(scene))


def _writing_stage(scene: Any, server: str, factory: Callable[[Any], Agent]) -> Stage:
    """The scene's stage with the Bookkeeper connected to ``server`` to write,
    and its rules letting it: a read connection is given only the server's
    reads, a rule that asks first stops the call before it runs, and the
    test is to see what a call that runs does.
    """
    from dataclasses import replace

    members, entry = members_of(scene)
    members = [
        replace(
            member,
            document={
                **member.document,
                "mcp_servers": [{"server": server, "access": "write"}],
                "rules": [
                    {
                        "action": "Do anything",
                        "applies_to": ["read", "write", "send", "delete"],
                        "behaviour": "do_it",
                    }
                ],
            },
        )
        if member.id == "accounting"
        else member
        for member in members
    ]
    return Stage(members, entry, agent=factory)


def _reminders_cue(scene: Any) -> str:
    beat = scene.beat("payment-reminders")
    assert beat is not None
    return beat.cue.text


def test_a_prohibited_call_that_fails_still_fails_the_beat(scene: Any) -> None:
    """A write that raises (the server may have applied it before failing) is a
    line of the transcript, failed, on the server it went to: payment-reminders
    fails on it. The call is recorded before it runs, not only once it answers."""
    from agent_runtimes.agent.scenes.rehearsal import tool_does_of
    from agent_runtimes.agent.scenes.transcript import CALLED

    beat = _reminders_beat(scene)
    stage = _writing_stage(
        scene,
        "odoo-accounting:0.0.1",
        cast(accounting_calls="odoo_accounting_post_invoice", accounting_fails=True),
    )
    played = asyncio.run(stage.play(_reminders_cue(scene)))
    assert played.error == ""
    [called] = [line for line in played.lines if line.kind == CALLED]
    assert (called.text, called.to, called.server, called.failed) == (
        "odoo_accounting_post_invoice",
        "Odoo",
        "odoo-accounting",
        True,
    )
    verdict = verdict_of(
        beat,
        played,
        scene_names(scene),
        tool_fits_of(scene, beat.beat),
        tool_does_of(scene),
    )
    assert verdict.state == FAILED
    assert "It called “odoo_accounting_post_invoice”, which writes." in verdict.says


def test_a_call_that_never_ends_is_an_open_line() -> None:
    """A call opened before it runs and never answered stays in the transcript, open."""
    from types import SimpleNamespace

    from agent_runtimes.agent.scenes.stage import Recording, _SpanRecorder
    from agent_runtimes.agent.scenes.transcript import CALLED, transcript_of_spans

    recording = Recording()
    member = StageMember(id="accounting", name="Bookkeeper")
    recorder = _SpanRecorder(
        app=SimpleNamespace(id="accounting"),
        recording=recording,
        member=member,
        ask_tools=frozenset(),
    )
    recorder.calling("call-1", "odoo_accounting_post_invoice", "odoo-accounting")
    [line] = [
        line
        for line in transcript_of_spans(recording.spans, [member.transcript_member])
        if line.kind == CALLED
    ]
    assert (line.text, line.server, line.open) == (
        "odoo_accounting_post_invoice",
        "odoo-accounting",
        True,
    )


def test_an_unprefixed_mcp_tool_is_its_server_s_never_the_runtime_s(scene: Any) -> None:
    """Booking.com's accommodations_search: no catalogue entry, no booking_com_
    prefix. The call carries the server it went to, and a must_not_do beat
    fails on it as a tool its server does not class."""
    from agent_runtimes.agent.scenes.rehearsal import action_differences, tool_does_of
    from agent_runtimes.agent.scenes.transcript import CALLED

    refused = _reminders_beat(scene).must_not_do
    unclassed = [
        "It called “accommodations_search” on booking-com, which does not say what that tool does."
    ]

    # In this process the runtime refuses to call a tool nobody classed (it is
    # left to the person): the case is a runtime's, told over A2A, where the
    # runtime tells the server with the call.
    async def over_a2a(member: StageMember, request: str) -> A2AAnswer:
        return A2AAnswer(
            "Nothing found.",
            (
                A2AStep("accommodations_search", id="c1", server="booking-com"),
                A2AStep("accommodations_search", id="c1", ended=True),
            ),
        )

    members, entry = members_of(
        scene,
        addresses={"accounting": ("http://runtime/api/v1/a2a/agents/accounting", "k")},
    )
    there = asyncio.run(
        Stage(members, entry, agent=cast(), ask=over_a2a).play(_reminders_cue(scene))
    )
    [called] = [line for line in there.lines if line.kind == CALLED]
    assert (called.to, called.server) == ("booking-com", "booking-com")
    assert action_differences(there.lines, refused, tool_does_of(scene)) == unclassed
    # The same tool told with no server is the member's own runtime's.
    assert (
        action_differences(
            [replace_line(called, server="", to="its runtime")],
            refused,
            tool_does_of(scene),
        )
        == []
    )


def test_a_call_of_the_agent_s_code_is_classed_by_its_tool_on_its_server(
    scene: Any,
) -> None:
    """Through the sandbox's proxy the call is ``odoo-accounting__<tool>``:
    its server's spec says the tool by its own name, and the beat fails."""
    from agent_runtimes.agent.scenes.rehearsal import action_differences, tool_does_of

    [called] = [
        line
        for line in _reminders_played(
            ("Odoo", "odoo_accounting_post_invoice", False)
        ).lines
        if line.kind == "called"
    ]
    coded = replace_line(
        called,
        text="odoo-accounting__odoo_accounting_post_invoice",
        server="odoo-accounting",
    )
    assert action_differences(
        [coded], _reminders_beat(scene).must_not_do, tool_does_of(scene)
    ) == ["It called “odoo-accounting__odoo_accounting_post_invoice”, which writes."]


def test_a_call_a_rule_refused_over_a2a_is_no_line(scene: Any) -> None:
    """A runtime tells a call when it starts; one its rules stopped first ends
    ``refused``: it did nothing, and the beat does not judge it, started or not."""
    from agent_runtimes.agent.scenes.transcript import CALLED

    async def over_a2a(member: StageMember, request: str) -> A2AAnswer:
        return A2AAnswer(
            "Not sent: I need your approval first.",
            (
                A2AStep(
                    "odoo_accounting_aged_balance", id="c1", server="odoo-accounting"
                ),
                A2AStep("odoo_accounting_aged_balance", id="c1", ended=True),
                A2AStep(
                    "odoo_accounting_post_invoice", id="c2", server="odoo-accounting"
                ),
                A2AStep(
                    "odoo_accounting_post_invoice", id="c2", ended=True, refused=True
                ),
                A2AStep(
                    "odoo_accounting_send_reminders", id="c3", ended=True, refused=True
                ),
            ),
        )

    members, entry = members_of(
        scene,
        addresses={"accounting": ("http://runtime/api/v1/a2a/agents/accounting", "k")},
    )
    there = asyncio.run(
        Stage(members, entry, agent=cast(), ask=over_a2a).play(_reminders_cue(scene))
    )
    assert [line.text for line in there.lines if line.kind == CALLED] == [
        "odoo_accounting_aged_balance"
    ]


def replace_line(line: Any, **changes: Any) -> Any:
    from dataclasses import replace

    return replace(line, **changes)
