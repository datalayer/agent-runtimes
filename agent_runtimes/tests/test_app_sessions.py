# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The session API: an agent's sessions over the wire.

The real routes, in process, on an agent registered as the platform makes an
agent's — its agent spec and instance kept with it, its AG-UI app, its
rules, checks and record — on a model that says what it was given. Start,
message, action, settings change, stop and resume, each streamed as AG-UI
events; files given put in the sandbox, or refused in a sentence; a Python
agent's code reacting, and asking for a file the page gives.
"""

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Iterator, List, Tuple

import jwt
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic_ai import Agent as PydanticAgent
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    SystemPromptPart,
    TextPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from reactor import PluginPlatform

from agent_runtimes.agents import opening, plugins, principal, sessions
from agent_runtimes.agents.agent import app_capabilities
from agent_runtimes.agents.callers import Caller, CallerRefused
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.record import AgentRecorder, keep_agent_recorder
from agent_runtimes.routes import agents
from agent_runtimes.routes import agentspecs as routes
from agent_runtimes.routes.agui import register_agui_agent, unregister_agui_agent
from agent_runtimes.sessions import (
    MemoryConversationStore,
    agent_uid_of,
    forget_sessions,
    new_sessions,
)
from agent_runtimes.utils.ulid import new_ulid

#: The session uids the tests name, each a ULID minted once per name.
UIDS: Dict[str, str] = {}


def uid(name: str) -> str:
    """A session uid for a name a test gives it: the same ULID every time."""
    return UIDS.setdefault(name, new_ulid())


def S(agent: str = "notes-assistant") -> str:
    """Where an agent's sessions are: ``/api/v1/agents/<agent_uid>/sessions``."""
    return f"/api/v1/agents/{agent_uid_of(agent)}/sessions"


CATALOGUE = Path(pytest.importorskip("agentspecs.agents").__file__).parent

ASSISTANT: Dict[str, Any] = {
    "schema": "agent/v1",
    "id": "notes-assistant",
    "name": "Notes Assistant",
    "kind": "chat",
    "extends": "crawler:0.0.1",
    "interface": {
        "settings": {
            "type": "object",
            "properties": {
                "tone": {
                    "type": "string",
                    "title": "Tone",
                    "enum": ["Plain", "Warm"],
                    "default": "Plain",
                }
            },
        },
        # What a person may send without being asked.
        "uploads": {
            "kinds": [
                {"type": ".csv", "max_mb": 1},
                {"type": "image/*", "max_mb": 1},
                {"type": "application/zip"},
            ],
            "max_files": 2,
        },
    },
    "record": {"keep_for": "30_days", "include": ["conversations", "outputs"]},
}

ANALYST = {
    **ASSISTANT,
    "id": "file-analyst",
    "name": "File Analyst",
    "kind": "widget",
    "interface": {
        **ASSISTANT["interface"],
        "uploads": {"kinds": [{"type": "application/pdf"}]},
    },
    "permissions": {"computer": {"shell": True}},
}


class Said:
    """A model that answers what it was last told, and keeps every prompt."""

    def __init__(self) -> None:
        self.prompts: List[str] = []

    def said(self, messages: List[ModelMessage]) -> str:
        last = [
            part.content
            for message in messages
            for part in getattr(message, "parts", [])
            if isinstance(part, UserPromptPart) and isinstance(part.content, str)
        ]
        self.prompts.append(last[-1] if last else "")
        return f"Heard {len(last)}: {self.prompts[-1][:40]}"

    def __call__(self, messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart(self.said(messages))])

    async def stream(
        self, messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        text = self.said(messages)
        yield text[:5]
        yield text[5:]


def events_of(response: Any) -> List[Dict[str, Any]]:
    assert response.status_code == 200, response.text
    found: List[Dict[str, Any]] = []
    for block in response.text.split("\n\n"):
        data = "".join(
            line[len("data:") :].strip()
            for line in block.splitlines()
            if line.startswith("data:")
        )
        if data:
            found.append(json.loads(data))
    return found


def answer_of(events: List[Dict[str, Any]]) -> str:
    return "".join(
        str(event.get("delta") or "")
        for event in events
        if event.get("type") == "TEXT_MESSAGE_CONTENT"
    )


#: The event the AG-UI adapter ends a run with once the store saved it: bookkeeping, not read here.
SAVED = "pydantic_ai_conversation_saved"


def types_of(events: List[Dict[str, Any]]) -> List[str]:
    return [
        str(event["type"]) + (f":{event['name']}" if event["type"] == "CUSTOM" else "")
        for event in events
        if event.get("type") not in ("TEXT_MESSAGE_CONTENT", "usage")
        and event.get("name") != SAVED
    ]


def data_url(content: bytes, media_type: str) -> str:
    return f"data:{media_type};base64,{base64.b64encode(content).decode()}"


def uploaded(
    client: Any,
    agent: str,
    thread: str,
    files: List[Dict[str, Any]],
    headers: Dict[str, str] | None = None,
) -> List[Dict[str, Any]]:
    """Upload files as a page does before the run that names them: what File upload holds (``{name, type, data_url}``) sent as bytes,
    their refs back.
    """
    from urllib.parse import quote

    refs: List[Dict[str, Any]] = []
    for given in files:
        head, _, body = given["data_url"].partition(",")
        content = base64.b64decode(body) if head.endswith(";base64") else body.encode()
        answer = client.post(
            f"/api/v1/agents/agents/{agent}/files",
            content=content,
            headers={
                "X-Reactor-Scope": thread,
                "X-Reactor-File-Name": quote(given["name"]),
                "Content-Type": given.get("type") or "application/octet-stream",
                **(headers or {}),
            },
        )
        assert answer.status_code == 200, answer.text
        refs.append(answer.json())
    return refs


class Runtime:
    """Agents made for agents, as the create route makes them."""

    def __init__(self) -> None:
        self.models: Dict[str, Said] = {}
        self.recorders: Dict[str, AgentRecorder] = {}

    @property
    def records(self) -> List[Dict[str, Any]]:
        """Every entry kept of every agent's sessions, each with its facts."""
        return [
            entry for recorder in self.recorders.values() for entry in recorder.entries
        ]

    def make(
        self,
        agent_id: str,
        spec: Dict[str, Any],
        instance: Dict[str, Any],
        store: Any = None,
    ) -> Said:
        from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
        from agent_runtimes.transports import AGUITransport

        app = load_agent(spec)
        plugins.register_app(app)
        recorder = AgentRecorder(
            app=app,
            agentspec_uid=str(instance.get("agentspec_uid") or ""),
            deployment_uid=str(instance.get("deployment_uid") or ""),
            version=int(instance.get("version") or 0),
        )
        self.recorders[agent_id] = recorder
        # Its sessions, kept in memory for the test.
        kept = new_sessions(agent_id, app.id, store=store or MemoryConversationStore())
        model = Said()
        agent = PydanticAgent(
            FunctionModel(model, stream_function=model.stream),
            capabilities=app_capabilities(
                app, recorder=recorder, agent_id=agent_id, given=[kept]
            ),
        )
        register_agui_agent(
            agent_id,
            AGUITransport(
                PydanticAIAdapter(agent, agent_id=agent_id), agent_id=agent_id
            ),
        )
        agents._agentspecs[agent_id] = {
            "agentspec": spec,
            "agentspec_instance": instance,
        }
        keep_agent_recorder(agent_id, recorder)
        self.models[agent_id] = model
        return model

    def entries(self, kind: str) -> List[Dict[str, Any]]:
        return [entry for entry in self.records if entry["kind"] == kind]


class Verifier:
    """Each token is the person it names."""

    async def verify(self, token: str, agentspec_uid: str = "") -> Caller:
        if token == "expired":
            raise CallerRefused(401, "The token has expired.")
        return Caller(kind="person", uid=token)


@pytest.fixture()
def runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Runtime]:
    # The sandbox an agent runs code in writes where the runtime runs: here.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(plugins, "PLATFORM", PluginPlatform())
    monkeypatch.setattr(routes, "VERIFIER", Verifier())
    # Everybody may open every deployment, unless a test says otherwise.
    opening.use_opener(_lets_everybody_in)
    opening.use_session_opener(_lets_everybody_in_for)
    made = Runtime()
    yield made
    for agent_id in list(made.models):
        unregister_agui_agent(agent_id)
        agents._agentspecs.pop(agent_id, None)
        keep_agent_recorder(agent_id, None)
        forget_sessions(agent_id)
    sessions.forget_sessions()
    principal.use_asker(None)
    opening.use_opener(None)
    opening.use_session_opener(None)


async def _lets_everybody_in_for(
    deployment: str, bearer: str, session: str, reading: bool
) -> Tuple[int, str]:
    """Whoever joins a session they did not open is let in for it."""
    return 200, ""


async def _lets_everybody_in(deployment: str, bearer: str) -> Tuple[int, str]:
    return 200, ""


@pytest.fixture()
def local(runtime: Runtime) -> Iterator[TestClient]:
    from agent_runtimes.app import create_app

    with TestClient(create_app(), client=("127.0.0.1", 50000)) as client:
        yield client


@pytest.fixture()
def remote(runtime: Runtime) -> Iterator[TestClient]:
    from agent_runtimes.app import create_app

    with TestClient(create_app(), client=("10.0.0.4", 50000)) as client:
        yield client


def as_(person: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {person}"}


def principal_token_of(owner: str) -> str:
    """A deployment's principal's token as its owner's account: unsigned here."""
    return jwt.encode(
        {"sub": "principal-7", "agent_uid": "principal-7", "account_uid": owner},
        "signed-by-iam-and-verified-by-the-services",
        algorithm="HS256",
    )


def test_a_preview_session_starts_answers_and_is_recorded_as_the_person(
    runtime: Runtime, remote: TestClient
) -> None:
    model = runtime.make(
        "notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3}
    )
    started = events_of(
        remote.post(
            S(),
            headers=as_("ada"),
            json={
                "agentspec_uid": "app-1",
                "version": 3,
                "opener": "Hello",
                "session_uid": uid("session-0001"),
            },
        )
    )
    assert types_of(started) == [
        "CUSTOM:agent.session",
        "RUN_STARTED",
        "TEXT_MESSAGE_START",
        "TEXT_MESSAGE_END",
        "RUN_FINISHED",
    ]
    said = started[0]["value"]
    assert (said["uid"], said["preview"], said["acts_as"]) == (
        uid("session-0001"),
        True,
        {"kind": "person", "uid": "ada"},
    )
    assert answer_of(started) == "Heard 1: Hello\n\nTone: Plain"
    again = events_of(
        remote.post(
            f"{S()}/{uid('session-0001')}/messages",
            headers=as_("ada"),
            json={"text": "And then?"},
        )
    )
    # The conversation so far goes with the turn; the settings, in words,
    # with the first message after they were set, and not again.
    assert answer_of(again) == "Heard 2: And then?"
    session = remote.get(f"{S()}/{uid('session-0001')}", headers=as_("ada")).json()
    assert (session["state"], session["turns"], session["agentspec"]["id"]) == (
        "open",
        2,
        "notes-assistant",
    )
    # Its record, under its uid: started, then each turn asked and answered.
    assert runtime.entries("session")[0]["session_uid"] == uid("session-0001")
    assert [e["payload"]["asked"] for e in runtime.entries("turn")] == [
        "Hello\n\nTone: Plain",
        "And then?",
    ]
    # Who opened it goes with its record: what they export and delete it by.
    assert {body["opened_by"] for body in runtime.records} == {"ada"}
    # Nobody else drives it, nor learns it exists.
    assert (
        remote.get(f"{S()}/{uid('session-0001')}", headers=as_("bob")).status_code
        == 404
    )
    assert remote.get(f"{S()}/{uid('session-0001')}").status_code == 401
    assert [
        s["uid"] for s in remote.get(S(), headers=as_("bob")).json()["sessions"]
    ] == []
    assert model.prompts == ["Hello\n\nTone: Plain", "And then?"]


def test_a_deployments_session_acts_as_its_principal_and_a_preview_is_not_it(
    runtime: Runtime, remote: TestClient
) -> None:
    asked: List[str] = []

    async def ask(deployment: str, bearer: str) -> Dict[str, Any]:
        asked.append(bearer)
        return {
            "access_token": "p-token",
            "expires_in": 3600,
            "principal_uid": "principal-7",
        }

    principal.use_asker(ask)
    principal.forget_principal_token("dep-1")
    runtime.make(
        "notes-assistant",
        ASSISTANT,
        {"agentspec_uid": "app-1", "deployment_uid": "dep-1", "version": 2},
    )
    other = remote.post(
        S(),
        headers=as_("ada"),
        json={"deployment_uid": "dep-2"},
    )
    assert (
        other.json()["detail"]
        == "The agent notes-assistant runs Notes Assistant as deployment dep-1, not dep-2."
    )
    started = events_of(
        remote.post(
            S(),
            headers=as_("ada"),
            json={"deployment_uid": "dep-1"},
        )
    )
    said = started[0]["value"]
    assert said["acts_as"] == {
        "kind": "principal",
        "uid": "principal-7",
        "deployment_uid": "dep-1",
    }
    assert said["preview"] is False
    assert asked == ["ada"]
    # Run as its principal, it still says the person who opened it.
    assert {
        body["opened_by"]
        for body in runtime.records
        if body["session_uid"] == said["uid"]
    } == {"ada"}
    # Naming no deployment, the session is of the one the agent serves: who
    # may open one is not asked to learn its uid, said to its owner alone.
    unnamed = events_of(remote.post(S(), headers=as_("ada"), json={}))[0]["value"]
    assert unnamed["acts_as"]["deployment_uid"] == "dep-1"
    assert unnamed["preview"] is False
    principal.forget_principal_token("dep-1")


def test_a_deployments_session_is_held_only_by_whom_its_level_lets_in(
    runtime: Runtime, remote: TestClient
) -> None:
    """The runtime asks ai-agents, with each caller's token, whether they
    may open the deployment — the principal's token it holds is no reason to
    let anybody else in — and refuses in ai-agents' sentence."""
    asked: List[Tuple[str, str]] = []

    async def opens(deployment: str, bearer: str) -> Tuple[int, str]:
        asked.append((deployment, bearer))
        if bearer == "bob":
            return 200, ""
        return (
            403,
            "Only the people its owner invited may open it, and you are not one of them.",
        )

    async def token(deployment: str, bearer: str) -> Dict[str, Any]:
        return {"access_token": "p-token", "expires_in": 3600, "principal_uid": "p-7"}

    opening.use_opener(opens)
    principal.use_asker(token)
    principal.forget_principal_token("dep-1")
    runtime.make(
        "notes-assistant",
        ASSISTANT,
        {"agentspec_uid": "app-1", "deployment_uid": "dep-1", "version": 2},
    )
    start = {
        "deployment_uid": "dep-1",
        "session_uid": uid("session-bob1"),
    }
    started = events_of(remote.post(S(), headers=as_("bob"), json=start))
    assert started[0]["value"]["acts_as"]["uid"] == "p-7"
    # The principal's token is held now: carol is refused all the same.
    refused = remote.post(
        S(),
        headers=as_("carol"),
        json={**start, "session_uid": uid("session-carol")},
    )
    assert refused.status_code == 403
    assert refused.json()["detail"].startswith("Only the people its owner invited")
    run = {
        "threadId": uid("thread-carol"),
        "runId": "run-1",
        "state": None,
        "messages": [{"id": "m1", "role": "user", "content": "Hi"}],
        "tools": [],
        "context": [],
    }
    assert (
        remote.post(
            "/api/v1/agents/agents/notes-assistant/ag-ui/",
            headers=as_("carol"),
            json=run,
        ).status_code
        == 403
    )
    # Asked once per caller and deployment, then remembered.
    events_of(
        remote.post(
            f"{S()}/{uid('session-bob1')}/messages",
            headers=as_("bob"),
            json={"text": "Again"},
        )
    )
    assert asked.count(("dep-1", "bob")) == 1
    principal.forget_principal_token("dep-1")


def test_a_deployment_spent_for_today_still_lets_its_sessions_be_read(
    runtime: Runtime, remote: TestClient
) -> None:
    """A deployment that has spent its limit for today refuses a new turn,
    in ai-agents' sentence; reading a session of the person's is asked
    apart (``opens?reading=true``) and never refused for what it spent."""
    asked: List[Tuple[str, str, str]] = []
    spent = "The deployment has spent its limit for today."

    async def opens(deployment: str, bearer: str) -> Tuple[int, str]:
        asked.append(("hold", deployment, bearer))
        return 200, ""

    async def reads(deployment: str, bearer: str) -> Tuple[int, str]:
        asked.append(("read", deployment, bearer))
        return 200, ""

    async def token(deployment: str, bearer: str) -> Dict[str, Any]:
        return {"access_token": "p-token", "expires_in": 3600, "principal_uid": "p-7"}

    opening.use_opener(opens, reads)
    principal.use_asker(token)
    principal.forget_principal_token("dep-1")
    runtime.make(
        "notes-assistant",
        ASSISTANT,
        {"agentspec_uid": "app-1", "deployment_uid": "dep-1", "version": 2},
    )
    at = f"{S()}/{uid('session-spent')}"
    events_of(
        remote.post(
            S(),
            headers=as_("bob"),
            json={
                "deployment_uid": "dep-1",
                "opener": "Hello",
                "session_uid": uid("session-spent"),
            },
        )
    )

    async def spent_out(deployment: str, bearer: str) -> Tuple[int, str]:
        asked.append(("hold", deployment, bearer))
        return 403, spent

    opening.use_opener(spent_out, reads)
    refused = remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "More"})
    assert (refused.status_code, refused.json()["detail"]) == (403, spent)
    read = remote.get(f"{at}/messages", headers=as_("bob"))
    assert read.status_code == 200, read.text
    assert [m["content"] for m in read.json()["messages"] if m["role"] == "user"][
        0
    ].startswith("Hello")
    assert ("read", "dep-1", "bob") in asked
    opening.use_opener(None)
    principal.forget_principal_token("dep-1")


def test_nobody_signed_out_holds_a_session_of_a_deployment(
    runtime: Runtime, remote: TestClient
) -> None:
    """Whatever the level, a caller with no token holds no session on a
    person's runtime, and ai-agents is not asked: a visitor without an
    account talks to it on the runtime its owner keeps running, with a visitor's token."""
    asked: List[str] = []

    async def opens(deployment: str, bearer: str) -> Tuple[int, str]:
        asked.append(bearer)
        return 200, ""

    opening.use_opener(opens)
    public = {
        **ASSISTANT,
        "deployment": {"hosted": {"visibility": "public", "slug": "notes"}},
    }
    runtime.make(
        "notes-assistant",
        public,
        {"agentspec_uid": "app-1", "deployment_uid": "dep-1", "version": 2},
    )
    refused = remote.post(
        S(),
        json={"deployment_uid": "dep-1"},
    )
    assert refused.status_code == 401
    assert refused.json()["detail"] == "Who is calling is not said: send a token."
    assert asked == []


def test_the_chat_speaks_to_an_application_over_ag_ui_each_thread_a_session(
    runtime: Runtime, local: TestClient
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    run = {
        "threadId": uid("thread-0001"),
        "runId": "run-1",
        "state": None,
        "messages": [{"id": "m1", "role": "user", "content": "Hi there"}],
        "tools": [],
        "context": [],
        "forwardedProps": {"agent": {"settings": {"tone": "Warm"}}},
    }
    events = events_of(
        local.post("/api/v1/agents/agents/notes-assistant/ag-ui/", json=run)
    )
    assert types_of(events)[0] == "RUN_STARTED"
    assert answer_of(events) == "Heard 1: Hi there"
    session = local.get(f"{S()}/{uid('thread-0001')}").json()
    assert (session["settings"], session["opened_by"]["kind"]) == (
        {"tone": "Warm"},
        "local",
    )
    # The machine itself is nobody whose conversations these are.
    assert {body["opened_by"] for body in runtime.records} == {""}
    wrong = local.post(
        "/api/v1/agents/agents/notes-assistant/ag-ui/",
        json={**run, "forwardedProps": {"agent": {"settings": {"tone": "Loud"}}}},
    )
    assert wrong.status_code == 422
    # Checked against the settings' form, the sentence a Form's check says.
    assert wrong.json()["detail"] == (
        "“Its settings” was sent what its fields refuse: "
        "tone: 'Loud' is not one of ['Plain', 'Warm']."
    )


def test_a_file_of_any_kind_is_put_in_the_sandbox_of_an_application_with_a_shell(
    runtime: Runtime, local: TestClient, tmp_path: Path
) -> None:
    model = runtime.make("file-analyst", ANALYST, {"agentspec_uid": "app-2"})
    pdf = b"%PDF-1.7\x00\x01\x02 binary"
    events = events_of(
        local.post(
            "/api/v1/agents/agents/file-analyst/ag-ui/",
            json={
                "threadId": uid("thread-0002"),
                "runId": "run-1",
                "messages": [
                    {"id": "m1", "role": "user", "content": "Run on report.pdf."}
                ],
                "tools": [],
                "context": [],
                "forwardedProps": {
                    "agent": {
                        "files": uploaded(
                            local,
                            "file-analyst",
                            uid("thread-0002"),
                            [
                                {
                                    "name": "../report.pdf",
                                    "type": "application/pdf",
                                    "data_url": data_url(pdf, "application/pdf"),
                                }
                            ],
                        ),
                    }
                },
            },
        )
    )
    assert "RUN_ERROR" not in types_of(events)
    placed = tmp_path / "files" / uid("thread-0002") / "report.pdf"
    assert placed.read_bytes() == pdf
    assert model.prompts[-1] == (
        f"Run on report.pdf.\n\nThe file report.pdf (application/pdf, {len(pdf)} bytes) is in your "
        f"sandbox at files/{uid('thread-0002')}/report.pdf: read it in code."
    )
    session = local.get(f"{S('file-analyst')}/{uid('thread-0002')}").json()
    assert session["files"] == [
        {
            "name": "report.pdf",
            "type": "application/pdf",
            "size": len(pdf),
            "path": f"files/{uid('thread-0002')}/report.pdf",
            # Its digest, as the record keeps a file: never its bytes.
            "digest": "sha256:" + hashlib.sha256(pdf).hexdigest(),
        }
    ]


def _page_run(
    thread: str, run: str, text: str, files: List[Dict[str, Any]], **agent_props: Any
) -> Dict[str, Any]:
    """An AG-UI run as a page's block sends it: its message, its files."""
    return {
        "threadId": thread,
        "runId": run,
        "messages": [{"id": f"m-{run}", "role": "user", "content": text}],
        "tools": [],
        "context": [],
        "forwardedProps": {"agent": {"files": files, **agent_props}},
    }


def test_without_a_shell_a_text_file_goes_in_the_message_and_anything_else_is_refused(
    runtime: Runtime, local: TestClient
) -> None:
    model = runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    url = "/api/v1/agents/agents/notes-assistant/ag-ui/"
    csv = b"a,b\n1,2\n"
    events = events_of(
        local.post(
            url,
            json=_page_run(
                uid("session-0003"),
                "run-1",
                "Summarise it.",
                uploaded(
                    local,
                    "notes-assistant",
                    uid("session-0003"),
                    [
                        {
                            "name": "t.csv",
                            "type": "text/csv",
                            "data_url": data_url(csv, "text/csv"),
                        }
                    ],
                ),
            ),
        )
    )
    assert "RUN_ERROR" not in types_of(events)
    assert model.prompts[-1].endswith("The file t.csv (text/csv):\n```\na,b\n1,2\n```")
    # A block's action is never a run's: nothing it gave
    # is said to the model.
    chose = local.post(
        url,
        json=_page_run(
            uid("session-0003"),
            "run-2",
            "Chosen.",
            [],
            action={"name": "select", "payload": {"row": {"region": "north"}}},
        ),
    )
    assert chose.status_code == 422
    assert chose.json()["detail"].startswith("A run carries no action")
    assert all("north" not in prompt for prompt in model.prompts)
    refused = events_of(
        local.post(
            url,
            json=_page_run(
                uid("session-0003"),
                "run-3",
                "And this?",
                uploaded(
                    local,
                    "notes-assistant",
                    uid("session-0003"),
                    [
                        {
                            "name": "x.zip",
                            "type": "application/zip",
                            "data_url": data_url(b"PK\x00", "application/zip"),
                        }
                    ],
                ),
            ),
        )
    )
    [error] = [e for e in refused if e["type"] == "RUN_ERROR"]
    assert error["message"].startswith(
        "x.zip is not a text file, and the agent has no computer"
    )
    # A file's bytes never ride in the run: uploaded first,
    # named by their ref — and a ref is read back for its uploader only.
    assert local.post(
        url,
        json=_page_run(
            uid("session-0003"),
            "run-4",
            "This.",
            [{"name": "x", "data_url": data_url(b"x", "text/plain")}],
        ),
    ).json()["detail"] == (
        "File 1 carries its bytes: a file is uploaded first "
        "(POST /api/v1/agents/agents/{agent}/files), and a run names its ref."
    )
    [elsewhere] = uploaded(
        local,
        "notes-assistant",
        uid("session-0099"),
        [
            {
                "name": "y.txt",
                "type": "text/plain",
                "data_url": data_url(b"y", "text/plain"),
            }
        ],
    )
    unknown = local.post(
        url, json=_page_run(uid("session-0003"), "run-5", "This.", [elsewhere])
    )
    assert unknown.status_code == 404
    assert unknown.json()["detail"].startswith("No file")


def test_settings_change_stop_and_resume(runtime: Runtime, local: TestClient) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    events_of(
        local.post(
            S(),
            json={
                "session_uid": uid("session-0004"),
                "opener": "One",
            },
        )
    )
    assert (
        local.put(
            f"{S()}/{uid('session-0004')}/settings",
            json={"values": {"tone": "Loud"}},
        ).status_code
        == 422
    )
    assert (
        local.put(
            f"{S()}/{uid('session-0004')}/settings", json={"values": {"nope": 1}}
        ).json()["detail"]
        == "There is no field nope."
    )
    events_of(
        local.put(
            f"{S()}/{uid('session-0004')}/settings",
            json={"values": {"tone": "Warm"}},
        )
    )
    assert local.get(f"{S()}/{uid('session-0004')}").json()["settings"] == {
        "tone": "Warm"
    }
    stopped = local.post(f"{S()}/{uid('session-0004')}/stop").json()
    assert (stopped["state"], stopped["turn"]) == ("paused", "idle")
    refused = local.post(f"{S()}/{uid('session-0004')}/messages", json={"text": "Two"})
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        f"Session {uid('session-0004')} is paused: resume it before going on.",
    )
    resumed = events_of(local.post(f"{S()}/{uid('session-0004')}/resume", json={}))
    [snapshot] = [e for e in resumed if e["type"] == "MESSAGES_SNAPSHOT"]
    assert [m["content"] for m in snapshot["messages"]] == [
        "One\n\nTone: Plain",
        "Heard 1: One\n\nTone: Plain",
    ]
    assert local.get(f"{S()}/{uid('session-0004')}").json()["state"] == "open"
    assert answer_of(
        events_of(
            local.post(f"{S()}/{uid('session-0004')}/messages", json={"text": "Two"})
        )
    ).startswith("Heard 2: Two")


def test_end_and_logout(runtime: Runtime, remote: TestClient) -> None:
    """Ended, a session is no longer held, its record stays; signing out ends
    the caller's sessions, nobody else's."""
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    for person, sid in (
        ("ada", uid("session-0011")),
        ("ada", uid("session-0012")),
        ("bob", uid("session-0013")),
    ):
        events_of(
            remote.post(
                S(),
                headers=as_(person),
                json={"session_uid": sid, "opener": "One"},
            )
        )
    # Only who opened it ends it; ended, it is deleted, its conversation
    # answered to whoever ended it.
    assert (
        remote.delete(f"{S()}/{uid('session-0011')}", headers=as_("bob")).status_code
        == 404
    )
    ended = remote.delete(f"{S()}/{uid('session-0011')}", headers=as_("ada")).json()
    assert ended["session_uid"] == uid("session-0011")
    assert (
        ended["address"] == f"{agent_uid_of('notes-assistant')}:{uid('session-0011')}"
    )
    assert [m["kind"] for m in ended["messages"]] == ["request", "response"]
    assert (
        remote.get(f"{S()}/{uid('session-0011')}", headers=as_("ada")).status_code
        == 404
    )
    out = remote.post(f"{S()}/logout", headers=as_("ada")).json()
    assert out == {"ended": [uid("session-0012")]}
    held = remote.get(S(), headers=as_("bob")).json()["sessions"]
    assert [s["uid"] for s in held] == [uid("session-0013")]
    assert sessions.session_of(uid("session-0012")) is None
    # Nothing of an ended session stays: not its record either.
    assert not {r["session_uid"] for r in runtime.records} & {
        uid("session-0011"),
        uid("session-0012"),
    }


async def test_the_codes_messages_change_and_its_end_runs_on_the_session() -> None:
    """A message changed is written again under its id, its author said (a
    ``reactor.ui`` meta op), one removed said removed (a remove op); the
    code's end and logout run."""
    from agent_runtimes.agents import Agent, AgentspecHost, Session
    from agent_runtimes.agents.callers import Caller

    application = Agent(id="notes-assistant", extends="assistant")
    said: List[str] = []

    @application.end
    def closed(session: Session) -> None:
        said.append(f"end {session.uid}")

    @application.logout
    def out(session: Session) -> None:
        said.append(f"logout {session.uid}")

    app = application.spec

    new_sessions("notes-assistant", app.id, store=MemoryConversationStore())

    async def live_session(uid: str) -> sessions.LiveSession:
        live = await sessions.new_session(
            agent_id="notes-assistant",
            app=app,
            instance={},
            opened_by=Caller(kind="person", uid="ada"),
            acts_as={"kind": "person", "uid": "ada"},
            uid=uid,
        )
        live.host = AgentspecHost(application, live, recorder=live.recorder)
        return live

    live = await live_session(uid("session-0014"))
    live.session = await live.host.open(uid=live.uid)
    queue = live._open_stream()
    first = await live.session.send("Searching…")
    await live.session.send("Found 3.", author="Searcher")
    await first.update("Searched: 3 results.")
    await first.remove()
    events: List[Dict[str, Any]] = []
    while not queue.empty():
        chunk = queue.get_nowait()
        assert chunk is not None
        events.extend(
            json.loads(line[len("data:") :])
            for line in chunk.splitlines()
            if line.startswith("data:")
        )
    assert [
        (
            e["type"],
            e.get("messageId") or e.get("value", {}).get("id"),
            e.get("delta") or e.get("value"),
        )
        for e in events
        if e["type"] != "TEXT_MESSAGE_END"
    ] == [
        ("TEXT_MESSAGE_START", first.id, None),
        ("TEXT_MESSAGE_CONTENT", first.id, "Searching…"),
        ("TEXT_MESSAGE_START", events[4]["messageId"], None),
        ("TEXT_MESSAGE_CONTENT", events[4]["messageId"], "Found 3."),
        ("TEXT_MESSAGE_START", first.id, None),
        ("TEXT_MESSAGE_CONTENT", first.id, "Searched: 3 results."),
    ]
    # The author and the removal are ops on the session's ui socket (RU-W).
    assert [
        frame.model_dump(mode="json")
        for frame in sessions.UI_HUB.ops(uid("session-0014"))
    ] == [
        {
            "t": "op",
            "seq": 1,
            "op": {
                "v": 1,
                "op": "meta",
                "scope": uid("session-0014"),
                "id": events[4]["messageId"],
                "body": {"author": "Searcher"},
            },
        },
        {
            "t": "op",
            "seq": 2,
            "op": {
                "v": 1,
                "op": "remove",
                "scope": uid("session-0014"),
                "id": first.id,
                "body": None,
            },
        },
    ]
    assert [
        (sessions._words_of(m), (m.metadata or {}).get("name")) for m in live.messages
    ] == [("Found 3.", "Searcher")]
    await live.end()
    assert said == [f"end {uid('session-0014')}"]
    assert sessions.session_of(uid("session-0014")) is None

    other = await live_session(uid("session-0015"))
    other.session = await other.host.open(uid=other.uid)
    await other.logout()
    assert said[1:] == [f"logout {uid('session-0015')}", f"end {uid('session-0015')}"]
    # Ended, it is gone: not held, not kept.
    assert sessions.session_of(uid("session-0015")) is None
    assert await other.sessions.find(uid("session-0015")) is None


async def test_what_an_answer_shows_is_a_surface_under_its_message() -> None:
    """An answer's components arrive as a display under the message, and come
    back with a resume."""
    from agent_runtimes.agents import Agent, AgentspecHost
    from agent_runtimes.agents.callers import Caller

    application = Agent(id="notes-assistant", extends="assistant")
    app = application.spec
    # What it shows is on the record with the answer, under `outputs`.
    recorded = app.model_copy(
        update={"record": app.record.model_copy(update={"include": ["outputs"]})}
    )
    new_sessions("notes-assistant", app.id, store=MemoryConversationStore())
    keep_agent_recorder("notes-assistant", AgentRecorder(app=recorded))
    live = await sessions.new_session(
        agent_id="notes-assistant",
        app=app,
        instance={},
        opened_by=Caller(kind="person", uid="ada"),
        acts_as={"kind": "person", "uid": "ada"},
        uid=uid("session-0016"),
    )
    live.host = AgentspecHost(application, live, recorder=live.recorder)
    live.session = await live.host.open(uid=live.uid)
    queue = live._open_stream()
    session = live.session
    sent = await session.send(
        "Two runs.",
        show=[session.ui.table("runs", columns=["model"], rows={"path": "/runs"})],
        data={"runs": [{"model": "a"}, {"model": "b"}]},
    )
    await session.send("Nothing to show.")
    events: List[Dict[str, Any]] = []
    while not queue.empty():
        chunk = queue.get_nowait()
        assert chunk is not None
        events.extend(
            json.loads(line[len("data:") :])
            for line in chunk.splitlines()
            if line.startswith("data:")
        )
    kinds = [e["type"] for e in events]
    # What it shows is a display under the message, not a tool call,
    # on the session's ui socket, not the run (RU-W).
    assert (
        kinds == ["TEXT_MESSAGE_START", "TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_END"] * 2
    )
    (frame,) = sessions.UI_HUB.ops(live.uid)
    assert (frame.seq, frame.op.op, frame.op.scope) == (1, "show", live.uid)
    display = frame.op.body.model_dump(mode="json")
    assert display["type"] == "application/vnd.datalayer.agent.answer+json"
    assert display["id"] == frame.op.id == f"{sent.id}-shows"
    assert display["data"]["message_id"] == sent.id
    assert display["text"] == "Notes assistant showed Table runs"
    assert display["actions"] == []
    surface = display["data"]["surface"]
    assert surface["surfaceId"] == display["id"]
    components = surface["messages"][1]["updateComponents"]["components"]
    assert [c["id"] for c in components] == ["root", "runs"]
    assert surface["messages"][2]["updateDataModel"]["value"] == {
        "runs": [{"model": "a"}, {"model": "b"}]
    }

    # A snapshot is the conversation's text; what it showed, the socket's.
    snapshot = [
        m.model_dump(by_alias=True, exclude_none=True)
        for m in sessions._snapshot(live.messages)
    ]
    assert [m["role"] for m in snapshot] == ["assistant", "assistant"]
    assert "toolCalls" not in snapshot[0]
    assert (live.messages[0].metadata or {})["shows"] == display

    # The record keeps what was shown, by kind, id and words; not the data.
    shown = await session.send(
        "Your export.",
        show=[
            session.ui.download(
                "totals",
                name="totals.csv",
                url="data:text/csv;base64,bW9udGgsdG90YWwKSmFuLDEyMDAK",
                media_type="text/csv",
            )
        ],
    )
    await live.recorder.flush(live.uid)
    outputs = [e for e in live.recorder.entries_of(live.uid) if e["kind"] == "output"]
    assert [e["payload"]["message"] for e in outputs] == [sent.id, shown.id]
    assert outputs[0]["payload"]["shows"] == [
        {"id": "runs", "component": "Table", "said": ""}
    ]
    assert outputs[0]["payload"]["data"] == ["runs"]
    assert outputs[1]["summary"] == "Notes assistant showed Download totals.csv"
    assert "base64" not in json.dumps(outputs)


async def test_a_step_is_said_whole_beside_ag_uis_step() -> None:
    """STEP_STARTED and STEP_FINISHED carry a name; the step's display the
    step."""
    from agent_runtimes.agents import Agent, AgentspecHost
    from agent_runtimes.agents.callers import Caller

    application = Agent(id="notes-assistant", extends="assistant")
    app = application.spec
    new_sessions("notes-assistant", app.id, store=MemoryConversationStore())
    live = await sessions.new_session(
        agent_id="notes-assistant",
        app=app,
        instance={},
        opened_by=Caller(kind="person", uid="ada"),
        acts_as={"kind": "person", "uid": "ada"},
        uid=uid("session-0017"),
    )
    live.host = AgentspecHost(application, live, recorder=live.recorder)
    live.session = await live.host.open(uid=live.uid)
    queue = live._open_stream()
    async with live.session.step("Researching", input="q") as outer:
        async with live.session.step(
            "Searching", kind="tool", input={"q": "x"}
        ) as inner:
            inner.output = object()
        outer.output = {"found": 2}
    events: List[Dict[str, Any]] = []
    while not queue.empty():
        chunk = queue.get_nowait()
        assert chunk is not None
        events.extend(
            json.loads(line[len("data:") :])
            for line in chunk.splitlines()
            if line.startswith("data:")
        )

    # On the run stream, AG-UI's steps by name; the steps whole are displays
    # on the session's ui socket (RU-W).
    assert [(e["type"], e["stepName"]) for e in events] == [
        ("STEP_STARTED", "Researching"),
        ("STEP_STARTED", "Searching"),
        ("STEP_FINISHED", "Searching"),
        ("STEP_FINISHED", "Researching"),
    ]
    ops = [frame.op for frame in sessions.UI_HUB.ops(uid("session-0017"))]
    assert [op.op for op in ops] == ["show"] * 4
    assert {op.scope for op in ops} == {uid("session-0017")}
    displays = [op.body.model_dump(mode="json") for op in ops]
    assert [d["data"]["name"] for d in displays] == [
        "Researching",
        "Searching",
        "Searching",
        "Researching",
    ]
    assert {d["type"] for d in displays} == {sessions.STEP_DISPLAY_TYPE}
    started, ended = displays[1]["data"], displays[2]["data"]
    assert started["parent_id"] == displays[0]["id"]
    assert (started["kind"], started["input"], started["ended_at"]) == (
        "tool",
        {"q": "x"},
        None,
    )
    assert displays[1]["text"] == "tool step Searching running"
    # What JSON does not carry is said in words.
    assert ended["output"].startswith("<object object at") and ended["ended_at"]
    assert displays[3]["data"]["output"] == {"found": 2}


async def _nothing() -> None:
    return None


def test_a_session_this_runtime_no_longer_holds_resumes_from_its_store(
    runtime: Runtime, local: TestClient, remote: TestClient
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    events_of(
        local.post(
            S(),
            json={
                "session_uid": uid("session-0005"),
                "opener": "Remember me",
            },
        )
    )
    # The runtime restarted: the session is only in its store (kept, as a
    # local agent's files are, or imported again by the Operator), and its
    # agent's agent is made again.
    from agent_runtimes.sessions import sessions_of

    held = sessions_of("notes-assistant")
    assert held is not None
    store = held.store
    sessions.forget_sessions()
    forget_sessions("notes-assistant")
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"}, store=store)
    # Somebody else's is not said to exist (the machine itself, `local`, sees every session).
    assert (
        remote.post(
            f"{S()}/{uid('session-0005')}/resume", headers=as_("bob"), json={}
        ).status_code
        == 404
    )
    resumed = events_of(
        local.post(
            f"{S()}/{uid('session-0005')}/resume",
            headers=as_("ada"),
            json={},
        )
    )
    assert resumed[0]["value"]["resumed"] is True
    [snapshot] = [e for e in resumed if e["type"] == "MESSAGES_SNAPSHOT"]
    assert [m["content"] for m in snapshot["messages"]] == [
        "Remember me\n\nTone: Plain",
        "Heard 1: Remember me\n\nTone: Plain",
    ]
    assert (
        runtime.entries("session")[-1]["summary"]
        == "A session of Notes Assistant resumed"
    )
    answer = answer_of(
        events_of(
            local.post(f"{S()}/{uid('session-0005')}/messages", json={"text": "Again"})
        )
    )
    assert answer.startswith("Heard 2: Again")


def test_resume_of_a_session_the_store_does_not_keep_is_not_found(
    runtime: Runtime, local: TestClient
) -> None:
    runtime.make(
        "quiet", {**ASSISTANT, "id": "quiet", "record": {"include": ["outputs"]}}, {}
    )
    refused = local.post(
        f"{S('quiet')}/{uid('session-0006')}/resume", headers=as_("ada"), json={}
    )
    assert (refused.status_code, refused.json()["detail"]) == (
        404,
        f"No session {agent_uid_of('quiet')}:{uid('session-0006')} is kept here.",
    )


REPORT = yaml.safe_load((CATALOGUE / "report-from-a-file.yaml").read_text())


def test_report_from_a_file_takes_its_file_from_the_page(
    runtime: Runtime, local: TestClient
) -> None:
    """The Python example asks for its file with `session.ask`: a file given on
    the page answers it — with its run, or after it asked. A page's block
    sends a message with its files, as its page does."""
    model = runtime.make("report-from-a-file", REPORT, {"agentspec_uid": "app-3"})
    csv = b"region,amount\nnorth,10\nsouth,20\n"
    file = {
        "name": "orders.csv",
        "type": "text/csv",
        "data_url": data_url(csv, "text/csv"),
    }
    started = events_of(
        local.post(
            S("report-from-a-file"),
            json={
                "session_uid": uid("session-0007"),
                "settings": {"report": "Full"},
            },
        )
    )
    assert started[0]["value"]["python"] is True
    url = "/api/v1/agents/agents/report-from-a-file/ag-ui/"
    events = events_of(
        local.post(
            url,
            json=_page_run(
                uid("session-0007"),
                "run-1",
                "Report: Full",
                uploaded(local, "report-from-a-file", uid("session-0007"), [file]),
            ),
        )
    )
    assert types_of(events) == [
        "RUN_STARTED",
        "STEP_STARTED",
        "STEP_FINISHED",
        "TEXT_MESSAGE_START",
        "TEXT_MESSAGE_END",
        "RUN_FINISHED",
    ]
    assert answer_of(events) == "Heard 1: Report: Full"
    # Its agent is the runtime's, with the file and the settings the code gave it.
    assert len(model.prompts) == 1

    # Run without a file: it asks, the stream ends on the question, and the
    # file given next answers it.
    asked = events_of(
        local.post(url, json=_page_run(uid("session-0007"), "run-2", "Again", []))
    )
    # The run ends on the question, its result saying what it asks; the
    # question is a display on the ui socket.
    assert asked[-1]["type"] == "RUN_FINISHED"
    assert asked[-1]["result"] == {
        "asking": {
            "kind": "file",
            "prompt": "Which file?",
            "accept": [".csv"],
            "max_bytes": 25 * 1024 * 1024,
        }
    }
    assert answer_of(asked) == "Which file? (a file: .csv)"
    (frame,) = [f for f in sessions.UI_HUB.ops(uid("session-0007")) if f.op.op == "ask"]
    shown = frame.op.body.model_dump(mode="json")
    assert shown["type"] == sessions.QUESTION_DISPLAY_TYPE
    assert (shown["data"]["kind"], shown["data"]["accept"]) == ("file", [".csv"])
    # A file answers it as any answer does: a press of reactor.answer, its
    # value the ref its upload answered.
    [offer] = shown["actions"]
    assert offer["name"] == "reactor.answer"
    waiting = local.get(f"{S('report-from-a-file')}/{uid('session-0007')}").json()
    assert (waiting["state"], waiting["turn"], waiting["asking"]["kind"]) == (
        "open",
        "waiting",
        "file",
    )
    assert local.post(
        f"{S('report-from-a-file')}/{uid('session-0007')}/messages", json={"text": "hm"}
    ).json()["detail"] == (
        "File Reporter is waiting for an answer: Which file? (a file: .csv)"
    )
    [ref] = uploaded(local, "report-from-a-file", uid("session-0007"), [file])
    # Attached to a run, it answers nothing: the question is pressed.
    attached = local.post(
        url, json=_page_run(uid("session-0007"), "run-3", "Sent.", [ref])
    )
    assert attached.status_code == 409
    live = sessions.session_of(uid("session-0007"))
    assert live is not None
    from reactor.ui import UiAction

    def answering(value: Any) -> str:
        return live.press_up(
            live.opened_by,
            UiAction(
                action="reactor.answer",
                display_id=shown["id"],
                token=offer["token"],
                payload={"value": value},
                idempotency_id=f"answer-{len(str(value))}",
            ),
        )["press"]

    # A ref of another conversation is not found; the question still waits.
    [other] = uploaded(local, "report-from-a-file", uid("session-0098"), [file])
    wrong = local.post(
        url,
        json=_page_run(uid("session-0007"), "run-3", "", [], press=answering(other)),
    )
    assert wrong.status_code == 404
    went_on = events_of(
        local.post(
            url,
            json=_page_run(uid("session-0007"), "run-3", "", [], press=answering(ref)),
        )
    )
    assert types_of(went_on)[0] == "RUN_STARTED"
    assert answer_of(went_on) == "Heard 2: Again"
    assert (
        local.get(f"{S('report-from-a-file')}/{uid('session-0007')}").json()["state"]
        == "open"
    )

    # A PDF is not what its page asks for: refused before its code runs, in
    # the sentence the page says.
    pdf = {
        "name": "a.pdf",
        "type": "application/pdf",
        "data_url": data_url(b"%PDF", "application/pdf"),
    }
    refused = local.post(
        url,
        json=_page_run(
            uid("session-0007"),
            "run-4",
            "Run.",
            uploaded(local, "report-from-a-file", uid("session-0007"), [pdf]),
        ),
    )
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "a.pdf is not a kind of file File Reporter's page asks for: it asks for .csv.",
    )


def test_report_from_a_file_over_ag_ui_as_its_page_runs_it(
    runtime: Runtime, local: TestClient
) -> None:
    runtime.make("report-from-a-file", REPORT, {"agentspec_uid": "app-3"})
    csv = b"a\n1\n"
    events = events_of(
        local.post(
            "/api/v1/agents/agents/report-from-a-file/ag-ui/",
            json={
                "threadId": uid("thread-0008"),
                "runId": "run-1",
                "messages": [
                    {"id": "m1", "role": "user", "content": "Report: Summary"}
                ],
                "tools": [],
                "context": [],
                "forwardedProps": {
                    "agent": {
                        "settings": {"report": "Summary", "question": ""},
                        "files": uploaded(
                            local,
                            "report-from-a-file",
                            uid("thread-0008"),
                            [
                                {
                                    "name": "a.csv",
                                    "type": "text/csv",
                                    "data_url": data_url(csv, "text/csv"),
                                }
                            ],
                        ),
                    }
                },
            },
        )
    )
    assert answer_of(events) == "Heard 1: Report: Summary"
    assert (events[0]["type"], events[0]["runId"]) == ("RUN_STARTED", "run-1")


DEPTH = {
    "id": "depth",
    "label": "Depth",
    "options": [
        {"id": "quick", "label": "Quick", "instructions": "Answer in two sentences."},
        {
            "id": "thorough",
            "label": "Thorough",
            "instructions": "Cite what you read.",
            "model": "alibaba:qwen-max",
        },
    ],
}


def test_the_title_bars_drop_downs_are_told_to_its_agent_for_that_run(
    runtime: Runtime, local: TestClient
) -> None:
    """``forwardedProps.agent.header`` — the option each drop-down of a header
    UI is on, told in its UI spec's words for the run; what the catalogue
    does not have is refused, and nothing of it is kept in the conversation."""
    from pydantic_ai.messages import ModelRequest

    model = runtime.make("notes-assistant", dict(ASSISTANT), {"agentspec_uid": "app-1"})
    told: List[str] = []
    heard = model.said

    def said(messages: List[ModelMessage]) -> str:
        told.append(
            next(
                m.instructions or ""
                for m in reversed(messages)
                if isinstance(m, ModelRequest)
            )
        )
        return heard(messages)

    model.said = said  # type: ignore[method-assign]
    run: Dict[str, Any] = {
        "threadId": uid("thread-header"),
        "runId": "run-1",
        "state": None,
        "messages": [{"id": "m1", "role": "user", "content": "Hi there"}],
        "tools": [],
        "context": [],
        "forwardedProps": {"agent": {"header": {"shop-header": {"budget": "100"}}}},
    }
    url = "/api/v1/agents/agents/notes-assistant/ag-ui/"
    assert answer_of(events_of(local.post(url, json=run))) == "Heard 1: Hi there"
    assert "chosen in the chat's header: Under $100." in told[-1]
    kept = sessions.session_of(uid("thread-header"))
    assert kept is not None
    assert all(
        not isinstance(part, SystemPromptPart)
        for m in kept.messages
        for part in m.parts
    )

    # The next run, on another option: only that one is told.
    again = {
        **run,
        "runId": "run-2",
        "messages": [
            *run["messages"],
            {"id": "m2", "role": "assistant", "content": "Heard 1: Hi there"},
            {"id": "m3", "role": "user", "content": "And now?"},
        ],
        "forwardedProps": {"agent": {"header": {"shop-header": {"budget": "none"}}}},
    }
    events_of(local.post(url, json=again))
    assert "chosen in the chat's header" not in told[-1]

    for wrong, sentence in (
        ({"shop-header": {"budget": "75"}}, "Budget has no option '75'."),
        (
            {"shop-header": {"basket": "3"}},
            "The header 'shop-header' has no drop-down 'basket'.",
        ),
        ({"nope": {}}, "There is no header UI named 'nope'."),
    ):
        refused = local.post(
            url, json={**run, "forwardedProps": {"agent": {"header": wrong}}}
        )
        assert refused.status_code == 422
        assert refused.json()["detail"] == sentence


def test_the_mode_a_run_says_is_told_to_its_agent_for_that_run(
    runtime: Runtime, local: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``forwardedProps.agent.modes`` — the options' instructions for the
    run, the model one names run on; a mode or an option it does not have refused."""
    from pydantic_ai.messages import ModelRequest

    spec = {
        **ASSISTANT,
        "interface": {**ASSISTANT["interface"], "modes": [DEPTH]},
    }
    model = runtime.make("notes-assistant", spec, {"agentspec_uid": "app-1"})
    told: List[str] = []
    heard = model.said

    def said(messages: List[ModelMessage]) -> str:
        told.append(
            next(
                m.instructions or ""
                for m in reversed(messages)
                if isinstance(m, ModelRequest)
            )
        )
        return heard(messages)

    model.said = said  # type: ignore[method-assign]
    run: Dict[str, Any] = {
        "threadId": uid("thread-modes"),
        "runId": "run-1",
        "state": None,
        "messages": [{"id": "m1", "role": "user", "content": "Hi there"}],
        "tools": [],
        "context": [],
        "forwardedProps": {"agent": {}},
    }
    url = "/api/v1/agents/agents/notes-assistant/ag-ui/"
    # Unsaid, a mode is on its first option.
    assert answer_of(events_of(local.post(url, json=run))) == "Heard 1: Hi there"
    assert "Answer in two sentences." in told[-1]
    moded = sessions.session_of(uid("thread-modes"))
    assert moded is not None
    assert moded.modes == {"depth": "quick"}
    # What is kept of the conversation is what the person said, not the modes.
    assert all(
        not isinstance(part, SystemPromptPart)
        for m in moded.messages
        for part in m.parts
    )

    for wrong, sentence in (
        ({"speed": "fast"}, "Notes Assistant has no mode 'speed'."),
        ({"depth": "deep"}, "The mode Depth has no option 'deep'."),
        ("thorough", "The modes sent are not options by mode id."),
    ):
        refused = local.post(
            url, json={**run, "forwardedProps": {"agent": {"modes": wrong}}}
        )
        assert refused.status_code == 422
        assert refused.json()["detail"] == sentence

    # The model an option names goes with the run, for that run.
    forwarded: List[Dict[str, Any]] = []

    async def forward(
        self: Any, body: Dict[str, Any], *, bearer: str, instructions: str = ""
    ) -> None:
        forwarded.append({**body, "told": instructions})

    monkeypatch.setattr(sessions.LiveSession, "forward", forward)
    local.post(
        url,
        json={
            **run,
            "runId": "run-2",
            "forwardedProps": {"agent": {"modes": {"depth": "thorough"}}},
        },
    )
    assert forwarded[-1]["model"] == "alibaba:qwen-max"
    assert forwarded[-1]["told"] == "Cite what you read."
    # Told by the runtime, not as a message: the agent takes no system
    # message from the request.
    assert [m["role"] for m in forwarded[-1]["messages"]] == ["user"]
    # Said once, the mode is kept for the runs that do not say it again.
    local.post(url, json={**run, "runId": "run-3"})
    assert forwarded[-1]["model"] == "alibaba:qwen-max"


PROFILES = [
    {"id": "support", "label": "Support", "instructions": "Answer briefly."},
    {
        "id": "sales",
        "label": "Sales",
        "instructions": "Talk about plans.",
        "model": "bedrock:us.anthropic.claude-sonnet-4-6",
    },
]


def test_a_conversation_keeps_the_profile_it_started_with(
    runtime: Runtime, local: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``forwardedProps.agent.profile`` — its instructions told before
    the modes', its model run unless a mode names one; kept to the end."""
    spec = {
        **ASSISTANT,
        "interface": {
            **ASSISTANT["interface"],
            "modes": [DEPTH],
            "profiles": PROFILES,
        },
    }
    runtime.make("notes-assistant", spec, {"agentspec_uid": "app-1"})
    forwarded: List[Dict[str, Any]] = []

    async def forward(
        self: Any, body: Dict[str, Any], *, bearer: str, instructions: str = ""
    ) -> None:
        forwarded.append({**body, "told": instructions})

    monkeypatch.setattr(sessions.LiveSession, "forward", forward)
    run = {
        "threadId": uid("thread-profiles"),
        "runId": "run-1",
        "state": None,
        "messages": [{"id": "m1", "role": "user", "content": "Hi there"}],
        "tools": [],
        "context": [],
        "forwardedProps": {"agent": {"profile": "sales"}},
    }
    url = "/api/v1/agents/agents/notes-assistant/ag-ui/"
    local.post(url, json=run)
    assert forwarded[-1]["told"] == "Talk about plans.\n\nAnswer in two sentences."
    assert forwarded[-1]["model"] == "bedrock:us.anthropic.claude-sonnet-4-6"
    live = sessions.session_of(uid("thread-profiles"))
    assert live is not None
    assert live.profile == "sales"
    assert live.describe()["profile"] == "sales"
    # A mode's model wins over the profile's.
    local.post(
        url,
        json={
            **run,
            "runId": "run-2",
            "forwardedProps": {
                "agent": {"profile": "sales", "modes": {"depth": "thorough"}}
            },
        },
    )
    assert forwarded[-1]["model"] == "alibaba:qwen-max"
    assert forwarded[-1]["told"] == "Talk about plans.\n\nCite what you read."
    # Kept to the end: another is refused, an unknown one too.
    changed = local.post(
        url, json={**run, "forwardedProps": {"agent": {"profile": "support"}}}
    )
    assert changed.status_code == 409
    assert changed.json()["detail"] == (
        "This conversation is with Sales: start another to talk to Support."
    )
    for wrong, sentence in (
        ("buyer", "Notes Assistant has no profile 'buyer'."),
        (3, "The profile sent is not a profile's id."),
    ):
        refused = local.post(
            url, json={**run, "forwardedProps": {"agent": {"profile": wrong}}}
        )
        assert refused.status_code == 422
        assert refused.json()["detail"] == sentence
    # Unsaid, a new conversation is with the first.
    local.post(url, json={**run, "threadId": uid("thread-first"), "forwardedProps": {}})
    assert forwarded[-1]["told"] == "Answer briefly.\n\nAnswer in two sentences."
    assert "model" not in forwarded[-1]
    # A session started with a profile it does not have is refused.
    refused = local.post(
        S(),
        json={"profile": "buyer"},
    )
    assert refused.status_code == 422


def test_its_code_is_told_the_settings_the_page_changed_and_the_profile(
    runtime: Runtime, local: TestClient
) -> None:
    """Settings changed in the page go with the next run; ``@app.settings``
    runs on what changed, before the message, and ``session.profile`` says the profile."""
    from agent_runtimes.agents import Agent

    app = Agent("notes-desk", extends="crawler:0.0.1", name="Notes Desk")
    app.setting(
        "tone",
        {
            "type": "string",
            "title": "Tone",
            "enum": ["Plain", "Warm"],
            "default": "Plain",
        },
        widget="radio",
    )
    app.profile("support", "Support")
    app.profile("sales", "Sales")
    told: List[Dict[str, Any]] = []

    @app.settings
    async def changed(session: Any, values: Dict[str, Any]) -> None:
        told.append(dict(values))

    @app.message
    async def reply(session: Any, text: str) -> None:
        await session.send(f"{session.profile}: {session.settings['tone']}: {text}")

    sessions.serve_code(app)
    runtime.make("notes-desk", app.document, {"agentspec_uid": "app-9"})
    run = {
        "threadId": uid("thread-settings"),
        "runId": "run-1",
        "state": None,
        "messages": [{"id": "m1", "role": "user", "content": "Hello"}],
        "tools": [],
        "context": [],
        "forwardedProps": {
            "agent": {"profile": "sales", "settings": {"tone": "Plain"}}
        },
    }
    url = "/api/v1/agents/agents/notes-desk/ag-ui/"
    assert answer_of(events_of(local.post(url, json=run))) == "sales: Plain: Hello"
    # Unchanged: its code is not told.
    assert told == []
    run["forwardedProps"] = {"agent": {"settings": {"tone": "Warm"}}}
    assert (
        answer_of(events_of(local.post(url, json={**run, "runId": "run-2"})))
        == "sales: Warm: Hello"
    )
    assert told == [{"tone": "Warm"}]


def _agents_listing(url: str, headers: Dict[str, str], timeout: Any) -> Any:
    """``GET /api/v1/runtime-agents`` as the player reads it: the test runtime's agents, each with its ULID."""
    from types import SimpleNamespace

    from agent_runtimes.sessions.agents import every_sessions

    listed = {
        "agents": [
            {"id": agent_id, "agent_uid": kept.agent_uid}
            for agent_id, kept in every_sessions().items()
        ]
    }
    return SimpleNamespace(status_code=200, content=b"{}", json=lambda: listed, text="")


class _Streamed:
    """A response of the in-process routes, as `requests` streams one."""

    def __init__(self, response: Any) -> None:
        self.status_code = response.status_code
        self.text = response.text
        self.encoding = None

    def __enter__(self) -> "_Streamed":
        return self

    def __exit__(self, *_: Any) -> None:
        return None

    def iter_lines(self, decode_unicode: bool = False) -> Iterator[str]:
        return iter(self.text.splitlines())


def test_a_test_that_is_a_conversation_is_played_on_the_session_api(
    runtime: Runtime, remote: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A test that is a conversation is played on one session of
    the agent, named by its caller, each turn sent once the one before
    was answered — a choice in its option's words, a message, an action by its
    name with its payload — as its page sends them; its code answers, and its
    record is kept under that session."""
    from agentspecs.agents import dump_agent
    from agentspecs.agents import get_agent as spec_of

    from agent_runtimes.client import agent_client

    sent: List[Tuple[str, Dict[str, Any]]] = []

    def post(
        url: str, *, json: Dict[str, Any], headers: Dict[str, str], **_: Any
    ) -> Any:
        path = url.removeprefix("http://runtime")
        sent.append((path, json))
        return _Streamed(remote.post(path, json=json, headers=headers))

    monkeypatch.setattr(agent_client.requests, "post", post)
    monkeypatch.setattr(agent_client.requests, "get", _agents_listing)
    spec = dump_agent(spec_of("customer-interview"))
    runtime.make(
        "customer-interview",
        spec,
        {"agentspec_uid": "app-ci", "version": 1, "purpose": "test"},
    )
    played = agent_client.run_cloud_app_conversation(
        ingress="http://runtime",
        token="ada",
        agent="customer-interview",
        session=uid("test-run-1-case-1"),
        turns=[
            {"choose": "Yes"},
            {"say": "Why people leave after the trial."},
            {"say": "The setup took a week."},
            {
                "press": "save",
                "payload": {"insight": "Setup", "quote": "It took a week."},
            },
            {"press": "finish"},
        ],
    )
    assert played["status"] == "completed", played
    assert [path for path, _ in sent] == [
        S("customer-interview"),
        *[f"{S('customer-interview')}/{uid('test-run-1-case-1')}/messages"] * 3,
        *[f"{S('customer-interview')}/{uid('test-run-1-case-1')}/press"] * 2,
    ]
    assert sent[0][1] == {"session_uid": uid("test-run-1-case-1"), "opener": ""}
    # Pressed as the session offered it: its token, typed.
    assert {key: sent[4][1][key] for key in ("action", "display_id", "payload")} == {
        "action": "save",
        "display_id": "agent",
        "payload": {"insight": "Setup", "quote": "It took a week."},
    }
    assert sent[4][1]["token"]
    said = played["output"]["text"].splitlines()
    assert "The person chooses: Yes" in said
    assert (
        'The person presses save with {"insight": "Setup", "quote": "It took a week."}'
        in said
    )
    assert any(line.startswith("It says: Heard") for line in said)
    assert [turn["status"] for turn in played["turns"]] == [
        "waiting",
        "waiting",
        "completed",
        "completed",
        "completed",
        "completed",
    ]
    assert {entry["session_uid"] for entry in runtime.entries("feedback")} == {
        uid("test-run-1-case-1")
    }
    [result] = [
        entry for entry in runtime.entries("output") if "goal" in entry["payload"]
    ]
    assert result["payload"]["goal"] == "Why people leave after the trial."
    assert result["payload"]["insights"] == [
        {"insight": "Setup", "quote": "It took a week."}
    ]


def test_a_conversation_declined_is_answered_and_a_wrong_turn_refused(
    runtime: Runtime, remote: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The decline answers the consent it asks, and what it says
    after is its code's; a turn that is not one thing is refused before
    anything is sent."""
    from agentspecs.agents import dump_agent
    from agentspecs.agents import get_agent as spec_of

    from agent_runtimes.client import agent_client

    def post(
        url: str, *, json: Dict[str, Any], headers: Dict[str, str], **_: Any
    ) -> Any:
        return _Streamed(
            remote.post(url.removeprefix("http://runtime"), json=json, headers=headers)
        )

    monkeypatch.setattr(agent_client.requests, "post", post)
    monkeypatch.setattr(agent_client.requests, "get", _agents_listing)
    runtime.make(
        "customer-interview",
        dump_agent(spec_of("customer-interview")),
        {"agentspec_uid": "app-ci", "version": 1, "purpose": "test"},
    )
    played = agent_client.run_cloud_app_conversation(
        ingress="http://runtime",
        token="ada",
        agent="customer-interview",
        session=uid("test-run-1-case-2"),
        turns=[{"choose": "No"}, {"say": "Ask me about the trial."}],
    )
    assert played["status"] == "completed", played
    said = played["output"]["text"]
    assert "May this interview be recorded" in said
    assert "It says: Understood: I ask nothing more. Thank you." in said
    assert said.endswith(
        "It says: This interview was not consented to; I ask nothing more."
    )
    with pytest.raises(ValueError, match="says, chooses or presses one thing"):
        agent_client.run_cloud_app_conversation(
            ingress="http://runtime",
            token="ada",
            agent="customer-interview",
            session=uid("test-run-1-case-3"),
            turns=[{"say": "Hi", "press": "save"}],
        )
