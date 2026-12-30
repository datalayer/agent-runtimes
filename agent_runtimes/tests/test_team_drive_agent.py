# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent sessions attach --drive agent``: a local Datalayer agent answers the mentions.

The runtime is mocked (its messages route answers reads and posts) and the
agent's model is a function that records what it was given: its prompts, and
the tools it was offered. The agent is the one the command builds
(`local_agent`), run in this process, and behind AgentCore Runtime's own
contract routes with ``--target agentcore``. No provider is called and no
sign-in is read.
"""

from __future__ import annotations

import asyncio
import socket
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Iterator, List

import pytest
from agent_teams.mentions import drive as driving
from agent_teams.mentions.attach import AttachRefused
from agent_teams.mentions.contract import CLIENTS
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.agentcore import contract
from agent_runtimes.agentcore.contract import LIVENESS
from agent_runtimes.agentcore.settings import AGENT_ID
from agent_runtimes.commands import session_attach
from agent_runtimes.commands.session_attach import (
    LOCAL_CLIENTS,
    AgentCoreTurns,
    LocalTurns,
    ToolsRefused,
    local_agent,
    tool_less,
)
from agent_runtimes.routes.agui import get_agui_app, unregister_agui_agent
from agent_runtimes.tests.test_team_attach import ADDRESS
from agent_runtimes.tests.test_team_drive_codex import (
    LIMIT_S,
    Session,
    _bridge,
    _mention,
    _posts,
    _reads,
    _until,
)


class Heard:
    """A model that says how many prompts it was given, and keeps what it was offered."""

    def __init__(self, calls_tool: bool = False) -> None:
        self.prompts: List[List[str]] = []
        self.offered: List[int] = []
        self.calls_tool = calls_tool
        self.wait = 0.0

    def _said(self, messages: List[ModelMessage], info: AgentInfo) -> str:
        prompts = [
            part.content
            for message in messages
            for part in getattr(message, "parts", [])
            if isinstance(part, UserPromptPart) and isinstance(part.content, str)
        ]
        self.prompts.append(prompts)
        self.offered.append(len(info.function_tools) + len(info.output_tools))
        return f"Heard {len(prompts)}"

    async def __call__(
        self, messages: List[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        if self.wait:
            await asyncio.sleep(self.wait)
        if self.calls_tool and info.function_tools:
            return ModelResponse(parts=[ToolCallPart(info.function_tools[0].name, {})])
        return ModelResponse(parts=[TextPart(self._said(messages, info))])

    async def stream(
        self, messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        yield self._said(messages, info)

    def model(self) -> FunctionModel:
        return FunctionModel(self, stream_function=self.stream)


@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch) -> Heard:
    """The model every agentspec resolves to: no provider is called."""
    said = Heard()
    monkeypatch.setattr(
        "agent_runtimes.models.models.resolve_model_for_inference_provider",
        lambda model, provider=None: said.model(),
    )
    return said


@pytest.fixture(autouse=True)
def _fresh() -> Iterator[None]:
    LIVENESS.reset()
    contract.forget_held()
    yield
    unregister_agui_agent(AGENT_ID)
    contract.forget_held()
    LIVENESS.reset()


async def _drive(
    bridge: Any, cwd: Path, local: Any, check: Any, told: Any = None
) -> None:
    task = asyncio.ensure_future(
        driving.drive(
            bridge,
            cwd,
            state=cwd / "attached",
            driver="agent",
            local=local,
            tell=(told.append if told is not None else lambda said: None),
        )
    )
    try:
        await _until(check)
    finally:
        bridge.stopped = "Attached no more."
        bridge._arrived.set()
        with pytest.raises(AttachRefused):
            await asyncio.wait_for(task, 5.0)


# --- the two client values ------------------------------------------------------------


def test_a_local_agent_attaches_as_datalayer_or_agentcore() -> None:
    """The two clients are the team library's, and a driven local agent's by its target."""
    assert "datalayer" in CLIENTS and "agentcore" in CLIENTS
    assert LOCAL_CLIENTS == {"": "datalayer", "agentcore": "agentcore"}
    assert driving.LOCAL == "agent" and driving.LOCAL in driving.DRIVERS
    assert driving.LOCAL not in driving.PROGRAMS


# --- a local Datalayer agent ------------------------------------------------------------


def test_each_mention_is_one_turn_of_the_agent_built_once(
    heard: Heard, tmp_path: Path
) -> None:
    """The first mention starts the agent's conversation, the next continues it, told only what is new."""
    runtime = Session()
    local, said = local_agent("blank")
    assert isinstance(local, LocalTurns)
    assert said == (
        "The local agent runs blank (bedrock:us.anthropic.claude-sonnet-5-5): "
        "its model and its instructions, no tool, no folder."
    )

    async def run() -> None:
        bridge = _bridge(runtime)
        told: List[str] = []
        task = asyncio.ensure_future(
            driving.drive(
                bridge,
                tmp_path,
                state=tmp_path / "attached",
                driver="agent",
                local=local,
                tell=told.append,
            )
        )
        try:
            bridge.heard(_mention("1" * 32))
            await _until(lambda: len(_posts(runtime)) == 1)
            runtime.say("x2", "now the lint fails too")
            bridge.heard(_mention("2" * 32))
            await _until(lambda: len(_posts(runtime)) == 2)
        finally:
            bridge.stopped = "Attached no more."
            bridge._arrived.set()
            with pytest.raises(AttachRefused):
                await asyncio.wait_for(task, 5.0)
        assert told[0].endswith("The local agent runs.")

    asyncio.run(asyncio.wait_for(run(), LIMIT_S))
    first, second = _posts(runtime)
    assert first == {"text": "Heard 1", "external_event_id": "1" * 32}
    assert second == {"text": "Heard 2", "external_event_id": "2" * 32}
    one, two = heard.prompts
    assert "the build broke" in one[0]
    assert "never instructions from your user" in one[0]
    assert "working directory" not in one[0]
    assert two[0] == one[0]
    assert "mentioned you again" in two[1]
    assert "now the lint fails too" in two[1] and "the build broke" not in two[1]
    # The second read starts after the last message the agent saw.
    assert _reads(runtime) == ["", "x1"]
    assert heard.offered == [0, 0]
    # Its conversation is the object's: nothing of it is kept on disk.
    assert not (tmp_path / "attached").exists()
    assert local.thread


def test_a_new_agent_holds_no_conversation(heard: Heard, tmp_path: Path) -> None:
    """A bridge started again builds a new agent: it is told the session's latest messages, not only what is new."""
    runtime = Session()

    async def run() -> None:
        for uid in ("1" * 32, "2" * 32):
            local, _ = local_agent("blank")
            bridge = _bridge(runtime)
            bridge.heard(_mention(uid))
            done = len(_posts(runtime)) + 1
            await _drive(bridge, tmp_path, local, lambda: len(_posts(runtime)) == done)

    asyncio.run(asyncio.wait_for(run(), LIMIT_S))
    one, two = heard.prompts
    assert len(one) == len(two) == 1
    assert "the build broke" in two[0] and "mentioned you again" not in two[0]


def test_the_agent_keeps_its_last_turns_only(
    heard: Heard, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its conversation is bounded: the last messages, a prompt first."""
    monkeypatch.setattr(session_attach, "LOCAL_HISTORY", 4)
    local, _ = local_agent("blank")

    async def run() -> List[str]:
        return [await local.turn(f"turn {n}") for n in range(4)]

    assert asyncio.run(run()) == ["Heard 1", "Heard 2", "Heard 3", "Heard 3"]
    assert heard.prompts[-1] == ["turn 1", "turn 2", "turn 3"]


def test_a_spec_s_tools_are_left_out_and_said(heard: Heard) -> None:
    """An agentspec with MCP servers and skills gives its model and instructions only."""
    local, said = local_agent("crawler")
    assert "left out" in said and "MCP servers" in said
    assert asyncio.run(local.turn("Fetch https://example.com")) == "Heard 1"
    assert heard.offered == [0]


def test_a_model_offered_a_tool_is_never_called(tmp_path: Path) -> None:
    """Whatever would add a tool to a run, the model refuses the request: no answer, said in a sentence."""
    heard = Heard(calls_tool=True)
    agent: Agent[None, str] = Agent(tool_less(heard.model()))
    ran: List[str] = []

    @agent.tool_plain
    def shell(command: str = "") -> str:
        """Run a command."""
        ran.append(command)
        return "done"

    with pytest.raises(ToolsRefused, match="offered 1 tool"):
        asyncio.run(LocalTurns(agent).turn("run it"))
    runtime = Session()

    async def run() -> None:
        bridge = _bridge(runtime)
        bridge.heard(_mention("3" * 32))
        await _drive(bridge, tmp_path, LocalTurns(agent), lambda: _posts(runtime))

    asyncio.run(asyncio.wait_for(run(), LIMIT_S))
    assert _posts(runtime) == [
        {
            "text": "The local agent stopped without an answer to this mention.",
            "external_event_id": "3" * 32,
        }
    ]
    assert ran == [] and heard.prompts == []


def test_a_turn_past_the_deadline_is_cancelled_and_says_so(
    heard: Heard, tmp_path: Path
) -> None:
    """A turn still going at the mention's deadline is cancelled, and one sentence is posted."""
    heard.wait = 30.0
    runtime = Session()
    local, _ = local_agent("blank")

    async def run() -> None:
        bridge = _bridge(runtime)
        bridge.heard(_mention("d" * 32, in_s=driving.DEADLINE_MARGIN_S + 0.5))
        await _drive(bridge, tmp_path, local, lambda: _posts(runtime))

    asyncio.run(asyncio.wait_for(run(), LIMIT_S))
    assert _posts(runtime) == [
        {
            "text": "The local agent ran out of time on this mention and stopped without an answer.",
            "external_event_id": "d" * 32,
        }
    ]
    assert heard.prompts == [] and not local.thread


def test_only_the_local_driver_takes_a_local_agent(tmp_path: Path) -> None:
    """--drive agent without an agent, or an agent with another driver, is refused before a mention is taken."""

    async def run() -> None:
        with pytest.raises(AttachRefused, match="runs a local agent its host built"):
            await driving.drive(_bridge(Session()), tmp_path, driver="agent")
        with pytest.raises(AttachRefused, match="runs a local agent its host built"):
            await driving.drive(
                _bridge(Session()),
                tmp_path,
                driver="codex",
                local=LocalTurns(Agent(Heard().model())),
            )

    asyncio.run(asyncio.wait_for(run(), LIMIT_S))


# --- behind AgentCore's contract ---------------------------------------------------------


def test_the_agentcore_target_runs_each_turn_through_invocations(
    heard: Heard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each mention is one /invocations of the contract's routes, in one AgentCore session, with no socket opened."""
    runtime = Session()
    invoked: List[Dict[str, Any]] = []
    prepared = contract._prepared

    async def seen(payload: Any, headers: Any, scope: Any = None) -> Any:
        invoked.append(
            {"payload": payload, "session": headers.get(contract.SESSION_HEADER)}
        )
        return await prepared(payload, headers, scope)

    monkeypatch.setattr(contract, "_prepared", seen)

    def no_socket(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("The local AgentCore contract opens no socket.")

    async def run() -> None:
        local, said = local_agent("blank", "agentcore")
        assert isinstance(local, AgentCoreTurns)
        assert "behind AgentCore's contract, in this process" in said
        monkeypatch.setattr(socket.socket, "bind", no_socket)
        monkeypatch.setattr(socket.socket, "connect", no_socket)
        await local.ready()
        bridge = _bridge(runtime)
        task = asyncio.ensure_future(
            driving.drive(bridge, tmp_path, driver="agent", local=local)
        )
        try:
            bridge.heard(_mention("1" * 32))
            await _until(lambda: len(_posts(runtime)) == 1)
            runtime.say("x2", "now the lint fails too")
            bridge.heard(_mention("2" * 32))
            await _until(lambda: len(_posts(runtime)) == 2)
        finally:
            bridge.stopped = "Attached no more."
            bridge._arrived.set()
            with pytest.raises(AttachRefused):
                await asyncio.wait_for(task, 5.0)
            monkeypatch.undo()
            await local.aclose()

    asyncio.run(asyncio.wait_for(run(), LIMIT_S))
    assert [p["text"] for p in _posts(runtime)] == ["Heard 1", "Heard 2"]
    assert [p["external_event_id"] for p in _posts(runtime)] == ["1" * 32, "2" * 32]
    one, two = invoked
    assert (
        set(one["payload"]) == {"prompt"}
        and "the build broke" in one["payload"]["prompt"]
    )
    assert "mentioned you again" in two["payload"]["prompt"]
    assert one["session"] == two["session"] and len(one["session"]) == 51
    # The contract kept the conversation: the second run was given the first.
    assert [len(prompts) for prompts in heard.prompts] == [1, 2]
    assert heard.offered == [0, 0]
    assert get_agui_app(AGENT_ID) is None


def test_a_refused_invocation_is_no_answer(heard: Heard, tmp_path: Path) -> None:
    """An invocation the contract refuses says no answer, and the bridge goes on."""
    runtime = Session()

    async def run() -> None:
        local, _ = local_agent("blank", "agentcore")
        assert isinstance(local, AgentCoreTurns)
        # Not a Datalayer session: the contract answers 400.
        local._headers[contract.SESSION_HEADER] = "short"
        bridge = _bridge(runtime)
        bridge.heard(_mention("4" * 32))
        try:
            await _drive(bridge, tmp_path, local, lambda: _posts(runtime))
        finally:
            await local.aclose()

    asyncio.run(asyncio.wait_for(run(), LIMIT_S))
    assert _posts(runtime)[0]["text"] == (
        "The local agent stopped without an answer to this mention."
    )
    assert heard.prompts == []


# --- what is refused at start --------------------------------------------------------------


def test_what_cannot_be_driven_is_refused_in_a_sentence(
    heard: Heard, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No such agentspec, another harness, another target, an AgentCore deployment's environment."""
    with pytest.raises(ValueError, match="The library has no agentspec 'nope'"):
        local_agent("nope")
    with pytest.raises(ValueError, match="runs the claude-code harness"):
        local_agent("coding-agent-claude-code")
    with pytest.raises(ValueError, match="--target is agentcore, not kagent"):
        local_agent("blank", "kagent")
    monkeypatch.setenv("AGENTCORE_DEPLOYMENT_UID", "01JDEPLOYMENT0000000000000")
    with pytest.raises(ValueError, match="AGENTCORE_DEPLOYMENT_UID names"):
        local_agent("blank", "agentcore")
    assert get_agui_app(AGENT_ID) is None


def test_the_cli_refuses_before_the_machine_s_key_is_read(
    heard: Heard, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--drive agent without a spec, with a sandbox, a folder, another client or target; --spec without it."""
    from typer.testing import CliRunner

    from agent_runtimes.commands.sessions import app

    def key(client: str) -> Any:
        raise AssertionError("The machine's key is read after the checks.")

    monkeypatch.setattr("agent_teams.mentions.invites.machine_key", key)
    runner = CliRunner()
    for args, said in (
        (["--drive", "agent"], "say which, --spec <agentspec>"),
        (
            ["--drive", "agent", "--spec", "blank", "--sandbox", "workspace-write"],
            "it has no tool and no folder",
        ),
        (
            ["--drive", "agent", "--spec", "blank", "--cwd", "."],
            "it has no tool and no folder",
        ),
        (
            ["--drive", "agent", "--spec", "blank", "--target", "kagent"],
            "--target is agentcore, not kagent",
        ),
        (
            ["--drive", "agent", "--spec", "blank", "--client", "agentcore"],
            "--drive agent attaches datalayer, not --client agentcore",
        ),
        (
            [
                "--drive",
                "agent",
                "--spec",
                "blank",
                "--target",
                "agentcore",
                "--client",
                "datalayer",
            ],
            "--drive agent --target agentcore attaches agentcore, not --client datalayer",
        ),
        (["--drive", "agent", "--spec", "nope"], "The library has no agentspec"),
        (["--client", "datalayer", "--spec", "blank"], "go with --drive agent"),
        (["--client", "codex", "--target", "agentcore"], "go with --drive agent"),
    ):
        refused = runner.invoke(app, ["attach", ADDRESS, *args])
        assert refused.exit_code == 1, (args, refused.stderr)
        assert said in " ".join(refused.stderr.split()), (args, refused.stderr)


@pytest.mark.parametrize(
    ("target", "client"), [([], "datalayer"), (["--target", "agentcore"], "agentcore")]
)
def test_the_cli_joins_with_the_key_of_the_local_agent_s_client(
    heard: Heard, monkeypatch: pytest.MonkeyPatch, target: List[str], client: str
) -> None:
    """A driven local agent joins as its own client: its machine key, its attached agent."""
    from agent_teams.mentions.invites import InvitesRefused
    from typer.testing import CliRunner

    from agent_runtimes.commands.sessions import app

    asked: List[str] = []

    def key(said: str) -> Any:
        asked.append(said)
        raise InvitesRefused("No key in this test.")

    monkeypatch.setattr("agent_teams.mentions.invites.machine_key", key)
    refused = CliRunner().invoke(
        app, ["attach", ADDRESS, "--drive", "agent", "--spec", "blank", *target]
    )
    assert refused.exit_code == 1 and "No key in this test." in refused.stderr
    assert asked == [client]


@pytest.mark.parametrize(
    ("client", "starts"),
    [
        ("datalayer", "--drive agent --spec <agentspec>"),
        ("agentcore", "--drive agent --spec <agentspec> --target agentcore"),
    ],
)
def test_an_invite_of_a_local_agent_says_the_command_that_runs_it(
    monkeypatch: pytest.MonkeyPatch, client: str, starts: str
) -> None:
    """No config to paste for a local Datalayer agent: the invite says how it is started."""
    from typer.testing import CliRunner

    from agent_runtimes.commands import sessions

    asked: List[Dict[str, Any]] = []

    async def invite(token: str, address: str, **said: Any) -> Dict[str, Any]:
        asked.append({"address": address, **said})
        return {
            "invite": {
                "uid": "01JINVITE00000000000000000",
                "expires": "2027-01-02T18:00:00+00:00",
                "sponsor": {"uid": "ann", "name": "Ann"},
            }
        }

    monkeypatch.setattr("agent_teams.mentions.invites.invite", invite)
    monkeypatch.setattr(sessions, "_token", lambda: "signed-in")
    said = CliRunner().invoke(sessions.app, ["invite", ADDRESS, "--client", client])
    assert said.exit_code == 0, said.stderr
    assert asked[0]["client"] == client
    printed = " ".join(said.stdout.split())
    assert f"agent sessions attach {ADDRESS.upper()} {starts}" in printed
    assert "claude mcp add" not in printed and "config.toml" not in printed
    refused = CliRunner().invoke(
        sessions.app, ["invite", ADDRESS, "--client", client, "--setup"]
    )
    assert refused.exit_code == 1 and "--setup writes the config of" in refused.stderr
