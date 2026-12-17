# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Agents on a runtime: configure, refuse, and decide.

`POST /api/v1/agents/configure` runs the agent an agent extends with what the
agent says differently; the agent creation itself is stubbed here — what
is checked is what it is asked for, and that what the builder's checks refuse
is refused before anything is created.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from reactor import PluginPlatform

from agent_runtimes.agents import plugins
from agent_runtimes.agents.loading import (
    AgentNotRunnable,
    agent_id_of,
    connected_server_ids,
    load_agent,
)
from agent_runtimes.routes import agentspecs as routes

pytest.importorskip("agentspecs.agents")

WEB_INVESTIGATOR = {
    "schema": "agent/v1",
    "id": "web-investigator",
    "name": "Web Research",
    "kind": "chat",
    "emoji": "\U0001f50e",
    "extends": "crawler:0.0.1",
    "model": "bedrock:us.anthropic.claude-sonnet-4-6",
    "system_prompt_append": "Open what you cite.",
    "mcp_servers": [{"server": "tavily:0.0.1"}],
}

TRIAGE_LIKE = {
    "schema": "agent/v1",
    "id": "mail",
    "name": "Mail",
    "kind": "chat",
    "extends": "crawler:0.0.1",
    "mcp_servers": [
        {"server": "google-workspace:0.0.1", "access": "write", "only": ["*gmail*"]}
    ],
    "rules": [
        {
            "action": "Delete anything",
            "applies_to": "delete",
            "behaviour": "leave_to_me",
        }
    ],
}


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> Any:
    from agent_runtimes.app import create_app
    from agent_runtimes.models import models
    from agent_runtimes.routes import agents

    # What configure leaves in the process stays with this test: the instance
    # it remembers under the agent's id, and the user token it exports as
    # DATALAYER_USER_TOKEN — left behind, with the shell's DATALAYER_IAM_URL,
    # every later in-process agent pulled a managed policy, fail-closed
    # (*the runtime's token names no account*). Set empty here, so that its
    # absence is recorded and the variable deleted again at teardown.
    monkeypatch.setattr(models, "_AGENTSPEC_INSTANCES", {})
    monkeypatch.setenv("DATALAYER_USER_TOKEN", "")
    created: list[Any] = []

    async def create_agent(request: Any, http_request: Any) -> dict:
        created.append(request)
        return {"id": request.name}

    async def delete_agent(
        name: str, stop_runtime: bool = False, runtime_id: Any = None
    ) -> None:
        return None

    monkeypatch.setattr(agents, "create_agent", create_agent)
    monkeypatch.setattr(agents, "delete_agent", delete_agent)
    monkeypatch.setattr(agents, "_emit_agent_assigned_event", lambda **kwargs: None)
    monkeypatch.setitem(agents._agentspecs, "default", None)
    # What crawler and its connection declare, set where it runs:
    # a spec whose secret is not there is refused before its agent is made.
    for name in (
        "TAVILY_API_KEY",
        "GITHUB_TOKEN",
        "GOOGLE_OAUTH_CLIENT_ID",
        "GOOGLE_OAUTH_CLIENT_SECRET",
    ):
        monkeypatch.setenv(name, "declared-for-this-test")
    routes._RUNNING.clear()
    monkeypatch.setattr(plugins, "PLATFORM", PluginPlatform())
    with TestClient(create_app(), client=("127.0.0.1", 50000)) as test_client:
        test_client.created = created
        yield test_client
    routes._RUNNING.clear()


def test_an_application_is_read_validated_and_typed_for_the_runtime() -> None:
    app = load_agent(WEB_INVESTIGATOR)
    assert (app.id, app.interface.layout, app.emoji) == (
        "web-investigator",
        "chat",
        "\U0001f50e",
    )
    # In the catalogue itself: it runs on its own run view.
    assert agent_id_of(app) == "web-investigator"
    assert connected_server_ids(app) == ["tavily"]
    rules = load_agent(TRIAGE_LIKE).rules
    assert rules[0].applies_to == ["delete"]
    with pytest.raises(AgentNotRunnable) as refused:
        load_agent({**WEB_INVESTIGATOR, "extends": "no-such-agent"})
    assert "There is no agent 'no-such-agent'" in refused.value.problems[0]


def test_configure_runs_the_applications_agent_with_what_it_says(client: Any) -> None:
    response = client.post(
        "/api/v1/agents/configure", json={"agentspec": WEB_INVESTIGATOR}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["agentspec"] == {
        "id": "web-investigator",
        "version": "0.0.1",
        "name": "Web Research",
        "emoji": "\U0001f50e",
    }
    [request] = client.created
    assert request.agent_spec_id == "web-investigator"
    assert request.model == "bedrock:us.anthropic.claude-sonnet-4-6"
    assert request.agentspec == WEB_INVESTIGATOR
    # Spoken to over AG-UI by its page and the terminal, whatever the runtime
    # started its default agent on.
    assert request.transport == "ag-ui"
    current = client.get("/api/v1/agents/current").json()
    assert (current["id"], current["kind"]) == ("web-investigator", "chat")
    assert current["suggestions"] == [
        {"summary": suggestion.label, "text": suggestion.text}
        for suggestion in load_agent(WEB_INVESTIGATOR).suggestions
    ]


def test_current_answers_the_agents_suggestions(client: Any) -> None:
    """What a host suggests asking, each summary with its text."""
    suggested = {
        **WEB_INVESTIGATOR,
        "suggestions": [
            "!replace",
            {"summary": "Compare", "text": "Compare the two launch options."},
            {"summary": "Risks", "text": "What are the risks?", "category": "Plan"},
        ],
    }
    assert (
        client.post(
            "/api/v1/agents/configure", json={"agentspec": suggested}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/agents/current").json()["suggestions"] == [
        {"summary": "Compare", "text": "Compare the two launch options."},
        {"summary": "Risks", "text": "What are the risks?"},
    ]


def test_what_the_builders_checks_refuse_is_refused_before_anything_runs(
    client: Any,
) -> None:
    response = client.post(
        "/api/v1/agents/configure",
        json={"agentspec": {**WEB_INVESTIGATOR, "colour": "red"}},
    )
    assert response.status_code == 422
    assert "colour is not a field" in response.json()["detail"]["problems"][0]
    assert client.created == []
    assert client.get("/api/v1/agents/current").status_code == 404


def test_decide_says_what_the_application_would_do_without_doing_it(
    client: Any,
) -> None:
    assert client.post("/api/v1/agents/decide", json={"tool": "x"}).status_code == 404
    client.post("/api/v1/agents/configure", json={"agentspec": TRIAGE_LIKE})
    archive = client.post(
        "/api/v1/agents/decide",
        json={
            "tool": "google-workspace__modify_gmail_message_labels",
            "arguments": {"remove_label_ids": ["INBOX"]},
        },
    ).json()
    assert archive["behaviour"] == "ask_first"
    trash = client.post(
        "/api/v1/agents/decide",
        json={
            "tool": "google-workspace__modify_gmail_message_labels",
            "arguments": {"add_label_ids": ["TRASH"]},
        },
    ).json()
    assert (trash["behaviour"], trash["rule"]) == ("leave_to_me", "Delete anything")
    assert trash["sentence"] == "Your rule “Delete anything”: leave it to you."
    drive = client.post(
        "/api/v1/agents/decide", json={"tool": "search_drive_files"}
    ).json()
    assert (drive["behaviour"], drive["because"]) == ("leave_to_me", "left_out")


def test_the_runtime_lists_applications_from_reactor_and_runs_its_own(
    client: Any,
) -> None:
    listed = client.get("/api/v1/agents").json()["agentspecs"]
    assert "web-investigator" in {app["id"] for app in listed}
    edited = {**WEB_INVESTIGATOR, "name": "Web research, edited"}
    assert (
        client.post("/api/v1/agents/configure", json={"agentspec": edited}).status_code
        == 200
    )
    assert client.get("/api/v1/agents/current").json()["name"] == "Web research, edited"
    names = {
        app["id"]: app["name"]
        for app in client.get("/api/v1/agents").json()["agentspecs"]
    }
    assert names["web-investigator"] == "Web research, edited"
    assert plugins.PLATFORM.has_plugin("agent-app-web-investigator")


def test_feedback_on_a_conversation_is_kept_in_the_record(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A thumb and a comment, through the recorder of the session."""
    from agent_runtimes.agents.record import AgentRecorder

    keeps = {**WEB_INVESTIGATOR, "record": {"include": ["outputs", "feedback"]}}
    assert (
        client.post("/api/v1/agents/configure", json={"agentspec": keeps}).status_code
        == 200
    )
    recorder = AgentRecorder(app=load_agent(keeps), agentspec_uid="app-7")
    recorder.start("thread-7")
    answer = client.post(
        "/api/v1/agents/feedback",
        json={
            "session": "thread-7",
            "liked": True,
            "comment": "Clear.",
            "message": "answer-2",
        },
    )
    assert answer.status_code == 200, answer.text
    # No code of its own heard it: a spec's agent.
    assert answer.json() == {
        "kept": True,
        "summary": "Liked it: Clear.",
        "heard": False,
    }
    [kept] = [e for e in recorder.entries_of("thread-7") if e["kind"] == "feedback"]
    assert kept["agentspec_uid"] == "app-7"
    assert kept["payload"] == {
        "liked": True,
        "comment": "Clear.",
        "by": "local",
        "message": "answer-2",
    }
    # A conversation it did not record, here, is not one to answer for.
    unknown = client.post(
        "/api/v1/agents/feedback", json={"session": "nowhere", "liked": False}
    )
    assert unknown.status_code == 404
    assert "No conversation nowhere" in unknown.json()["detail"]


def test_feedback_is_heard_by_its_code(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once kept, a Python agent's `@app.feedback` hears it."""
    from agent_runtimes.agents import (
        Agent,
        AgentspecHost,
        Feedback,
        Session,
        sessions,
    )
    from agent_runtimes.agents.callers import Caller
    from agent_runtimes.agents.record import AgentRecorder

    keeps = {**WEB_INVESTIGATOR, "record": {"include": ["outputs", "feedback"]}}
    assert (
        client.post("/api/v1/agents/configure", json={"agentspec": keeps}).status_code
        == 200
    )
    application = Agent(id="web-investigator", extends="assistant")
    heard: list = []

    @application.feedback
    async def said(session: Session, feedback: Feedback) -> None:
        heard.append((session.uid, feedback))
        if not feedback.liked:
            session.tags = [*session.tags, "to-review"]

    import asyncio

    from agent_runtimes.agents.record import keep_agent_recorder
    from agent_runtimes.sessions import (
        MemoryConversationStore,
        forget_sessions,
        new_sessions,
    )
    from agent_runtimes.tests.test_app_sessions import uid

    app = load_agent(keeps)
    recorder = AgentRecorder(app=app, agentspec_uid="app-7")
    # The session's recorder is its agent's.
    keep_agent_recorder("default", recorder)
    new_sessions("default", app.id, store=MemoryConversationStore())
    live = asyncio.run(
        sessions.new_session(
            agent_id="default",
            app=app,
            instance={},
            opened_by=Caller(kind="local", uid=""),
            acts_as={"kind": "person", "uid": ""},
            uid=uid("thread-9"),
        )
    )
    live.host = AgentspecHost(application, live, recorder=recorder)
    try:
        recorder.start(live.uid)
        live.session = asyncio.run(live.host.open(uid=live.uid))
        answer = client.post(
            "/api/v1/agents/feedback",
            json={
                "session": live.uid,
                "liked": False,
                "comment": "Too long.",
                "message": "answer-1",
            },
        )
        assert answer.status_code == 200, answer.text
        assert answer.json()["heard"] is True
        assert heard == [
            (
                live.uid,
                Feedback(
                    liked=False, comment="Too long.", message="answer-1", by="local"
                ),
            )
        ]
        # What its code did with it is kept with the conversation.
        assert live.session.tags == ("to-review",)
        threads = [
            entry
            for entry in recorder.entries_of(live.uid)
            if entry["kind"] == "thread"
        ]
        assert threads[-1]["payload"]["tags"] == ["to-review"]
    finally:
        sessions.forget_sessions()
        forget_sessions("default")
        keep_agent_recorder("default", None)


def test_feedback_is_refused_when_the_application_keeps_none(client: Any) -> None:
    from agent_runtimes.agents.record import AgentRecorder

    assert (
        client.post(
            "/api/v1/agents/configure", json={"agentspec": WEB_INVESTIGATOR}
        ).status_code
        == 200
    )

    recorder = AgentRecorder(app=load_agent(WEB_INVESTIGATOR))
    recorder.start("thread-8")
    refused = client.post(
        "/api/v1/agents/feedback", json={"session": "thread-8", "liked": True}
    )
    assert refused.status_code == 409
    assert "keeps no feedback" in refused.json()["detail"]


TABLE_OFF = (
    "The UI “Surfaces in the conversation” is not enabled, and its page uses its block Table: "
    "it is off the Canvas until it is."
)


def test_configure_says_a_block_of_a_plugin_its_organization_turned_off(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    asked: list[tuple[str, dict]] = []

    def get(url: str, headers: dict, timeout: float) -> httpx.Response:
        asked.append((url, headers))
        return httpx.Response(
            200, json={"success": True, "plugins_off": ["a2ui-surface"]}
        )

    monkeypatch.setattr(httpx, "get", get)
    with_table = {**WEB_INVESTIGATOR, "interface": {"components": ["Table"]}}
    response = client.post(
        "/api/v1/agents/configure",
        json={"agentspec": with_table, "organization_uid": "01ORG", "user_token": "t"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert TABLE_OFF in body["setup"]
    assert (
        body["plugins_off_says"] == "Organization 01ORG has turned off: a2ui-surface."
    )
    [(url, headers)] = asked
    assert url.endswith("/api/iam/v1/organizations/01ORG/plugins-off")
    assert headers == {"Authorization": "Bearer t"}


def test_configure_with_no_organization_takes_none_off_and_says_so(client: Any) -> None:
    with_table = {**WEB_INVESTIGATOR, "interface": {"components": ["Table"]}}
    body = client.post(
        "/api/v1/agents/configure", json={"agentspec": with_table}
    ).json()
    assert TABLE_OFF not in body["setup"]
    assert body["plugins_off_says"].startswith("No organization was named")


APP_PY = """from agent_runtimes.agents import Agent, Session

app = Agent(id="hello", kind="chat", extends="assistant:0.0.1", name="Hello")


@app.start
async def opening(session: Session) -> None:
    await session.say("Hello.")
"""


def test_build_runs_the_file_apart_and_answers_its_spec(client: Any) -> None:
    """The Studio's Run — the file built by a process of its own."""
    built = client.post("/api/v1/agents/build", json={"file": "app.py", "text": APP_PY})
    assert built.status_code == 200, built.text
    spec = built.json()["spec"]
    assert spec.startswith("# Built from app.py by `agent specs build`")
    assert "# agent:code start: opening (app.py:6)" in spec
    assert "\nid: hello\n" in spec
    broken = client.post(
        "/api/v1/agents/build",
        json={"file": "app.py", "text": "import nowhere_at_all\n"},
    )
    assert broken.status_code == 422
    [problem] = broken.json()["detail"]["problems"]
    assert problem.startswith("app.py does not load: ModuleNotFoundError")
    folder = client.post(
        "/api/v1/agents/build", json={"file": "../app.py", "text": APP_PY}
    )
    assert folder.status_code == 422
    assert "is not the name of a Python file" in folder.json()["detail"]["problems"][0]


def test_a_file_that_never_ends_is_stopped_not_the_server() -> None:
    from agent_runtimes.agents.build import build_apart

    with pytest.raises(AgentNotRunnable) as refused:
        build_apart("app.py", "while True:\n    pass\n", timeout=2)
    assert refused.value.problems == [
        "app.py did not build within 2 seconds: it was stopped."
    ]


def test_eject_answers_an_app_py_that_builds_the_same_spec(client: Any) -> None:
    """The Studio's Eject — nothing kept on the runtime."""
    import yaml

    spec = yaml.safe_dump(WEB_INVESTIGATOR, sort_keys=False, allow_unicode=True)
    ejected = client.post("/api/v1/agents/eject", json={"spec": spec})
    assert ejected.status_code == 200, ejected.text
    body = ejected.json()
    assert body["code"]["file"] == "app.py"
    assert "Written by `agent specs eject`" in body["code"]["text"]
    assert body["spec"].startswith("# Built from app.py by `agent specs build`")
    assert yaml.safe_load(body["spec"]) == WEB_INVESTIGATOR
    refused = client.post("/api/v1/agents/eject", json={"spec": "- a list\n"})
    assert refused.status_code == 422
    assert "is not an agent's spec" in refused.json()["detail"]["problems"][0]


def test_build_and_eject_are_a_persons() -> None:
    from agent_runtimes.app import create_app

    with TestClient(create_app(), client=("203.0.113.9", 50000)) as stranger:
        for path, body in (
            ("/api/v1/agents/build", {"text": APP_PY}),
            ("/api/v1/agents/eject", {"spec": "id: x\n"}),
        ):
            assert stranger.post(path, json=body).status_code == 401
