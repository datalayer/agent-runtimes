# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The prompt's conversation is a session of its agent: `/sessions`, `/pause`
and `/resume <n|address>` on an agent run as such, against a runtime in process.

The prompt sends its turns to its agent's AG-UI endpoint whose threads are
sessions; `/pause` pauses this one, says what its memory was given and how
to resume it, and ends the prompt (on Datalayer, its runtime runs on
without asking); `/resume <address>` in a new prompt holds it again from its
agent's store and loads its conversation, so the next message goes on with
it; `/transfer` moves it to another place under the same session uid.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai import Agent
from pydantic_ai.models.function import FunctionModel

from agent_runtimes.agent import launch
from agent_runtimes.agent.session import (
    AgentSession,
    is_session_agui_url,
    session_agui_url,
)
from agent_runtimes.agents import sessions
from agent_runtimes.chat.commands import _BUILTIN_GROUPS, pause, resume
from agent_runtimes.chat.commands import sessions as sessions_command
from agent_runtimes.memory.registry import (
    register_memory_backend,
    unregister_memory_backend,
)
from agent_runtimes.routes import agents
from agent_runtimes.routes.agui import register_agui_agent, unregister_agui_agent
from agent_runtimes.sessions import (
    MemoryConversationStore,
    agent_uid_of,
    forget_sessions,
    new_sessions,
)
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    Said,
    answer_of,
    as_,
    events_of,
    remote,
    runtime,
)
from agent_runtimes.utils.ulid import new_ulid

AGENT = "default"
SPEC = "marketer"


def S(agent: str = AGENT) -> str:
    """Where an agent's sessions are: ``/api/v1/agents/<agent_uid>/sessions``."""
    return f"/api/v1/agents/{agent_uid_of(agent)}/sessions"


class Memory:
    """A memory that keeps what it is given, or refuses."""

    def __init__(self, refuses: str = "") -> None:
        self.given: List[List[Dict[str, Any]]] = []
        #: The session each was given in: memory belongs to its session.
        self.sessions: List[str] = []
        self.refuses = refuses

    async def add(
        self, messages: List[Dict[str, Any]], metadata: Any = None, *, session: str
    ) -> None:
        if self.refuses:
            raise RuntimeError(self.refuses)
        self.given.append([dict(m) for m in messages])
        self.sessions.append(session)


def _make(agent_id: str, model: Said) -> None:
    """An agent made as such, its sessions kept by its capability."""
    from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
    from agent_runtimes.transports import AGUITransport

    kept = new_sessions(agent_id, SPEC, store=MemoryConversationStore())
    agent = Agent(
        FunctionModel(model, stream_function=model.stream), capabilities=[kept]
    )
    register_agui_agent(
        agent_id,
        AGUITransport(PydanticAIAdapter(agent, agent_id=agent_id), agent_id=agent_id),
    )
    agents._agentspecs[agent_id] = {"agent_spec_id": SPEC, "name": "The Marketer"}


@pytest.fixture(autouse=True)
def adas_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """The runtime is Ada's: a session of an agent run as such is its owner's."""
    monkeypatch.setenv("DATALAYER_USER_UID", "ada")


@pytest.fixture()
def marketer(runtime: Runtime) -> Iterator[Said]:  # noqa: F811 - the fixture
    """An agent made as such — no agent spec — its sessions in its store."""
    model = Said()
    _make(AGENT, model)
    try:
        yield model
    finally:
        unregister_agui_agent(AGENT)
        agents._agentspecs.pop(AGENT, None)
        unregister_memory_backend(AGENT)
        forget_sessions(AGENT)


class Console:
    def __init__(self) -> None:
        self.lines: List[str] = []

    def print(self, text: Any = "", **kwargs: Any) -> None:
        self.lines.append(str(text))


def _prompt(cloud_runtime: str = "") -> Any:
    """A prompt of the agent, as `agent` makes it: its turns sent to the session path."""
    agent_url = session_agui_url("http://runtime", AGENT)
    return SimpleNamespace(
        console=Console(),
        server_url="http://runtime",
        agent_url=agent_url,
        agent_id=AGENT,
        cloud_runtime=cloud_runtime or None,
        running=True,
        _agui_client=None,
        scripted=False,
        last_error="",
        session=AgentSession(
            server_url="http://runtime",
            agent_id=AGENT,
            token="ada",
            agent_uid=agent_uid_of(AGENT),
        ),
    )


@pytest.fixture()
def wired(
    marketer: Said,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[TestClient]:
    """
    The commands' HTTP calls reach the runtime in process.

    Yields
    ------
    TestClient
        The runtime's client the calls reach.
    """

    def request(
        method: str, url: str, headers: Any = None, timeout: Any = None, **kwargs: Any
    ) -> Any:
        return remote.request(
            method, url.replace("http://runtime", ""), headers=headers, **kwargs
        )

    monkeypatch.setattr(httpx, "request", request)
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, headers=None, timeout=None: request("GET", url, headers=headers),
    )
    # No key of the person's in the test's environment: the prompt signs as
    # the fixture says; a local agent's files are the test's.
    monkeypatch.delenv("DATALAYER_API_KEY", raising=False)
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    yield remote


def _run(command_module: Any, tux: Any, argv: str = "") -> List[str]:
    tux.console.lines.clear()
    asyncio.run(command_module.execute(tux, argv))
    return list(tux.console.lines)


def _say(client: TestClient, tux: Any, text: str) -> str:
    """A message as the prompt sends it: the conversation so far, and this one."""
    from agent_runtimes.transports.clients import AGUIClient

    if tux._agui_client is None:
        tux._agui_client = AGUIClient(tux.agent_url)
    conversation = tux._agui_client.conversation
    tux.session.session_uid = conversation.thread_id
    conversation.add_user_message(text)
    messages: List[Dict[str, Any]] = [
        {"id": m.id, "role": m.role, "content": m.content}
        for m in conversation.messages
    ]
    answer = answer_of(
        events_of(
            client.post(
                tux.agent_url.replace("http://runtime", ""),
                headers=as_("ada"),
                json={
                    "threadId": conversation.thread_id,
                    "runId": f"run-{len(messages)}",
                    "messages": messages,
                    "tools": [],
                    "context": [],
                    "state": None,
                    "forwardedProps": None,
                },
            )
        )
    )
    conversation.add_assistant_message(answer)
    return answer


def test_the_prompt_sends_its_turns_to_its_agents_sessions() -> None:
    url = session_agui_url("http://127.0.0.1:8123/", "default")
    assert url == "http://127.0.0.1:8123/api/v1/agents/agents/default/ag-ui/"
    assert is_session_agui_url(url)
    assert not is_session_agui_url("http://127.0.0.1:8123/api/v1/ag-ui/default/")
    session = AgentSession(server_url="http://127.0.0.1:8123", agent_id="default")
    assert session.session_agui_url == url


def test_pause_is_one_of_the_prompts_commands() -> None:
    groups = dict(_BUILTIN_GROUPS)
    # List, pause, resume: together, under one heading of /help.
    assert groups["Sessions"][:3] == ("sessions", "pause", "resume")
    assert "pause" not in groups["Session"]
    assert pause.NAME == "pause" and pause.GROUP == "Sessions"
    assert resume.GROUP == "Sessions" and sessions_command.GROUP == "Sessions"
    assert "Pause" in pause.DESCRIPTION


def test_pause_with_no_message_yet_says_so(wired: TestClient) -> None:
    tux = _prompt()
    [said] = _run(pause, tux, "--yes")
    assert said.startswith("Nothing to pause: this conversation has no message yet.")
    assert tux.running is True


def test_pause_and_end_ask_first_and_enter_declines(
    wired: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import questionary

    from agent_runtimes.chat.commands import end

    asked: List[Any] = []

    def confirm(question: str, default: bool) -> Any:
        asked.append((question, default))

        async def no() -> bool:
            return False

        return SimpleNamespace(ask_async=no)

    monkeypatch.setattr(questionary, "confirm", confirm)
    monkeypatch.setattr(launch, "interactive", lambda: True)
    tux = _prompt(cloud_runtime="runtime-1")
    _say(wired, tux, "One")
    address = f"{agent_uid_of(AGENT)}:{tux.session.session_uid}"
    assert _run(pause, tux) == ["Not paused."]
    assert _run(end, tux) == ["Not ended."]
    assert [default for _, default in asked] == [False, False]
    assert all(address in question for question, _ in asked)
    assert tux.running is True


def test_pause_and_end_do_nothing_where_nobody_can_answer(wired: TestClient) -> None:
    from agent_runtimes.chat.commands import end

    tux = _prompt(cloud_runtime="runtime-1")
    _say(wired, tux, "One")
    tux.scripted = True
    for command in (pause, end):
        [said] = _run(command, tux)
        assert f"`/{command.NAME} --yes` says it" in said and tux.last_error == said
    assert tux.running is True


def test_end_ends_the_session_and_the_prompt_and_its_runtime_runs_on(
    wired: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.chat.commands import end
    from agent_runtimes.commands import sessions as command

    ended: List[str] = []

    def end_session(address: str, token: str) -> str:
        ended.append(address)
        return "Ended."

    monkeypatch.setattr(command, "end_session", end_session)
    monkeypatch.setattr(command, "_token", lambda: "ada")
    tux = _prompt(cloud_runtime="runtime-1")
    assert _run(end, tux) == [end.NOTHING_TO_END]
    _say(wired, tux, "One")
    address = f"{agent_uid_of(AGENT)}:{tux.session.session_uid}"
    assert _run(end, tux, "--yes") == ["Ended."]
    assert ended == [address] and tux.running is False
    assert launch._SESSION_PAUSED == {"runtime-1"}
    launch._SESSION_PAUSED.clear()


def test_end_on_this_machine_says_what_to_use(wired: TestClient) -> None:
    from agent_runtimes.chat.commands import end

    tux = _prompt()
    _say(wired, tux, "One")
    assert _run(end, tux, "--yes") == [end.ON_THIS_MACHINE]
    assert tux.running is True


def test_sessions_pause_a_new_prompt_and_resume_go_on_with_the_conversation(
    wired: TestClient,
    marketer: Said,  # noqa: F811 - the fixture
) -> None:
    memory = Memory()
    register_memory_backend(AGENT, memory)  # type: ignore[arg-type]
    tux = _prompt()
    first = _say(wired, tux, "My name is Ada.")
    second = _say(wired, tux, "And I sell tea.")
    uid = tux.session.session_uid
    address = f"{agent_uid_of(AGENT)}:{uid}"

    managed, line = _run(sessions_command, tux)
    assert managed.startswith("On this machine: kept here until you delete it")
    assert line.startswith(f"❯ 1  {address}  local  open    team mode  {SPEC}  2 turns")

    said = _run(pause, tux, "--yes")
    assert said == [
        f"Paused {address} ({SPEC}, 2 turns, local): its conversation is kept.",
        "Its memory was given 4 messages of the conversation.",
        f"Resume it: `agent --resume` lists it; or `agent --resume {address}`; "
        f"or `agent --local -a {SPEC}`, then `/resume {address}`.",
    ]
    # The prompt ends; nothing is left running on this machine.
    assert tux.running is False and tux._agui_client is None
    assert launch._SESSION_MOVED == set() and launch._SESSION_PAUSED == set()
    assert [m["content"] for m in memory.given[0]] == [
        "My name is Ada.",
        first,
        "And I sell tea.",
        second,
    ]

    # A new process: a new prompt of the agent, a runtime that holds nothing.
    sessions._SESSIONS.clear()
    again = _prompt()
    _, listed = _run(sessions_command, again)
    assert listed.startswith(f"  1  {address}  local  paused")
    assert "2 turns" in listed
    # By its number in the list, as well as by its address.
    [no_such] = _run(resume, again, "7")
    assert no_such.startswith("There is no session 7 in the last /sessions")
    [resumed] = _run(resume, again, "1")
    assert resumed == (
        f"Resumed {address} ({SPEC}, local): 2 turns replayed. "
        "Your next message goes on with it; /pause, /swap and the /sessions family act on it."
    )
    conversation = again._agui_client.conversation
    assert conversation.thread_id == uid and again.session.session_uid == uid
    assert [(m.role, m.content) for m in conversation.messages] == [
        ("user", "My name is Ada."),
        ("assistant", first),
        ("user", "And I sell tea."),
        ("assistant", second),
    ]
    # The third turn is the session's, with what was said before.
    third = _say(wired, again, "What do I sell?")
    assert third.startswith("Heard 3: What do I sell?")
    described = wired.get(f"{S()}/{uid}", headers=as_("ada")).json()
    assert (described["state"], described["turns"]) == ("open", 3)
    asyncio.run(again._agui_client.disconnect())


def test_a_session_of_another_agent_is_refused_in_a_sentence(
    wired: TestClient,
) -> None:
    tux = _prompt()
    elsewhere = f"{new_ulid()}:{new_ulid()}"
    [said] = _run(resume, tux, elsewhere)
    assert said.startswith(f"Session {elsewhere} is another agent's")
    assert f"Start `agent --connect {elsewhere}` if it is open" in said
    assert f"`agent --resume {elsewhere}` if paused" in said
    assert tux._agui_client is None and tux.last_error == said


def test_on_datalayer_pause_leaves_the_agent_running_without_asking(
    wired: TestClient,
) -> None:
    from agent_runtimes.tests.test_agent_launch import FakeClient, _launched

    tux = _prompt(cloud_runtime="runtime-1")
    _say(wired, tux, "One")
    address = f"{agent_uid_of(AGENT)}:{tux.session.session_uid}"
    said = _run(pause, tux, "--yes")
    assert said[-2] == (
        f"Resume it: `agent --resume` lists it; or `agent --resume {address}`; "
        f"or `agent -a {SPEC}`, then `/resume {address}`."
    )
    # Kept by the platform while it is paused: where it is on the web.
    assert (
        said[-1]
        == "On the web: https://datalayer.ai/agents/sessions, under Paused sessions."
    )
    # A session's pause is never its agent's: the runtime runs on.
    assert launch._SESSION_PAUSED == {"runtime-1"} and launch._SESSION_MOVED == set()

    client = FakeClient()
    told: List[str] = []

    def never(question: str, default: bool) -> bool:
        raise AssertionError("A runtime whose session paused is not asked about.")

    launch.finish_cloud(_launched(client), can_ask=True, ask=never, say=told.append)
    assert client.paused == [] and client.stopped == []
    [lead, *commands] = told[0].splitlines()
    assert lead.startswith(
        "The cloud agent runtime-1 runs on with its other sessions, "
    )
    assert commands[-1].strip().startswith("agent runtimes pause RUNTIME-1   ")
    assert launch._SESSION_PAUSED == set()


def test_on_datalayer_transfer_leaves_the_agent_running_without_asking(
    wired: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One rule: a session leaving its agent (`/transfer`) pauses the agent
    no more than its pause does — its other sessions are not the transfer's.
    """
    from agent_runtimes.chat.commands import transfer as transfer_command
    from agent_runtimes.sessions.places import LocalPlace
    from agent_runtimes.tests.test_agent_launch import FakeClient, _launched

    tux = _prompt(cloud_runtime="runtime-1")
    _say(wired, tux, "One")
    uid = tux.session.session_uid
    went: List[List[str]] = []
    here = LocalPlace(new_ulid(), agent_spec_id=SPEC)
    with monkeypatch.context() as patched:
        patched.setattr(httpx, "AsyncClient", Reached(wired))
        asyncio.run(
            transfer_command.execute(
                tux, "--yes", destination=here, token="the-token", go_on=went.append
            )
        )
    assert went == [["--resume", f"{here.agent_uid}:{uid}"]]
    assert launch._SESSION_MOVED == {"runtime-1"} and launch._SESSION_PAUSED == set()

    client = FakeClient()
    told: List[str] = []

    def never(question: str, default: bool) -> bool:
        raise AssertionError("A runtime whose session moved is not asked about.")

    launch.finish_cloud(_launched(client), can_ask=True, ask=never, say=told.append)
    # Neither paused nor stopped: it runs on, said with what it costs and how to pause it.
    assert client.paused == [] and client.stopped == []
    [lead, *commands] = told[0].splitlines()
    assert lead == (
        "The cloud agent runtime-1 runs on without the session transferred, "
        "billed until its reservation ends."
    )
    # The session is gone from it: it is not offered there.
    assert not any(uid in command for command in commands)
    assert commands[-1].strip().startswith("agent runtimes pause RUNTIME-1   ")
    assert launch._SESSION_MOVED == set()


def test_the_prompt_talks_to_the_agents_sessions_endpoint() -> None:
    """A runtime says whether it keeps agent sessions; its version is no proof (a
    checkout says a stale one).
    """
    from agent_runtimes.agent.session import AgentRefused, conversation_url

    class Answer:
        def __init__(self, status: int, body: Dict[str, Any]) -> None:
            self.status_code, self.body = status, body

        def json(self) -> Dict[str, Any]:
            return self.body

    def says(status: int, body: Dict[str, Any]) -> Any:
        return lambda url, timeout: Answer(status, body)

    url = conversation_url(
        "http://runtime/",
        "default",
        get=says(200, {"version": "1.11.0", "agent_sessions": True}),
    )
    assert url == "http://runtime/api/v1/agents/agents/default/ag-ui/"
    with pytest.raises(AgentRefused, match="keeps no session of an agent"):
        conversation_url("http://runtime", "default", get=says(200, {"version": "x"}))
    # Nothing is guessed of a runtime that does not answer.
    with pytest.raises(AgentRefused, match="did not say what it runs"):
        conversation_url("http://runtime", "default", get=says(503, {}))


def test_the_local_runtime_is_asked_what_it_runs_with_its_token() -> None:
    """The runtime's loopback is no proof of anybody, so the CLI asks
    the runtime it started what it runs with that runtime's token.
    """
    from agent_runtimes.agent.session import conversation_url

    asked: list[Dict[str, Any]] = []

    class Answer:
        status_code = 200

        def json(self) -> Dict[str, Any]:
            return {"agent_sessions": True}

    def get(url: str, timeout: float, **kwargs: Any) -> Answer:
        asked.append(kwargs)
        return Answer()

    signed = {"Authorization": "Bearer the-local-runtimes-token"}
    conversation_url("http://127.0.0.1:9999", "default", get=get, headers=signed)
    conversation_url("http://127.0.0.1:9999", "default", get=get)
    assert asked == [{"headers": signed}, {}]


def test_this_runtime_says_it_keeps_agent_sessions(wired: TestClient) -> None:
    said = wired.get("/api/v1/runtime/status").json()
    assert said["agent_sessions"] is True and said["version"]


def test_sessions_with_a_number_or_an_address_switches_the_prompt(
    wired: TestClient,
    marketer: Said,  # noqa: F811 - the fixture
) -> None:
    tux = _prompt()
    _say(wired, tux, "My name is Ada.")
    first = f"{agent_uid_of(AGENT)}:{tux.session.session_uid}"
    _run(pause, tux, "--yes")

    # A new prompt of the agent, on a session of its own.
    sessions._SESSIONS.clear()
    again = _prompt()
    _say(wired, again, "Another conversation.")
    other = f"{agent_uid_of(AGENT)}:{again.session.session_uid}"
    assert other != first
    listed = _run(sessions_command, again)
    number = next(line[1:].split()[0] for line in listed if f"  {first}  " in line)
    # `/sessions <n>`: the prompt goes on with that session, and says which
    # it is on; the one it was on is left as it is.
    said = _run(sessions_command, again, number)
    assert said[0].startswith(f"Resumed {first} ({SPEC}, local): 1 turn replayed.")
    assert said[-1] == (
        f"This prompt is on session {first} now; {other} is left as it is: "
        f"`/sessions {other}` comes back to it."
    )
    assert again.session.address == first
    left = wired.get(f"{S()}/{other.split(':')[1]}", headers=as_("ada")).json()
    assert left["state"] == "open"
    # By its address as well.
    back = _run(sessions_command, again, other)
    assert back[-1].startswith(f"This prompt is on session {other} now")
    asyncio.run(again._agui_client.disconnect())


class Reached:
    """``httpx.AsyncClient`` reaching the runtime in process: the prompt's own runtime."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    def __call__(self, **kwargs: Any) -> "Reached":
        return self

    async def __aenter__(self) -> "Reached":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    async def request(self, method: str, url: str, **kwargs: Any) -> Any:
        return self.client.request(method, url.replace("http://runtime", ""), **kwargs)


def test_transfer_pauses_moves_and_goes_on_where_it_was_sent(
    wired: TestClient,
    marketer: Said,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.chat.commands import transfer as transfer_command
    from agent_runtimes.sessions.places import LocalPlace

    assert "transfer" in dict(_BUILTIN_GROUPS)["Sessions"]
    tux = _prompt()
    _say(wired, tux, "My name is Ada.")
    uid = tux.session.session_uid
    address = f"{agent_uid_of(AGENT)}:{uid}"
    went: List[List[str]] = []
    asked: List[str] = []
    # The agent on Datalayer: a store of its own, apart from the runtime's.
    datalayer = LocalPlace(new_ulid(), agent_spec_id=SPEC, where="cloud")

    def run(argv: str, **more: Any) -> List[str]:
        tux.console.lines.clear()
        with monkeypatch.context() as patched:
            patched.setattr(httpx, "AsyncClient", Reached(wired))
            asyncio.run(
                transfer_command.execute(
                    tux,
                    argv,
                    destination=datalayer,
                    token="the-token",
                    go_on=went.append,
                    **more,
                )
            )
        return list(tux.console.lines)

    # Not the place it is in.
    assert run("local") == [
        "This session is on this machine: it is transferred to Datalayer (`/transfer cloud`)."
    ]

    def declined(question: str) -> bool:
        asked.append(question)
        return False

    # Asked first, naming what is sent; declined, nothing is paused or sent.
    assert run("", confirm=declined) == ["Not transferred: nothing was sent."]
    assert f"Transfer this session ({address}) to Datalayer?" in asked[0]
    assert wired.get(f"{S()}/{uid}", headers=as_("ada")).json()["state"] == "open"
    said = run("--yes")
    to_address = f"{datalayer.agent_uid}:{uid}"
    assert said[-2:] == [
        f"Transferred {address} to Datalayer as {to_address}: 1 turn, 2 messages. "
        "It lives on Datalayer now, under the same session uid, and is gone from this machine.",
        f"Going on with it on Datalayer: `agent --resume {to_address}`.",
    ]
    # Gone from here, kept there, paused, under the same session uid.
    assert wired.get(f"{S()}/{uid}", headers=as_("ada")).status_code == 404
    there = asyncio.run(datalayer.get(uid))
    assert (there["state"], there["turns"]) == ("paused", 1)
    # The prompt ends, and `agent --resume <address>` goes on with it there.
    assert tux.running is False and went == [["--resume", to_address]]
    # Signed out, it says so; the session is paused where it was.
    other = _prompt()
    _say(wired, other, "Another.")
    other.console.lines.clear()
    asyncio.run(transfer_command.execute(other, "--yes", token=""))
    assert other.console.lines[-2] == (
        "[red]Not signed in: a session is transferred to Datalayer with your token "
        "(`datalayer sign in`).[/red]"
    )
    assert other.console.lines[-1].startswith(
        "The session is paused where it was: `/resume "
    )


def test_a_new_session_before_any_message_is_opened_with_the_persons_token(
    wired: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A prompt just started has no token on its session yet: the runtime is
    asked which agent it is as the person, never as nobody."""
    from agent_runtimes.chat.commands import sessions
    from agent_runtimes.sessions import remote

    monkeypatch.setenv("DATALAYER_API_KEY", "ada")
    asked: List[Any] = []

    def agent_uid_at(url: str, agent_id: str, headers: Any = None) -> str:
        asked.append((agent_id, (headers or {}).get("Authorization")))
        return str(agent_uid_of(AGENT))

    async def open_(self: Any, **kwargs: Any) -> Dict[str, Any]:
        return {"address": ""}

    async def switch(tux: Any, named: str) -> None:
        return None

    monkeypatch.setattr(remote, "agent_uid_at", agent_uid_at)
    monkeypatch.setattr("agent_runtimes.sessions.places.RuntimePlace.open", open_)
    monkeypatch.setattr(sessions, "_switch", switch)
    tux = _prompt("runtime-1")
    tux.session = AgentSession(server_url="http://runtime", agent_id="")
    _run(sessions, tux, "new Books")
    assert tux.last_error == ""
    assert asked == [(AGENT, "Bearer ada")]
