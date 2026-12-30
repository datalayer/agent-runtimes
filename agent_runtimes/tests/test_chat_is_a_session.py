# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A chat over a protocol route is a session.

A conversation sent to an agent's own protocol address — Vercel AI
(``POST /api/v1/vercel-ai/{agent}``), AG-UI (``POST /api/v1/ag-ui/{agent}/``)
— is one session of that agent, named by the conversation's id
(`sessions.chats`): opened by its first message, gone on with by the next,
listed with its title, turns and usage as a session of the session API is,
and told to the platform by the same rule (a signed-in person's with their
bearer). A chat id that is a ULID is the session's uid; any other names the
ULID derived from the agent's and it. A paused session a chat goes on with
is resumed. An agent registered by hand, without the sessions capability,
keeps none and is run as before.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from pydantic_ai import Agent
from pydantic_ai.models.function import FunctionModel

from agent_runtimes.routes import agents
from agent_runtimes.routes.agui import (
    ensure_agui_dispatch,
    register_agui_agent,
    unregister_agui_agent,
)
from agent_runtimes.routes.vercel_ai import (
    register_vercel_agent,
    unregister_vercel_agent,
)
from agent_runtimes.sessions import (
    MemoryConversationStore,
    NoChatId,
    agent_uid_of,
    forget_sessions,
    new_sessions,
    platform,
    session_uid_of_chat,
)
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    S,
    Said,
    answer_of,
    as_,
    events_of,
    runtime,
    uid,
)
from agent_runtimes.tests.test_sessions_on_platform import RUNTIME, Runtimes
from agent_runtimes.utils.ulid import is_ulid, new_ulid

AGENT = "default"
SPEC = "steward"
VERCEL = f"/api/v1/vercel-ai/{AGENT}"
AGUI = f"/api/v1/ag-ui/{AGENT}/"


@pytest.fixture()
def steward(runtime: Runtime) -> Iterator[Said]:  # noqa: F811 - the fixture
    """An agent made as such, served over Vercel AI and AG-UI, its sessions kept in memory."""
    from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
    from agent_runtimes.transports import AGUITransport, VercelAITransport

    kept = new_sessions(AGENT, SPEC, store=MemoryConversationStore())
    model = Said()
    agent = Agent(
        FunctionModel(model, stream_function=model.stream), capabilities=[kept]
    )
    adapter = PydanticAIAdapter(agent, agent_id=AGENT)
    register_agui_agent(AGENT, AGUITransport(adapter, agent_id=AGENT))
    register_vercel_agent(AGENT, VercelAITransport(adapter, agent_id=AGENT))
    agents._agentspecs[AGENT] = {"agent_spec_id": SPEC, "name": "The Steward"}
    try:
        yield model
    finally:
        unregister_agui_agent(AGENT)
        unregister_vercel_agent(AGENT)
        agents._agentspecs.pop(AGENT, None)
        forget_sessions(AGENT)


@pytest.fixture()
def web(steward: Said) -> Iterator[TestClient]:
    """The runtime as a page elsewhere reaches it, its agent's AG-UI address mounted."""
    from agent_runtimes.app import create_app

    app = create_app()
    with TestClient(app, client=("10.0.0.4", 50000)) as client:
        ensure_agui_dispatch(app, f"/api/v1/ag-ui/{AGENT}", AGENT)
        yield client


@pytest.fixture()
def cloud(monkeypatch: pytest.MonkeyPatch, web: TestClient) -> Iterator[Runtimes]:
    """The runtime is a cloud one that knows where Runtimes is."""
    monkeypatch.setenv(platform.RUNTIME_ID_VARIABLE, RUNTIME)
    monkeypatch.setenv(platform.RUNTIMES_URL_VARIABLE, "https://runtimes.test/")
    fake = Runtimes()
    platform.use_platform_transport(__import__("httpx").MockTransport(fake.handler))
    try:
        yield fake
    finally:
        platform.use_platform_transport(None)


def _vercel(
    client: TestClient,
    chat: str,
    said: List[str],
    answers: List[str],
    headers: Dict[str, str] | None = None,
) -> Any:
    """A request as a Vercel AI chat sends it: its id, and the whole conversation."""
    messages: List[Dict[str, Any]] = []
    for index, text in enumerate(said):
        messages.append(
            {
                "id": f"u{index}",
                "role": "user",
                "parts": [{"type": "text", "text": text}],
            }
        )
        if index < len(answers):
            messages.append(
                {
                    "id": f"a{index}",
                    "role": "assistant",
                    "parts": [{"type": "text", "text": answers[index]}],
                }
            )
    return client.post(
        VERCEL,
        headers=headers or as_("ada"),
        json={
            "id": chat,
            "trigger": "submit-message",
            "sdkVersion": 6,
            "messages": messages,
        },
    )


def _text_of(response: Any) -> str:
    """What a Vercel AI stream answered, in words."""
    assert response.status_code == 200, response.text
    said: List[str] = []
    for line in response.text.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            chunk = json.loads(line[len("data:") :].strip())
        except ValueError:
            continue
        if isinstance(chunk, dict) and chunk.get("type") == "text-delta":
            said.append(str(chunk.get("delta") or ""))
    return "".join(said)


def _listed(client: TestClient, person: str = "ada") -> List[Dict[str, Any]]:
    answered = client.get(S(AGENT), headers=as_(person))
    assert answered.status_code == 200, answered.text
    return list(answered.json()["sessions"])


def test_the_session_of_a_chat_is_told_from_its_id_alone() -> None:
    agent, other = new_ulid(), new_ulid()
    chat = new_ulid()
    # A ULID is the session's uid, in either case.
    assert session_uid_of_chat(agent, chat) == chat
    assert session_uid_of_chat(agent, chat.lower()) == chat
    # Any other id names one ULID per agent, the same every time.
    derived = session_uid_of_chat(agent, "chat-7f3a")
    assert is_ulid(derived)
    assert derived == session_uid_of_chat(agent, "chat-7f3a")
    assert derived != session_uid_of_chat(agent, "chat-7f3b")
    assert derived != session_uid_of_chat(other, "chat-7f3a")
    with pytest.raises(NoChatId):
        session_uid_of_chat(agent, "")


def test_a_vercel_ai_chat_opens_a_session_and_goes_on_with_it(
    steward: Said, web: TestClient
) -> None:
    chat = uid("vercel-0001")
    assert _listed(web) == []
    first = _text_of(_vercel(web, chat, ["Tell me about the fleet"], []))
    assert first == "Heard 1: Tell me about the fleet"
    [one] = _listed(web)
    assert one["session_uid"] == chat
    assert one["address"] == f"{agent_uid_of(AGENT)}:{chat}"
    assert (one["turns"], one["state"], one["turn"]) == (1, "open", "idle")
    assert one["name"] == "Tell me about the fleet"
    assert one["kind"] == "runtime-agent"
    active = one["last_activity_at"]
    # The same chat again: the same session, its conversation the store's.
    second = _text_of(
        _vercel(web, chat, ["Tell me about the fleet", "And now?"], [first])
    )
    assert second == "Heard 2: And now?"
    [one] = _listed(web)
    assert (one["session_uid"], one["turns"]) == (chat, 2)
    assert one["name"] == "Tell me about the fleet"
    assert one["last_activity_at"] >= active
    # What the session API reads of it is what the chat said.
    thread = web.get(f"{S(AGENT)}/{chat}/messages", headers=as_("ada"))
    assert thread.status_code == 200, thread.text
    assert [m["content"] for m in thread.json()["messages"]] == [
        "Tell me about the fleet",
        first,
        "And now?",
        second,
    ]


def test_a_chat_whose_id_is_no_ulid_is_the_session_derived_from_it(
    steward: Said, web: TestClient
) -> None:
    derived = session_uid_of_chat(agent_uid_of(AGENT), "chat-7f3a")
    first = _text_of(_vercel(web, "chat-7f3a", ["Hello"], []))
    _text_of(_vercel(web, "chat-7f3a", ["Hello", "Again"], [first]))
    [one] = _listed(web)
    assert (one["session_uid"], one["turns"]) == (derived, 2)
    # Another chat is another session.
    _text_of(_vercel(web, "chat-7f3b", ["Hello"], []))
    assert len(_listed(web)) == 2


def test_a_chat_that_comes_with_a_past_opens_its_session_with_it(
    steward: Said, web: TestClient
) -> None:
    # A page reloaded under a new id still holds what was said: its session starts with it.
    chat = uid("vercel-past")
    answered = _text_of(
        _vercel(web, chat, ["Name the fleet", "And its size?"], ["It is the Aurora."])
    )
    assert answered == "Heard 2: And its size?"
    [one] = _listed(web)
    assert (one["session_uid"], one["turns"], one["name"]) == (
        chat,
        2,
        "Name the fleet",
    )
    # Once the session holds a conversation, a client's copy of it is not read.
    again = _text_of(
        _vercel(web, chat, ["Never said", "Nor this", "Third"], ["Made up", "Made up"])
    )
    assert again == "Heard 3: Third"
    assert _listed(web)[0]["turns"] == 3


def test_the_vercel_ai_chats_own_token_scheme_names_the_person(
    steward: Said, web: TestClient
) -> None:
    # The chat sends Jupyter's scheme: `Authorization: token <the person's token>`.
    chat = uid("vercel-token")
    _text_of(_vercel(web, chat, ["Hello"], [], headers={"Authorization": "token ada"}))
    [one] = _listed(web)
    assert one["opened_by"] == {"kind": "person", "uid": "ada"}
    # Nobody else's: not listed to them, and their chat under that id is refused.
    assert _listed(web, "bob") == []
    assert _vercel(web, chat, ["Mine"], [], headers=as_("bob")).status_code in (
        404,
        409,
    )
    assert (
        _vercel(web, chat, ["Hello"], [], headers={"Accept": "*/*"}).status_code == 401
    )
    assert _vercel(web, "", ["Hello"], []).status_code == 422


def test_a_persons_chat_is_told_to_the_operator_once(
    steward: Said, web: TestClient, cloud: Runtimes
) -> None:
    chat = uid("vercel-cloud")
    first = _text_of(_vercel(web, chat, ["Hello"], []))
    [opened] = cloud.of("POST")
    assert opened["path"] == platform.SESSIONS_PATH
    assert opened["authorization"] == "Bearer ada"
    assert opened["body"]["session_uid"] == chat
    assert opened["body"]["agent_uid"] == agent_uid_of(AGENT)
    assert opened["body"]["opened_by"] == "ada"
    assert opened["body"]["placement"] == {"engine": "datalayer", "runtimeUid": RUNTIME}
    assert opened["body"]["runs"]["agentSpecId"] == SPEC
    _text_of(_vercel(web, chat, ["Hello", "Again"], [first]))
    assert len(cloud.of("POST")) == 1


def test_a_chat_going_on_with_a_paused_session_resumes_it(
    steward: Said, web: TestClient
) -> None:
    chat = uid("vercel-paused")
    first = _text_of(_vercel(web, chat, ["Hello"], []))
    stopped = web.post(f"{S(AGENT)}/{chat}/stop", headers=as_("ada"), json={})
    assert stopped.status_code == 200, stopped.text
    assert _listed(web)[0]["state"] == "paused"
    second = _text_of(_vercel(web, chat, ["Hello", "Still there?"], [first]))
    assert second == "Heard 2: Still there?"
    [one] = _listed(web)
    assert (one["state"], one["turns"]) == ("open", 2)


def test_an_ag_ui_run_at_the_agents_own_address_is_a_session(
    steward: Said, web: TestClient
) -> None:
    thread = uid("agui-0001")

    def run(
        said: List[Dict[str, Any]], thread_id: str = thread
    ) -> List[Dict[str, Any]]:
        return events_of(
            web.post(
                AGUI,
                headers=as_("ada"),
                json={
                    "threadId": thread_id,
                    "runId": f"run-{len(said)}",
                    "messages": said,
                    "tools": [],
                    "context": [],
                    "state": None,
                    "forwardedProps": None,
                },
            )
        )

    first = answer_of(run([{"id": "u0", "role": "user", "content": "Hello"}]))
    assert first == "Heard 1: Hello"
    [one] = _listed(web)
    assert (one["session_uid"], one["turns"], one["name"]) == (thread, 1, "Hello")
    # A thread named otherwise is the session derived from its name.
    run([{"id": "u0", "role": "user", "content": "Hi"}], "thread-9c")
    assert {s["session_uid"] for s in _listed(web)} == {
        thread,
        session_uid_of_chat(agent_uid_of(AGENT), "thread-9c"),
    }


def _agui(web: TestClient, thread: str, said: List[str]) -> Any:
    """An AG-UI run at the agent's own address, its thread and what was said."""
    return web.post(
        AGUI,
        headers=as_("ada"),
        json={
            "threadId": thread,
            "runId": f"run-{len(said)}",
            "messages": [
                {"id": f"u{index}", "role": "user", "content": text}
                for index, text in enumerate(said)
            ],
            "tools": [],
            "context": [],
            "state": None,
            "forwardedProps": None,
        },
    )


def test_an_ag_ui_chat_going_on_with_a_paused_session_resumes_it(
    steward: Said, web: TestClient
) -> None:
    thread = uid("agui-paused")
    assert answer_of(events_of(_agui(web, thread, ["Hello"]))) == "Heard 1: Hello"
    stopped = web.post(f"{S(AGENT)}/{thread}/stop", headers=as_("ada"), json={})
    assert stopped.status_code == 200, stopped.text
    assert _listed(web)[0]["state"] == "paused"
    again = _agui(web, thread, ["Hello", "Still there?"])
    assert again.status_code == 200, again.text
    assert "Still there?" in answer_of(events_of(again))
    [one] = _listed(web)
    assert (one["state"], one["turns"]) == ("open", 2)


def test_an_ag_ui_chat_goes_on_with_a_session_its_runtime_no_longer_holds(
    steward: Said, web: TestClient
) -> None:
    from agent_runtimes.agents import sessions as held

    thread = uid("agui-kept")
    assert answer_of(events_of(_agui(web, thread, ["Hello"]))) == "Heard 1: Hello"
    # Kept in the store, held by no runtime: what a resumed runtime starts with.
    assert held._SESSIONS.pop(thread, None) is not None
    again = _agui(web, thread, ["Hello", "Back?"])
    assert again.status_code == 200, again.text
    assert "Back?" in answer_of(events_of(again))
    [one] = _listed(web)
    assert (one["session_uid"], one["state"], one["turns"]) == (thread, "open", 2)
    # Nobody else's thread is held again for them.
    held._SESSIONS.pop(thread, None)
    theirs = web.post(
        AGUI,
        headers=as_("bob"),
        json={
            "threadId": thread,
            "runId": "run-b",
            "messages": [{"id": "u0", "role": "user", "content": "Mine"}],
            "tools": [],
            "context": [],
            "state": None,
            "forwardedProps": None,
        },
    )
    assert theirs.status_code in (404, 409), theirs.text
    assert _listed(web)[0]["turns"] == 2


def test_a_chat_going_on_with_a_session_datalayer_never_heard_of_opens_it_there(
    steward: Said, web: TestClient, cloud: Runtimes
) -> None:
    from agent_runtimes.agents import sessions as held

    # One per transport: kept in the store, held by nobody, unknown to the
    # Operator (imported onto this runtime).
    for thread, go_on in (
        (uid("agui-imported"), lambda t: _agui(web, t, ["Hello", "Back?"])),
        (
            uid("vercel-imported"),
            lambda t: _vercel(web, t, ["Hello", "Back?"], ["Heard 1: Hello"]),
        ),
    ):
        assert _agui(web, thread, ["Hello"]).status_code == 200
        assert held._SESSIONS.pop(thread, None) is not None
        cloud.calls.clear()
        cloud.known = set()
        # The Operator does not take its opening: the chat is refused in a
        # sentence, and the session is not held.
        cloud.refuses = True
        refused = go_on(thread)
        assert refused.status_code == 502, refused.text
        assert "did not take its opening" in refused.text
        assert held.session_of(thread) is None
        # It takes it: opened there once, as its person, before the run.
        cloud.refuses = False
        cloud.calls.clear()
        again = go_on(thread)
        assert again.status_code == 200, again.text
        assert [(c["method"], c["authorization"]) for c in cloud.calls][:2] == [
            ("PATCH", "Bearer ada"),
            ("POST", "Bearer ada"),
        ]
        [opened] = cloud.of("POST")
        assert opened["body"]["session_uid"] == thread
        assert thread in cloud.known
        live = held.session_of(thread)
        assert live is not None and live.state == "open"


def test_a_vercel_ai_request_is_refused_while_a_turn_of_its_session_runs(
    steward: Said, web: TestClient
) -> None:
    from agent_runtimes.agents.sessions import session_of

    chat = uid("vercel-busy")
    first = _text_of(_vercel(web, chat, ["Hello"], []))
    live = session_of(chat)
    assert live is not None
    # A turn of the chat runs: another request for the same conversation is not run.
    turn = live.chat_turn("Slow one", "ada")
    heard = len(steward.prompts)
    busy = _vercel(web, chat, ["Hello", "Me too"], [first])
    assert busy.status_code == 409, busy.text
    assert "answering" in busy.json()["detail"]
    assert len(steward.prompts) == heard and len(live._chat_runs) == 1
    # Once it ended, the chat goes on.
    web.portal.call(turn.ended)
    assert _text_of(_vercel(web, chat, ["Hello", "Now?"], [first])) == "Heard 2: Now?"


@pytest.mark.parametrize("how", ["stop", "interrupt", "end", "logout"])
def test_a_vercel_ai_run_is_cancelled_and_waited_for_as_its_session_closes(
    steward: Said, web: TestClient, how: str
) -> None:
    import asyncio

    from agent_runtimes.agents.sessions import session_of

    chat = uid(f"vercel-{how}")
    _text_of(_vercel(web, chat, ["Hello"], []))
    live = session_of(chat)
    assert live is not None
    seen: Dict[str, Any] = {}

    async def body() -> Any:
        """An adapter's run that says one chunk, then works until cancelled."""
        try:
            yield "data: {}\n\n"
            await asyncio.Event().wait()
        finally:
            # What is still held when the run is let go of.
            seen["state_as_cancelled"] = live.state
            seen["cancelled"] = True

    async def closes() -> None:
        turn = live.chat_turn("Work for a long time", "ada")
        stream = turn.stream(body())
        assert await stream.__anext__() == "data: {}\n\n"
        assert live.turn == "running"
        await getattr(live, how)()
        # The run was cancelled, and waited for, before the session went on.
        seen["cancelled_before_it_returned"] = seen.get("cancelled", False)
        seen["stopped"] = turn.stopped
        seen["runs"] = dict(live._chat_runs)
        with pytest.raises(StopAsyncIteration):
            await stream.__anext__()

    web.portal.call(closes)
    assert seen["cancelled_before_it_returned"] is True
    assert seen["state_as_cancelled"] == "open"
    assert seen["stopped"] is True and seen["runs"] == {}
    assert live.turn == "idle"
    if how in ("end", "logout"):
        assert session_of(chat) is None and _listed(web) == []
    else:
        assert _listed(web)[0]["state"] == ("paused" if how == "stop" else "open")


def test_a_vercel_ai_turn_stopped_before_its_run_starts_is_not_run(
    steward: Said, web: TestClient
) -> None:
    from agent_runtimes.agents.sessions import session_of

    chat = uid("vercel-early")
    _text_of(_vercel(web, chat, ["Hello"], []))
    live = session_of(chat)
    assert live is not None
    ran: List[str] = []

    async def body() -> Any:
        ran.append("ran")
        yield "data: {}\n\n"

    async def stopped_first() -> List[Any]:
        turn = live.chat_turn("Never run", "ada")
        await live.stop()
        return [chunk async for chunk in turn.stream(body())]

    assert web.portal.call(stopped_first) == []
    assert ran == [] and live._chat_runs == {} and live.state == "paused"


def test_an_agent_registered_without_sessions_is_run_as_before(
    runtime: Runtime,  # noqa: F811 - the fixture
) -> None:
    from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
    from agent_runtimes.app import create_app
    from agent_runtimes.transports import VercelAITransport

    model = Said()
    agent = Agent(FunctionModel(model, stream_function=model.stream))
    register_vercel_agent(
        "by-hand",
        VercelAITransport(
            PydanticAIAdapter(agent, agent_id="by-hand"), agent_id="by-hand"
        ),
    )
    try:
        with TestClient(create_app(), client=("10.0.0.4", 50000)) as client:
            answered = client.post(
                "/api/v1/vercel-ai/by-hand",
                json={
                    "id": "any",
                    "trigger": "submit-message",
                    "sdkVersion": 6,
                    "messages": [
                        {
                            "id": "u0",
                            "role": "user",
                            "parts": [{"type": "text", "text": "Hi"}],
                        }
                    ],
                },
            )
            assert _text_of(answered) == "Heard 1: Hi"
    finally:
        unregister_vercel_agent("by-hand")
