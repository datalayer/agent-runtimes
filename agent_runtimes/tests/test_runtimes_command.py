# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent runtimes …` drives an agent's runtime on Datalayer without a prompt:
create, ls, get, say, pause, resume, delete — each against a fake
Runtimes (the Operator's records, their phase advancing as they are read)
and a fake runtime (its agents listing and its session API, streaming AG-UI).
"""

from __future__ import annotations

import json
from collections import deque
from types import SimpleNamespace
from typing import Any, Deque, Dict, Iterator, List, Optional

import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import runtimes as command
from agent_runtimes.utils.ulid import new_ulid

runner = CliRunner()

TOKEN = "the-token"
AGENT = new_ulid()
OTHER_AGENT = new_ulid()
RUNTIME = new_ulid()
PAUSED = new_ulid()
#: The fake runtime's ingress: a plain host, so its routes are at its root.
INGRESS = "http://runtime.test"


def _record(uid: str, phase: str, **more: Any) -> Dict[str, Any]:
    return {
        "uid": uid,
        "runtime_name": uid,
        "given_name": more.pop("given_name", "shopper"),
        "environment": {"name": "ai-agents-env", "title": "AI Agents"},
        "ingress": INGRESS if phase == "running" else "",
        "token": "never-printed",
        "kind": "agent",
        "agent_spec_id": "assistant",
        "phase": phase,
        "agents": [],
        "sessions": 0,
        "pause": {},
        "expired_at": "",
        **more,
    }


class FakeRuntimes:
    """Runtimes' records, each read advancing its phase along what was queued."""

    def __init__(self, records: Dict[str, Dict[str, Any]]) -> None:
        self.records = records
        self.steps: Dict[str, Deque[Dict[str, Any]]] = {}
        self.paused: List[tuple] = []
        self.resumed: List[tuple] = []
        self.stopped: List[str] = []

    def will(self, uid: str, *steps: Dict[str, Any]) -> None:
        """What the record says at each of the next reads."""
        self.steps[uid] = deque(steps)

    def _now(self, uid: str) -> Dict[str, Any]:
        queued = self.steps.get(uid)
        if queued:
            self.records[uid].update(queued.popleft())
            record = self.records[uid]
            record["ingress"] = INGRESS if record["phase"] == "running" else ""
        return dict(self.records[uid])

    def list(self) -> Dict[str, Any]:
        return {"success": True, "runtimes": [self._now(uid) for uid in self.records]}

    def get(self, uid: str) -> Dict[str, Any]:
        if uid not in self.records:
            return {
                "success": False,
                "message": "Failed to get runtime: HTTP 404 - Not found",
            }
        return {"success": True, "runtime": self._now(uid)}

    def pause(self, uid: str, **body: Any) -> Dict[str, Any]:
        self.paused.append((uid, body))
        return {
            "success": True,
            "message": "Pausing.",
            "runtime_uid": uid,
            "phase": "pausing",
        }

    def resume(self, uid: str, **body: Any) -> Dict[str, Any]:
        self.resumed.append((uid, body))
        return {
            "success": True,
            "message": "Resuming.",
            "runtime_uid": uid,
            "phase": "resuming",
        }

    def stop(self, uid: str) -> Dict[str, Any]:
        if uid not in self.records:
            return {
                "success": False,
                "message": "Failed to stop runtime: HTTP 404 - Not found",
            }
        self.stopped.append(uid)
        return {"success": True, "message": "Runtime stopped successfully."}


class FakeDatalayer:
    """The `AgentClient` the commands reach: its Runtimes API and `create_runtime`."""

    def __init__(self, runtimes: FakeRuntimes) -> None:
        self.runtimes = runtimes
        self.created: List[Dict[str, Any]] = []
        #: The Agents made before each launch (`POST /agents`), and those deleted.
        self.agents_made: List[Dict[str, Any]] = []
        self.agents_deleted: List[str] = []

    def _get_api_key(self) -> str:
        return TOKEN

    def launch_credits(self, environment: str, minutes: float) -> float:
        return 0.01 * 60 * minutes

    def create_agent(self, **asked: Any) -> Dict[str, Any]:
        self.agents_made.append(asked)
        return {"uid": f"01AGENT{len(self.agents_made)}", "name": asked["name"]}

    def delete_agent(self, uid: str) -> None:
        self.agents_deleted.append(uid)

    def create_runtime(self, **asked: Any) -> Any:
        self.created.append(asked)
        uid = new_ulid()
        self.runtimes.records[uid] = _record(
            uid,
            "pending",
            given_name=asked.get("name") or f"runtime-{uid[-4:]}",
            agent_spec_id=asked["agent_spec_id"],
            environment={"name": asked["environment"], "title": None},
        )
        return SimpleNamespace(
            uid=uid,
            runtime_name=uid,
            name=asked.get("name") or f"runtime-{uid[-4:]}",
            environment=asked["environment"],
            ingress="",
            jupyter_token="never-printed",
            expired_at="",
        )


def _sse(events: List[Dict[str, Any]]) -> PlainTextResponse:
    body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
    return PlainTextResponse(body, media_type="text/event-stream")


def _turn(uid: str, agent_uid: str, text: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = [
        {
            "type": "CUSTOM",
            "name": "agent.session",
            "value": {"uid": uid, "address": f"{agent_uid}:{uid}", "state": "open"},
        },
        {"type": "RUN_STARTED", "threadId": uid, "runId": "r"},
    ]
    if text == "fail":
        events.append({"type": "RUN_ERROR", "message": "model down"})
        return events
    events += [
        {"type": "TEXT_MESSAGE_START", "messageId": "m", "role": "assistant"},
        {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m", "delta": f"Heard: {text}"},
        {"type": "TEXT_MESSAGE_END", "messageId": "m"},
        {"type": "RUN_FINISHED", "threadId": uid, "runId": "r"},
    ]
    return events


class FakeRuntime:
    """A runtime's own routes: its agents with their ULIDs, and each agent's
    session API — an opener opens a session, a message is its next turn.
    """

    def __init__(self, agents: Optional[List[Dict[str, Any]]] = None) -> None:
        self.agents = agents or [
            {
                "id": "default",
                "agent_uid": AGENT,
                "agent_spec_id": "assistant",
                "transport": "ag-ui",
            }
        ]
        self.sessions: Dict[str, List[str]] = {}
        self.asked: List[tuple] = []
        #: The deployment each agent serves, by the agent's id: none unless a test says.
        self.deployments: Dict[str, str] = {}

    def _signed(self, request: Request) -> Optional[JSONResponse]:
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return JSONResponse({"detail": "Who are you?"}, status_code=401)
        return None

    async def list_agents(self, request: Request) -> Any:
        return self._signed(request) or JSONResponse({"agents": self.agents})

    async def deployment(self, request: Request) -> Any:
        refused = self._signed(request)
        if refused:
            return refused
        agent = request.path_params["agent"]
        if agent not in self.deployments:
            # As the runtime answers it: a deployment nobody owns is refused
            # to everybody, so an agent that serves none is a 403.
            return JSONResponse(
                {
                    "detail": "Only the owner of the deployment an agent here serves keeps it on this runtime."
                },
                status_code=403,
            )
        return JSONResponse(
            {"agent": agent, "deployment_uid": self.deployments[agent], "version": 1}
        )

    async def open_session(self, request: Request) -> Any:
        refused = self._signed(request)
        if refused:
            return refused
        body = await request.json()
        agent_uid = request.path_params["agent_uid"]
        uid = new_ulid()
        self.sessions[uid] = [body.get("opener", "")]
        self.asked.append(("open", agent_uid, body))
        return _sse(_turn(uid, agent_uid, body.get("opener", "")))

    async def message(self, request: Request) -> Any:
        refused = self._signed(request)
        if refused:
            return refused
        uid = request.path_params["session_uid"]
        if uid not in self.sessions:
            return JSONResponse(
                {"detail": f"No session {uid} is held here."}, status_code=404
            )
        body = await request.json()
        self.sessions[uid].append(body["text"])
        self.asked.append(
            ("message", request.path_params["agent_uid"], uid, body["text"])
        )
        return _sse(_turn(uid, request.path_params["agent_uid"], body["text"]))

    async def resume(self, request: Request) -> Any:
        # A session this runtime does not hold is resumed from its store, as
        # the runtime's route does; the fake keeps nothing beyond what it holds.
        refused = self._signed(request)
        if refused:
            return refused
        agent_uid = request.path_params["agent_uid"]
        uid = request.path_params["session_uid"]
        if uid not in self.sessions:
            return JSONResponse(
                {"detail": f"No session {agent_uid}:{uid} is kept here."},
                status_code=404,
            )
        return _sse(_turn(uid, agent_uid, ""))

    def app(self) -> Starlette:
        return Starlette(
            routes=[
                Route("/api/v1/runtime-agents", self.list_agents),
                Route("/api/v1/agents/agents/{agent}/deployment", self.deployment),
                Route(
                    "/api/v1/agents/{agent_uid}/sessions",
                    self.open_session,
                    methods=["POST"],
                ),
                Route(
                    "/api/v1/agents/{agent_uid}/sessions/{session_uid}/messages",
                    self.message,
                    methods=["POST"],
                ),
                Route(
                    "/api/v1/agents/{agent_uid}/sessions/{session_uid}/resume",
                    self.resume,
                    methods=["POST"],
                ),
            ]
        )


@pytest.fixture()
def fakes(monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    runtimes = FakeRuntimes(
        {
            RUNTIME: _record(RUNTIME, "running", sessions=2),
            PAUSED: _record(
                PAUSED,
                "paused",
                always_on=True,
                given_name="analyst",
                agent_spec_id="data-analyst",
                agents=[
                    {
                        "agentUid": OTHER_AGENT,
                        "agentSpecId": "data-analyst",
                        "id": "default",
                    }
                ],
                sessions=1,
                pause={
                    "mode": "light",
                    "by": "ada",
                    "at": 1794470400,
                    "why": "the night",
                },
            ),
        }
    )
    datalayer = FakeDatalayer(runtimes)
    runtime = FakeRuntime()
    monkeypatch.setattr(command, "_sleep", lambda seconds: None)
    monkeypatch.delenv("DATALAYER_RUNTIMES_URL", raising=False)
    command.use_clients(datalayer=datalayer, runtime=TestClient(runtime.app()))
    try:
        yield {"datalayer": datalayer, "runtimes": runtimes, "runtime": runtime}
    finally:
        command.use_clients(None, None)
        cloud_sessions.use_operator_transport(None)


def _json_of(result: Any) -> Any:
    return json.loads(result.stdout)


# --- ls and get ----------------------------------------------------------------------------------


def test_ls_says_phase_kind_agentspec_and_sessions(fakes: Dict[str, Any]) -> None:
    result = runner.invoke(command.app, ["ls"])
    assert result.exit_code == 0, result.output
    assert "running" in result.stdout and "paused" in result.stdout
    assert "assistant" in result.stdout and "data-analyst" in result.stdout
    assert "never-printed" not in result.output
    # Always on is a column of its own, never a kind: the always-on agent's kind is agent.
    lines = result.stdout.splitlines()

    def cells(line: str) -> list:
        return [cell.strip() for cell in line.strip().strip("|").split("|")]

    header = cells(next(line for line in lines if "UID" in line))
    always = cells(next(line for line in lines if PAUSED in line))
    plain = cells(next(line for line in lines if RUNTIME in line))
    kind_at = header.index("Kind")
    assert header[kind_at + 1] == "Always on"
    assert always[kind_at : kind_at + 2] == ["agent", "yes"]
    assert plain[kind_at : kind_at + 2] == ["agent", ""]
    as_json = _json_of(runner.invoke(command.app, ["ls", "--json"]))
    rows = {row["uid"]: row for row in as_json["runtimes"]}
    assert rows[RUNTIME]["phase"] == "running" and rows[RUNTIME]["sessions"] == 2
    assert rows[RUNTIME]["always_on"] is False
    assert rows[PAUSED] == {
        "uid": PAUSED,
        "name": "analyst",
        "phase": "paused",
        "kind": "agent",
        "always_on": True,
        "waiting": "",
        "agent_spec_id": "data-analyst",
        "environment": "ai-agents-env",
        "sessions": 1,
        "agents": [
            {"agent_uid": OTHER_AGENT, "agent_spec_id": "data-analyst", "id": "default"}
        ],
        "expired_at": "",
        "unmetered": False,
    }


def test_get_shows_the_agents_the_sessions_count_and_your_sessions(
    fakes: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    session_uid = new_ulid()

    def operator(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        assert request.url.path == "/api/runtimes/v1/sessions"
        return httpx.Response(
            200,
            json={
                "sessions": [
                    {
                        "session_uid": session_uid,
                        "agent_uid": OTHER_AGENT,
                        "state": "paused",
                        "mode": "team",
                        "name": "The night's books",
                        "turns": 4,
                        "runtime_uid": PAUSED,
                        "runs": {"kind": "agent", "agentSpecId": "data-analyst"},
                        "last_activity_at": 1794470400,
                    },
                    {
                        "session_uid": new_ulid(),
                        "agent_uid": AGENT,
                        "state": "open",
                        "mode": "team",
                        "turns": 1,
                        "placement": {"engine": "datalayer", "runtimeUid": RUNTIME},
                        "runs": {"kind": "agent", "agentSpecId": "assistant"},
                        "last_activity_at": 1794470500,
                    },
                ]
            },
        )

    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "http://runtimes.test")
    cloud_sessions.use_operator_transport(httpx.MockTransport(operator))
    result = runner.invoke(command.app, ["get", PAUSED])
    assert result.exit_code == 0, result.output
    assert f"agent        {OTHER_AGENT}  data-analyst  as default" in result.stdout
    assert "sessions     1 on the runtime" in result.stdout
    assert (
        f"{OTHER_AGENT}:{session_uid}  paused  4 turns  — The night's books"
        in result.stdout
    )
    assert (
        "pause        mode light, by ada, at 1794470400, why the night" in result.stdout
    )
    assert "never-printed" not in result.output
    as_json = _json_of(runner.invoke(command.app, ["get", PAUSED, "--json"]))
    assert [s["address"] for s in as_json["your_sessions"]] == [
        f"{OTHER_AGENT}:{session_uid}"
    ]
    assert as_json["pause"]["why"] == "the night" and as_json["sessions"] == 1


def test_get_says_why_a_session_its_resume_could_not_open_again_is_paused(
    fakes: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    held, left = new_ulid(), new_ulid()
    why = "It could not be opened again: its store refused it."

    def operator(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "sessions": [
                    {
                        "session_uid": uid,
                        "agent_uid": OTHER_AGENT,
                        "state": state,
                        "mode": "team",
                        "turns": 5,
                        "runtime_uid": PAUSED,
                        "runs": {"kind": "agent", "agentSpecId": "data-analyst"},
                        "ended_reason": reason,
                    }
                    for uid, state, reason in (
                        (held, "open", ""),
                        (left, "paused", why),
                    )
                ]
            },
        )

    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "http://runtimes.test")
    cloud_sessions.use_operator_transport(httpx.MockTransport(operator))
    result = runner.invoke(command.app, ["get", PAUSED])
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    at = next(i for i, line in enumerate(lines) if f"{OTHER_AGENT}:{left}" in line)
    assert "paused  5 turns" in lines[at]
    assert lines[at + 1].strip() == f"paused: {why}"
    # An open one says no reason.
    opened = next(i for i, line in enumerate(lines) if f"{OTHER_AGENT}:{held}" in line)
    assert "paused:" not in lines[opened + 1]
    as_json = _json_of(runner.invoke(command.app, ["get", PAUSED, "--json"]))
    assert {s["uid"]: s.get("why") for s in as_json["your_sessions"]} == {
        held: None,
        left: why,
    }


def test_get_without_a_uid_or_of_a_stranger_is_a_sentence(
    fakes: Dict[str, Any],
) -> None:
    missing = runner.invoke(command.app, ["get"])
    assert missing.exit_code == 1 and "Name the runtime" in missing.output
    unknown = runner.invoke(command.app, ["get", "01NOBODY"])
    assert (
        unknown.exit_code == 1
        and "Runtime 01NOBODY could not be read" in unknown.output
    )


# --- create --------------------------------------------------------------------------------------


def test_create_asks_nothing_and_answers_the_uid_and_phase(
    fakes: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "agent_runtimes.agent.launch.default_agentspec", lambda: "assistant"
    )
    result = runner.invoke(command.app, ["create", "--json"])
    assert result.exit_code == 0, result.output
    asked = fakes["datalayer"].created[0]
    assert (
        asked["environment"],
        asked["time_reservation"],
        asked["agent_spec_id"],
    ) == (
        "ai-agents-env",
        30,
        "assistant",
    )
    # The Agent is made first, from the catalogue's spec, with its launch
    # choices; the runtime is launched for it by its uid.
    [made] = fakes["datalayer"].agents_made
    assert (made["made_by"], made["spec"]["id"]) == ("catalogue", "assistant")
    assert made["max_credits"] == pytest.approx(0.01 * 60 * 30)
    assert asked["agent_uid"] == "01AGENT1"
    answered = _json_of(result)
    assert answered["phase"] == "pending" and answered["agent_spec_id"] == "assistant"
    assert answered["uid"] in fakes["runtimes"].records and answered["agent_uid"] == ""
    assert answered["agent"] == "01AGENT1"
    assert "your default agentspec" in result.stderr
    named = runner.invoke(
        command.app,
        ["create", "-a", "shopper", "--name", "Shop", "-e", "my-env", "-m", "5"],
    )
    assert named.exit_code == 0, named.output
    asked = fakes["datalayer"].created[1]
    assert (
        asked["name"],
        asked["environment"],
        asked["time_reservation"],
        asked["agent_spec_id"],
    ) == (
        "Shop",
        "my-env",
        5,
        "shopper",
    )
    assert "runs shopper on my-env, reserved 5 min." in named.stdout
    # --name names the agent too, before its spec's name: the UI shows the
    # agent by the name given, not as its spec ("Blank").
    assert fakes["datalayer"].agents_made[1]["name"] == "Shop"
    assert fakes["datalayer"].agents_made[0]["name"] != "Shop"
    # --name names the agent too, before its spec's name: the UI shows the
    # agent by the name given, not as its spec ("Blank").
    assert fakes["datalayer"].agents_made[1]["name"] == "Shop"
    assert fakes["datalayer"].agents_made[0]["name"] != "Shop"


def test_create_wait_polls_until_running_and_names_the_agent(
    fakes: Dict[str, Any],
) -> None:
    datalayer: FakeDatalayer = fakes["datalayer"]
    runtimes: FakeRuntimes = fakes["runtimes"]
    made = datalayer.create_runtime

    def create_then_queue(**asked: Any) -> Any:
        created = made(**asked)
        runtimes.will(
            created.uid,
            {"phase": "pending"},
            {"phase": "starting"},
            {"phase": "running"},
        )
        return created

    datalayer.create_runtime = create_then_queue  # type: ignore[method-assign]
    result = runner.invoke(
        command.app, ["create", "-a", "assistant", "--wait", "--json"]
    )
    assert result.exit_code == 0, result.output
    answered = _json_of(result)
    assert answered["phase"] == "running" and answered["agent_uid"] == AGENT
    uid = answered["uid"]
    assert [
        line for line in result.stderr.splitlines() if line.startswith("Runtime")
    ] == [
        f"Runtime {uid} is pending.",
        f"Runtime {uid} is starting.",
        f"Runtime {uid} is running.",
    ]


def test_create_refused_by_datalayer_is_a_sentence(fakes: Dict[str, Any]) -> None:
    def refuse(**asked: Any) -> Any:
        raise RuntimeError("Runtime creation failed (environment='x'): no credits")

    fakes["datalayer"].create_runtime = refuse
    result = runner.invoke(command.app, ["create", "-a", "assistant"])
    assert result.exit_code == 1
    assert "Datalayer refused the runtime: Runtime creation failed" in result.output
    assert "Its agent 01AGENT1 was deleted." in result.output
    assert fakes["datalayer"].agents_deleted == ["01AGENT1"]


def test_create_without_an_agent_launches_nothing(fakes: Dict[str, Any]) -> None:
    from agent_runtimes.client.agent_client import AgentRefusedError

    def refuse(**asked: Any) -> Any:
        raise AgentRefusedError(409, "You hold 5 drafts, the most you may.")

    fakes["datalayer"].create_agent = refuse
    result = runner.invoke(command.app, ["create", "-a", "assistant"])
    assert result.exit_code == 1
    assert "did not make the agent" in result.output
    assert "You hold 5 drafts, the most you may." in result.output
    assert fakes["datalayer"].created == []
    unknown = runner.invoke(command.app, ["create", "-a", "no-such-spec-anywhere"])
    assert unknown.exit_code == 1
    assert "No agentspec no-such-spec-anywhere in the catalogue" in unknown.output


# --- pause and resume ----------------------------------------------------------------------------


def test_pause_wait_goes_pausing_then_paused(fakes: Dict[str, Any]) -> None:
    runtimes: FakeRuntimes = fakes["runtimes"]
    runtimes.will(
        RUNTIME, {"phase": "pausing"}, {"phase": "pausing"}, {"phase": "paused"}
    )
    result = runner.invoke(command.app, ["pause", RUNTIME, "--wait"])
    assert result.exit_code == 0, result.output
    assert runtimes.paused == [(RUNTIME.lower(), {"mode": "light"})]
    assert f"Runtime {RUNTIME} is pausing." in result.stderr
    assert result.stdout.strip() == f"Runtime {RUNTIME} is paused."
    runtimes.records[RUNTIME]["phase"] = "running"
    criu = runner.invoke(
        command.app, ["pause", RUNTIME, "--criu", "--why", "the night", "--json"]
    )
    assert criu.exit_code == 0, criu.output
    assert runtimes.paused[-1] == (
        RUNTIME.lower(),
        {"mode": "criu", "why": "the night"},
    )
    assert _json_of(criu) == {
        "uid": RUNTIME,
        "phase": "pausing",
        "mode": "criu",
        "message": "Pausing.",
        "pause": {},
    }


def test_a_pause_that_did_not_go_through_says_why(fakes: Dict[str, Any]) -> None:
    runtimes: FakeRuntimes = fakes["runtimes"]
    runtimes.will(
        RUNTIME,
        {"phase": "pausing"},
        {
            "phase": "running",
            "pause": {
                "mode": "light",
                "failed": "The runtime did not answer its conversations.",
            },
        },
    )
    result = runner.invoke(command.app, ["pause", RUNTIME, "--wait"])
    assert result.exit_code == 1
    assert (
        f"✗ Runtime {RUNTIME} is running: it did not go through. The runtime did not answer its conversations."
        in result.output
    )


def test_a_criu_pause_runtimes_refuses_is_said_once_in_its_words(
    fakes: Dict[str, Any], monkeypatch: Any
) -> None:
    """CRIU off on the platform (`DATALAYER_RUNTIMES_CRIU_PAUSE`): Runtimes answers 400 with why."""
    runtimes: FakeRuntimes = fakes["runtimes"]
    why = (
        "A pause takes no CRIU checkpoint on this platform: it exports the runtime's "
        "conversations and removes its pod, and a resume gives them back to a new one. "
        "Pause with mode light."
    )

    def refused(uid: str, **body: Any) -> Dict[str, Any]:
        runtimes.paused.append((uid, body))
        return {
            "success": False,
            "message": f"Unexpected error during pause of {uid}: Failed to request the URL "
            f"https://run1.example/api/runtimes/v1/runtimes/{uid}/pause "
            f'(status=400, body={{"detail":"{why}"}})',
        }

    monkeypatch.setattr(runtimes, "pause", refused)
    result = runner.invoke(command.app, ["pause", RUNTIME, "--criu"])
    assert result.exit_code == 1
    assert runtimes.paused == [(RUNTIME.lower(), {"mode": "criu"})]
    assert result.output.strip() == f"✗ Runtime {RUNTIME} was not paused: {why}"


def test_resume_wait_until_running_on_the_same_uid(fakes: Dict[str, Any]) -> None:
    runtimes: FakeRuntimes = fakes["runtimes"]
    runtimes.will(
        PAUSED, {"phase": "resuming"}, {"phase": "starting"}, {"phase": "running"}
    )
    result = runner.invoke(command.app, ["resume", PAUSED, "--wait", "--json"])
    assert result.exit_code == 0, result.output
    assert runtimes.resumed == [(PAUSED.lower(), {})]
    assert _json_of(result)["phase"] == "running" and _json_of(result)["uid"] == PAUSED
    assert [
        line for line in result.stderr.splitlines() if line.startswith("Runtime")
    ] == [
        f"Runtime {PAUSED} is resuming.",
        f"Runtime {PAUSED} is starting.",
        f"Runtime {PAUSED} is running.",
    ]


def test_a_resume_on_a_new_pod_says_the_uid_it_runs_as_and_get_says_its_handle(
    fakes: Dict[str, Any],
) -> None:
    runtimes: FakeRuntimes = fakes["runtimes"]
    now = "01madck0t7waygz54vnz9w9y8s"
    # Asked by the uid it was paused under, the record is the new pod's once it runs.
    runtimes.will(
        PAUSED,
        {"phase": "resuming"},
        {"phase": "running", "uid": now, "runtime_name": now},
    )
    result = runner.invoke(command.app, ["resume", PAUSED, "--wait"])
    assert result.exit_code == 0, result.output
    said = result.stdout.strip()
    assert said.startswith(f"Runtime {PAUSED} is running, as runtime {now}: ")
    assert "still names it" in said and "kept its address" in said
    as_json = runner.invoke(command.app, ["get", PAUSED, "--json"])
    assert (
        _json_of(as_json)["uid"] == now and _json_of(as_json)["resumed_from"] == PAUSED
    )
    got = runner.invoke(command.app, ["get", PAUSED])
    assert (
        f"uid          {now}  (resumed from {PAUSED}, which still names it)"
        in got.stdout
    )
    # Asked again without waiting: said truthfully before it runs.
    runtimes.records[PAUSED].update(
        {"phase": "paused", "uid": PAUSED, "runtime_name": PAUSED}
    )
    quick = runner.invoke(command.app, ["resume", PAUSED])
    assert quick.exit_code == 0, quick.output
    assert "a uid of its own" in quick.stdout and "on the same uid" not in quick.stdout


def test_resume_that_fails_or_takes_too_long_is_a_sentence(
    fakes: Dict[str, Any],
) -> None:
    runtimes: FakeRuntimes = fakes["runtimes"]
    runtimes.will(
        PAUSED,
        {"phase": "resuming"},
        {
            "phase": "paused",
            "pause": {"mode": "light", "failed": "No node has a whole CPU."},
        },
    )
    failed = runner.invoke(command.app, ["resume", PAUSED, "--wait"])
    assert failed.exit_code == 1
    assert (
        f"Runtime {PAUSED} is paused: it did not go through. No node has a whole CPU."
        in failed.output
    )
    runtimes.records[PAUSED]["pause"] = {}
    runtimes.will(PAUSED, {"phase": "resuming"}, {"phase": "resuming"})
    late = runner.invoke(command.app, ["resume", PAUSED, "--wait", "--timeout", "0"])
    assert late.exit_code == 1
    assert f"Runtime {PAUSED} is still resuming after 0 s" in late.output
    missing = runner.invoke(command.app, ["resume"])
    assert missing.exit_code == 1 and "Name the runtime" in missing.output


# --- say -----------------------------------------------------------------------------------------


def test_say_opens_a_session_then_goes_on_with_it(fakes: Dict[str, Any]) -> None:
    runtime: FakeRuntime = fakes["runtime"]
    opened = runner.invoke(command.app, ["say", RUNTIME, "My name is Ada."])
    assert opened.exit_code == 0, opened.output
    (session_uid,) = runtime.sessions
    assert opened.stderr.strip().endswith(f"Session {AGENT}:{session_uid} opened.")
    assert opened.stdout.strip() == "Heard: My name is Ada."
    assert runtime.asked[0] == (
        "open",
        AGENT,
        {"opener": "My name is Ada.", "goes_on": True},
    )

    again = runner.invoke(
        command.app,
        ["say", RUNTIME, "What is my name?", "--session", session_uid, "--json"],
    )
    assert again.exit_code == 0, again.output
    assert _json_of(again) == {
        "runtime": RUNTIME,
        "agent_uid": AGENT,
        "address": f"{AGENT}:{session_uid}",
        "session_uid": session_uid,
        "status": "completed",
        "answer": "Heard: What is my name?",
        "failure_cause": "",
    }
    assert runtime.sessions[session_uid] == ["My name is Ada.", "What is my name?"]

    by_address = runner.invoke(
        command.app,
        ["say", RUNTIME, "And again?", "--session", f"{AGENT}:{session_uid}"],
    )
    assert by_address.exit_code == 0, by_address.output
    assert by_address.stdout.strip() == "Heard: And again?"

    titled = runner.invoke(command.app, ["say", RUNTIME, "Hello", "--name", "Tea"])
    assert titled.exit_code == 0, titled.output
    assert runtime.asked[-1] == (
        "open",
        AGENT,
        {"opener": "Hello", "goes_on": True, "name": "Tea"},
    )


def test_say_on_a_deployments_runtime_opens_a_session_of_the_deployment(
    fakes: Dict[str, Any],
) -> None:
    """An always-on agent's runtime: its agent serves the deployment,
    and a session opened on it says which (the runtime refuses one that
    does not: a Preview runs on an agent of its own).
    """
    runtime: FakeRuntime = fakes["runtime"]
    runtime.deployments["default"] = "dep-7"
    opened = runner.invoke(command.app, ["say", RUNTIME, "Hello"])
    assert opened.exit_code == 0, opened.output
    assert runtime.asked[-1] == (
        "open",
        AGENT,
        {"opener": "Hello", "goes_on": True, "deployment_uid": "dep-7"},
    )
    # The next turn of the session names nothing: the session is the deployment's already.
    (session_uid,) = runtime.sessions
    again = runner.invoke(
        command.app, ["say", RUNTIME, "More", "--session", session_uid]
    )
    assert again.exit_code == 0, again.output
    assert runtime.asked[-1] == ("message", AGENT, session_uid, "More")


def test_say_refuses_what_cannot_be_said(fakes: Dict[str, Any]) -> None:
    paused = runner.invoke(command.app, ["say", PAUSED, "Hello"])
    assert paused.exit_code == 1
    assert (
        f"Runtime {PAUSED} is paused: `agent runtimes resume {PAUSED} --wait` first."
        in paused.output
    )
    nothing = runner.invoke(command.app, ["say", RUNTIME])
    assert nothing.exit_code == 1 and "Say something" in nothing.output
    unknown_session = runner.invoke(
        command.app, ["say", RUNTIME, "Hi", "--session", new_ulid()]
    )
    assert unknown_session.exit_code == 1 and "No session" in unknown_session.output
    failed = runner.invoke(command.app, ["say", RUNTIME, "fail"])
    assert failed.exit_code == 1 and "model down" in failed.output
    fakes["runtimes"].will(RUNTIME, {"phase": "resuming"})
    resuming = runner.invoke(command.app, ["say", RUNTIME, "Hello"])
    assert (
        resuming.exit_code == 1 and f"Runtime {RUNTIME} is resuming" in resuming.output
    )


def test_say_on_a_runtime_with_several_agents_needs_agent(
    fakes: Dict[str, Any],
) -> None:
    runtime: FakeRuntime = fakes["runtime"]
    runtime.agents = [
        {"id": "default", "agent_uid": AGENT, "agent_spec_id": "assistant"},
        {"id": "shopper", "agent_uid": OTHER_AGENT, "agent_spec_id": "shopper"},
    ]
    # The runtime's agentspec picks among them.
    chosen = runner.invoke(command.app, ["say", RUNTIME, "Hello"])
    assert chosen.exit_code == 0, chosen.output
    assert runtime.asked[-1][1] == AGENT
    # Named by the id the runtime serves it under, or by its ULID.
    by_id = runner.invoke(command.app, ["say", RUNTIME, "Hello", "--agent", "shopper"])
    assert by_id.exit_code == 0 and runtime.asked[-1][1] == OTHER_AGENT
    by_ulid = runner.invoke(
        command.app, ["say", RUNTIME, "Hello", "--agent", OTHER_AGENT.lower()]
    )
    assert by_ulid.exit_code == 0 and runtime.asked[-1][1] == OTHER_AGENT
    # Nothing picks: the agents are named.
    fakes["runtimes"].records[RUNTIME]["agent_spec_id"] = "something-else"
    several = runner.invoke(command.app, ["say", RUNTIME, "Hello"])
    assert several.exit_code == 1
    assert (
        f"serves 2 agents: --agent <ULID> names one of default ({AGENT}), shopper ({OTHER_AGENT})."
        in several.output
    )


# --- delete --------------------------------------------------------------------------------------


def test_delete_without_a_uid_is_a_sentence_not_a_prompt(
    fakes: Dict[str, Any],
) -> None:
    missing = runner.invoke(command.app, ["rm"])
    assert missing.exit_code == 1
    assert "Name the runtime: agent runtimes rm <uid>" in missing.output
    assert fakes["runtimes"].stopped == []
    deleted = runner.invoke(command.app, ["rm", PAUSED, "--json"])
    assert deleted.exit_code == 0, deleted.output
    assert _json_of(deleted) == {"uid": PAUSED, "deleted": True}
    assert fakes["runtimes"].stopped == [PAUSED]
    said = runner.invoke(command.app, ["rm", RUNTIME])
    assert said.exit_code == 0, said.output
    assert (
        f"Deleted runtime {RUNTIME}: its conversations are kept as ended history "
        "(readable, never resumed)."
    ) in said.output
    gone = runner.invoke(command.app, ["rm", "01NOBODY"])
    assert gone.exit_code == 1 and "Runtime 01NOBODY was not deleted" in gone.output


def test_terminate_is_no_command(fakes: Dict[str, Any]) -> None:
    # Every stop is a pause (`agent runtimes pause`); no alias.
    assert runner.invoke(command.app, ["terminate", PAUSED]).exit_code != 0
    assert fakes["runtimes"].stopped == []


def test_the_group_has_every_verb_and_no_questionary(fakes: Dict[str, Any]) -> None:
    import inspect

    result = runner.invoke(command.app, ["--help"])
    assert result.exit_code == 0
    for verb in (
        "create",
        "ls",
        "get",
        "say",
        "pause",
        "resume",
        "rm",
        "update",
        "inspect",
        "health",
    ):
        assert verb in result.output
    assert "questionary" not in inspect.getsource(command)


def test_expires_says_never_for_an_unmetered_runtime_alone() -> None:
    """A runtime created for 60 minutes whose record says no end yet (no
    pod running: starting, paused) is not said to never expire."""
    from agent_runtimes.commands.runtimes import _expires, row_of

    assert _expires("", unmetered=True) == "never"
    assert _expires("", unmetered=False) == "(unsaid)"
    assert _expires(None) == "(unsaid)"
    assert _expires("1797905680.000") not in ("never", "(unsaid)")
    assert row_of(_record(new_ulid(), "running", unmetered=True))["unmetered"] is True
    assert row_of(_record(new_ulid(), "running"))["unmetered"] is False
