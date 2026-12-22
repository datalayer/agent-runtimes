# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent specs build` and `agent specs run app.py`."""

import asyncio
import os
import re
from pathlib import Path
from typing import Any, List, TypeVar

import pytest
import yaml
from rich.console import Console
from typer.testing import CliRunner

from agent_runtimes.agents import Agent
from agent_runtimes.agents.build import (
    CodeMark,
    build,
    read_code_marks,
)
from agent_runtimes.agents.loading import AgentNotRunnable, load_agent
from agent_runtimes.agents.session import ChoiceQuestion, FormQuestion, Session
from agent_runtimes.agents.terminal import AgentTux, TerminalChannel, ask_once
from agent_runtimes.commands import agentspecs as commands
from agent_runtimes.commands.agentspecs import NOT_READY, PASSES, app, validate_file

pytest.importorskip("agentspecs.agents")

runner = CliRunner()

_T = TypeVar("_T")


def _kept(store: list[Any], item: Any, result: _T) -> _T:
    """Keep ``item`` in ``store`` and answer ``result``, as a stub recording its calls."""
    store.append(item)
    return result


APP_PY = """\
from pydantic import BaseModel

from agent_runtimes.agents import Agent, Session


class Saved(BaseModel):
    a: int


app = Agent(id="interview", kind="chat", extends="crawler:0.0.1")
app.suggestion("Interview me about my onboarding.", "Onboarding")
app.rule("send the summary", applies_to="send", behaviour="ask_first")


@app.start
async def opening(session: Session) -> None:
    session.state["turns"] = 0
    await session.send("What do you want to learn?")


@app.message
async def reply(session: Session, text: str) -> None:
    session.state["turns"] += 1
    await session.send(f"{VERSION} heard {text} ({session.state['turns']})")


@app.action("save", payload=Saved)
def save(session: Session, payload: Saved) -> None:
    session.state["saved"] = payload.model_dump()

VERSION = "v1"
"""


def write(tmp_path: Path, text: str = APP_PY, name: str = "app.py") -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


# --- build -----------------------------------------------------------------


def test_build_writes_the_spec_the_file_amounts_to_with_its_code_marked(
    tmp_path: Path,
) -> None:
    built = build(write(tmp_path))
    document = yaml.safe_load(built.text)
    assert document == built.document
    assert load_agent(document).id == "interview"
    assert document["suggestions"][-1]["summary"] == "Onboarding"
    assert (
        read_code_marks(built.text)
        == built.marks
        == [
            CodeMark("start", "opening", "app.py:15"),
            CodeMark("message", "reply", "app.py:21"),
            CodeMark("action save", "save", "app.py:27"),
        ]
    )
    assert "# agent:code message: reply (app.py:21)" in built.text.splitlines()
    # Its action typed, the model's schema in the spec.
    [action] = document["interface"]["actions"]
    assert action["name"] == "save"
    assert action["payload"]["required"] == ["a"]


def test_the_command_prints_it_or_writes_it(tmp_path: Path) -> None:
    path = write(tmp_path)
    printed = runner.invoke(app, ["build", str(path)])
    assert printed.exit_code == 0, printed.output
    assert yaml.safe_load(printed.output)["id"] == "interview"
    out = tmp_path / "app.yaml"
    written = runner.invoke(app, ["build", str(path), "--out", str(out)])
    assert written.exit_code == 0, written.output
    assert "its code decides 3 things" in written.output
    assert read_code_marks(out.read_text())
    again = runner.invoke(app, ["build", str(path), "--out", str(out)])
    assert again.exit_code == 1 and "--force" in again.output
    assert (
        runner.invoke(app, ["build", str(path), "-o", str(out), "--force"]).exit_code
        == 0
    )


def test_a_workers_schedule_is_marked_as_code(tmp_path: Path) -> None:
    built = build(
        write(
            tmp_path,
            "from agent_runtimes.agents import Agent\n"
            "app = Agent(id='triage', kind='worker', extends='crawler:0.0.1',\n"
            "                  goal='Sort the inbox.')\n"
            "@app.schedule('0 8 * * *', description='Every morning')\n"
            "def digest(session):\n"
            "    pass\n",
        )
    )
    assert built.document["triggers"][0]["cron"] == "0 8 * * *"
    assert built.marks == [CodeMark("schedule digest", "digest", "app.py:4")]


def test_code_that_decides_nothing_is_said_so(tmp_path: Path) -> None:
    built = build(
        write(
            tmp_path,
            "from agent_runtimes.agents import Agent\n"
            "app = Agent(id='plain', kind='chat', extends='crawler:0.0.1')\n",
        )
    )
    assert built.marks == []
    assert "Its code decides nothing" in built.text


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("x = 1\n", "defines 0 agents; it has to define one"),
        (
            "from agent_runtimes.agents import Agent\n"
            "a = Agent(id='a', extends='crawler:0.0.1')\n"
            "b = Agent(id='b', extends='crawler:0.0.1')\n",
            "defines 2 agents; it has to define one",
        ),
        ("def broken(:\n", "app.py does not load: SyntaxError"),
        (
            "raise RuntimeError('no key')\n",
            "app.py does not load: RuntimeError: no key",
        ),
    ],
)
def test_build_refuses_with_a_sentence(tmp_path: Path, text: str, said: str) -> None:
    path = write(tmp_path, text)
    with pytest.raises(AgentNotRunnable, match=said.replace("(", r"\(")):
        build(path)
    result = runner.invoke(app, ["build", str(path)])
    assert result.exit_code == 1
    assert said in result.output


def test_build_refuses_a_spec_that_does_not_validate(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "from agent_runtimes.agents import Agent\n"
        "app = Agent(id='lost', kind='chat', extends='no-such-agent:9.9.9')\n",
    )
    with pytest.raises(AgentNotRunnable) as refused:
        build(path)
    result = runner.invoke(app, ["build", str(path)])
    assert result.exit_code == 1
    assert refused.value.problems[0] in result.output


def test_a_spec_is_not_built(tmp_path: Path) -> None:
    path = write(tmp_path, "id: x\n", name="app.yaml")
    result = runner.invoke(app, ["build", str(path)])
    assert result.exit_code == 1 and "is not an app.py" in result.output


# --- validate and push take an app.py -------------------------------------


def test_validate_builds_an_app_py_first(tmp_path: Path) -> None:
    good = validate_file(write(tmp_path))
    assert good.verdict != NOT_READY, good.problems
    bad = validate_file(write(tmp_path, "x = 1\n", name="empty.py"))
    assert bad.verdict == NOT_READY
    assert "defines 0 agents" in bad.problems[0]
    plain = write(
        tmp_path,
        "from agent_runtimes.agents import Agent\n"
        "app = Agent(id='plain', kind='chat', extends='crawler:0.0.1')\n"
        "app.mcp_server('tavily:0.0.1')\n",
        name="plain.py",
    )
    assert validate_file(plain).verdict == PASSES


def test_push_saves_the_built_spec_and_the_file(tmp_path: Path, monkeypatch) -> None:
    saved: List[Any] = []
    monkeypatch.setattr(commands, "_store", lambda: object())
    monkeypatch.setattr(
        "agent_runtimes.agents.store.push",
        lambda store, uid, text, code=None: (_kept(saved, (text, code), 3), "saved"),
    )
    path = write(tmp_path)
    result = runner.invoke(app, ["push", str(path), "--agent", "app-1"])
    assert result.exit_code == 0, result.output
    text, code = saved[0]
    assert read_code_marks(text) and yaml.safe_load(text)["id"] == "interview"
    # The app.py itself, kept in the agent's item beside it.
    assert code == {"file": path.name, "text": path.read_text()}


def test_pull_writes_the_app_py_beside_the_spec_it_builds(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(commands, "_store", lambda: object())
    code = {"file": "app.py", "text": "# the code\n"}
    monkeypatch.setattr(
        "agent_runtimes.agents.store.pull",
        lambda store, uid: ("id: interview\n", 4, code),
    )
    out = tmp_path / "app.yaml"
    result = runner.invoke(app, ["pull", "app-1", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "app.py").read_text() == "# the code\n"
    assert out.read_text() == "id: interview\n"
    # Neither is overwritten unless asked.
    again = runner.invoke(app, ["pull", "app-1", "--out", str(out)])
    assert again.exit_code == 1 and "there already" in again.output


# --- run ------------------------------------------------------------------


class _Process:
    def terminate(self) -> None:
        pass

    def join(self, timeout: float) -> None:
        pass


@pytest.fixture
def local_server(monkeypatch) -> List[Any]:
    """`run` with the server, the runtime and the renderer stood in for."""
    calls: List[Any] = []
    monkeypatch.setattr(
        "agent_runtimes.chat.cli._start_agent_runtime_server",
        lambda agent: (_Process(), 4321),
    )
    monkeypatch.setattr(
        "agent_runtimes.chat.cli._wait_for_server", lambda *a, **k: True
    )
    monkeypatch.setattr("agent_runtimes.agent.launch.speak_ag_ui", lambda url: True)
    monkeypatch.setattr(
        commands,
        "configure_on",
        lambda url, document, organization=None: _kept(
            calls, ("configure", url, document), {}
        ),
    )

    async def run_app_tux(application: Any, **kwargs: Any) -> None:
        calls.append(("tux", application, kwargs))

    async def run_tux(*args: Any, **kwargs: Any) -> None:
        calls.append(("plain tux", args, kwargs))

    monkeypatch.setattr("agent_runtimes.agents.terminal.run_app_tux", run_app_tux)
    monkeypatch.setattr("agent_runtimes.chat.tux.run_tux", run_tux)
    return calls


def test_run_builds_an_app_py_and_runs_its_code_in_the_renderer(
    tmp_path: Path, local_server: List[Any]
) -> None:
    result = runner.invoke(app, ["run", str(write(tmp_path)), "--local"])
    assert result.exit_code == 0, result.output
    (configure, tux) = local_server
    assert configure[0] == "configure" and configure[1] == "http://127.0.0.1:4321"
    assert configure[2]["id"] == "interview"
    assert tux[0] == "tux" and isinstance(tux[1], Agent)
    handler = tux[1].handler("message")
    assert handler is not None and handler.__name__ == "reply"
    assert tux[2]["extra_suggestions"][-1] == "Interview me about my onboarding."
    assert tux[2]["reload"] is None


class _Attached:
    """A runtime attached to with -r, as `launch_cloud` hands it back."""

    attached = True
    runtime_name = "runtime-9"
    server_url = "http://127.0.0.1:5555"
    ingress = "https://run1.example/runtime-9"


@pytest.mark.parametrize(
    ("refusal", "told"),
    [
        (
            "Interview is not set up: the MCP server earthdata needs "
            "EARTHDATA_TOKEN, which this runtime was not given: add it to the "
            "account's secrets (or set it before a local run), then configure it again.",
            True,
        ),
        ("Interview names a model this runtime cannot run.", False),
    ],
)
def test_an_application_refused_on_a_runtime_attached_to_is_told_to_launch_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refusal: str, told: bool
) -> None:
    """Its secrets are given at launch only."""
    import typer

    launched: List[Any] = []
    monkeypatch.setattr(
        "agent_runtimes.agent.launch.launch_cloud",
        lambda *args, **kwargs: _kept(launched, kwargs, _Attached()),
    )
    monkeypatch.setattr(
        "agent_runtimes.agent.launch.finish_cloud", lambda *args, **kwargs: None
    )

    def refuse(url: str, document: Any, organization: Any = None) -> Any:
        raise typer.BadParameter(refusal)

    monkeypatch.setattr(commands, "configure_on", refuse)
    result = runner.invoke(
        app, ["run", str(write(tmp_path)), "--cloud", "-r", "runtime-9"]
    )
    assert result.exit_code != 0
    assert launched[0]["runtime"] == "runtime-9"
    # Typer boxes its error (styled on CI): the words, without the box.
    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    said = " ".join(plain.replace("│", " ").split())
    assert ("runtime-9 was not launched for" in said) is told
    if told:
        assert "Run it without --runtime to launch one for it." in said


def test_a_spec_runs_as_before_and_watches_when_asked(
    tmp_path: Path, local_server: List[Any]
) -> None:
    spec = tmp_path / "app.yaml"
    spec.write_text(build(write(tmp_path)).text)
    assert runner.invoke(app, ["run", str(spec), "--local"]).exit_code == 0
    assert local_server[-1][0] == "plain tux"
    assert runner.invoke(app, ["run", str(spec), "--local", "--watch"]).exit_code == 0
    assert local_server[-1][0] == "tux" and callable(local_server[-1][2]["reload"])


def test_run_refuses_an_app_py_that_does_not_build(
    tmp_path: Path, local_server: List[Any]
) -> None:
    result = runner.invoke(app, ["run", str(write(tmp_path, "x = 1\n")), "--local"])
    assert result.exit_code == 1
    assert "defines 0 agents" in result.output
    assert local_server == []


def test_the_watcher_rebuilds_and_reconfigures_on_a_change(
    tmp_path: Path, monkeypatch
) -> None:
    configured: List[Any] = []
    monkeypatch.setattr(
        commands, "configure_on", lambda url, document: configured.append(document)
    )
    path = write(tmp_path)
    reload = commands._watcher(path, "http://runtime")
    assert reload() is None
    path.write_text(APP_PY.replace('"v1"', '"v2"'))
    stat = path.stat()
    os.utime(path, (stat.st_atime, stat.st_mtime + 5))
    rebuilt = reload()
    assert isinstance(rebuilt, Agent) and configured[0]["id"] == "interview"
    assert reload() is None
    path.write_text("x = 1\n")
    os.utime(path, (stat.st_atime, stat.st_mtime + 10))
    with pytest.raises(AgentNotRunnable, match="defines 0 agents"):
        reload()


# --- the terminal: the code in process ---------------------------------------------


def _console() -> Console:
    return Console(record=True, width=200, force_terminal=False)


def test_ask_once_runs_start_then_message(tmp_path: Path) -> None:
    console = _console()
    asyncio.run(ask_once(build(write(tmp_path)).application, "hello", console))
    said = console.export_text()
    assert "What do you want to learn?" in said
    assert "v1 heard hello (1)" in said


def test_the_terminal_channel_asks_at_the_prompt() -> None:
    answers = iter(["2", "warm", ""])
    channel = TerminalChannel(_console(), read=lambda prompt: next(answers))
    choice = asyncio.run(channel.ask("s", ChoiceQuestion("Which?", ("a", "b"))))
    assert choice == "b"
    form = asyncio.run(
        channel.ask(
            "s",
            FormQuestion(
                "Settings",
                {
                    "type": "object",
                    "properties": {
                        "tone": {
                            "type": "string",
                            "title": "Tone",
                            "enum": ["warm", "dry"],
                        },
                        "note": {"type": "string", "title": "Note"},
                    },
                },
            ),
        )
    )
    assert form == {"tone": "warm"}


def test_the_renderer_routes_to_the_code_and_reloads_with_the_state(
    tmp_path: Path,
) -> None:
    path = write(tmp_path)
    rebuilt: List[Any] = []
    tux = AgentTux(
        build(path).application,
        reload=lambda: rebuilt.pop() if rebuilt else None,
        agent_url="http://runtime/api/v1/ag-ui/default/",
        server_url="http://runtime",
        agent_id="default",
    )
    tux.console = tux.channel.console = _console()

    async def go() -> None:
        async def prompt(self: Any) -> str:
            return "hello"

        # The first prompt opens the session: the code's start runs.
        original = AgentTux.__mro__[1].show_prompt
        AgentTux.__mro__[1].show_prompt = prompt
        try:
            assert await tux.show_prompt() == "hello"
            await tux.send_message("hello")
            assert await tux.handle_command('/action save {"a": 1}') is None
            path.write_text(APP_PY.replace('"v1"', '"v2"'))
            rebuilt.append(build(path).application)
            await tux.show_prompt()
            await tux.send_message("again")
        finally:
            AgentTux.__mro__[1].show_prompt = original

    asyncio.run(go())
    said = tux.console.export_text()
    assert "What do you want to learn?" in said
    assert "v1 heard hello (1)" in said
    assert "rebuilt" in said
    # The session went on, its state kept, through the new code.
    assert "v2 heard again (2)" in said
    assert tux.app_session is not None
    assert tux.app_session.state["saved"] == {"a": 1}


def test_the_terminal_shows_an_author_an_edit_a_removal_and_ends_the_session() -> None:
    """A terminal does not write over what it printed."""
    from agent_runtimes.agents import Session

    app = Agent(id="interview", extends="assistant")
    ended: List[str] = []

    @app.start
    async def opening(session: Session) -> None:
        first = await session.send("Searching…")
        other = await session.send("Found 3.", author="Searcher")
        await first.update("Searched: 3 results.")
        await other.remove()
        await session.send(
            "Here.",
            show=[
                session.ui.table(
                    "runs", title="Runs", columns=["model"], rows={"path": "/runs"}
                )
            ],
            data={"runs": []},
        )

    @app.end
    def closed(session: Session) -> None:
        ended.append(session.uid)

    tux = AgentTux(
        app,
        agent_url="http://runtime/api/v1/ag-ui/default/",
        server_url="http://runtime",
        agent_id="default",
    )
    tux.console = tux.channel.console = _console()

    async def go() -> None:
        tux.app_session = await tux.host.open()
        await tux.end_session()

    asyncio.run(go())
    said = tux.console.export_text()
    assert "● Searching…" in said
    assert "● Searcher: Found 3." in said
    assert "↻ edited: Searched: 3 results." in said
    assert "✗ a message was removed." in said
    # What an answer shows is named, not drawn.
    assert "▣ Table runs: Runs" in said
    assert tux.app_session is not None and ended == [tux.app_session.uid]


def test_the_terminal_runs_an_applications_commands() -> None:
    """``/<command> words`` — the code answers the one it has, else its prompt is sent."""
    app = Agent(id="desk", extends="assistant")
    app.command("summarise", "Summarise", prompt="Summarise: {input}")
    heard: List[str] = []

    @app.command("export", "Export the notes")
    async def export(session: Session, words: str) -> None:
        heard.append(words)

    tux = AgentTux(
        app,
        agent_url="http://runtime/api/v1/ag-ui/default/",
        server_url="http://runtime",
        agent_id="default",
    )
    tux.console = tux.channel.console = _console()

    async def go() -> None:
        tux.app_session = await tux.host.open()
        assert await tux.handle_command("/summarise the call") == "Summarise: the call"
        assert await tux.handle_command("/export as csv") is None

    asyncio.run(go())
    assert heard == ["as csv"]


def test_a_rules_marker_is_written_as_it_is() -> None:
    """A spec that drops the rules of the agent it extends (`!replace`) builds: the
    marker is a string, kept, and a rule on one class still names it alone."""
    from agent_runtimes.agents.build import _written

    document = {
        "rules": [
            "!replace",
            {"action": "Read the books", "applies_to": ["read"], "behaviour": "do_it"},
        ]
    }
    assert _written(document)["rules"] == [
        "!replace",
        {"action": "Read the books", "applies_to": "read", "behaviour": "do_it"},
    ]
