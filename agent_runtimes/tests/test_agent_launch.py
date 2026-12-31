# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Where ``agent`` runs its agent: here, or on Datalayer."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List

import httpx
import pytest

from agent_runtimes.agent import launch
from agent_runtimes.agent.launch import (
    CLOUD,
    DEFAULT_MINUTES,
    LOCAL,
    SHIPPED_AGENTSPEC,
    CloudLaunch,
    NotSignedIn,
    Relay,
    choose_environment,
    choose_minutes,
    choose_where,
    finish_cloud,
    minutes_problem,
    where_of_agent,
)
from agent_runtimes.agent.start_lists import START_QUESTION

#: What the platform's agents environment declares (``ai-agents-env``).
AGENT_CAPABILITIES = {"capabilities": [{"name": "agent", "enabled": True}]}


@dataclass
class Env:
    name: str
    title: str = ""
    burning_rate: float = 0.01
    metadata: Any = None


def said_rows(text: str) -> List[str]:
    """Each line said, a command and what it does joined by `` | `` however wide its column."""
    import re

    return [" | ".join(re.split(r"\s{3,}", line.strip())) for line in text.splitlines()]


def test_agent_runs_on_datalayer_unless_local(monkeypatch: pytest.MonkeyPatch) -> None:
    """Signed in, `agent` alone is the cloud; --local is this machine; nothing is asked."""
    monkeypatch.setattr(launch, "signed_in", lambda: True)
    assert where_of_agent() == CLOUD
    assert where_of_agent(cloud=True) == CLOUD
    assert where_of_agent(local=True) == LOCAL
    with pytest.raises(ValueError):
        where_of_agent(local=True, cloud=True)


def test_signed_out_agent_runs_on_this_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Signed out, `agent` alone runs here; --cloud still asks for Datalayer (and says to sign in)."""
    monkeypatch.setattr(launch, "signed_in", lambda: False)
    assert where_of_agent() == LOCAL
    assert where_of_agent(cloud=True) == CLOUD


def test_the_key_source_names_the_environment_variable_or_the_sign_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in launch.KEY_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(launch, "signed_in", lambda: False)
    assert launch.key_source() is None
    monkeypatch.setattr(launch, "signed_in", lambda: True)
    assert launch.key_source() == "sign-in"
    monkeypatch.setenv("DATALAYER_API_KEY", "k")
    assert launch.key_source() == "DATALAYER_API_KEY"


def test_the_welcome_says_who_and_with_which_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.chat.tux import CliTux

    monkeypatch.setattr(launch, "key_source", lambda: None)
    out = CliTux._welcome_lines("Eric Charles")
    assert out == ["Welcome!"]
    assert not any("Eric" in line for line in out)
    monkeypatch.setattr(launch, "key_source", lambda: "sign-in")
    assert CliTux._welcome_lines("Eric Charles") == ["Welcome back Eric Charles!"]
    monkeypatch.setattr(launch, "key_source", lambda: "TEST_DATALAYER_API_KEY")
    assert CliTux._welcome_lines("Eric Charles") == ["Welcome back Eric Charles!"]


def test_whoami_says_who_and_where_the_key_comes_from() -> None:
    from agent_runtimes.chat.commands import whoami

    assert whoami.key_words(None).startswith("none: run `datalayer sign in`")
    assert "your sign-in" in whoami.key_words("sign-in")
    assert "TEST_DATALAYER_API_KEY environment variable" in whoami.key_words(
        "TEST_DATALAYER_API_KEY"
    )
    lines = whoami.profile_lines(
        {
            "first_name_t": "Eric",
            "last_name_t": "Charles",
            "handle_s": "eric",
            "uid": "U1",
            "roles_ss": ["platform_member"],
        }
    )
    assert lines == [
        "  Name:   Eric Charles",
        "  Handle: eric",
        "  UID:    U1",
        "  Roles:  platform_member",
    ]
    from agent_runtimes.chat.commands import _BUILTIN_GROUPS

    assert "whoami" in dict(_BUILTIN_GROUPS)["Session"]


def test_an_application_is_asked_where_and_nothing_is_remembered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`agent specs run` asks, this machine proposed each time; no `where` kept."""
    prefs = tmp_path / "agent.json"
    monkeypatch.setattr(launch, "PREFERENCES", prefs)
    assert choose_where(local=True) == LOCAL
    assert choose_where(cloud=True) == CLOUD
    with pytest.raises(ValueError):
        choose_where(local=True, cloud=True)
    # Nobody at the terminal: never something billed by surprise.
    assert choose_where(can_ask=False) == LOCAL
    defaults: List[str] = []

    def ask(question: str, choices: list, default: str) -> str:
        defaults.append(default)
        assert [value for _, value in choices] == [LOCAL, CLOUD]
        return CLOUD

    assert choose_where(can_ask=True, ask=ask) == CLOUD
    assert choose_where(can_ask=True, ask=ask) == CLOUD
    assert defaults == [LOCAL, LOCAL]
    assert not prefs.exists()
    with pytest.raises(KeyboardInterrupt):
        choose_where(can_ask=True, ask=lambda *_: None)


def test_the_default_agentspec_is_kept_in_the_preferences(tmp_path: Path) -> None:
    prefs = tmp_path / "agent.json"
    assert launch.default_agentspec(prefs) == SHIPPED_AGENTSPEC == "assistant"
    assert not launch.default_agentspec_is_set(prefs)
    # An old `where` is dropped as the file is written again.
    prefs.write_text(json.dumps({"where": "cloud", "other": 1}))
    launch.set_default_agentspec("crawler", prefs)
    assert launch.default_agentspec(prefs) == "crawler"
    assert launch.default_agentspec_is_set(prefs)
    assert json.loads(prefs.read_text()) == {"other": 1, "default_agentspec": "crawler"}


def test_the_environment_and_the_minutes() -> None:
    envs = [
        Env(
            "python-cpu-env", "Python", metadata={"capabilities": [{"name": "sandbox"}]}
        ),
        Env("ai-agents-env", "Agents", metadata=AGENT_CAPABILITIES),
    ]
    assert choose_environment(envs, can_ask=False).name == "ai-agents-env"
    with pytest.raises(launch.CloudRefused, match="cannot launch an agent"):
        choose_environment(envs, environment="python-cpu-env", can_ask=True)
    with pytest.raises(launch.CloudRefused, match="no environment named"):
        choose_environment(envs, environment="nope", can_ask=False)
    offered: List[list] = []

    def pick(question: str, choices: list, default: str) -> str:
        offered.append(choices)
        assert default == "ai-agents-env"
        return default

    assert choose_environment(envs, can_ask=True, ask=pick).name == "ai-agents-env"
    # The agent-capable first; the other behind "Show disabled environments".
    assert [(c[1], c[2]) for c in offered[0]] == [
        ("ai-agents-env", ""),
        (launch.SHOW_DISABLED, ""),
    ]

    assert choose_minutes(envs[1], can_ask=False) == DEFAULT_MINUTES
    assert choose_minutes(envs[1], minutes=12, can_ask=True) == 12
    with pytest.raises(ValueError):
        choose_minutes(envs[1], minutes=0, can_ask=False)
    asked: List[str] = []

    def ask(question: str, default: str, validate: Any) -> str:
        asked.append(question)
        assert validate("abc") is not True and validate("45") is True
        return "45"

    assert choose_minutes(envs[1], can_ask=True, ask=ask) == 45
    assert "0.60 credits a minute" in asked[0]
    assert minutes_problem("10") is None and minutes_problem("999")


def _upstream() -> tuple[Any, str]:
    """A runtime stand-in: says what it was asked, and streams."""
    import uvicorn
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse, StreamingResponse
    from starlette.routing import Route

    async def echo(request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "path": request.url.path,
                "query": request.url.query,
                "auth": request.headers.get("authorization"),
                "body": (await request.body()).decode(),
            }
        )

    async def stream(request: Request) -> StreamingResponse:
        async def events():
            for index in range(3):
                yield f"data: {index}\n\n".encode()

        return StreamingResponse(events(), media_type="text/event-stream")

    port = launch._free_port()
    app = Starlette(
        routes=[
            Route("/agent-runtimes/pool/runtime/stream", stream),
            Route("/{path:path}", echo, methods=["GET", "POST"]),
        ]
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    return server, f"http://127.0.0.1:{port}/agent-runtimes/pool/runtime"


def test_the_relay_reaches_the_runtime_as_the_person_and_streams() -> None:
    server, target = _upstream()
    relay = Relay(target=target, token="the-token").start()
    try:
        answer = httpx.post(
            f"{relay.url}/api/v1/ag-ui/default/?x=1",
            content="hello",
            headers={"Authorization": "Bearer somebody-else"},
        ).json()
        assert answer == {
            "path": "/agent-runtimes/pool/runtime/api/v1/ag-ui/default/",
            "query": "x=1",
            # The person's token, never what the caller sent.
            "auth": "Bearer the-token",
            "body": "hello",
        }
        with httpx.stream("GET", f"{relay.url}/stream") as response:
            assert response.headers["content-type"].startswith("text/event-stream")
            assert "".join(response.iter_text()) == "data: 0\n\ndata: 1\n\ndata: 2\n\n"
    finally:
        relay.stop()
        server.should_exit = True


def _socket_upstream() -> tuple[Any, str, List[dict]]:
    """A runtime stand-in with a ui socket: welcomes a hello, says what it
    was asked, and closes as a reader too slow is closed (4429) on ``slow``.
    """
    import uvicorn
    from starlette.applications import Starlette
    from starlette.routing import WebSocketRoute
    from starlette.websockets import WebSocket

    asked: List[dict] = []

    async def ui(websocket: WebSocket) -> None:
        await websocket.accept(subprotocol="reactor.ui.v1")
        hello = json.loads(await websocket.receive_text())
        asked.append(
            {
                "path": websocket.url.path,
                "query": websocket.url.query,
                "auth": websocket.headers.get("authorization"),
                "hello": hello,
            }
        )
        if hello.get("scope") == "another":
            await websocket.close(code=4403, reason="No session another is held here.")
            return
        await websocket.send_text(json.dumps({"t": "welcome", "seq": 0}))
        while True:
            said = await websocket.receive_text()
            if said == "slow":
                await websocket.close(code=4429, reason="Too slow.")
                return
            asked.append({"then": said})
            await websocket.send_text(f"heard {said}")

    port = launch._free_port()
    app = Starlette(
        routes=[WebSocketRoute("/agent-runtimes/pool/runtime/api/v1/agents/ui", ui)]
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    return server, f"http://127.0.0.1:{port}/agent-runtimes/pool/runtime", asked


def test_the_relay_reaches_the_runtimes_sockets_as_the_person() -> None:
    """A session's ui socket through the relay: its hello signed as the
    person, frames both ways, and the runtime's close code as it sent it.
    A relay that forwarded requests only refused every socket (HTTP 403),
    and a cloud session's live messages stopped as it was resumed.
    """
    import asyncio

    from websockets.asyncio.client import connect
    from websockets.exceptions import ConnectionClosed

    from agent_runtimes.sessions.said import UI_WS_PROTOCOL, ui_socket_url

    server, target, asked = _socket_upstream()
    relay = Relay(target=target, token="the-token").start()

    async def talk() -> tuple[str, str, Any, Any]:
        async with connect(
            f"{ui_socket_url(relay.url)}?x=1", subprotocols=[UI_WS_PROTOCOL]
        ) as socket:
            await socket.send(
                json.dumps({"t": "hello", "token": "somebody-else", "scope": "S1"})
            )
            welcome = await socket.recv()
            # Only the hello is signed: what follows is passed on as it is.
            await socket.send(json.dumps({"t": "hello", "token": "kept"}))
            heard = await socket.recv()
            await socket.send("slow")
            with pytest.raises(ConnectionClosed) as closed:
                await socket.recv()
            return welcome, heard, socket.subprotocol, closed.value.rcvd

    async def refused() -> Any:
        async with connect(
            ui_socket_url(relay.url), subprotocols=[UI_WS_PROTOCOL]
        ) as socket:
            await socket.send(
                json.dumps({"t": "hello", "token": "", "scope": "another"})
            )
            with pytest.raises(ConnectionClosed) as closed:
                await socket.recv()
            return closed.value.rcvd

    try:
        welcome, heard, subprotocol, slow = asyncio.run(talk())
        assert json.loads(welcome) == {"t": "welcome", "seq": 0}
        assert subprotocol == UI_WS_PROTOCOL
        assert asked[0] == {
            "path": "/agent-runtimes/pool/runtime/api/v1/agents/ui",
            "query": "x=1",
            "auth": "Bearer the-token",
            # The person's token, never what the caller sent.
            "hello": {"t": "hello", "token": "the-token", "scope": "S1"},
        }
        assert asked[1] == {"then": json.dumps({"t": "hello", "token": "kept"})}
        assert heard == "heard " + json.dumps({"t": "hello", "token": "kept"})
        assert (slow.code, slow.reason) == (4429, "Too slow.")
        gone = asyncio.run(refused())
        assert (gone.code, gone.reason) == (4403, "No session another is held here.")
        assert asked[-1]["hello"]["token"] == "the-token"
    finally:
        relay.stop()
        server.should_exit = True


def test_a_socket_the_runtime_does_not_open_is_closed_with_why() -> None:
    import asyncio

    from websockets.asyncio.client import connect
    from websockets.exceptions import ConnectionClosed

    relay = Relay(target=f"http://127.0.0.1:{launch._free_port()}", token="t").start()

    async def talk() -> Any:
        async with connect(f"ws://127.0.0.1:{relay.port}/api/v1/agents/ui") as socket:
            with pytest.raises(ConnectionClosed) as closed:
                await socket.recv()
            return closed.value.rcvd

    try:
        gone = asyncio.run(talk())
        assert gone.code == 1011
        assert gone.reason.startswith(launch.RUNTIME_SILENT)
    finally:
        relay.stop()


def test_only_a_hello_is_signed() -> None:
    assert json.loads(launch.signed_hello('{"t": "hello", "scope": "S"}', "tok")) == {
        "t": "hello",
        "scope": "S",
        "token": "tok",
    }
    assert launch.signed_hello('{"t": "pong"}', "tok") == '{"t": "pong"}'
    assert launch.signed_hello("not json", "tok") == "not json"
    assert launch.socket_url("https://h/x") == "wss://h/x"
    assert launch.socket_url("http://127.0.0.1:1/x") == "ws://127.0.0.1:1/x"


#: What `agent` says once it paused the cloud agent runtime-1 it leaves.
PAUSED_RUNTIME_1 = (
    "Paused cloud agent runtime-1: its conversations are kept. "
    "To carry on, the Datalayer UI or:\n"
    "  agent runtimes resume runtime-1"
)


class FakeClient:
    def __init__(self, stops: bool = True):
        self.stopped: List[str] = []
        self.paused: List[str] = []
        self.created: dict = {}
        self.stops = stops
        #: The Agents made before each launch (`POST /agents`), and those deleted.
        self.agents_made: List[dict] = []
        self.agents_deleted: List[str] = []
        #: The Agents the Operator lists (`GET /agents`): none unless a test says.
        self.agents: List[dict] = []

    def list_agents(self, phase: Any = None) -> List[dict]:
        return self.agents

    def _get_api_key(self) -> str:
        return "the-token"

    def create_agent(self, **asked: Any) -> dict:
        self.agents_made.append(asked)
        return {"uid": "01AGENT", "name": asked["name"]}

    def delete_agent(self, uid: str) -> None:
        self.agents_deleted.append(uid)

    def list_environments(self) -> list:
        return [Env("ai-agents-env", "Agents", 0.02, AGENT_CAPABILITIES)]

    def create_runtime(self, **kwargs: Any) -> Any:
        self.created = kwargs
        return type(
            "Runtime",
            (),
            {
                "runtime_name": "runtime-1",
                "ingress": "https://run1.example/jupyter/server/pool/runtime-1",
                "jupyter_token": "the-jupyter-token",
            },
        )()

    def stop_runtime(self, name: str) -> bool:
        self.stopped.append(name)
        return self.stops

    def pause_runtime(self, name: str) -> bool:
        self.paused.append(name)
        return self.stops


def test_launch_reserves_what_was_chosen_and_reaches_it_through_a_relay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient()
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: True
    )
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: True)
    started = launch.launch_cloud("crawler", minutes=15, can_ask=False)
    try:
        assert client.created == {
            "environment": "ai-agents-env",
            "time_reservation": 15,
            "agent_spec_id": "crawler",
            "agent_uid": "01AGENT",
        }
        assert client.agents_made[0]["made_by"] == "catalogue"
        assert (
            started.relay.target == "https://run1.example/agent-runtimes/pool/runtime-1"
        )
        assert started.agent_url == f"{started.relay.url}/api/v1/ag-ui/default/"
        assert started.credits == pytest.approx(0.02 * 60 * 15)
    finally:
        started.relay.stop()


def test_a_runtime_that_never_answers_is_deleted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient()
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: False)
    with pytest.raises(RuntimeError, match="did not answer"):
        launch.launch_cloud("crawler", can_ask=False)
    assert client.stopped == ["runtime-1"]


def test_without_credentials_nothing_is_launched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.client import agent_client

    class NoKey:
        def __init__(self, *args: Any, **kwargs: Any):
            raise ValueError("An API key is required.")

    monkeypatch.setattr(agent_client, "AgentClient", NoKey)
    with pytest.raises(NotSignedIn):
        launch.make_client()


def _launched(client: FakeClient) -> CloudLaunch:
    relay = Relay(target="http://127.0.0.1:1", token="t")
    return CloudLaunch(
        "runtime-1",
        "ai-agents-env",
        10,
        "https://run1.example/jupyter/server/p/runtime-1",
        relay,
        client,
        "the-jupyter-token",
    )


def test_a_session_left_open_is_said_right_above_the_stop_question() -> None:
    from agent_runtimes.agent.launch import leave_session

    events: List[str] = []

    def ask(question: str, default: bool) -> bool:
        events.append(f"? {question}")
        return True

    leave_session("runtime-1", "S1")
    finish_cloud(_launched(FakeClient()), can_ask=True, ask=ask, say=events.append)
    assert events == [
        "Session S1 pauses as its runtime pauses: `agent` lists it as it starts, "
        "and `/resume S1` goes on with it.",
        "? Pause the cloud agent runtime-1? It is billed until you do.",
        PAUSED_RUNTIME_1,
    ]
    # Said once: the next finish of the same runtime has no session to say.
    events.clear()
    finish_cloud(_launched(FakeClient()), can_ask=True, ask=ask, say=events.append)
    assert events[0].startswith("? Pause the cloud agent runtime-1?")


def test_exit_says_goodbye_first_and_leaves_the_session_to_the_stop_question() -> None:
    import asyncio
    from types import SimpleNamespace

    from agent_runtimes.agent import launch
    from agent_runtimes.chat.banner import GOODBYE_MESSAGE
    from agent_runtimes.chat.commands import exit as exit_command

    printed: List[str] = []
    console = SimpleNamespace(
        print=lambda *args, **kwargs: printed.append(" ".join(map(str, args)))
    )
    session = SimpleNamespace(session_uid="S2")
    cloud = SimpleNamespace(
        console=console,
        session=session,
        cloud_runtime="runtime-2",
        _agui_client=None,
        running=True,
    )
    asyncio.run(exit_command.execute(cloud))  # type: ignore[arg-type]
    assert any(GOODBYE_MESSAGE in line for line in printed)
    assert not any("S2" in line for line in printed)
    assert launch._LEFT_SESSIONS.pop("runtime-2") == "S2"

    printed.clear()
    local = SimpleNamespace(
        console=console,
        session=session,
        cloud_runtime=None,
        _agui_client=None,
        running=True,
    )
    asyncio.run(exit_command.execute(local))  # type: ignore[arg-type]
    goodbye = next(i for i, line in enumerate(printed) if GOODBYE_MESSAGE in line)
    paused = next(i for i, line in enumerate(printed) if "Session S2 pauses" in line)
    assert goodbye < paused


def test_exit_from_a_cloud_agent_left_running_says_resume_with_its_session() -> None:
    import asyncio
    from types import SimpleNamespace

    from agent_runtimes.chat.commands import exit as exit_command

    cloud = SimpleNamespace(
        console=SimpleNamespace(print=lambda *args, **kwargs: None),
        session=SimpleNamespace(session_uid="01SESSION"),
        cloud_runtime="runtime-1",
        _agui_client=None,
        running=True,
    )
    asyncio.run(exit_command.execute(cloud))  # type: ignore[arg-type]
    said: List[str] = []
    finish_cloud(
        _launched(FakeClient()), can_ask=True, ask=lambda q, d: False, say=said.append
    )
    # Known by its ULID alone: given the agent the launch runs.
    assert "agent --resume | Reconnect to a session" in said_rows(said[-1])


def test_a_prompt_ended_otherwise_still_says_its_session() -> None:
    """Ctrl-C, Ctrl-D: the session the prompt was in (`session_open`)."""
    from agent_runtimes.agent.launch import session_open

    session_open("runtime-1", "01OPEN")
    said: List[str] = []
    finish_cloud(_launched(FakeClient()), keep=True, say=said.append)
    assert "agent --resume | Reconnect to a session" in said_rows(said[-1])
    # Said once: the next finish knows no session, and says the picker.
    said.clear()
    finish_cloud(_launched(FakeClient()), keep=True, say=said.append)
    assert "agent --resume | Reconnect to a session" in said_rows(said[-1])


def test_left_running_names_the_agent_and_puts_each_command_on_its_line() -> None:
    from agent_runtimes.agent.launch import leave_session

    asked: List[str] = []
    said: List[str] = []
    launch = _launched(FakeClient())
    launch.agent_name = "Assistant"
    leave_session("runtime-1", "01AGENT:01SESSION")

    def ask(question: str, default: bool) -> bool:
        asked.append(question)
        return False

    finish_cloud(launch, can_ask=True, ask=ask, say=said.append)
    assert asked == ["Pause the cloud agent Assistant? It is billed until you do."]
    assert said_rows(said[-1]) == [
        "Left running until its reservation ends.",
        "agent --connect 01AGENT:01SESSION | Reconnect to this session",
        "agent --connect 01AGENT | Create a new session on this agent",
        "agent sessions pause 01AGENT:01SESSION | Pause this session",
        "agent runtimes pause RUNTIME-1 | Pause this agent",
    ]
    # No session known, nor the agent: the picker.
    said.clear()
    finish_cloud(_launched(FakeClient()), keep=True, say=said.append)
    assert said_rows(said[-1])[1:] == [
        "agent --resume | Reconnect to a session",
        "agent runtimes pause RUNTIME-1 | Pause this agent",
    ]
    # A session known by its ULID alone, on an agent the launch knows.
    said.clear()
    launch = _launched(FakeClient())
    launch.agent_uid = "01AGENT"
    leave_session("runtime-1", "01SESSION")
    finish_cloud(launch, keep=True, say=said.append)
    assert said_rows(said[-1])[1:3] == [
        "agent --connect 01AGENT:01SESSION | Reconnect to this session",
        "agent --connect 01AGENT | Create a new session on this agent",
    ]


def test_the_end_of_a_session_pauses_the_runtime_unless_it_is_kept_running() -> None:
    said: List[str] = []
    client = FakeClient()
    finish_cloud(_launched(client), can_ask=False, say=said.append)
    # Every stop is a pause: never the delete.
    assert client.paused == ["runtime-1"] and client.stopped == []
    assert said[-1] == PAUSED_RUNTIME_1

    client = FakeClient()
    finish_cloud(_launched(client), keep=True, say=said.append)
    assert client.paused == [] and "agent runtimes pause RUNTIME-1" in said[-1]

    client = FakeClient()
    finish_cloud(
        _launched(client), can_ask=True, ask=lambda q, d: False, say=said.append
    )
    assert client.paused == []
    # Reached by its uid, whatever its agent speaks: no protocol's address.
    assert "agent --runtime" not in said[-1]
    assert "/ag-ui/" not in said[-1]

    client = FakeClient(stops=False)
    finish_cloud(
        _launched(client), can_ask=True, ask=lambda q, d: True, say=said.append
    )
    assert said[-1] == (
        "Could not pause cloud agent runtime-1: pause it with "
        "`agent runtimes pause runtime-1`."
    )


def test_an_application_is_configured_on_the_runtime_or_refused_in_sentences(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import typer

    from agent_runtimes.commands import agentspecs as commands

    calls: List[tuple] = []

    def post(url: str, json: dict, timeout: float) -> httpx.Response:
        calls.append((url, json))
        if json["agentspec"].get("id") == "refused":
            return httpx.Response(
                422,
                json={"detail": {"problems": ["There is no agent or Cog named 'x'."]}},
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200, json={"setup": []}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(httpx, "post", post)
    assert commands.configure_on("http://relay", {"id": "web-investigator"}) == {
        "setup": []
    }
    assert calls[0][0] == "http://relay/api/v1/agents/configure"
    with pytest.raises(typer.BadParameter, match="no agent or Cog named"):
        commands.configure_on("http://relay", {"id": "refused"})


@dataclass
class Running:
    runtime_name: str
    environment: str
    ingress: str
    expired_at: Any
    jupyter_token: str = "the-jupyter-token"


def test_minutes_left_read_from_what_the_platform_says() -> None:
    now = 1_760_000_000.0  # 2025-10-09T08:53:20Z
    assert launch.minutes_left(now + 600, now=now) == 10
    assert launch.minutes_left((now + 120) * 1000, now=now) == 2
    assert launch.minutes_left("2025-10-09T09:03:20Z", now=now) == 10
    assert launch.minutes_left("soon", now=now) is None
    assert launch.minutes_left(now - 60, now=now) == 0


def test_a_running_agent_runtime_is_offered_before_a_new_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtimes = [
        Running(
            "kernel-1", "python-cpu-env", "https://x/jupyter/server/p/kernel-1", None
        ),
        Running(
            "runtime-9",
            "ai-agents-env",
            "https://run1.example/jupyter/server/p/runtime-9",
            time.time() + 900,
        ),
    ]
    offered: List[list] = []

    def ask(question: str, choices: list, default: str) -> str:
        offered.append(choices)
        return default

    picked = launch.choose_running(runtimes, can_ask=True, ask=ask)
    assert picked is runtimes[1]
    # Only agent runtimes, and a new one always possible.
    assert [value for _, value in offered[0]] == ["runtime-9", "__new__"]
    assert "min left" in offered[0][0][0]
    assert (
        launch.choose_running(runtimes, can_ask=True, ask=lambda *_: "__new__") is None
    )
    assert launch.choose_running(runtimes, can_ask=False) is None

    client = FakeClient()
    client.list_runtimes = lambda: runtimes
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(
        launch, "_select", lambda question, choices, default: "runtime-9"
    )
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: True
    )
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: True)
    monkeypatch.setattr(launch, "ensure_agentspec", lambda *args, **kwargs: False)
    back = launch.launch_cloud("crawler", can_ask=True)
    try:
        # Nothing launched: the runtime that runs is the one reached.
        assert client.created == {}
        assert back.runtime_name == "runtime-9" and back.minutes >= 14
        assert back.relay.target == "https://run1.example/agent-runtimes/p/runtime-9"
    finally:
        back.relay.stop()


def test_the_start_lists_the_sessions_and_goes_on_with_the_one_picked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The start lists sessions, not agents (the user, 6 December 2026): each
    open or paused session of a running agent, with its address; picked, its
    runtime is reached and the session gone on with, so the exit's hint names
    `agent --connect <agent-ulid>:<session-ulid>`."""
    from agent_runtimes.agent import cloud_sessions

    runtimes = [
        Running(
            "runtime-9",
            "ai-agents-env",
            "https://run1.example/jupyter/server/p/runtime-9",
            time.time() + 900,
        ),
        Running(
            "runtime-7",
            "ai-agents-env",
            "https://run1.example/jupyter/server/p/runtime-7",
            time.time() + 900,
        ),
    ]
    sessions: List[dict] = [
        {
            "uid": "S1",
            "address": "A9:S1",
            "state": "open",
            "name": "Quarterly numbers",
            "turns": 3,
            "runs_on": {"kind": "runtime", "uid": "runtime-9"},
        },
        {
            "uid": "S0",
            "address": "A9:S0",
            "state": "ended",
            "runs_on": {"kind": "runtime", "uid": "runtime-9"},
        },
    ]
    offered: List[list] = []

    def ask(question: str, choices: list, default: str) -> str:
        offered.append([question, choices])
        return default

    picked = launch.choose_start(runtimes, can_ask=True, ask=ask, sessions=sessions)
    assert picked == launch.SessionPick("runtime-9", "S1", "A9")
    question, choices = offered[0]
    assert question == "You have sessions on Datalayer."
    # The open session, by its title, turns and address; the ended one left
    # out; a runtime that runs none of them listed itself.
    assert [value for _, value in choices] == ["A9:S1", "runtime-7", "__new__"]
    assert choices[0][0].startswith("Resume ")
    assert "Quarterly numbers, 3 turns, ai-agents-env · A9:S1" in choices[0][0]

    async def listed(token: str, state: str = "") -> list:
        return sessions

    monkeypatch.setattr(cloud_sessions, "live_sessions", listed)
    client = FakeClient()
    client.list_runtimes = lambda: runtimes
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "_select", lambda question, choices, default: "A9:S1")
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: True
    )
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: True)
    monkeypatch.setattr(launch, "ensure_agentspec", lambda *args, **kwargs: False)
    back = launch.launch_cloud(None, can_ask=True)
    try:
        assert client.created == {}
        assert back.runtime_name == "runtime-9"
        assert (back.session, back.agent_uid) == ("S1", "A9")
        hint = launch.left_running_said(back, "Left running.", "S1")
        assert "agent --connect A9:S1" in hint and "agent --connect A9 " in hint
    finally:
        back.relay.stop()
        launch._OPEN_SESSIONS.pop("runtime-9", None)


# --- a runtime set up for the account before anything is configured on it


def test_the_record_datalayer_sets_a_runtime_up_with_is_told_from_the_pools() -> None:
    import inspect

    from agent_runtimes.app import _create_and_register_cli_agent
    from agent_runtimes.routes.agents import CreateAgentRequest

    # What configure-from-spec records: the request the agent was created from.
    configured = CreateAgentRequest(
        name="default", agent_spec_id="assistant"
    ).model_dump()
    configured.pop("jupyter_sandbox", None)
    assert launch.set_up_by_datalayer(configured)
    assert launch.set_up_by_datalayer({**configured, "sandbox": None})

    # What a pooled pod records at boot, from the image's agentspec.
    booted_source = inspect.getsource(_create_and_register_cli_agent)
    assert '"id": getattr(agent_spec, "id", agent_id)' in booted_source
    assert '"selected_mcp_servers"' not in booted_source
    booted = {
        "id": "assistant",
        "agent_spec_id": "assistant",
        "mcp_servers": [],
    }
    assert not launch.set_up_by_datalayer(booted)
    assert not launch.set_up_by_datalayer(None)


def test_the_agent_a_runtime_starts_with_keeps_sessions() -> None:
    """`agent --local --prompt` talks to the agent the runtime made at its
    start: made without its sessions, every session was refused (409, "keeps
    no sessions: it was made without them")."""
    import asyncio

    from fastapi import FastAPI

    from agent_runtimes.agents.callers import Caller
    from agent_runtimes.agents.sessions import new_session, session_app
    from agent_runtimes.app import _create_and_register_cli_agent
    from agent_runtimes.context.session import unregister_agent as forget_context
    from agent_runtimes.routes.acp import unregister_agent
    from agent_runtimes.routes.agents import _agentspecs
    from agent_runtimes.sessions import forget_sessions, sessions_of
    from agent_runtimes.specs.agents import get_agent_spec

    name = "chat-started-with-the-runtime"

    async def started() -> tuple[str, str]:
        info = await _create_and_register_cli_agent(
            app=FastAPI(),
            agent_id=name,
            agent_spec=get_agent_spec("blank"),
            enable_codemode=False,
            skills=[],
            all_mcp_servers=[],
            api_prefix="/api/v1",
            protocol="ag-ui",
        )
        app, instance = session_app(name)
        live = await new_session(
            agent_id=name,
            app=app,
            instance=instance,
            opened_by=Caller(kind="person", uid="u-1", name="Ann", handle="ann"),
            acts_as={},
        )
        return str(info["agent"]["agent_uid"]), str(live.uid)

    try:
        agent_uid, session = asyncio.run(started())
        kept = sessions_of(name)
        assert kept is not None and kept.agent_spec_id == "blank"
        # What its sessions are addressed under is said at its start.
        assert agent_uid == kept.agent_uid and len(agent_uid) == 26
        assert len(session) == 26
    finally:
        forget_sessions(name)
        unregister_agent(name)
        forget_context(name)
        _agentspecs.pop(name, None)


def test_nothing_is_configured_before_datalayer_set_the_runtime_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient()
    calls: List[str] = []
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)

    def set_up(url: str, timeout: float = 180.0, failed: Any = None) -> bool:
        calls.append("set up")
        return True

    def speaks(url: str, timeout: float = 120.0) -> bool:
        calls.append("ag-ui")
        return True

    monkeypatch.setattr(launch, "wait_until_set_up", set_up)
    monkeypatch.setattr(launch, "speak_ag_ui", speaks)
    started = launch.launch_cloud("crawler", can_ask=False)
    try:
        assert calls == ["set up", "ag-ui"]
    finally:
        started.relay.stop()


def test_a_runtime_datalayer_never_sets_up_is_deleted_in_a_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient()
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: False
    )
    with pytest.raises(RuntimeError, match="did not set up runtime-1 in time.*deleted"):
        launch.launch_cloud("crawler", can_ask=False)
    assert client.stopped == ["runtime-1"]


def test_a_stop_says_where_and_what_it_stops() -> None:
    from agent_runtimes.agent.launch import runtime_said, stopped_said, stopping_said

    # The four: cloud or local, an agent or an agent.
    assert [
        runtime_said(cloud=cloud, app=app)
        for cloud in (True, False)
        for app in (False, True)
    ] == [
        "cloud agent",
        "cloud app",
        "local agent",
        "local app",
    ]
    assert stopping_said(cloud=False, app=True) == "Stopping local app…"
    assert stopped_said(cloud=False, app=False) == "Stopped local agent."
    assert stopped_said(cloud=True, app=True, name="r-1") == "Stopped cloud app r-1."

    # Asked before a cloud runtime is paused: an agent's, billed.
    asked: List[str] = []

    def ask(question: str, default: bool) -> bool:
        asked.append(question)
        return True

    said: List[str] = []
    finish_cloud(_launched(FakeClient()), can_ask=True, ask=ask, say=said.append)
    assert asked == ["Pause the cloud agent runtime-1? It is billed until you do."]
    assert said == [PAUSED_RUNTIME_1]
    # An app's, unmetered: no credits used, never culled for time.
    launch = _launched(FakeClient())
    launch.app, launch.unmetered = True, True
    asked.clear()
    said.clear()
    finish_cloud(launch, can_ask=True, ask=ask, say=said.append)
    assert asked == [
        "Pause the cloud app runtime-1? It is unmetered and runs until you pause it."
    ]
    assert said == [
        "Paused cloud app runtime-1: its conversations are kept. "
        "To carry on, the Datalayer UI or:\n"
        "  agent runtimes resume runtime-1"
    ]
    # Kept, and given back after a pause: the same words.
    kept: List[str] = []
    finish_cloud(launch, keep=True, say=kept.append)
    assert kept[0].startswith(
        "The cloud app runtime-1 keeps running until you pause it (unmetered, it uses no credits)."
    )


def test_a_catalogue_agent_is_sent_as_the_catalogue_writes_it() -> None:
    from agentspecs.agents import load_raw_agents, parse_agent

    made_by, spec = launch.agent_definition("data-analyst")
    assert made_by == "catalogue"
    # Its MCP servers by reference, as the runtime's agentspecs parses them.
    assert spec["mcp_servers"] and all(
        isinstance(server, str) for server in spec["mcp_servers"]
    )
    parse_agent(spec)
    with_servers = [
        agent_id
        for agent_id, raw in load_raw_agents().items()
        if raw.get("mcp_servers")
    ]
    assert with_servers
    for agent_id in with_servers:
        parse_agent(launch.agent_definition(agent_id)[1])
    with pytest.raises(launch.CloudRefused, match="No agentspec nobody"):
        launch.agent_definition("nobody")


def test_a_lent_connection_is_sent_as_lent_at_launch() -> None:
    """What the launch makes the Agent with says which connections its owner lends."""
    sent: dict[str, Any] = {}

    class Client:
        def create_agent(self, **kwargs: Any) -> dict[str, Any]:
            sent.update(kwargs)
            return {"uid": "agent-1"}

    launch.make_agent(Client(), "shared-accounting", max_credits=1.0)
    said = [(c["server"], c["as"], c["lent"]) for c in sent["spec"]["mcp_servers"]]
    assert said == [
        ("odoo:0.0.1", "user", True),
        ("odoo-accounting:0.0.1", "user", True),
    ]
    # A spec given whole, as the Studio's or a file's, the same.
    launch.make_agent(Client(), "mine", max_credits=1.0, agentspec=dict(sent["spec"]))
    assert [c["lent"] for c in sent["spec"]["mcp_servers"]] == [True, True]


def test_a_failed_agent_ends_the_wait_for_its_set_up_with_its_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    # The runtime answers, never set up: only the Agent says it failed.
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, timeout=None: (_ for _ in ()).throw(httpx.ConnectError("no")),
    )
    monkeypatch.setattr(launch.time, "sleep", lambda seconds: None)
    agent = {
        "phase": "failed",
        "reason": "the companion refused the start hooks: HTTP 422",
    }
    with pytest.raises(launch.CloudRefused, match="refused the start hooks: HTTP 422"):
        launch.wait_until_set_up(
            "http://relay.invalid",
            timeout=5,
            failed=lambda: launch.agent_failed_reason(agent),
        )
    # As the Operator writes it, under status; not failed: nothing said.
    assert (
        launch.agent_failed_reason({"status": {"phase": "Failed", "reason": "no"}})
        == "no"
    )
    assert launch.agent_failed_reason({"phase": "starting"}) is None


def test_a_launch_whose_agent_failed_stops_and_deletes_its_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    client = FakeClient()
    client.get_agent = lambda uid: {
        "phase": "failed",
        "reason": "the companion refused the start hooks: HTTP 422",
    }
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, timeout=None: (_ for _ in ()).throw(httpx.ConnectError("no")),
    )
    with pytest.raises(launch.CloudRefused, match="HTTP 422.*deleted"):
        launch.launch_cloud("crawler", can_ask=False)
    assert client.stopped == ["runtime-1"]


def test_the_environment_is_always_asked_unless_named_or_nobody_is_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient()
    asked: List[Any] = []
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: True
    )
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: True)
    monkeypatch.setattr(launch, "choose_minutes", lambda env, **kwargs: 30)

    def select(question: str, choices: list, default: str) -> str:
        asked.append((question, [choice[1] for choice in choices], default))
        return default

    monkeypatch.setattr(launch, "_select", select)
    monkeypatch.setattr(launch, "interactive", lambda: True)
    # The agent from the default, from --spec or picked: the environment asked,
    # every one listed, the default selected.
    started = launch.launch_cloud("crawler")
    started.relay.stop()
    assert asked == [
        (
            "Choose the environment to launch Crawler agent",
            ["ai-agents-env"],
            "ai-agents-env",
        )
    ]
    # Named with -e: not asked.
    asked.clear()
    started = launch.launch_cloud("crawler", environment="ai-agents-env")
    started.relay.stop()
    assert asked == []
    # Nobody at the terminal: not asked.
    monkeypatch.setattr(launch, "interactive", lambda: False)
    started = launch.launch_cloud("crawler")
    started.relay.stop()
    assert asked == []


@dataclass
class HeldRuntime:
    runtime_name: str
    environment: str
    agents: list
    kind: str = "agent"
    ingress: str = "https://run1.example/jupyter/server/p/x"
    expired_at: Any = None
    jupyter_token: str = "the-jupyter-token"


def test_the_agents_of_the_spec_are_offered_with_their_phase_and_a_new_one() -> None:
    blank = [{"agentSpecId": "blank"}]
    runtimes = [
        HeldRuntime("01aa", "ai-agents-env", blank),
        HeldRuntime("01bb", "ai-agents-env", blank),
        HeldRuntime("01cc", "ai-agents-env", [{"agentSpecId": "crawler"}]),
    ]
    client = FakeClient()
    client.list_agents = lambda phase=None: [  # type: ignore[method-assign]
        {
            "phase": "paused",
            "runtimes": [{"object": "runtime-01bb", "phase": "paused"}],
        },
        {
            "phase": "running",
            "runtimes": [{"object": "runtime-01aa", "phase": "running"}],
        },
    ]
    phases = launch.runtime_phases(client)
    assert phases == {"01aa": "running", "01bb": "paused"}
    offered: List[list] = []

    def ask(question: str, choices: list, default: str) -> str:
        offered.append(choices)
        return "01bb"

    picked = launch.choose_running(
        runtimes, can_ask=True, ask=ask, agent_id="blank", phases=phases
    )
    assert picked is runtimes[1]
    # Only that spec's, each with its environment, phase and uid, and a new one.
    labels = [label for label, _ in offered[0]]
    assert [value for _, value in offered[0]] == ["01aa", "01bb", "__new__"]
    assert (
        labels[0].startswith("Reconnect to ") and "ai-agents-env, running" in labels[0]
    )
    assert labels[0].endswith("· 01aa")
    assert labels[1].startswith("Resume ") and "paused" in labels[1]
    # None of that spec: nothing asked, the environment is next.
    assert (
        launch.choose_running(
            runtimes, can_ask=True, ask=ask, agent_id="terra", phases=phases
        )
        is None
    )
    assert len(offered) == 1


def test_no_pulse_draws_while_a_question_is_built_and_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import sys

    import questionary
    from rich.console import Console
    from rich.file_proxy import FileProxy

    from agent_runtimes.chat.activity import Activity

    activity = Activity(Console(file=io.StringIO(), force_terminal=True))
    activity.wait("Looking for your running agents…")
    assert activity._live is not None
    seen: List[Any] = []

    class Question:
        application = type("App", (), {"key_bindings": None})()

        def unsafe_ask(self) -> str:
            seen.append(("asked", activity._live, isinstance(sys.stdout, FileProxy)))
            return "ai-agents-env"

    def select(*args: Any, **kwargs: Any) -> Question:
        # Built once the terminal is quiet: never on the Live's FileProxy.
        seen.append(("built", activity._live, isinstance(sys.stdout, FileProxy)))
        return Question()

    monkeypatch.setattr(questionary, "select", select)
    with launch.asking_quiets(activity.clear):
        answer = launch._select(
            "Choose the environment to launch the agent", [("A", "a", "")], "a"
        )
    assert answer == "ai-agents-env"
    assert seen == [("built", None, False), ("asked", None, False)]


def _own_agent(uid: str, name: str, phase: str, runtime: str) -> dict:
    """One of the person's Agents, as the Operator lists it, holding one runtime."""
    return {
        "uid": uid,
        "name": name,
        "phase": phase,
        "access": "owner",
        "owner_uid": "01ME",
        "launch": {"billing_entity": {"type": "user", "uid": "01ME", "handle": "me"}},
        "runtimes": [{"object": f"runtime-{runtime}", "phase": phase}],
    }


def _kept(store: List[Any], item: Any, result: Any) -> Any:
    """Keep ``item`` in ``store`` and answer ``result``, as a stub recording its calls."""
    store.append(item)
    return result


#: How the recorded launches key the environment question, whatever agent it names.
ENVIRONMENT_ASKED = "Choose the environment to launch …"


def _start_recorded(
    monkeypatch: pytest.MonkeyPatch, answers: dict, runtimes: list
) -> tuple[FakeClient, List[Any]]:
    """A launch whose every question is recorded and answered from ``answers``."""
    client = FakeClient()
    client.list_runtimes = lambda: runtimes
    asked: List[Any] = []
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: True
    )
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: True)
    monkeypatch.setattr(launch, "ensure_agentspec", lambda *args, **kwargs: False)
    monkeypatch.setattr(launch, "choose_minutes", lambda env, **kwargs: 30)
    monkeypatch.setattr(launch, "interactive", lambda: True)

    def select(question: str, choices: list, default: str) -> str:
        # The environment question names the agent launched: one key for it.
        if question.startswith("Choose the environment to launch "):
            question = ENVIRONMENT_ASKED
        asked.append((question, [label for label, *_ in choices]))
        return answers[question]

    monkeypatch.setattr(launch, "_select", select)

    def tree(question: str, rows: list, default: str) -> str:
        # The start's tree: each line as its text.
        asked.append((question, [row.text for row in rows]))
        return answers[question]

    monkeypatch.setattr("agent_runtimes.agent.start_lists._ask_tree", tree)
    return client, asked


def test_a_default_set_is_offered_and_a_new_agent_lists_the_specs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launch.set_default_agentspec("crawler")
    picked: List[str] = []
    first = START_QUESTION
    env = ENVIRONMENT_ASKED
    # The default: straight to the environment, no spec list.
    client, asked = _start_recorded(
        monkeypatch, {first: launch.LAUNCH_DEFAULT, env: "ai-agents-env"}, []
    )
    started = launch.launch_cloud(
        None, pick_agent=lambda: _kept(picked, "list", "terra")
    )
    started.relay.stop()
    label = launch.default_agent_label("crawler")
    assert [q for q, _ in asked] == [first, env]
    # No agent: the tree says so, the launches under it.
    assert [one for one in asked[0][1] if "New agent" in one] == [
        f"+ New agent · default ({label})",
        "+ New agent",
    ]
    assert "No agent of yours on Datalayer yet." in asked[0][1]
    assert picked == [] and client.created["agent_spec_id"] == "crawler"
    # A new agent: the spec list, then the environment.
    client, asked = _start_recorded(
        monkeypatch, {first: launch.LAUNCH_NEW, env: "ai-agents-env"}, []
    )
    started = launch.launch_cloud(
        None, pick_agent=lambda: _kept(picked, "list", "terra")
    )
    started.relay.stop()
    assert [q for q, _ in asked] == [first, env]
    assert picked == ["list"] and client.created["agent_spec_id"] == "terra"


def test_a_draft_picked_is_launched_as_its_own_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    picked: List[str] = []
    first = START_QUESTION
    env = ENVIRONMENT_ASKED
    # A draft written whole (the Studio's): its spec is sent with the launch.
    client, asked = _start_recorded(
        monkeypatch, {first: "agent:01DRAFT", env: "ai-agents-env"}, []
    )
    client.agents = [_own_agent("01DRAFT", "Website helper", "draft", "")]
    spec = {"id": "website-helper", "name": "Website helper"}
    client.get_agent = lambda uid: {"uid": uid, "made_by": "spec"}
    client.get_agent_definition = lambda uid: {"spec": spec}
    started = launch.launch_cloud(
        None, pick_agent=lambda: _kept(picked, "list", "terra")
    )
    started.relay.stop()
    # The tree, then the environment: no spec list, no Agent made or deleted.
    assert [q for q, _ in asked] == [first, env]
    assert "└─ + Launch it" in asked[0][1]
    assert picked == [] and client.agents_made == [] and client.agents_deleted == []
    assert client.created["agent_uid"] == "01DRAFT"
    assert client.created["agentspec"] == spec
    # A draft made from the catalogue: launched by its agentspec's id.
    client, asked = _start_recorded(
        monkeypatch, {first: "agent:01DRAFT", env: "ai-agents-env"}, []
    )
    client.agents = [_own_agent("01DRAFT", "Crawler", "draft", "")]
    client.get_agent = lambda uid: {"uid": uid, "made_by": "catalogue"}
    client.get_agent_definition = lambda uid: {"spec": {"id": "crawler"}}
    started = launch.launch_cloud(
        None, pick_agent=lambda: _kept(picked, "list", "terra")
    )
    started.relay.stop()
    assert client.agents_made == [] and "agentspec" not in client.created
    assert client.created["agent_spec_id"] == "crawler"
    assert client.created["agent_uid"] == "01DRAFT"


def test_a_draft_refused_at_launch_stays_a_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = _start_recorded(
        monkeypatch,
        {START_QUESTION: "agent:01DRAFT", ENVIRONMENT_ASKED: "ai-agents-env"},
        [],
    )
    client.agents = [_own_agent("01DRAFT", "Crawler", "draft", "")]
    client.get_agent = lambda uid: {"uid": uid, "made_by": "catalogue"}
    client.get_agent_definition = lambda uid: {"spec": {"id": "crawler"}}

    def refuse(**kwargs: Any) -> Any:
        raise RuntimeError("No credits left.")

    client.create_runtime = refuse  # type: ignore[method-assign]
    with pytest.raises(launch.CloudRefused) as refused:
        launch.launch_cloud(None, pick_agent=lambda: "terra")
    assert "No credits left." in str(refused.value)
    assert "stays a draft" in str(refused.value)
    assert client.agents_deleted == []


def test_without_a_default_or_running_agents_the_specs_are_listed_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    picked: List[str] = []
    env = ENVIRONMENT_ASKED
    client, asked = _start_recorded(monkeypatch, {env: "ai-agents-env"}, [])
    started = launch.launch_cloud(
        None, pick_agent=lambda: _kept(picked, "list", "terra")
    )
    started.relay.stop()
    # No first question: the list, then the environment.
    assert picked == ["list"] and [q for q, _ in asked] == [env]
    assert client.created["agent_spec_id"] == "terra"


def test_running_agents_are_asked_before_any_spec_and_go_back_without_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    picked: List[str] = []
    runtimes = [
        HeldRuntime("01aa", "ai-agents-env", [{"agentSpecId": "blank"}]),
        HeldRuntime("01cc", "ai-agents-env", [{"agentSpecId": "crawler"}]),
    ]
    client, asked = _start_recorded(
        monkeypatch, {START_QUESTION: "agent:01AGENTAA"}, runtimes
    )
    client.agents = [
        _own_agent("01AGENTAA", "Blank", "running", "01aa"),
        _own_agent("01AGENTCC", "Crawler", "running", "01cc"),
    ]
    back = launch.launch_cloud(None, pick_agent=lambda: _kept(picked, "list", "terra"))
    back.relay.stop()
    # Every agent of yours, of any spec, then a new one; a running one picked:
    # a new session on it, no spec, no environment.
    assert [q for q, _ in asked] == [START_QUESTION]
    assert asked[0][1][-1] == "+ New agent"
    assert sum(one == "└─ + New session" for one in asked[0][1]) == 2
    assert picked == [] and back.runtime_name == "01aa" and client.created == {}
    # --spec: only that spec's agents are offered, as running runtimes.
    first = "You have agents on Datalayer."
    client, asked = _start_recorded(
        monkeypatch,
        {
            first: launch.LAUNCH_NEW,
            ENVIRONMENT_ASKED: "ai-agents-env",
        },
        runtimes,
    )
    started = launch.launch_cloud("crawler")
    started.relay.stop()
    assert asked[0][0] == first and len(asked[0][1]) == 2
    assert "01cc" in asked[0][1][0]


def test_a_paused_agent_picked_is_resumed_and_reached_on_its_new_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    paused = HeldRuntime("01old", "ai-agents-env", [{"agentSpecId": "blank"}])
    client, asked = _start_recorded(
        monkeypatch, {START_QUESTION: "agent:01AGENTOLD"}, [paused]
    )
    client.agents = [_own_agent("01AGENTOLD", "Blank", "paused", "01old")]
    resumed: List[str] = []
    # Resumed on a runtime of the pool: a new uid and address, read on the old uid.
    new = {
        "uid": "01new",
        "runtime_name": "01new",
        "phase": "running",
        "environment": {"name": "ai-agents-env"},
        "ingress": "https://run1.example/jupyter/server/p/01new",
        "token": "new-token",
        "agents": [{"agentSpecId": "blank"}],
    }
    client.runtimes = SimpleNamespace(
        resume=lambda uid: _kept(resumed, uid, {"success": True}),
        get=lambda uid: {"success": True, "runtime": new},
    )
    back = launch.launch_cloud(None, pick_agent=lambda: "terra")
    try:
        assert resumed == ["01old"]
        assert back.runtime_name == "01new" and client.created == {}
        assert back.relay.target == "https://run1.example/agent-runtimes/p/01new"
    finally:
        back.relay.stop()


def test_the_agents_are_read_under_a_reading_sessions_spinner() -> None:
    """Before "You have agents on Datalayer.", the wait says what it reads."""
    import inspect

    source = inspect.getsource(launch.launch_cloud)
    reading = source.index('with spinning("Reading sessions…"):')
    assert (
        reading
        < source.index("phases = runtime_phases(client)")
        < source.index("choose_start(")
    )
    with launch.spinning("Reading sessions…"):
        pass


# --- the address said after a cloud run names the runtime's agent


#: The real `runtime_agent_uid`: the tests' conftest stubs it, as it asks a runtime.
REAL_RUNTIME_AGENT_UID = launch.runtime_agent_uid


def test_the_runtime_s_agent_ulid_is_asked_of_the_runtime_through_the_relay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.sessions import remote

    asked: List[tuple] = []

    def agent_uid_at(base: str, agent_id: str, **kwargs: Any) -> str:
        asked.append((base, agent_id))
        return "01RUNTIMEAGENT"

    monkeypatch.setattr(remote, "agent_uid_at", agent_uid_at)
    assert REAL_RUNTIME_AGENT_UID("http://127.0.0.1:9") == "01RUNTIMEAGENT"
    assert asked == [("http://127.0.0.1:9", launch.CLOUD_AGENT_NAME)]

    def refused(base: str, agent_id: str, **kwargs: Any) -> str:
        raise remote.AgentNotFound("The runtime serves no agent 'default'.")

    # Not said: a session's address is then asked of the Operator.
    monkeypatch.setattr(remote, "agent_uid_at", refused)
    assert REAL_RUNTIME_AGENT_UID("http://127.0.0.1:9") == ""


def test_a_launch_s_resume_address_names_the_runtime_s_agent_not_the_agent_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It said ``agent --connect 01M956NFHK…:01M956NX1S…``, the Agent object's
    ULID (`make_agent`), and that address answered "There is no session": the
    session is the runtime's agent's, which the runtime mints itself."""
    client = FakeClient()
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: True
    )
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: True)
    monkeypatch.setattr(launch, "runtime_agent_uid", lambda url: "01RUNTIMEAGENT")
    started = launch.launch_cloud("crawler", minutes=15, can_ask=False)
    try:
        # The Agent object is still made, and named to the runtime.
        assert client.created["agent_uid"] == "01AGENT"
        assert started.agent_uid == "01RUNTIMEAGENT"
        hint = launch.left_running_said(started, "Left running.", "01SESSION")
        assert "agent --connect 01RUNTIMEAGENT:01SESSION" in hint
        assert "01AGENT" not in hint.replace("01RUNTIMEAGENT", "")
    finally:
        started.relay.stop()


def test_a_runtime_reconnected_to_and_left_at_once_says_its_agent_s_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reconnected to through its row and left before the first message: it
    said a bare ``agent --resume``; now the agent's ULID, which opens a new
    session on it."""
    held = HeldRuntime("01aa", "ai-agents-env", [{"agentSpecId": "blank"}])
    client, _ = _start_recorded(
        monkeypatch, {START_QUESTION: "agent:01AGENTAA"}, [held]
    )
    client.agents = [_own_agent("01AGENTAA", "Blank", "running", "01aa")]
    monkeypatch.setattr(launch, "runtime_agent_uid", lambda url: "01RUNTIMEAGENT")
    back = launch.launch_cloud(None, pick_agent=lambda: "terra")
    try:
        assert back.runtime_name == "01aa" and back.agent_uid == "01RUNTIMEAGENT"
        lines = launch.left_running_said(back, "Left running.").splitlines()
        assert said_rows("\n".join(lines))[1] == (
            "agent --connect 01RUNTIMEAGENT | Create a new session on this agent"
        )
        assert "    agent --resume" not in lines
    finally:
        back.relay.stop()


def test_a_paused_runtime_named_is_resumed_before_it_is_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``--runtime`` (a session's own runtime, paused with it): resumed first,
    then reached as a running one is, nothing launched."""
    from types import SimpleNamespace

    held = HeldRuntime("01old", "ai-agents-env", [{"agentSpecId": "blank"}])
    client, _ = _start_recorded(monkeypatch, {}, [held])
    client.list_agents = lambda phase=None: [  # type: ignore[method-assign]
        {
            "phase": "paused",
            "runtimes": [{"object": "runtime-01old", "phase": "paused"}],
        }
    ]
    resumed: List[str] = []
    record = {
        "uid": "01old",
        "runtime_name": "01old",
        "phase": "running",
        "environment": {"name": "ai-agents-env"},
        "ingress": "https://run1.example/jupyter/server/p/01old",
        "token": "new-token",
    }
    client.runtimes = SimpleNamespace(
        resume=lambda uid: _kept(resumed, uid, {"success": True}),
        get=lambda uid: {"success": True, "runtime": record},
    )
    back = launch.launch_cloud(None, runtime="01old", can_ask=False)
    try:
        assert resumed == ["01old"] and client.created == {}
        assert back.runtime_name == "01old" and back.attached
    finally:
        back.relay.stop()

    # Running: reached, nothing resumed.
    resumed.clear()
    client.list_agents = lambda phase=None: [  # type: ignore[method-assign]
        {"phase": "running", "runtimes": [{"object": "runtime-01old"}]}
    ]
    back = launch.launch_cloud(None, runtime="01old", can_ask=False)
    try:
        assert resumed == [] and back.runtime_name == "01old"
    finally:
        back.relay.stop()


# --- the review of #182


#: The real strict listing: the tests' conftest stubs it, as it asks Datalayer.
REAL_LISTED_RUNTIMES = launch.listed_runtimes


def _session_start(
    monkeypatch: pytest.MonkeyPatch, state: str, answers: bool = True
) -> FakeClient:
    """A start that lists one session of ``state`` on runtime-9 and picks it."""
    from agent_runtimes.agent import cloud_sessions

    runtimes = [
        Running(
            "runtime-9",
            "ai-agents-env",
            "https://run1.example/jupyter/server/p/runtime-9",
            time.time() + 900,
        )
    ]
    sessions = [
        {
            "uid": "S1",
            "address": "A9:S1",
            "state": state,
            "runs_on": {"kind": "runtime", "uid": "runtime-9"},
        }
    ]

    async def listed(token: str, state: str = "") -> list:
        return sessions

    monkeypatch.setattr(cloud_sessions, "live_sessions", listed)
    client = FakeClient()
    client.list_runtimes = lambda: runtimes
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "_select", lambda question, choices, default: "A9:S1")
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: answers)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: True
    )
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: True)
    monkeypatch.setattr(launch, "ensure_agentspec", lambda *args, **kwargs: False)
    return client


def test_an_open_session_picked_is_joined_and_a_paused_one_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Picked open, its runtime ran before the prompt: left running at the
    end, nobody asked to pause it. Picked paused, the end is a launch's."""
    _session_start(monkeypatch, "open")
    back = launch.launch_cloud(None, can_ask=True)
    try:
        assert back.joined and back.session == "S1"
    finally:
        back.relay.stop()
        launch._OPEN_SESSIONS.pop("runtime-9", None)
    said: List[str] = []
    finish_cloud(back, can_ask=True, ask=lambda q, d: True, say=said.append)
    assert back.client.paused == []
    assert said[-1].startswith("Left ")

    _session_start(monkeypatch, "paused")
    back = launch.launch_cloud(None, can_ask=True)
    try:
        assert not back.joined
    finally:
        back.relay.stop()
        launch._OPEN_SESSIONS.pop("runtime-9", None)


def test_a_session_picked_whose_runtime_does_not_answer_launches_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its conversation is on that runtime: a new agent would open another."""
    client = _session_start(monkeypatch, "open", answers=False)
    with pytest.raises(
        launch.CloudRefused, match="runs session A9:S1 but does not answer"
    ):
        launch.launch_cloud(None, can_ask=True)
    assert client.created == {} and client.agents_made == []


def test_sessions_that_cannot_be_read_at_the_start_are_a_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Operator away: a `CloudRefused`, which the launch's callers say in a
    sentence, never a traceback."""
    from agent_runtimes.agent import cloud_sessions

    client = _session_start(monkeypatch, "open")

    async def away(token: str, state: str = "") -> list:
        raise cloud_sessions.CloudSessionsRefused(
            "Datalayer refused to list your sessions (503): The Operator is away."
        )

    monkeypatch.setattr(cloud_sessions, "live_sessions", away)
    with pytest.raises(launch.CloudRefused, match="The Operator is away"):
        launch.launch_cloud(None, can_ask=True)
    assert client.created == {}


def test_the_runtimes_are_listed_strictly(monkeypatch: pytest.MonkeyPatch) -> None:
    """A listing that fails is refused, never read as no runtime: a session's
    runtime is taken for gone, and another launched, only on a listing that
    answered."""
    client = FakeClient()

    def down() -> list:
        raise TimeoutError("timed out")

    client.list_runtimes = down
    with pytest.raises(launch.CloudRefused, match="did not list your runtimes"):
        REAL_LISTED_RUNTIMES(client)
    held = HeldRuntime(
        "01aa", "ai-agents-env", [{"agentSpecId": "assistant", "agentUid": "01AGENT"}]
    )
    client.list_runtimes = lambda: [held]
    assert REAL_LISTED_RUNTIMES(client) == [held]


def test_an_agent_with_no_session_is_found_on_its_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`agent --connect <agent-ulid>` said at the exit of a runtime left before
    its first message: the agent is found where the Operator records it."""
    held = HeldRuntime(
        "01aa", "ai-agents-env", [{"agentSpecId": "assistant", "agentUid": "01AGENT"}]
    )
    monkeypatch.setattr(launch, "listed_runtimes", lambda client=None: [held])
    assert launch.runtime_of_agent("01agent") == "01aa"
    assert launch.runtime_of_agent("01OTHER") == ""


def test_exit_leaving_a_cloud_agent_running_says_this_session_by_the_runtime_s_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`/exit`, the agent left running: the commands name the session in use,
    `agent --connect <agent-ulid>:<session-ulid>`, under the ULID of the agent
    the runtime serves, beside the new session's and the pause's."""
    import asyncio
    from types import SimpleNamespace

    from agent_runtimes.chat.commands import exit as exit_command

    client = FakeClient()
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: True
    )
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: True)
    monkeypatch.setattr(launch, "runtime_agent_uid", lambda url: "01RUNTIMEAGENT")
    started = launch.launch_cloud("crawler", minutes=15, can_ask=False)
    started.relay.stop()
    # The first message opened the session; /exit leaves it.
    launch.session_open(started.runtime_name, "01SESSION")
    tux = SimpleNamespace(
        console=SimpleNamespace(print=lambda *args, **kwargs: None),
        session=SimpleNamespace(session_uid="01SESSION"),
        cloud_runtime=started.runtime_name,
        _agui_client=None,
        running=True,
    )
    asyncio.run(exit_command.execute(tux))  # type: ignore[arg-type]
    said: List[str] = []
    finish_cloud(started, can_ask=True, ask=lambda q, d: False, say=said.append)
    assert said_rows(said[-1])[1:] == [
        "agent --connect 01RUNTIMEAGENT:01SESSION | Reconnect to this session",
        "agent --connect 01RUNTIMEAGENT | Create a new session on this agent",
        "agent sessions pause 01RUNTIMEAGENT:01SESSION | Pause this session",
        "agent runtimes pause RUNTIME-1 | Pause this agent",
    ]


def test_leaving_a_session_joined_says_how_to_go_back_to_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An open session picked at the start, left with no message sent: the
    runtime keeps running it, and the commands name it."""
    _session_start(monkeypatch, "open")
    back = launch.launch_cloud(None, can_ask=True)
    back.relay.stop()
    launch._OPEN_SESSIONS.pop("runtime-9", None)
    said: List[str] = []
    finish_cloud(back, can_ask=True, ask=lambda q, d: True, say=said.append)
    assert "agent --connect A9:S1 | Reconnect to this session" in said_rows(said[-1])
    assert back.client.paused == []


def test_run_as_makes_the_agent_run_as_that_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`agent --run-as` makes the Agent run as the organization or team it names, one of the caller's."""
    from types import SimpleNamespace

    from agent_runtimes.agents import hosted

    people = hosted.People(
        uid="ME",
        handle="ana",
        memberships=(
            {"type": "organization", "uid": "ORG", "handle": "acme"},
            {
                "type": "team",
                "uid": "TEAM",
                "handle": "finance",
                "organization_uid": "ORG",
            },
        ),
    )
    monkeypatch.setattr(hosted, "read_people", lambda *_: people)
    sent: dict[str, Any] = {}

    class Client:
        urls = SimpleNamespace(iam_url="http://platform")

        def _get_api_key(self) -> str:
            return "key"

        def create_agent(self, **kwargs: Any) -> dict[str, Any]:
            sent.clear()
            sent.update(kwargs)
            return {"uid": "agent-1"}

    launch.make_agent(Client(), "shared-accounting", max_credits=1.0, run_as="acme")
    assert sent["billing_entity"] == {
        "type": "organization",
        "uid": "ORG",
        "handle": "acme",
    }
    launch.make_agent(
        Client(), "shared-accounting", max_credits=1.0, run_as="team:finance"
    )
    assert sent["billing_entity"]["uid"] == "TEAM"
    assert sent["billing_entity"]["source_organization_uid"] == "ORG"
    # Without it, the account the CLI bills (the client's own default).
    launch.make_agent(Client(), "shared-accounting", max_credits=1.0)
    assert "billing_entity" not in sent
    # One the caller is no member of is refused, and nothing is made.
    sent.clear()
    with pytest.raises(launch.CloudRefused, match="member of no organization or team"):
        launch.make_agent(
            Client(), "shared-accounting", max_credits=1.0, run_as="legal"
        )
    assert not sent
