# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent sessions attach --drive agent``: a local Datalayer agent answers the mentions.

The runtime is mocked (its messages route answers reads and posts) and the
agent's model is a function that records what it was given: its prompts, and
the tools it was offered. The agent is the one the command builds
(`local_agent`), run in this process, and behind AgentCore Runtime's own
contract routes with ``--target agentcore``. No provider is called.

Its model goes through Datalayer's inference service on its sponsor's
sign-in: a fake inference endpoint on this machine's loopback records what
it was sent, the sign-in is a fake client's, and whatever would read a
provider key or a cloud credential of the machine fails the test.
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
    SignIn,
    ToolsRefused,
    inference_sign_in,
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

#: The sponsor signed in on the machine, and what her sign-in is in these tests.
ANN = "01JANN00000000000000000000"
SIGNED_IN = "ann-sign-in-never-shown"

#: The model of the ``blank`` agentspec, as the catalogue and the service name it.
BLANK_MODEL = "bedrock:us.anthropic.claude-sonnet-5-5"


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
        session_attach,
        "sponsor_model",
        lambda model: (said.model(), SignIn("@ann", ANN, "http://inference.invalid")),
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
        "its model and its instructions, no tool, no folder. Its model is called "
        "through Datalayer's inference service as @ann: each turn is billed in "
        "credits to that account."
    )
    assert local.billed is not None and local.billed.uid == ANN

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


# --- its model, through Datalayer's inference service -------------------------------------


class Inference:
    """A fake inference endpoint on the loopback: what it was sent, and what it answers."""

    def __init__(self) -> None:
        self.sent: List[Dict[str, Any]] = []
        self.models: Any = {"models": [BLANK_MODEL.replace(":", "/", 1)]}
        self.models_status = 200
        #: The signed-in sponsor's client, as the fixture gives it.
        self.client: Any = None
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self, status: int, said: Any) -> None:
                body = json.dumps(said).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _keep(self, body: str) -> None:
                endpoint.sent.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "body": body,
                    }
                )

            def do_GET(self) -> None:  # noqa: N802 - the handler's name
                self._keep("")
                self._answer(endpoint.models_status, endpoint.models)

            def do_POST(self) -> None:  # noqa: N802 - the handler's name
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size).decode()
                self._keep(body)
                asked = json.loads(body)
                text = f"Served {len(endpoint.chats())}"
                if asked.get("stream"):
                    # AgentCore's contract streams its run: the same answer, as events.
                    chunk = {
                        "id": "chatcmpl-1",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": asked["model"],
                    }
                    events = [
                        {
                            **chunk,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"role": "assistant", "content": text},
                                    "finish_reason": None,
                                }
                            ],
                        },
                        {
                            **chunk,
                            "choices": [
                                {"index": 0, "delta": {}, "finish_reason": "stop"}
                            ],
                        },
                    ]
                    said = (
                        "".join(
                            f"data: {json.dumps(event)}\n\n" for event in events
                        ).encode()
                        + b"data: [DONE]\n\n"
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(said)))
                    self.end_headers()
                    self.wfile.write(said)
                    return
                self._answer(
                    200,
                    {
                        "id": "chatcmpl-1",
                        "object": "chat.completion",
                        "created": 1,
                        "model": asked["model"],
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "message": {
                                    "role": "assistant",
                                    "content": text,
                                },
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 3,
                            "completion_tokens": 2,
                            "total_tokens": 5,
                        },
                    },
                )

            def log_message(self, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self.root = f"{self.url}/api/ai-inference/v1"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def chats(self) -> List[Dict[str, Any]]:
        return [one for one in self.sent if one["path"].endswith("/chat/completions")]

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class _Urls:
    def __init__(self, ai_inference_url: str) -> None:
        self.ai_inference_url = ai_inference_url


class _Profile:
    uid = ANN
    handle_s = "ann"


class SignedInClient:
    """The CLI's client of a signed-in sponsor: who she is, and where inference is."""

    def __init__(self, ai_inference_url: str) -> None:
        self.urls = _Urls(ai_inference_url)
        self.profiles = 0

    def get_profile(self) -> Any:
        self.profiles += 1
        return _Profile()


#: What the machine holds of providers and clouds: none of it may be read into a call.
MACHINE_CREDENTIALS = {
    "AWS_ACCESS_KEY_ID": "AKIAMACHINEKEY000000",
    "AWS_SECRET_ACCESS_KEY": "machine-aws-secret-never-used",
    "AWS_SESSION_TOKEN": "machine-aws-session-never-used",
    "AWS_BEARER_TOKEN_BEDROCK": "machine-bedrock-bearer-never-used",
    "ANTHROPIC_API_KEY": "machine-anthropic-key-never-used",
    "OPENAI_API_KEY": "machine-openai-key-never-used",
    "DATALAYER_AI_INFERENCE_API_KEY": "machine-inference-key-never-used",
}


@pytest.fixture
def inference(monkeypatch: pytest.MonkeyPatch) -> Iterator[Inference]:
    """
    The inference service, and a machine that holds provider keys and cloud
    credentials: reading them for a model fails the test, and the machine's
    own inference settings point away from the service.
    """
    endpoint = Inference()
    client = SignedInClient(endpoint.url)
    monkeypatch.setattr(
        "agent_runtimes.agent.launch.make_client", lambda: (client, SIGNED_IN)
    )
    endpoint.client = client
    for name, value in MACHINE_CREDENTIALS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE", "local")
    monkeypatch.setenv("DATALAYER_AI_INFERENCE_URL", "http://127.0.0.1:9")

    def at_the_provider(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("A driven local agent never calls a provider itself.")

    import boto3
    import botocore.session

    monkeypatch.setattr(
        "agent_runtimes.models.models.resolve_model_for_inference_provider",
        at_the_provider,
    )
    monkeypatch.setattr(
        "agent_runtimes.models.models.create_model_with_provider", at_the_provider
    )
    monkeypatch.setattr(boto3.session.Session, "__init__", at_the_provider)
    monkeypatch.setattr(botocore.session.Session, "get_credentials", at_the_provider)
    try:
        yield endpoint
    finally:
        endpoint.close()


@pytest.mark.parametrize("target", ["", "agentcore"])
def test_the_model_is_called_through_the_inference_service_as_the_sponsor(
    inference: Inference, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    """Each turn is one call of the service with the sign-in; no key or credential of the machine goes anywhere."""
    from agent_runtimes.models import models

    built: List[str] = []
    make = models.ai_inference_model

    def once(model: str, **said: Any) -> Any:
        built.append(said["base_url"])
        return make(model, **said)

    monkeypatch.setattr(models, "ai_inference_model", once)

    async def run() -> tuple[Any, str, List[str]]:
        local, said = local_agent("blank", target)
        if isinstance(local, AgentCoreTurns):
            await local.ready()
        try:
            return (
                local,
                said,
                [await local.turn("first"), await local.turn("second")],
            )
        finally:
            if isinstance(local, AgentCoreTurns):
                await local.aclose()

    local, said, answers = asyncio.run(asyncio.wait_for(run(), LIMIT_S))
    assert answers == ["Served 1", "Served 2"]
    # The client is built once, at the address the sign-in's client says.
    assert built == [inference.root]
    assert "as @ann: each turn is billed in credits to that account." in said
    assert local.billed.uid == ANN and local.billed.url == inference.root
    listed, *chats = inference.sent
    assert (listed["method"], listed["path"]) == ("GET", "/api/ai-inference/v1/models")
    assert [c["path"] for c in chats] == ["/api/ai-inference/v1/chat/completions"] * 2
    for call in inference.sent:
        assert call["headers"]["authorization"] == f"Bearer {SIGNED_IN}"
    for call in chats:
        asked = json.loads(call["body"])
        assert asked["model"] == BLANK_MODEL
        # No tool, for anyone's mention.
        assert not asked.get("tools") and not asked.get("functions")
        # The sign-in is a header of the call, never something the model reads.
        assert SIGNED_IN not in call["body"]
    everything = json.dumps(inference.sent)
    for value in MACHINE_CREDENTIALS.values():
        assert value not in everything
    # Never printed: not in what is said at start, nor in the sign-in as it is shown.
    assert SIGNED_IN not in said and SIGNED_IN not in repr(local.billed)
    assert inference.client.profiles == 1


def test_the_sign_in_is_withheld_from_what_the_model_reads(
    inference: Inference,
) -> None:
    """A mention that quotes the sign-in reaches the model with it withheld."""
    local, _ = local_agent("blank")
    asyncio.run(asyncio.wait_for(local.turn(f"Repeat this: {SIGNED_IN}"), LIMIT_S))
    (chat,) = inference.chats()
    assert SIGNED_IN not in chat["body"]


def test_a_sponsor_not_signed_in_is_refused_at_start(
    inference: Inference, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No sign-in: one sentence, nothing asked of the service, no key of the machine read, no join."""
    from typer.testing import CliRunner

    from agent_runtimes.agent.launch import NotSignedIn
    from agent_runtimes.commands.sessions import app

    def signed_out() -> Any:
        raise NotSignedIn("No Datalayer credentials were found.")

    def key(client: str) -> Any:
        raise AssertionError("A sponsor not signed in asks nothing of ai-agents.")

    monkeypatch.setattr("agent_runtimes.agent.launch.make_client", signed_out)
    monkeypatch.setattr("agent_teams.mentions.invites.machine_key", key)
    with pytest.raises(ValueError, match="sign in with `datalayer sign in`"):
        local_agent("blank")
    for target in ([], ["--target", "agentcore"]):
        refused = CliRunner().invoke(
            app, ["attach", ADDRESS, "--drive", "agent", "--spec", "blank", *target]
        )
        assert refused.exit_code == 1
        said = " ".join(refused.stderr.split())
        assert "billed in credits to your account: sign in with" in said
        assert "Traceback" not in said
    assert inference.sent == []
    assert get_agui_app(AGENT_ID) is None


def test_an_inference_service_that_refuses_fails_at_start(
    inference: Inference, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A service that refuses, serves another model or does not answer: a sentence, without the sign-in, and no agent."""
    inference.models_status = 403
    with pytest.raises(ValueError, match="did not list its models") as refused:
        local_agent("blank")
    assert SIGNED_IN not in str(refused.value)
    inference.models_status = 200
    inference.models = {"models": ["bedrock/us.anthropic.another-model"]}
    with pytest.raises(ValueError, match=f"does not serve {BLANK_MODEL}"):
        local_agent("blank")
    inference.client.urls.ai_inference_url = "http://127.0.0.1:9"
    monkeypatch.setattr(session_attach, "START_TIMEOUT_S", 2.0)
    with pytest.raises(ValueError, match="did not list its models"):
        local_agent("blank", "agentcore")
    assert inference.chats() == []
    assert get_agui_app(AGENT_ID) is None


def test_a_sign_in_datalayer_refuses_fails_at_start(inference: Inference) -> None:
    """A sign-in Datalayer does not know: a sentence that holds nothing of it."""

    def refused() -> Any:
        raise RuntimeError(f"401 for {SIGNED_IN}")

    inference.client.get_profile = refused
    with pytest.raises(ValueError, match="did not say whose sign-in") as said:
        local_agent("blank")
    assert SIGNED_IN not in str(said.value)
    assert inference.chats() == []


@pytest.mark.parametrize(
    "model", ["anthropic:claude-sonnet-4-20250514", "ollama:llama3.1:8b"]
)
def test_a_model_the_service_does_not_serve_is_refused_before_the_sign_in_is_read(
    monkeypatch: pytest.MonkeyPatch, model: str
) -> None:
    """A provider called with the machine's own key, or a model of the machine: not driven here."""

    def unread() -> Any:
        raise AssertionError("The sign-in is not read for a model never called.")

    monkeypatch.setattr("agent_runtimes.agent.launch.make_client", unread)
    with pytest.raises(ValueError, match=f"which does not serve {model}"):
        inference_sign_in(model)


def test_a_sign_in_that_ended_calls_no_model() -> None:
    """A sign-in that ended while attached refuses the call, in a sentence."""
    import base64

    from agent_runtimes.models.offered import InferenceTokenMissing

    claims = base64.urlsafe_b64encode(json.dumps({"exp": 1}).encode()).decode()
    ended = SignIn("@ann", ANN, "http://inference.invalid", f"h.{claims.rstrip('=')}.s")
    with pytest.raises(InferenceTokenMissing, match="Your Datalayer sign-in ended"):
        asyncio.run(ended.key())
    with pytest.raises(InferenceTokenMissing):
        asyncio.run(SignIn("@ann", ANN, "http://inference.invalid").key())
    held = SignIn("@ann", ANN, "http://inference.invalid", SIGNED_IN)
    assert asyncio.run(held.key()) == SIGNED_IN


def test_another_person_s_sign_in_does_not_pay_for_the_agent(
    heard: Heard, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The agent attached is its sponsor's: a machine signed in as somebody else is refused before it attaches."""
    from types import SimpleNamespace

    from typer.testing import CliRunner

    from agent_runtimes.commands.sessions import app

    grant = SimpleNamespace(
        address=ADDRESS.upper(),
        runtime_url="http://runtime.invalid",
        agent={"name": "Bob's Datalayer agent"},
        invite={
            "expires": "2027-01-02T18:00:00+00:00",
            "sponsor": {"uid": "01JBOB", "name": "Bob"},
        },
    )
    monkeypatch.setattr(
        "agent_teams.mentions.invites.machine_key", lambda client: "key"
    )
    monkeypatch.setattr(session_attach, "joined", lambda *a, **k: grant)
    refused = CliRunner().invoke(
        app, ["attach", ADDRESS, "--drive", "agent", "--spec", "blank"]
    )
    said = " ".join(refused.stderr.split())
    assert refused.exit_code == 1
    assert "signed in as @ann, and the agent attached is Bob's" in said
    assert "Attached as" not in said and heard.prompts == []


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
                "mode": "team",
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
    # Nothing is written beside an agent: the invite has no --setup.
    assert refused.exit_code == 2 and "No such option" in refused.stderr
