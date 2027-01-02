# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A harness's agent has a ULID and sessions, as a Pydantic AI agent has.

The create route gives an agent on a catalogue harness its sessions
capability — a new ULID, or the one the create names — before its process
is launched; the runtime lists it under that ULID; a chat with it over AG-UI
is a session, opened by its first message; the session routes list, show,
say, pause, resume, export and end it; its turns are kept in the session's
conversation by the harness's AG-UI stream (`transports.agui_stream`), the
words only; and a session given back to a runtime whose harness no longer
holds its own (a new pod) goes on, the harness given the conversation so far
as text with its first prompt, and saying so.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.conversation import Conversation
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart

from agent_runtimes.adapters.acp_agent import (
    GIVEN_BACK_LIMIT,
    WORKSPACE_VARIABLE,
    ACPAgent,
    GivenBack,
)
from agent_runtimes.adapters.base import (
    AgentContext,
    AgentResponse,
    BaseAgent,
    StreamEvent,
    ToolDefinition,
)
from agent_runtimes.agents import sessions as live_sessions
from agent_runtimes.guardrails.shield_policy import policies_of
from agent_runtimes.routes import agents as agents_route
from agent_runtimes.sessions import (
    SESSIONS_PATH_VARIABLE,
    MemoryConversationStore,
    agent_uid_of,
    sessions_of,
)
from agent_runtimes.tests.test_acp_agent import (
    FAKE,
    Store,
    an_agent,
    catalogued_fake,
    fake_harness,
    texts,
    turn,
)
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    answer_of,
    events_of,
    local,
    runtime,
)
from agent_runtimes.transports.agui_stream import (
    KeptConversation,
    NoKeptConversation,
    agui_events,
)
from agent_runtimes.types import HarnessAcpSpec, HarnessCapabilitiesSpec
from agent_runtimes.utils.ulid import is_ulid, new_ulid

AGENT = "chat"
CREATE = "/api/v1/runtime-agents"


def _create(client: TestClient, **more: Any) -> Any:
    return client.post(
        CREATE,
        json={
            "name": AGENT,
            "agent_spec": {"id": "fake", "name": "fake", "harness": "fake"},
            "transport": "ag-ui",
            **more,
        },
    )


@pytest.fixture()
def harness_runtime(
    runtime: Runtime,  # noqa: F811 - the fixture
    local: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[TestClient]:
    """A runtime whose catalogue offers the fake harness, its workspace the test's."""
    catalogued_fake(monkeypatch)
    (tmp_path / "README.md").write_text("# A readme\n", encoding="utf-8")
    monkeypatch.setenv(WORKSPACE_VARIABLE, str(tmp_path))
    # Its sessions in a folder of the test's own: another test's fake
    # harness agent is the same agentspec, its ULID and sessions kept.
    monkeypatch.setenv(SESSIONS_PATH_VARIABLE, str(tmp_path / "sessions"))
    # A runtime on a machine, configured no platform: no event leaves the test.
    monkeypatch.delenv("DATALAYER_AI_AGENTS_URL", raising=False)
    try:
        yield local
    finally:
        if AGENT in agents_route._agents:
            local.delete(f"{CREATE}/{AGENT}")
        agents_route._agentspecs.pop(AGENT, None)


def S() -> str:
    return f"/api/v1/agents/{agent_uid_of(AGENT)}/sessions"


def _chat(client: TestClient, thread: str, text: str) -> List[Dict[str, Any]]:
    return events_of(
        client.post(
            f"/api/v1/ag-ui/{AGENT}/",
            json={
                "threadId": thread,
                "runId": new_ulid(),
                "messages": [{"id": new_ulid(), "role": "user", "content": text}],
            },
        )
    )


def test_a_harness_agent_is_made_with_a_ulid_and_listed_under_it(
    harness_runtime: TestClient,
) -> None:
    made = _create(harness_runtime)
    assert made.status_code == 200, made.text
    agent_uid = made.json()["agent_uid"]
    assert is_ulid(agent_uid) and agent_uid == agent_uid_of(AGENT)
    assert isinstance(agents_route._agents[AGENT][0], ACPAgent)
    listed = harness_runtime.get(CREATE).json()["agents"]
    assert [one["agent_uid"] for one in listed if one["id"] == AGENT] == [agent_uid]
    # Its sessions are there to list, none yet.
    assert harness_runtime.get(S()).json()["sessions"] == []


def test_the_ulid_a_create_names_is_the_harness_agents_and_one_that_is_none_starts_nothing(
    harness_runtime: TestClient,
) -> None:
    refused = _create(harness_runtime, agent_uid="not-a-ulid")
    assert refused.status_code == 422, refused.text
    # Refused before its process was launched, and nothing of it is kept.
    assert AGENT not in agents_route._agents and sessions_of(AGENT) is None
    recorded = new_ulid()
    made = _create(harness_runtime, agent_uid=recorded)
    assert made.status_code == 200, made.text
    assert made.json()["agent_uid"] == recorded == agent_uid_of(AGENT)


def test_a_chat_with_a_harness_is_a_session_listed_shown_said_paused_resumed_and_ended(
    harness_runtime: TestClient,
) -> None:
    client = harness_runtime
    assert _create(client).status_code == 200
    agent_uid = agent_uid_of(AGENT)
    thread = new_ulid()
    first = _chat(client, thread, "hello")
    assert answer_of(first).endswith("done") and first[-1]["type"] == "RUN_FINISHED"

    # Listed and shown, under the agent's ULID and the chat's id.
    [listed] = client.get(S()).json()["sessions"]
    assert (listed["address"], listed["turns"], listed["state"], listed["name"]) == (
        f"{agent_uid}:{thread}",
        1,
        "open",
        "hello",
    )
    shown = client.get(f"{S()}/{thread}").json()
    assert (shown["address"], shown["harness"], shown["turns"]) == (
        f"{agent_uid}:{thread}",
        "fake",
        1,
    )

    # Said: the next turn, through the session API.
    said = events_of(client.post(f"{S()}/{thread}/messages", json={"text": "again"}))
    assert answer_of(said).endswith("done")
    assert client.get(f"{S()}/{thread}").json()["turns"] == 2

    # Paused: nothing runs until it is resumed.
    stopped = client.post(f"{S()}/{thread}/stop").json()
    assert (stopped["state"], stopped["turn"]) == ("paused", "idle")
    refused = client.post(f"{S()}/{thread}/messages", json={"text": "more"})
    assert refused.status_code == 409
    assert client.get(S(), params={"state": "paused"}).json()["sessions"][0][
        "session_uid"
    ] == (thread)

    # Resumed: the conversation so far, the words of each turn.
    resumed = events_of(client.post(f"{S()}/{thread}/resume", json={}))
    [snapshot] = [e for e in resumed if e["type"] == "MESSAGES_SNAPSHOT"]
    assert [m["role"] for m in snapshot["messages"]] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert [m["content"] for m in snapshot["messages"] if m["role"] == "user"] == [
        "hello",
        "again",
    ]
    assert client.get(f"{S()}/{thread}").json()["state"] == "open"

    # Exported whole: what a pause of its runtime writes down.
    exported = client.get(f"{S()}/{thread}/conversation").json()
    assert exported["address"] == f"{agent_uid}:{thread}"
    assert [m["kind"] for m in exported["messages"]] == [
        "request",
        "response",
        "request",
        "response",
    ]

    # Ended: deleted, its conversation answered.
    ended = client.delete(f"{S()}/{thread}")
    assert ended.status_code == 200, ended.text
    assert client.get(S()).json()["sessions"] == []


def test_a_session_given_back_to_a_new_harness_process_goes_on_told_the_conversation_as_text(
    harness_runtime: TestClient,
) -> None:
    """A runtime resumed on a new pod: the agent made under its recorded
    ULID, its conversations given back; the harness's own session went with
    its process, so its next turn is given the conversation as text and says
    so — the session is resumed, its conversation, address and turns kept.
    """
    client = harness_runtime
    assert _create(client).status_code == 200
    agent_uid = agent_uid_of(AGENT)
    thread = new_ulid()
    _chat(client, thread, "hello")
    client.post(f"{S()}/{thread}/stop")
    exported = client.get(f"{S()}/{thread}/conversation").json()

    # The runtime is gone: its agent, the harness's process, what it held.
    assert client.delete(f"{CREATE}/{AGENT}").status_code == 200
    live_sessions._SESSIONS.pop(thread, None)
    assert sessions_of(AGENT) is None

    # A new one: the agent under its recorded ULID, its conversation given back.
    assert _create(client, agent_uid=agent_uid).json()["agent_uid"] == agent_uid
    # (A machine's own files kept it: given back over them, as a pod's
    # memory, empty, is given it.)
    given = client.put(
        f"{S()}/{thread}/conversation", params={"replace": "true"}, json=exported
    )
    assert given.status_code == 201, given.text
    [listed] = client.get(S()).json()["sessions"]
    assert (listed["address"], listed["state"], listed["turns"]) == (
        f"{agent_uid}:{thread}",
        "paused",
        1,
    )
    events_of(client.post(f"{S()}/{thread}/resume", json={}))
    said = answer_of(
        events_of(client.post(f"{S()}/{thread}/messages", json={"text": "again"}))
    )
    assert (
        "it starts a new one, given back the 2 earlier message(s) of this "
        "conversation as text." in said
    )
    assert said.endswith("done")
    assert client.get(f"{S()}/{thread}").json()["turns"] == 2


@pytest.mark.asyncio
async def test_a_create_asked_again_while_the_first_runs_makes_one_agent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A harness takes a while to launch; a caller that gives up and asks
    again (the Operator's retry) waits for the first create, then is answered
    about the agent it made: the same ULID when it names it, a conflict when
    it names none — never a second process started over the first.
    """
    import asyncio

    from fastapi import FastAPI, HTTPException
    from starlette.requests import Request

    from agent_runtimes.routes.agents import CreateAgentRequest, create_agent

    catalogued_fake(monkeypatch)
    (tmp_path / "README.md").write_text("# A readme\n", encoding="utf-8")
    monkeypatch.setenv(WORKSPACE_VARIABLE, str(tmp_path))
    monkeypatch.setenv(SESSIONS_PATH_VARIABLE, str(tmp_path / "sessions"))
    app = FastAPI()
    app.state.codemode_workspace_path = str(tmp_path)
    app.state.codemode_generated_path = str(tmp_path / "generated")
    app.state.codemode_skills_path = str(tmp_path / "skills")
    app.state.durable_lifecycle = None
    scope = {
        "type": "http",
        "app": app,
        "method": "POST",
        "path": CREATE,
        "headers": [],
        "query_string": b"",
        "scheme": "http",
        "server": ("127.0.0.1", 0),
    }
    recorded = new_ulid()

    def asked(**more: Any) -> Any:
        return create_agent(
            CreateAgentRequest(
                name=AGENT,
                agent_spec={"id": "fake", "name": "fake", "harness": "fake"},
                transport="ag-ui",
                **more,
            ),
            Request(scope),
        )

    started: List[Any] = []
    initialize = ACPAgent.initialize

    async def counted(self: ACPAgent) -> None:
        started.append(self)
        await initialize(self)

    monkeypatch.setattr(ACPAgent, "initialize", counted)
    try:
        answers: List[Any] = list(
            await asyncio.gather(
                asked(agent_uid=recorded),
                asked(agent_uid=recorded),
                asked(),
                return_exceptions=True,
            )
        )
        assert [answers[0].agent_uid, answers[1].agent_uid] == [recorded, recorded]
        assert isinstance(answers[2], HTTPException) and answers[2].status_code == 409
        assert len(started) == 1 and agents_route._agents[AGENT][0] is started[0]
    finally:
        if AGENT in agents_route._agents:
            await agents_route.delete_agent(AGENT)
        agents_route._agentspecs.pop(AGENT, None)


# --- the stream keeps the turn -----------------------------------------------------


class _Told(BaseAgent):
    """An agent that is not pydantic-ai's, answering what a test says."""

    spec_id = "coder"

    def __init__(self, events: List[StreamEvent]) -> None:
        self.events = events
        self.history: List[Dict[str, Any]] = []

    async def run(self, prompt: str, context: AgentContext) -> AgentResponse:
        raise NotImplementedError("It is only streamed.")

    async def stream(
        self, prompt: str, context: AgentContext
    ) -> AsyncIterator[StreamEvent]:
        self.history = list(context.conversation_history)
        for event in self.events:
            yield event

    def get_tools(self) -> List[ToolDefinition]:
        return []

    @property
    def name(self) -> str:
        return "told"


async def _kept_with(messages: List[Any]) -> KeptConversation:
    store = MemoryConversationStore()
    uid = new_ulid()
    await store.save(Conversation(conversation_id=uid), scope="ada")
    if messages:
        conversation = await store.load(uid, scope="ada")
        assert conversation is not None
        conversation.messages.extend(messages)
        await store.save(conversation, scope="ada")
    return await KeptConversation.of((store, "ada"), uid)


def _words(conversation: Any) -> List[tuple[str, str]]:
    said: List[tuple[str, str]] = []
    for message in conversation.messages:
        if isinstance(message, ModelRequest):
            said.append(("user", str(message.parts[0].content)))
        else:
            said.append(
                (
                    "assistant",
                    "".join(
                        p.content for p in message.parts if isinstance(p, TextPart)
                    ),
                )
            )
    return said


@pytest.mark.asyncio
async def test_the_stream_tells_the_stores_history_and_keeps_the_turn_before_its_last_event() -> (
    None
):
    kept = await _kept_with(
        [
            ModelRequest(parts=[UserPromptPart("one")], metadata={"agent": "other"}),
            ModelResponse(parts=[TextPart("first")]),
        ]
    )
    agent = _Told(
        [
            StreamEvent(type="text", data="sec"),
            StreamEvent(type="text", data="ond"),
            StreamEvent(type="tool_call", data={"id": "c1", "name": "Read"}),
            StreamEvent(type="text", data="after"),
            StreamEvent(type="done", data={"stop_reason": "end_turn"}),
        ]
    )
    body = {
        "threadId": kept.conversation.conversation_id,
        "runId": "r",
        # A client's copy of the conversation is not read: the store's is.
        "messages": [
            {"role": "user", "content": "made up"},
            {"id": "asked-1", "role": "user", "content": "two"},
        ],
    }
    seen: List[str] = []
    async for event in agui_events(agent, body, kept=kept):
        if event.type.value == "RUN_FINISHED":
            # Saved already: a client that stops reading here loses nothing.
            loaded = await kept.store.load(
                kept.conversation.conversation_id, scope="ada"
            )
            assert loaded is not None and len(loaded.messages) == 5
        seen.append(event.type.value)
    assert seen[-1] == "RUN_FINISHED"
    assert agent.history == [
        {"role": "user", "content": "one", "agent": "other"},
        {"role": "assistant", "content": "first"},
    ]
    loaded = await kept.store.load(kept.conversation.conversation_id, scope="ada")
    assert loaded is not None
    assert _words(loaded) == [
        ("user", "one"),
        ("assistant", "first"),
        ("user", "two"),
        ("assistant", "second"),
        ("assistant", "after"),
    ]
    asked = loaded.messages[2]
    assert asked.metadata == {"id": "asked-1", "agent": "coder"}


@pytest.mark.asyncio
async def test_a_turn_the_harness_stopped_is_kept_with_its_sentence_and_one_with_no_words_too() -> (
    None
):
    kept = await _kept_with([])
    uid = kept.conversation.conversation_id
    stopped = _Told([StreamEvent(type="error", data="Fake agent refused the turn: no")])
    events = [
        e.type.value
        async for e in agui_events(
            stopped,
            {"threadId": uid, "messages": [{"role": "user", "content": "bad"}]},
            kept=kept,
        )
    ]
    assert events[-1] == "RUN_ERROR"

    class Broken(_Told):
        async def stream(self, prompt: str, context: Any) -> Any:
            yield StreamEvent(type="text", data="So far")
            raise RuntimeError("it broke")

    kept = await KeptConversation.of((kept.store, "ada"), uid)
    body = {"threadId": uid, "messages": [{"role": "user", "content": "more"}]}
    async for _ in agui_events(Broken([]), body, kept=kept):
        pass
    silent = _Told([StreamEvent(type="done", data={})])
    kept = await KeptConversation.of((kept.store, "ada"), uid)
    async for _ in agui_events(
        silent,
        {"threadId": uid, "messages": [{"role": "user", "content": "quiet"}]},
        kept=kept,
    ):
        pass
    loaded = await kept.store.load(uid, scope="ada")
    assert loaded is not None
    assert _words(loaded) == [
        ("user", "bad"),
        ("assistant", "Fake agent refused the turn: no"),
        ("user", "more"),
        ("assistant", "So far"),
        ("assistant", "The agent failed: it broke"),
        ("user", "quiet"),
        ("assistant", ""),
    ]
    # A run that is no session's turn keeps nothing, as before.
    free = _Told(
        [StreamEvent(type="text", data="hi"), StreamEvent(type="done", data={})]
    )
    async for _ in agui_events(free, {"prompt": "x"}):
        pass
    assert len((await kept.store.load(uid, scope="ada")).messages) == 7


@pytest.mark.asyncio
async def test_a_turn_of_a_session_the_store_does_not_keep_is_refused() -> None:
    with pytest.raises(NoKeptConversation, match="is kept here"):
        await KeptConversation.of((MemoryConversationStore(), "ada"), new_ulid())


# --- a session the harness cannot bring back is given the conversation as text ------


@pytest.mark.asyncio
async def test_a_harness_that_cannot_load_its_session_is_told_the_conversation_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new session of a harness, where its own could not be brought back
    (no `loadSession`: OpenCode's shape): its first prompt carries the
    conversation so far as text, the next one does not; a harness that loads
    its own session is told nothing.
    """
    store = Store()
    forgetful = fake_harness(
        id="forgetful",
        acp=HarnessAcpSpec(command="x", args=[], mcp="lend", load_session=False),
        capabilities=HarnessCapabilitiesSpec(
            resume="none",
            fork_history="replay",
            interrupt=True,
            steering=False,
            images=False,
            compaction="own",
        ),
    )
    first = an_agent(tmp_path, state_store=store, harness=forgetful, spec_id="spec-f")
    try:
        await turn(first, "hello", session="s")
    finally:
        await first.cleanup()
    second = an_agent(tmp_path, state_store=store, harness=forgetful, spec_id="spec-f")
    prompts: List[str] = []
    told = second._prompt_blocks

    def heard(prompt: str, acp_session: str) -> List[Any]:
        blocks = told(prompt, acp_session)
        prompts.append(blocks[-1].text)
        return blocks

    monkeypatch.setattr(second, "_prompt_blocks", heard)
    history = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": [{"type": "text", "text": "done"}]},
        {"role": "system", "content": "never told"},
    ]
    try:
        events = await turn(second, "again", session="s", conversation_history=history)
        await turn(second, "more", session="s", conversation_history=history)
    finally:
        await second.cleanup()
    assert (
        "cannot be loaded: it starts a new one, given back the 2 earlier message(s) "
        "of this conversation as text." in texts(events)
    )
    assert prompts == [
        "This conversation went on before this session of yours began; you hold "
        "none of it but what follows, given back to you as text:\n"
        "The person: hello\nThe agent: done\n\nThe person goes on:\n\nagain",
        "more",
    ]


def test_what_is_given_back_is_the_latest_that_fits_and_says_what_it_left_out() -> None:
    assert GivenBack.of([]) == GivenBack()
    assert GivenBack.of([{"role": "user", "content": "  "}]).text == ""
    long = "x" * (GIVEN_BACK_LIMIT - 10)
    given = GivenBack.of(
        [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": long},
            {"role": "user", "content": "last"},
        ]
    )
    assert (given.messages, given.left_out) == (1, 2)
    assert "(its 2 earliest message(s) left out for length):" in given.text
    assert given.text.endswith("The person: last\n\nThe person goes on:")


def test_the_fake_harness_is_what_these_tests_run() -> None:
    """The harness these tests launch: the ACP SDK's fake agent, by its file."""
    harness = fake_harness()
    assert harness.acp is not None and harness.acp.args == [str(FAKE)]
    assert harness.acp.command == sys.executable
    assert policies_of(None) is not None
