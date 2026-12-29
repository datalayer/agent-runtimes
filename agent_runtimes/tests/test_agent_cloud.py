# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent`` on Datalayer: what the cloud offers, attaching, refusals, and the
slash commands reading the cloud runtime.

The Datalayer API is a fake client; the cloud runtime is a small Starlette
agent behind the real relay, so every request a slash command makes
crosses the same relay, with the same token, as on Datalayer.
"""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from typing import Any, List, Optional, TypeVar

import httpx
import pytest

from agent_runtimes.agent import launch
from agent_runtimes.agent.launch import (
    CLOUD,
    LOCAL,
    CloudLaunch,
    CloudOffer,
    CloudRefused,
    Relay,
    agent_capable,
    check_credits,
    choose_environment,
    choose_where,
    ensure_agentspec,
    environment_choices,
    find_running,
    finish_cloud,
    offer_lines,
    read_offer,
)

_T = TypeVar("_T")


def _kept(store: list[Any], item: Any, result: _T) -> _T:
    """Keep ``item`` in ``store`` and answer ``result``, as a stub recording its calls."""
    store.append(item)
    return result


AGENTS = {"capabilities": [{"name": "agent", "enabled": True}]}
SANDBOX = {"capabilities": [{"name": "sandbox", "enabled": True}]}


@dataclass
class Env:
    name: str
    title: str = ""
    burning_rate: float = 0.0008  # credits a second: 0.048 a minute
    metadata: Any = None


@dataclass
class Running:
    runtime_name: str
    environment: str
    ingress: str = "https://run1.example/jupyter/server/pool/runtime-9"
    jupyter_token: str = "the-jupyter-token"
    expired_at: Any = None
    uid: str = ""
    name: str = ""
    #: What it runs, as the Operator says it.
    kind: str = ""
    #: The agent spec a deployment's runtime names.
    agentspec_uid: str = ""
    #: The agents on it and its sessions, as the Operator records them.
    agents: list = field(default_factory=list)
    sessions: int = 0


ENVIRONMENTS = [
    Env("ai-agents-env", "AI Agents Environment", 0.0008, AGENTS),
    Env(
        "kaggle-cpu",
        "Kaggle CPU",
        0.0,
        {**SANDBOX, "description": "<p>Kaggle notebook sessions</p>"},
    ),
    Env("eric/geospatial-analysis", "Geospatial analysis", 0.0008, {}),
]


@dataclass
class FakeDatalayer:
    """The Datalayer API, as `AgentClient` presents it."""

    credits: Optional[float] = 100.0
    running: List[Any] = field(default_factory=list)
    refuse: Optional[str] = None
    created: dict = field(default_factory=dict)
    stopped: List[str] = field(default_factory=list)
    paused: List[str] = field(default_factory=list)
    #: The Agents made before each launch (`POST /agents`), and those deleted.
    agents_made: List[dict] = field(default_factory=list)
    agents_deleted: List[str] = field(default_factory=list)

    def _get_api_key(self) -> str:
        return "the-token"

    def create_agent(self, **asked: Any) -> dict:
        self.agents_made.append(asked)
        return {"uid": "01AGENT", "name": asked["name"]}

    def delete_agent(self, uid: str) -> None:
        self.agents_deleted.append(uid)

    def list_environments(self) -> list:
        return list(ENVIRONMENTS)

    def list_runtimes(self) -> list:
        return list(self.running)

    def _get_usage_credits(self) -> dict:
        if self.credits is None:
            return {"success": False, "message": "down"}
        return {"success": True, "credits": {"credits": self.credits}}

    def create_runtime(self, **kwargs: Any) -> Any:
        if self.refuse:
            raise RuntimeError(self.refuse)
        self.created = kwargs
        return Running("runtime-1", kwargs["environment"])

    def stop_runtime(self, name: str) -> bool:
        self.stopped.append(name)
        return True

    def pause_runtime(self, name: str) -> bool:
        self.paused.append(name)
        return True


@pytest.fixture
def datalayer(monkeypatch: pytest.MonkeyPatch) -> FakeDatalayer:
    client = FakeDatalayer()
    monkeypatch.setattr(launch, "make_client", lambda: (client, "the-token"))
    monkeypatch.setattr(launch, "wait_until_ready", lambda url, timeout=180.0: True)
    monkeypatch.setattr(
        launch, "wait_until_set_up", lambda url, timeout=180.0, failed=None: True
    )
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: True)
    return client


# --- what Datalayer offers ------------------------------------------------------


def test_datalayer_is_not_offered_to_somebody_not_signed_in() -> None:
    def ask(*args: Any) -> str:
        raise AssertionError("nobody is asked")

    assert choose_where(can_ask=True, ask=ask, cloud_offered=False) == LOCAL
    # The flag still says so, and is refused later in a sentence.
    assert choose_where(cloud=True, cloud_offered=False) == CLOUD


def test_only_environments_that_hold_an_agent_are_offered(
    datalayer: FakeDatalayer,
) -> None:
    datalayer.running = [
        Running("kernel-1", "python-cpu-env"),
        Running("runtime-9", "ai-agents-env", expired_at=time.time() + 900),
    ]
    offer = read_offer(datalayer)
    assert [e.name for e in offer.agent_environments] == ["ai-agents-env"]
    assert [r.runtime_name for r in offer.agent_runtimes] == ["runtime-9"]
    assert agent_capable(ENVIRONMENTS[0]) and not agent_capable(ENVIRONMENTS[1])
    # A deployment's runtime serves its agent only: not one to go back to.
    kept = Running(
        "runtime-10",
        "ai-agents-env",
        expired_at=time.time() + 900,
        kind="agent",
        agentspec_uid="01AGENTSPEC",
    )
    datalayer.running.append(kept)
    assert [r.runtime_name for r in read_offer(datalayer).agent_runtimes] == [
        "runtime-9"
    ]

    lines = offer_lines(offer)
    assert lines[0] == "Credits: 100.00 left."
    # The hidden ones are said under the picker's list, not here.
    assert not any("hidden" in line for line in lines)
    # The environments are offered in the picker, not here.
    assert not any("ai-agents-env —" in line for line in lines)
    # The running agents are listed by the picker right below, not here.
    assert not any("runtime-9" in line for line in lines)
    assert not any(line.startswith("Running agents") for line in lines)
    # The cloud's models are listed once connected.
    assert lines[-1] == "Models: /models lists them once connected."

    datalayer.credits = None
    assert read_offer(datalayer).credits is None
    assert offer_lines(read_offer(datalayer))[0].startswith("Credits: not known")


def test_credits_are_checked_before_anything_is_reserved() -> None:
    env = ENVIRONMENTS[0]
    check_credits(None, env, 30)  # unknown: the platform decides
    check_credits(10.0, env, 30)  # 1.44 at most
    with pytest.raises(CloudRefused, match="No credits left"):
        check_credits(0.0, env, 30)
    with pytest.raises(CloudRefused, match="costs at most 1.44 credits"):
        check_credits(1.0, env, 30)


def test_the_cloud_environments_are_offered_with_what_they_cost() -> None:
    agents = (
        "ai-agents-env — AI Agents Environment, 0.048 credits a minute",
        "ai-agents-env",
        "",
    )
    # At first: those that can launch an agent, then a line to show the
    # disabled ones and a line to show the hidden ones.
    assert environment_choices(ENVIRONMENTS) == [
        agents,
        ("Show disabled environments (1)", launch.SHOW_DISABLED, ""),
        ("Show hidden environments (1)", launch.SHOW_HIDDEN, ""),
    ]
    # Shown: the disabled greyed with why; the hidden to be tried.
    disabled = environment_choices(ENVIRONMENTS, show_disabled=True)
    assert (
        "kaggle-cpu — Kaggle notebook sessions, not priced",
        "kaggle-cpu",
        launch.NO_AGENT,
    ) in disabled
    assert ("Show disabled environments (1)", launch.SHOW_DISABLED, "") not in disabled
    hidden = environment_choices(ENVIRONMENTS, show_hidden=True)
    assert "eric/geospatial-analysis" in [value for _, value, _ in hidden]
    assert launch.SHOW_HIDDEN not in [value for _, value, _ in hidden]


def test_the_picker_opens_what_its_lines_show() -> None:
    asked: list[list[str]] = []
    answers = iter([launch.SHOW_HIDDEN, "eric/geospatial-analysis"])

    def ask(question: str, choices: list, default: str) -> str:
        asked.append([value for _, value, _ in choices])
        return next(answers)

    picked = choose_environment(ENVIRONMENTS, can_ask=True, ask=ask)
    assert picked.name == "eric/geospatial-analysis"
    assert launch.SHOW_HIDDEN in asked[0] and "eric/geospatial-analysis" not in asked[0]
    assert "eric/geospatial-analysis" in asked[1]


def test_an_environment_that_cannot_hold_an_agent_is_refused() -> None:
    assert choose_environment(ENVIRONMENTS, can_ask=False).name == "ai-agents-env"
    with pytest.raises(CloudRefused, match="kaggle-cpu cannot launch an agent"):
        choose_environment(ENVIRONMENTS, environment="kaggle-cpu", can_ask=False)
    # A user environment says nothing of its capabilities: named, it is tried.
    named = choose_environment(
        ENVIRONMENTS, environment="eric/geospatial-analysis", can_ask=False
    )
    assert named.name == "eric/geospatial-analysis"
    with pytest.raises(CloudRefused, match="no environment named"):
        choose_environment(ENVIRONMENTS, environment="nope", can_ask=False)
    with pytest.raises(CloudRefused, match="No environment that can launch"):
        choose_environment(ENVIRONMENTS[1:], can_ask=False)


def test_a_runtime_is_found_by_name_or_refused_in_a_sentence() -> None:
    offer = CloudOffer(
        [],
        [
            Running("kernel-1", "python-cpu-env"),
            Running("runtime-9", "ai-agents-env", uid="01K9"),
        ],
    )
    assert find_running(offer, "runtime-9").runtime_name == "runtime-9"
    assert find_running(offer, "01K9").runtime_name == "runtime-9"
    with pytest.raises(CloudRefused, match="holds no agent"):
        find_running(offer, "kernel-1")
    with pytest.raises(CloudRefused, match=r"running: runtime-9\)"):
        find_running(offer, "runtime-0")


# --- launching and attaching ----------------------------------------------------


def test_attaching_launches_nothing_and_makes_the_agent_the_chosen_one(
    datalayer: FakeDatalayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    datalayer.running = [Running("runtime-9", "ai-agents-env")]
    asked: List[tuple] = []
    monkeypatch.setattr(
        launch,
        "ensure_agentspec",
        lambda url, spec, runtime_name, token, agent_setup=None: _kept(
            asked, (spec, token), True
        ),
    )
    back = launch.launch_cloud("crawler", runtime="runtime-9", can_ask=False)
    try:
        assert datalayer.created == {}
        assert back.attached and back.agent_spec_id == "crawler"
        assert asked == [("crawler", "the-token")]
        # Its agent's name leads, not the runtime's uid.
        assert back.agent_name == "Crawler"
        assert back.label == "Crawler on Datalayer (ai-agents-env)"
    finally:
        back.relay.stop()

    with pytest.raises(CloudRefused, match="No agent named runtime-0"):
        launch.launch_cloud("crawler", runtime="runtime-0", can_ask=False)


class _Urls:
    runtimes_url = "https://run1.example/"


class _Answer:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


def test_an_agent_created_on_a_sandbox_s_runtime_relabels_it_through_the_operator(
    datalayer: FakeDatalayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    posted: List[tuple] = []

    def post(url: str, json: dict, headers: dict, timeout: float) -> _Answer:
        posted.append((url, json, headers["Authorization"]))
        return _Answer(200)

    monkeypatch.setattr(httpx, "post", post)
    datalayer._urls = _Urls()
    sandbox = Running("runtime-9", "ai-agents-env", uid="01sbx", kind="sandbox")
    datalayer.running = [sandbox]
    monkeypatch.setattr(
        launch,
        "ensure_agentspec",
        lambda url, spec, runtime_name, token, agent_setup=None: True,
    )
    back = launch.launch_cloud("crawler", runtime="runtime-9", can_ask=False)
    try:
        assert posted == [
            (
                "https://run1.example/api/runtimes/v1/runtimes/01sbx/agent",
                {"agent_spec_id": "crawler"},
                "Bearer the-token",
            )
        ]
        assert sandbox.kind == "agent"
    finally:
        back.relay.stop()

    # An agent's runtime keeps its kind: the Operator is not asked.
    posted.clear()
    back = launch.launch_cloud("crawler", runtime="runtime-9", can_ask=False)
    try:
        assert posted == []
    finally:
        back.relay.stop()


def test_a_refused_relabel_is_said_and_the_relay_stopped(
    datalayer: FakeDatalayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, json, headers, timeout: _Answer(409, "an agent's runtime"),
    )
    datalayer._urls = _Urls()
    datalayer.running = [
        Running("runtime-9", "ai-agents-env", uid="01sbx", kind="sandbox")
    ]
    monkeypatch.setattr(
        launch,
        "ensure_agentspec",
        lambda url, spec, runtime_name, token, agent_setup=None: True,
    )
    with pytest.raises(
        CloudRefused, match=r"refused to note that 01sbx now runs crawler \(409\)"
    ):
        launch.launch_cloud("crawler", runtime="runtime-9", can_ask=False)


def test_a_new_runtime_asks_for_an_environment_and_runs_the_default_agentspec(
    datalayer: FakeDatalayer, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setattr(launch, "PREFERENCES", tmp_path / "agent.json")
    launch.set_default_agentspec("accountant")
    asked: List[str] = []

    def select(question: str, choices: list, default: str) -> str:
        asked.append(question)
        return default

    monkeypatch.setattr(launch, "_select", select)
    monkeypatch.setattr(launch, "_text", lambda q, default, validate: "10")
    notes: List[str] = []
    started = launch.launch_cloud(
        None, reconnect=False, can_ask=True, note=notes.append
    )
    try:
        # No agentspec asked for: the person's default runs, and is said.
        assert asked == [
            "Choose the environment to launch Accountant agent",
        ]
        # The Agent is made first, from the catalogue's spec, with its launch
        # choices; the runtime is launched for it by its uid.
        assert datalayer.created == {
            "environment": "ai-agents-env",
            "time_reservation": 10,
            "agent_spec_id": "accountant",
            "agent_uid": "01AGENT",
        }
        [made] = datalayer.agents_made
        assert made["made_by"] == "catalogue"
        assert made["spec"]["id"] == "accountant"
        assert made["max_credits"] == pytest.approx(0.0008 * 60 * 10)
        assert any("accountant, your default agentspec" in line for line in notes)
        assert started.agent_spec_id == "accountant"
        assert started.credits == pytest.approx(0.0008 * 60 * 10)
    finally:
        started.relay.stop()

    # -a names the agent, and nothing is said about a default.
    notes.clear()
    started = launch.launch_cloud(
        "crawler", minutes=5, can_ask=False, note=notes.append
    )
    try:
        assert datalayer.created["agent_spec_id"] == "crawler" and notes == []
    finally:
        started.relay.stop()


def test_an_application_s_launch_carries_its_appspec(datalayer: FakeDatalayer) -> None:
    app = {"schema": "agent/v1", "id": "web-investigator"}
    started = launch.launch_cloud(
        "assistant", reconnect=False, can_ask=False, minutes=5, agentspec=app
    )
    try:
        # Its connections' secrets given at launch.
        assert datalayer.created["agentspec"] == app
    finally:
        started.relay.stop()
    started = launch.launch_cloud("crawler", reconnect=False, can_ask=False, minutes=5)
    try:
        assert "agentspec" not in datalayer.created
    finally:
        started.relay.stop()


def test_an_application_is_never_offered_a_running_runtime(
    datalayer: FakeDatalayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One not launched for the agent was not given its secrets."""
    datalayer.running = [Running("runtime-9", "ai-agents-env")]
    offered: List[Any] = []
    monkeypatch.setattr(
        launch,
        "choose_start",
        lambda running, can_ask, **kwargs: _kept(offered, running, None),
    )
    app = {"schema": "agent/v1", "id": "web-investigator"}
    started = launch.launch_cloud("assistant", can_ask=False, minutes=5, agentspec=app)
    try:
        assert offered == [] and not started.attached
        assert datalayer.created["agentspec"] == app
    finally:
        started.relay.stop()
    # An agent alone is still offered the running one first.
    started = launch.launch_cloud("crawler", can_ask=False, minutes=5)
    try:
        assert len(offered) == 1
    finally:
        started.relay.stop()


def test_an_application_on_a_runtime_attached_to_is_told_to_launch_one() -> None:
    said = launch.attached_refusal("runtime-9", "Web research")
    assert said == (
        "runtime-9 was not launched for Web research: a runtime is given an "
        "agent's secrets when it is launched for it. Run it without "
        "--runtime to launch one for it."
    )


def test_refusals_launch_nothing(datalayer: FakeDatalayer) -> None:
    datalayer.credits = 0.0
    with pytest.raises(CloudRefused, match="No credits left"):
        launch.launch_cloud("crawler", can_ask=False)
    assert datalayer.created == {}

    datalayer.credits = 100.0
    datalayer.refuse = (
        "Runtime creation failed (environment='ai-agents-env'): pool empty"
    )
    with pytest.raises(
        CloudRefused, match="Datalayer refused the launch: .*pool empty"
    ):
        launch.launch_cloud("crawler", can_ask=False)


def test_an_agentspec_the_runtime_lacks_deletes_the_runtime_in_a_sentence(
    datalayer: FakeDatalayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(launch, "speak_ag_ui", lambda url, timeout=120.0: False)
    monkeypatch.setattr(launch, "library_has", lambda url, spec: False)
    with pytest.raises(CloudRefused, match="not available on runtime-1.*was deleted"):
        launch.launch_cloud("crawler", can_ask=False)
    assert datalayer.stopped == ["runtime-1"]


def test_an_agentspec_the_catalogue_lacks_makes_no_agent_and_launches_nothing(
    datalayer: FakeDatalayer,
) -> None:
    with pytest.raises(
        CloudRefused, match="No agentspec brand-new-spec in the catalogue"
    ):
        launch.launch_cloud("brand-new-spec", can_ask=False)
    assert datalayer.agents_made == [] and datalayer.created == {}


def test_an_agent_datalayer_refuses_to_make_launches_nothing(
    datalayer: FakeDatalayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.client.agent_client import AgentRefusedError

    def refuse(**asked: Any) -> dict:
        raise AgentRefusedError(409, "You hold 5 drafts, the most you may.")

    monkeypatch.setattr(datalayer, "create_agent", refuse)
    with pytest.raises(
        CloudRefused, match="did not make the agent Crawler: You hold 5 drafts"
    ):
        launch.launch_cloud("crawler", can_ask=False)
    assert datalayer.created == {}


def test_a_refused_launch_deletes_the_agent_made_for_it(
    datalayer: FakeDatalayer,
) -> None:
    datalayer.refuse = "pool empty"
    with pytest.raises(CloudRefused, match="pool empty Its agent 01AGENT was deleted"):
        launch.launch_cloud("crawler", can_ask=False)
    assert datalayer.agents_deleted == ["01AGENT"]


def test_an_application_s_agent_is_made_from_its_spec(datalayer: FakeDatalayer) -> None:
    document = {"id": "my-app", "name": "My app", "tags": ["x"], "description": "Mine."}
    started = launch.launch_cloud(
        "assistant", can_ask=False, agentspec=document, label="My app"
    )
    try:
        [made] = datalayer.agents_made
        assert (made["made_by"], made["name"], made["spec"]) == (
            "spec",
            "My app",
            document,
        )
        assert (made["tags"], made["description"]) == (["x"], "Mine.")
        assert datalayer.created["agent_uid"] == "01AGENT"
    finally:
        started.relay.stop()


def test_a_runtime_gone_back_to_is_left_running_without_somebody_to_ask() -> None:
    client = FakeDatalayer()
    relay = Relay(target="http://127.0.0.1:1", token="t")
    attached = CloudLaunch(
        "runtime-9",
        "ai-agents-env",
        10,
        "https://run1.example/jupyter/server/p/runtime-9",
        relay,
        client,
        "the-jupyter-token",
        attached=True,
    )
    said: List[str] = []
    finish_cloud(attached, can_ask=False, say=said.append)
    assert client.paused == [] and "agent runtimes pause RUNTIME-9" in said[-1]


# --- a cloud runtime, behind the relay --------------------------------------------


#: The ULID of the fake runtime's one agent, under which its sessions are
#: addressed (``<agent_uid>:<session_uid>``).
AGENT_UID = "01JRUNTIME9AGENTDEFAULT0000"
#: What a runtime from before agent sessions said of itself.
VERSION_WITHOUT_SESSIONS = "1.5.128"


class FakeRuntime:
    """A cloud agent runtime of the current version: what the slash commands
    read, who asked, and its one agent's sessions — each thread of the
    prompt's AG-UI runs a session of the agent (``POST
    /api/v1/agents/agents/default/ag-ui/``), opened at its first turn, listed
    and read under the agent's ULID (``/api/v1/agents/<agent_uid>/sessions``).

    ``sessions=False`` is a runtime from before agent sessions: an old version,
    saying it keeps none, its agent listed without a ULID.
    """

    def __init__(
        self,
        spec_id: str = "assistant",
        library: tuple = (),
        sessions: bool = True,
    ):
        self.spec_id = spec_id
        self.library = set(library) | {spec_id}
        self.keeps_sessions = sessions
        self.seen: List[tuple[str, str, Optional[str]]] = []
        self.configured: List[dict] = []
        self.models_asked_for: List[Optional[str]] = []
        #: The agent's sessions, by uid: each its turns (what was asked).
        self.sessions: dict[str, dict] = {}
        self.server: Any = None
        self.url = ""

    def _agent_listed(self) -> dict:
        listed: dict = {"id": "default", "transport": "ag-ui"}
        if self.keeps_sessions:
            listed["agent_uid"] = AGENT_UID
        return listed

    def _session_said(self, uid: str) -> dict:
        kept = self.sessions[uid]
        return {
            "uid": uid,
            "address": f"{AGENT_UID}:{uid}",
            "agent": "default",
            "state": "open",
            "locality": "cloud",
            "turns": len(kept["turns"]),
            "held": True,
            "turn": "idle",
        }

    def _run(self, body: dict) -> Any:
        """The agent's answer to one AG-UI run, its thread the session:
        the ``ag_ui`` package's own events, as the real route streams them.
        A turn asking ``fail`` is the agent's error.
        """
        from ag_ui.core import (
            EventType,
            RunErrorEvent,
            RunFinishedEvent,
            RunStartedEvent,
            TextMessageContentEvent,
            TextMessageEndEvent,
            TextMessageStartEvent,
        )
        from ag_ui.encoder import EventEncoder
        from starlette.responses import StreamingResponse

        # Either spelling an AG-UI client sends, as the real route reads it.
        thread = str(body.get("threadId") or body.get("thread_id") or "")
        run = str(body.get("runId") or body.get("run_id") or "")
        asked = str((body.get("messages") or [{}])[-1].get("content") or "")
        self.sessions.setdefault(thread, {"turns": []})["turns"].append(asked)
        encoder = EventEncoder()

        def events() -> Any:
            yield RunStartedEvent(
                type=EventType.RUN_STARTED, thread_id=thread, run_id=run
            )
            if asked == "fail":
                yield RunErrorEvent(type=EventType.RUN_ERROR, message="model down")
                return
            yield TextMessageStartEvent(
                type=EventType.TEXT_MESSAGE_START, message_id="m", role="assistant"
            )
            yield TextMessageContentEvent(
                type=EventType.TEXT_MESSAGE_CONTENT,
                message_id="m",
                delta=f"I am the runtime's agent, in session {thread}.",
            )
            yield TextMessageEndEvent(type=EventType.TEXT_MESSAGE_END, message_id="m")
            yield RunFinishedEvent(
                type=EventType.RUN_FINISHED, thread_id=thread, run_id=run
            )

        return StreamingResponse(
            (encoder.encode(event) for event in events()),
            media_type="text/event-stream",
        )

    def app(self) -> Any:
        from starlette.applications import Starlette
        from starlette.requests import Request
        from starlette.responses import JSONResponse
        from starlette.routing import Route

        from agent_runtimes._version import __version__

        prefix = "/agent-runtimes/pool/runtime-9"
        runtime = self
        sessions_base = f"/api/v1/agents/{AGENT_UID}/sessions"

        async def route(request: Request) -> Any:
            path = request.url.path[len(prefix) :]
            runtime.seen.append(
                (request.method, path, request.headers.get("authorization"))
            )
            if path == "/health":
                return JSONResponse({"status": "ok"})
            if path == "/health/startup":
                return JSONResponse(
                    {"agent": {"id": "default", "model": "bedrock:claude"}}
                )
            if path == "/api/v1/agents/agents/default/ag-ui/":
                if not runtime.keeps_sessions:
                    return JSONResponse({"detail": f"no route {path}"}, status_code=404)
                return runtime._run(await request.json())
            if path == sessions_base and runtime.keeps_sessions:
                return JSONResponse(
                    {
                        "sessions": [
                            runtime._session_said(uid) for uid in runtime.sessions
                        ]
                    }
                )
            if path.startswith(f"{sessions_base}/") and runtime.keeps_sessions:
                uid = path[len(sessions_base) + 1 :]
                if uid in runtime.sessions:
                    return JSONResponse(runtime._session_said(uid))
                return JSONResponse(
                    {"detail": f"No session {uid} of default is held here."},
                    status_code=404,
                )
            if path == "/api/v1/configure/models":
                runtime.models_asked_for.append(request.query_params.get("agent_id"))
                return JSONResponse(
                    {
                        "source": "ai-inference",
                        "note": "ai-inference at https://x/api/ai-inference/v1 serves bedrock:us.anthropic.claude-sonnet-4-6.",
                        "models": [
                            {
                                "id": "bedrock:us.anthropic.claude-sonnet-4-6",
                                "name": "Claude Sonnet 4.6",
                                "available": True,
                            },
                            {
                                "id": "openai:gpt-5",
                                "name": "GPT-5",
                                "available": False,
                                "missing_env_vars": ["OPENAI_API_KEY"],
                            },
                        ],
                        "decision_models": [],
                        "decisions_note": "Answers a decision's typed questions.",
                    }
                )
            if path == "/api/v1/configure/skills":
                return JSONResponse(
                    {
                        "skills": [
                            {"id": "pdf", "name": "PDF", "description": "Read PDFs"}
                        ]
                    }
                )
            if path == "/api/v1/configure/agents/default/spec":
                return JSONResponse(
                    {"agent_spec_id": runtime.spec_id, "skills": ["pdf"]}
                )
            if path == "/api/v1/runtime/status":
                # What the prompt asks first: whether the runtime keeps its
                # agent's conversations as sessions. One that does is of the
                # current version; one that does not is from before them.
                if runtime.keeps_sessions:
                    said = {"version": __version__, "agent_sessions": True}
                else:
                    said = {
                        "version": VERSION_WITHOUT_SESSIONS,
                        "agent_sessions": False,
                    }
                return JSONResponse({"status": "ready", **said})
            if path == "/api/v1/runtime-agents":
                return JSONResponse({"agents": [runtime._agent_listed()]})
            if path == "/api/v1/runtime-agents/default":
                return JSONResponse(
                    {
                        "toolsets": {
                            "tools": [{"name": "cloud_search", "description": "x"}]
                        }
                    }
                )
            if path == "/api/v1/mcp/servers":
                return JSONResponse(
                    [
                        {
                            "id": "tavily",
                            "name": "Tavily",
                            "is_running": True,
                            "tools": [],
                        }
                    ]
                )
            if path.startswith("/api/v1/runtime-agents/library/"):
                spec = path.rsplit("/", 1)[-1]
                if spec in runtime.library:
                    return JSONResponse({"id": spec})
                return JSONResponse({"detail": "not found"}, status_code=404)
            if path == "/api/v1/runtime-agents/configure-from-spec":
                body = await request.json()
                runtime.configured.append(body)
                if body["agent_spec_id"] not in runtime.library:
                    return JSONResponse({"detail": "not found"}, status_code=404)
                runtime.spec_id = body["agent_spec_id"]
                return JSONResponse({"ok": True})
            return JSONResponse({"detail": f"no route {path}"}, status_code=404)

        return Starlette(
            routes=[
                Route(
                    "/{path:path}",
                    route,
                    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                )
            ]
        )

    def start(self) -> "FakeRuntime":
        import uvicorn

        port = launch._free_port()
        self.server = uvicorn.Server(
            uvicorn.Config(self.app(), host="127.0.0.1", port=port, log_level="error")
        )
        threading.Thread(target=self.server.run, daemon=True).start()
        deadline = time.monotonic() + 10
        while not self.server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        self.url = f"http://127.0.0.1:{port}/agent-runtimes/pool/runtime-9"
        return self

    def stop(self) -> None:
        self.server.should_exit = True


@pytest.fixture
def cloud_runtime() -> Any:
    runtime = FakeRuntime(library=("crawler",)).start()
    relay = Relay(target=runtime.url, token="the-token").start()
    yield runtime, relay
    relay.stop()
    runtime.stop()


def test_going_back_with_another_agentspec_reconfigures_the_runtimes_agent(
    cloud_runtime: Any,
) -> None:
    runtime, relay = cloud_runtime
    assert not ensure_agentspec(
        relay.url, "assistant", runtime_name="runtime-9", token="the-token"
    )
    assert runtime.configured == []
    assert ensure_agentspec(
        relay.url, "crawler", runtime_name="runtime-9", token="the-token"
    )
    assert runtime.configured == [
        {"agent_spec_id": "crawler", "transport": "ag-ui", "user_token": "the-token"}
    ]
    with pytest.raises(CloudRefused, match="agentspec nope is not available on"):
        ensure_agentspec(relay.url, "nope", runtime_name="runtime-9", token="t")


def test_the_relay_says_when_the_cloud_runtime_does_not_answer() -> None:
    relay = Relay(target=f"http://127.0.0.1:{launch._free_port()}", token="t").start()
    try:
        response = httpx.get(f"{relay.url}/api/v1/configure/models")
        assert response.status_code == 502
        assert response.json()["detail"].startswith(launch.RUNTIME_SILENT)
    finally:
        relay.stop()


def _tux(server_url: str) -> Any:
    from rich.console import Console

    from agent_runtimes.chat.tux import CliTux

    tux = CliTux(
        agent_url=f"{server_url}/api/v1/ag-ui/default/",
        server_url=server_url,
        agent_id="default",
        where="runtime-9 on Datalayer (ai-agents-env)",
    )
    tux.console = Console(record=True, width=160, color_system=None)
    return tux


def _said(tux: Any) -> str:
    return tux.console.export_text()


def test_the_slash_commands_read_the_cloud_runtime_as_the_person(
    cloud_runtime: Any,
) -> None:
    runtime, relay = cloud_runtime
    tux = _tux(relay.url)

    async def run() -> None:
        for command in ("/models", "/skills", "/tools", "/mcp"):
            assert await tux.handle_command(command) == ""

    asyncio.run(run())
    said = _said(tux)
    assert "Models on runtime-9 on Datalayer (ai-agents-env) (2)" in said
    assert "bedrock:us.anthropic.claude-sonnet-4-6" in said
    assert "missing OPENAI_API_KEY" in said
    # What the runtime said of its models, and for the session's agent.
    assert "serves bedrock:us.anthropic.claude-sonnet-4-6." in said
    assert runtime.models_asked_for == ["default"]
    assert "pdf" in said
    assert "cloud_search" in said
    assert "Tavily" in said or "tavily" in said
    paths = {path for _, path, _ in runtime.seen}
    assert {
        "/api/v1/configure/models",
        "/api/v1/configure/skills",
        "/api/v1/runtime-agents/default",
        "/api/v1/mcp/servers",
    } <= paths
    # Every request reached the runtime with the person's token.
    assert {auth for _, _, auth in runtime.seen} == {"Bearer the-token"}


def test_a_model_the_cloud_runtime_cannot_run_is_refused_there(
    cloud_runtime: Any,
) -> None:
    runtime, relay = cloud_runtime
    tux = _tux(relay.url)
    asyncio.run(tux.handle_command("/models openai:gpt-5"))
    assert (
        "openai:gpt-5 cannot be used on runtime-9 on Datalayer (ai-agents-env) "
        "(has no OPENAI_API_KEY for it): nothing was switched." in _said(tux)
    )
    assert not any(
        path == "/api/v1/runtime-agents/configure-from-spec"
        for _, path, _ in runtime.seen
    )

    asyncio.run(tux.handle_command("/models bedrock:us.anthropic.claude-sonnet-4-6"))
    assert runtime.configured[-1]["agent_spec"]["model"] == (
        "bedrock:us.anthropic.claude-sonnet-4-6"
    )
    # The runtime's one agent, recreated from the agentspec it runs.
    assert runtime.configured[-1]["agent_spec_id"] == runtime.spec_id
    assert runtime.configured[-1]["agent_id"] == "default"
    # Switching on Datalayer never moves the sandbox to this machine.
    assert runtime.configured[-1]["agent_spec"].get("sandbox_variant") != "local-eval"


def test_a_cloud_runtime_that_does_not_answer_runs_no_command() -> None:
    relay = Relay(target=f"http://127.0.0.1:{launch._free_port()}", token="t").start()
    try:
        tux = _tux(relay.url)
        ran: List[str] = []
        spec = tux.commands["models"]

        async def handler(args: str) -> None:
            ran.append(args)

        object.__setattr__(spec, "handler", handler)
        asyncio.run(tux.handle_command("/models"))
        assert ran == []
        # An error: said on standard error when piped, and kept as the line's.
        assert "does not answer (status 502)" in str(tux.last_error)
        # What needs no runtime still runs.
        assert asyncio.run(tux.handle_command("/help")) == ""
    finally:
        relay.stop()


# --- the startup flow -------------------------------------------------------------


def test_where_is_asked_before_the_agentspec(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from agent_runtimes.chat import cli

    order: List[str] = []
    monkeypatch.setattr(
        cli,
        "_choose_where_at_start",
        lambda local, cloud: _kept(order, f"where cloud={cloud}", CLOUD),
    )

    def launched(agent_id: Any, **kwargs: Any) -> Any:
        order.append(f"launch {agent_id} runtime={kwargs.get('runtime')}")
        raise SystemExit(0)

    monkeypatch.setattr(cli, "_launch_on_datalayer", launched)
    monkeypatch.setattr(
        cli,
        "_pick_agentspec_interactive",
        lambda cloud=False: _kept(order, "pick", "x"),
    )
    result = CliRunner().invoke(cli.app, ["--runtime", "runtime-9"])
    assert result.exit_code == 0
    # --runtime is --cloud, and no local agentspec list is shown first.
    assert order == ["where cloud=True", "launch None runtime=runtime-9"]

    result = CliRunner().invoke(cli.app, ["--runtime", "runtime-9", "--local"])
    assert result.exit_code != 0


def _recorded_start(monkeypatch: pytest.MonkeyPatch, order: List[str]) -> Any:
    """The start's welcome, picker and launch, each recorded in ``order``."""
    from agent_runtimes.chat import cli
    from agent_runtimes.chat.tux import CliTux

    monkeypatch.setattr(CliTux, "show_welcome", lambda self: order.append("welcome"))
    monkeypatch.setattr(cli, "_choose_where_at_start", lambda local, cloud: CLOUD)

    def launched(agent_id: Any, **kwargs: Any) -> Any:
        order.append(f"launch {agent_id}")
        raise SystemExit(0)

    monkeypatch.setattr(cli, "_launch_on_datalayer", launched)
    monkeypatch.setattr(
        cli,
        "_pick_agentspec_interactive",
        lambda cloud=False: _kept(order, f"pick cloud={cloud}", "books"),
    )
    return cli


def test_a_named_spec_opens_with_the_welcome_as_agent_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from typer.testing import CliRunner

    order: List[str] = []
    cli = _recorded_start(monkeypatch, order)
    result = CliRunner().invoke(cli.app, ["--spec", "crawler"])
    assert result.exit_code == 0, result.output
    # The welcome and its preamble first, then the launch.
    assert order == ["welcome", "launch crawler"]


def test_a_bare_agent_hands_the_agentspec_question_to_the_launch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On Datalayer the agents to go back to are asked first: the agentspec
    question (the default offered, or the list) is the launch's to ask, only
    for a new agent (`launch.choose_start`)."""
    from typer.testing import CliRunner

    from agent_runtimes.chat import cli
    from agent_runtimes.chat.tux import CliTux

    order: List[str] = []
    monkeypatch.setattr(CliTux, "show_welcome", lambda self: order.append("welcome"))
    monkeypatch.setattr(cli, "_choose_where_at_start", lambda local, cloud: CLOUD)

    def launched(agent_id: Any, **kwargs: Any) -> Any:
        order.append(f"launch {agent_id} pick={kwargs.get('pick_agent') is not None}")
        raise SystemExit(0)

    monkeypatch.setattr(cli, "_launch_on_datalayer", launched)
    monkeypatch.setattr(launch, "interactive", lambda: True)
    for default in (None, "crawler"):
        order.clear()
        if default:
            launch.set_default_agentspec(default)
        result = CliRunner().invoke(cli.app, [])
        assert result.exit_code == 0, result.output
        assert order == ["welcome", "launch None pick=True"]
    # --spec: no agentspec question.
    order.clear()
    CliRunner().invoke(cli.app, ["--spec", "terra"])
    assert order == ["welcome", "launch terra pick=False"]
    # Without a terminal, nobody is asked.
    order.clear()
    monkeypatch.setattr(launch, "interactive", lambda: False)
    CliRunner().invoke(cli.app, [])
    assert order == ["welcome", "launch None pick=False"]


def test_a_refusal_is_one_sentence_and_the_exit(
    datalayer: FakeDatalayer, capsys: pytest.CaptureFixture
) -> None:
    import typer

    from agent_runtimes.chat import cli

    datalayer.credits = 0.0
    with pytest.raises(typer.Exit):
        cli._launch_on_datalayer(
            "assistant", environment=None, minutes=None, runtime=None
        )
    out = capsys.readouterr().out
    assert "Credits: 0.00 left." in out
    assert "No credits left on Datalayer" in out
    assert datalayer.created == {}


def test_a_pick_gone_on_with_says_the_credits_once(
    datalayer: FakeDatalayer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    import typer

    from agent_runtimes.agent.start_lists import GoOnWith
    from agent_runtimes.chat import cli
    from agent_runtimes.commands import sessions

    offers: List[Any] = []
    gone: List[Any] = []
    read: List[str] = []
    address = "01AGENT:01SESSION"

    def picked(agent_id: Any, **asked: Any) -> Any:
        offers.append(asked["offer"])
        raise GoOnWith(["--resume", address])

    def credits(client: Any) -> float:
        read.append("credits")
        return 100.0

    monkeypatch.setattr(launch, "launch_cloud", picked)
    monkeypatch.setattr(launch, "read_credits", credits)
    monkeypatch.setattr(
        sessions,
        "_run_loop",
        lambda arguments, welcomed=False, offered=False: gone.append(
            (arguments, welcomed, offered)
        ),
    )
    # The start: the credits and the models are said, then the pick goes on
    # as `agent --resume`, told that they and the welcome are on the screen.
    with pytest.raises(typer.Exit):
        cli._launch_on_datalayer(None, environment=None, minutes=None)
    assert "Credits: 100.00 left." in capsys.readouterr().out
    assert gone == [(["--resume", address], True, True)] and read == ["credits"]
    # Gone on with, on the runtime that holds the session: nothing said
    # again, and the credits not read again (nothing is launched).
    with pytest.raises(typer.Exit):
        cli._launch_on_datalayer(
            None, environment=None, minutes=None, runtime="runtime-9", offered=True
        )
    out = capsys.readouterr().out
    assert "Credits" not in out and "Models" not in out
    assert read == ["credits"] and offers[-1].credits is None
    # With no runtime named a launch may follow: read for its check, not said.
    with pytest.raises(typer.Exit):
        cli._launch_on_datalayer(None, environment=None, minutes=None, offered=True)
    assert "Credits" not in capsys.readouterr().out
    assert read == ["credits", "credits"] and offers[-1].credits == 100.0


def test_on_datalayer_no_agentspec_list_is_shown(
    datalayer: FakeDatalayer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    from agent_runtimes.chat import cli

    def never(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("no agentspec list on Datalayer")

    monkeypatch.setattr(cli, "_pick_agentspec_interactive", never)
    monkeypatch.setattr(launch, "interactive", lambda: False)
    started = cli._launch_on_datalayer(None, environment=None, minutes=5)
    try:
        out = capsys.readouterr().out
        assert "Credits: 100.00 left." in out
        assert "The runtime's agent is assistant" in out
        assert datalayer.created["environment"] == "ai-agents-env"
    finally:
        started.relay.stop()


def test_agent_forwards_where_to_the_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    import agent_runtimes.__main__ as main
    from agent_runtimes.agent import entrypoint
    from agent_runtimes.chat import cli

    forwarded: List[list] = []
    monkeypatch.setattr(entrypoint, "opens_workspace", lambda: True)
    monkeypatch.setattr(cli, "app", lambda args: forwarded.append(args))
    result = CliRunner().invoke(
        main.app,
        ["--runtime", "runtime-9", "-a", "crawler", "--minutes", "5", "--keep"],
    )
    assert result.exit_code == 0, result.output
    assert forwarded == [
        [
            "--spec",
            "crawler",
            "--runtime",
            "runtime-9",
            "--minutes",
            "5",
            "--keep",
        ]
    ]


def test_a_launch_carries_how_its_agent_is_configured(
    datalayer: FakeDatalayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = {"without_mcp_servers": True, "without_skills": ["github"]}
    started = launch.launch_cloud(
        "marketer", reconnect=False, can_ask=False, minutes=5, agent_setup=setup
    )
    try:
        assert datalayer.created["agent_setup"] == setup
    finally:
        started.relay.stop()
    # Attached to, the runtime's agent is configured the same way.
    datalayer.running = [Running("runtime-9", "ai-agents-env")]
    asked: List[Any] = []
    monkeypatch.setattr(
        launch,
        "ensure_agentspec",
        lambda url, spec, runtime_name, token, agent_setup=None: _kept(
            asked, agent_setup, True
        ),
    )
    back = launch.launch_cloud(
        "marketer", runtime="runtime-9", can_ask=False, agent_setup=setup
    )
    try:
        assert asked == [setup]
    finally:
        back.relay.stop()


def test_the_cli_says_the_setup_from_its_options() -> None:
    from agent_runtimes.chat.cli import _agent_setup

    assert _agent_setup(False, None) is None
    assert _agent_setup(True, ["github", "crawl"]) == {
        "without_mcp_servers": True,
        "without_skills": ["github", "crawl"],
    }


def test_agent_offers_the_seed_agents_the_catalogue_enables() -> None:
    """The local picker offers the agents the catalogue enables and lists,
    the seed agents and Jupyter; assistant, enabled and not
    listed, is the shipped default agentspec (no picker on Datalayer)."""
    from agent_runtimes.chat import cli
    from agent_runtimes.specs.agents import get_agent_spec, list_agentspecs

    seed = [
        "accountant",
        "belgian-federal",
        "blank",
        "clouder",
        "data-analyst",
        "functional-analyst",
        "jupyter",
        "marketer",
        "security-auditor",
        "security-coordinator",
        "shopper",
        "terra",
        "traveller",
    ]
    assert cli.offered_agentspec_ids() == seed
    simple = get_agent_spec("assistant")
    assert simple is not None and simple.enabled and not simple.listed
    assert launch.SHIPPED_AGENTSPEC == "assistant"
    assert "assistant" in {spec.id for spec in list_agentspecs()}


def test_a_running_runtime_is_named_by_its_agent_then_its_uid_once() -> None:
    named = Running(
        "01m8v7d506phdfrsdy379djrgp",
        "ai-agents-env",
        name="open-check",
        agents=[
            {"agent_uid": "01A", "agent_spec_id": "data-analyst"},
            {"agent_uid": "01B", "agent_spec_id": "data-analyst"},
        ],
        sessions=1,
    )
    data_analyst = launch.agentspec_name("data-analyst")
    assert launch.runtime_line(named) == (
        f"{data_analyst} — 1 session, ai-agents-env · 01m8v7d506phdfrsdy379djrgp"
    )
    # The Operator's own keys (agentSpecId) name it too; none: "An agent",
    # never the runtime's generated name.
    camel = Running(
        "01m93a5hs49zspzka30pnvs4mx",
        "ai-agents-env",
        name="runtime-ai-agents-env-08a5",
        agents=[{"agentUid": "01A", "agentSpecId": "assistant", "id": "default"}],
    )
    assert launch.runtime_line(camel).startswith("Assistant — 0 sessions")
    blank = Running("01m93", "ai-agents-env", name="runtime-ai-agents-env-08a5")
    assert launch.runtime_line(blank) == "An agent — 0 sessions, ai-agents-env · 01m93"


def test_a_sandbox_in_an_agent_environment_is_not_a_running_agent() -> None:
    """A code runtime launched in ai-agents-env (a test's, a notebook's) runs
    no agent: it is not offered under "Running agents", though --runtime may
    still name it and give it one."""
    sandbox = Running("test_runtime-1", "ai-agents-env", uid="01sbx", kind="sandbox")
    agent = Running("runtime-9", "ai-agents-env", uid="01agt", kind="agent")
    offer = launch.CloudOffer(ENVIRONMENTS, [sandbox, agent])
    assert [r.runtime_name for r in offer.agent_runtimes] == ["runtime-9"]
    assert launch.find_running(offer, "test_runtime-1") is sandbox


def test_the_picker_leads_each_spec_with_its_emoji_and_says_each_variable_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    from types import SimpleNamespace

    from agent_runtimes.chat import cli
    from agent_runtimes.specs import agents

    def server(server_id: str, *names: str) -> Any:
        return SimpleNamespace(id=server_id, required_env_vars=list(names))

    accountant = SimpleNamespace(
        id="accountant",
        description="Books.",
        enabled=True,
        emoji="🧾",
        model="",
        mcp_servers=[
            server("odoo", "DATALAYER_API_KEY:0.0.1"),
            server("mail", "DATALAYER_API_KEY", "SMTP_HOST"),
        ],
        optional=SimpleNamespace(mcp_servers=["mail"]),
    )
    plain = SimpleNamespace(
        id="plain",
        description="",
        enabled=True,
        emoji="",
        model="",
        mcp_servers=[],
        optional=None,
    )
    monkeypatch.setattr(agents, "list_agentspecs", lambda: [accountant, plain])
    monkeypatch.setenv("AGENT_AGENTSPEC_CONTEXT_IDS", "accountant,plain")
    monkeypatch.setenv("NO_COLOR", "1")
    # The question and the Enter that answers it, as a terminal shows them.
    monkeypatch.setattr("builtins.input", lambda prompt="": print(prompt) or "")
    assert cli._pick_agentspec_interactive(cloud=True) == "accountant"
    out = capsys.readouterr().out
    # The house word, first, with nothing blank before it (the welcome
    # ends with its own blank line), and never two blank lines in a row.
    assert out.startswith(f"{cli.GREEN_LIGHT}Agent specs:")
    assert "\n\n\n" not in out
    assert "🧾" in out and "●" in out  # plain has no emoji: the dot
    # Required by one server, optional for another: said once, required.
    assert out.count("DATALAYER_API_KEY") == 1
    assert "DATALAYER_API_KEY (optional)" not in out
    assert "SMTP_HOST (optional)" in out
    assert cli.spec_env_vars(accountant) == (["DATALAYER_API_KEY"], ["SMTP_HOST"])


def test_a_person_behind_the_start_s_pulse_is_still_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import sys

    from rich.console import Console
    from rich.file_proxy import FileProxy

    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    terminal = Terminal()
    monkeypatch.setattr(sys, "stdin", terminal)
    # A rich Live (the start's pulse) puts a FileProxy in sys.stdout, which
    # says it is no terminal: the file it proxies is asked.
    monkeypatch.setattr(sys, "stdout", FileProxy(Console(file=terminal), terminal))
    assert launch.interactive()
