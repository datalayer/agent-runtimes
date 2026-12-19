# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent specs deploy`: the Studio's deployments, from a terminal."""

import json
from typing import Any

import httpx
import pytest

from agent_runtimes.agents.deployments import (
    Deployments,
    DeployRefused,
    deploy,
    deployment_of,
    slug_of,
    slug_problem,
    version_of_model,
)
from agent_runtimes.utils.ulid import new_ulid


class FakeSpacer:
    """The Spacer's items and ai-agents' deployments, as much as a deployment touches."""

    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {
            "app-1": {
                "uid": "app-1",
                "type_s": "agentspec",
                "name_t": "Web Investigator",
                "metadata_s": json.dumps({"space": "space-1"}),
                "model_s": json.dumps(
                    {
                        "format": "agentspec.item/v1",
                        "spec": {},
                        "state": {"revision": 3},
                    }
                ),
            }
        }
        self.deployments: dict[str, dict[str, Any]] = {}
        self.created = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/api/ai-agents/v1/agents/deployments"):
            return self.agents(
                request, path.removeprefix("/api/ai-agents/v1/agents/deployments")
            )
        path = path.removeprefix("/api/spacer/v1")
        if request.method == "GET" and path.startswith("/lexicals/"):
            uid = path.split("/")[2]
            if uid not in self.items:
                return httpx.Response(404, json={"success": False, "message": "no"})
            return httpx.Response(
                200, json={"success": True, "document": self.items[uid]}
            )
        if request.method == "PUT" and path.endswith("/model"):
            uid = path.split("/")[2]
            self.items[uid]["model_s"] = json.loads(request.content)["model"]
            return httpx.Response(200, json={"success": True})
        return httpx.Response(405)

    def agents(self, request: httpx.Request, rest: str) -> httpx.Response:
        if request.method == "GET" and not rest:
            return httpx.Response(
                200,
                json={"success": True, "deployments": list(self.deployments.values())},
            )
        if request.method == "POST" and not rest:
            body = json.loads(request.content)
            if any(d["slug"] == body["slug"] for d in self.deployments.values()):
                return httpx.Response(
                    422, json={"detail": "already the address of an agent"}
                )
            self.created += 1
            uid = f"dep-{self.created}"
            self.deployments[uid] = {**body, "uid": uid, "state": "live"}
            return httpx.Response(
                200, json={"success": True, "deployment": self.deployments[uid]}
            )
        uid = rest.strip("/")
        if uid not in self.deployments:
            return httpx.Response(404, json={"detail": "Deployment not found"})
        if request.method == "PATCH":
            self.deployments[uid].update(json.loads(request.content))
            return httpx.Response(
                200, json={"success": True, "deployment": self.deployments[uid]}
            )
        if request.method == "DELETE":
            del self.deployments[uid]
            return httpx.Response(200, json={"success": True})
        return httpx.Response(405)


@pytest.fixture
def spacer() -> FakeSpacer:
    return FakeSpacer()


@pytest.fixture
def deployments(spacer: FakeSpacer) -> Deployments:
    client = httpx.Client(transport=httpx.MockTransport(spacer.handle))
    return Deployments("http://spacer", "token", client=client)


def test_a_first_deploy_creates_it_at_an_address_from_its_name(deployments, spacer):
    deployment, done = deploy(deployments, "app-1")
    assert done == "created"
    assert (deployment.version, deployment.slug, deployment.state) == (
        3,
        "web-investigator",
        "live",
    )
    stored = spacer.deployments[deployment.uid]
    assert (stored["agentspec_uid"], stored["space_uid"], stored["agentspec_name"]) == (
        "app-1",
        "space-1",
        "Web Investigator",
    )


def test_another_version_moves_it_and_the_same_one_changes_nothing(deployments):
    first, _ = deploy(deployments, "app-1", slug="desk")
    moved, done = deploy(deployments, "app-1", version=2)
    assert (done, moved.uid, moved.version, moved.slug) == (
        "moved",
        first.uid,
        2,
        "desk",
    )
    _, done = deploy(deployments, "app-1", version=2)
    assert done == "unchanged"


def test_a_paused_deployment_is_resumed(deployments, spacer):
    first, _ = deploy(deployments, "app-1")
    spacer.deployments[first.uid]["state"] = "paused"
    resumed, done = deploy(deployments, "app-1")
    assert (done, resumed.state) == ("resumed", "live")


def test_what_stands_in_the_way_is_said(deployments):
    with pytest.raises(DeployRefused, match="no version 9"):
        deploy(deployments, "app-1", version=9)
    with pytest.raises(DeployRefused, match="lower-case"):
        deploy(deployments, "app-1", slug="Not A Slug")
    deploy(deployments, "app-1", slug="desk")
    with pytest.raises(DeployRefused, match="already at /agents/desk"):
        deploy(deployments, "app-1", slug="other")
    with pytest.raises(DeployRefused, match="could not be read"):
        deploy(deployments, "missing")


def test_an_address_another_account_holds_is_refused_by_ai_agents(deployments, spacer):
    spacer.deployments["theirs"] = {
        "uid": "theirs",
        "agentspec_uid": "x",
        "slug": "desk",
        "version": 1,
    }
    # Theirs is not listed to us in production; the server says no all the same.
    spacer.deployments["theirs"]["agentspec_uid"] = "someone-elses"
    with pytest.raises(DeployRefused):
        deploy(deployments, "app-1", slug="desk")


def test_a_deployment_is_read_as_ai_agents_answers():
    assert slug_of("Web Research!") == "web-research"
    assert slug_problem("", []) and not slug_problem("ok-1", [])
    parsed = deployment_of(
        {"uid": "x", "agentspec_uid": "a", "version": "2", "state": "paused"}
    )
    assert (parsed.version, parsed.state, parsed.target) == (2, "paused", "hosted")
    assert deployment_of(None).version == 1
    assert (
        version_of_model('{"format": "agentspec.item/v1", "state": {"revision": 4}}')
        == 4
    )
    # Another form is refused, not guessed at.
    for older in ('{"version": 4}', "not json", None):
        with pytest.raises(DeployRefused, match="older form"):
            version_of_model(older)


# --- a session of a deployment, woken by its trigger ----------------

DIGEST = {
    "schema": "agent/v1",
    "id": "digest",
    "name": "Digest",
    "kind": "worker",
    "extends": "crawler:0.0.1",
    "goal": "A digest of the week's news, every Monday.",
    "triggers": [
        {"type": "once", "at": "launch"},
        {"type": "schedule", "cron": "0 9 * * 1", "prompt": "Write the Monday digest."},
        {"type": "schedule", "cron": "0 18 * * 5", "description": "Sum up the week."},
    ],
}


def test_the_schedules_of_an_application_are_known_by_their_position():
    from agent_runtimes.agents.deployments import ScheduleTrigger, schedule_triggers

    assert schedule_triggers(DIGEST) == [
        ScheduleTrigger(1, "0 9 * * 1", "Write the Monday digest.", ""),
        # No prompt: its description is what the agent is asked.
        ScheduleTrigger(2, "0 18 * * 5", "Sum up the week.", "Sum up the week."),
    ]
    assert schedule_triggers({"triggers": []}) == []
    with pytest.raises(DeployRefused, match="asks its agent nothing"):
        schedule_triggers({"triggers": [{"type": "schedule", "cron": "0 9 * * 1"}]})
    with pytest.raises(DeployRefused, match="says no time"):
        schedule_triggers({"triggers": [{"type": "schedule", "prompt": "Go."}]})


def test_a_woken_session_is_created_with_its_deployment_and_what_woke_it():
    pytest.importorskip("agentspecs.agents")
    from agent_runtimes.agents.deployments import session_payload

    woken = {
        "kind": "schedule",
        "schedule_uid": "sch-1",
        "run_uid": "run-1",
        "cron": "0 9 * * 1",
    }
    payload = session_payload(
        DIGEST, agentspec_uid="app-1", deployment_uid="dep-1", version=4, woken_by=woken
    )
    assert payload["name"] == "digest"
    assert payload["agent_spec_id"] == "crawler"
    # The session API's transport: `start_session` opens the session on it.
    assert payload["transport"] == "ag-ui"
    assert payload["agentspec"] == DIGEST
    assert payload["agentspec_instance"] == {
        "agentspec_uid": "app-1",
        "deployment_uid": "dep-1",
        "version": 4,
        "woken_by": woken,
    }
    # Made under the Operator Agent's own uid: one id names it everywhere.
    assert payload["agent_uid"] == "app-1"
    with pytest.raises(DeployRefused, match="extends no agent of the catalogue"):
        session_payload(
            {
                **{k: v for k, v in DIGEST.items() if k != "extends"},
                "id": "digest-of-mine",
            },
            agentspec_uid="app-1",
            deployment_uid="dep-1",
            version=4,
            woken_by=woken,
        )


def _runtime(answers: list[httpx.Response], seen: list[httpx.Request]) -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answers.pop(0)

    return httpx.Client(transport=httpx.MockTransport(handle))


WOKEN = {
    "kind": "schedule",
    "schedule_uid": "sch-1",
    "position": 1,
    "cron": "0 9 * * 1",
}

WOKEN_PAYLOAD = {
    "name": "digest",
    "transport": "ag-ui",
    "agentspec_instance": {
        "agentspec_uid": "app-1",
        "deployment_uid": "dep-1",
        "version": 4,
        "woken_by": WOKEN,
    },
}


def _sse(*events: dict) -> bytes:
    return b"".join(f"data: {json.dumps(event)}\n\n".encode() for event in events)


SESSION_SAID = {"type": "CUSTOM", "name": "agent.session", "value": {"uid": "s-1"}}

#: The ULID the runtime lists its agent with: what its sessions are addressed under.
AGENT_UID = new_ulid()


def _listed() -> httpx.Response:
    """The runtime's agents, as it lists them: the digest with its ULID."""
    return httpx.Response(
        200, json={"agents": [{"id": "digest", "agent_uid": AGENT_UID}]}
    )


def test_a_woken_session_creates_its_agent_then_opens_a_session_woken():
    """The agent made, then a session of it on the session API —
    said to be woken, the trigger's prompt its opener — whose stream is read
    to its end."""
    from agent_runtimes.agents.deployments import start_session

    seen: list[httpx.Request] = []
    # The runtime was just launched: it does not answer at first.
    client = _runtime(
        [
            httpx.Response(503, text="starting"),
            httpx.Response(201, json={"id": "digest"}),
            _listed(),
            httpx.Response(
                200,
                content=_sse(
                    SESSION_SAID,
                    {"type": "RUN_STARTED", "threadId": "s-1", "runId": "r"},
                    {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m", "delta": "Do"},
                    {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m", "delta": "ne."},
                    {"type": "RUN_FINISHED", "threadId": "s-1", "runId": "r"},
                ),
                headers={"content-type": "text/event-stream"},
            ),
        ],
        seen,
    )
    started = start_session(
        ingress="https://run1.example/jupyter/server/rt-1",
        token="tok",
        payload=WOKEN_PAYLOAD,
        prompt="Write the Monday digest.",
        wait_seconds=0,
        client=client,
    )
    assert started == {
        "agent_id": "digest",
        "session_uid": "s-1",
        "result": {"status": "completed", "output": {"text": "Done."}},
    }
    assert [str(request.url) for request in seen] == [
        "https://run1.example/agent-runtimes/rt-1/api/v1/runtime-agents",
        "https://run1.example/agent-runtimes/rt-1/api/v1/runtime-agents",
        "https://run1.example/agent-runtimes/rt-1/api/v1/runtime-agents",
        f"https://run1.example/agent-runtimes/rt-1/api/v1/agents/{AGENT_UID}/sessions",
    ]
    assert {request.headers["authorization"] for request in seen} == {"Bearer tok"}
    assert json.loads(seen[3].content) == {
        "agentspec_uid": "app-1",
        "version": 4,
        "deployment_uid": "dep-1",
        "opener": "Write the Monday digest.",
        "woken_by": WOKEN,
    }


@pytest.mark.parametrize(
    ("events", "result"),
    [
        (
            [SESSION_SAID, {"type": "RUN_ERROR", "message": "The turn failed: boom"}],
            {
                "status": "failed",
                "output": {"text": ""},
                "failure_cause": "The turn failed: boom",
            },
        ),
        (
            [
                SESSION_SAID,
                {"type": "RUN_STARTED"},
                {"type": "TEXT_MESSAGE_CONTENT", "delta": "Which?"},
                # A run that ended on a question says so in its result.
                {
                    "type": "RUN_FINISHED",
                    "result": {"asking": {"kind": "text", "prompt": "Which?"}},
                },
            ],
            {
                "status": "waiting",
                "output": {"text": "Which?"},
                "failure_cause": "It asked 'Which?', and nobody is present to answer.",
            },
        ),
        (
            [SESSION_SAID, {"type": "RUN_STARTED"}],
            {
                "status": "failed",
                "output": {"text": ""},
                "failure_cause": "The session's stream ended before its run finished.",
            },
        ),
    ],
)
def test_a_woken_session_that_fails_asks_or_breaks_off_is_said(events, result):
    from agent_runtimes.agents.deployments import start_session

    client = _runtime(
        [
            httpx.Response(201, json={"id": "digest"}),
            _listed(),
            httpx.Response(200, content=_sse(*events)),
        ],
        [],
    )
    started = start_session(
        ingress="https://rt",
        token="t",
        payload=WOKEN_PAYLOAD,
        prompt="p",
        client=client,
    )
    assert (started["session_uid"], started["result"]) == ("s-1", result)


def test_a_woken_session_the_runtime_refuses_is_said():
    from agent_runtimes.agents.deployments import SessionNotStarted, start_session

    seen: list[httpx.Request] = []
    refused = _runtime([httpx.Response(422, json={"detail": "no such agent"})], seen)
    with pytest.raises(SessionNotStarted, match="refused the agent"):
        start_session(
            ingress="https://rt",
            token="t",
            payload=WOKEN_PAYLOAD,
            prompt="p",
            client=refused,
        )
    silent = _runtime([httpx.Response(502)] * 2, seen)
    with pytest.raises(SessionNotStarted, match="could not be created"):
        start_session(
            ingress="https://rt",
            token="t",
            payload=WOKEN_PAYLOAD,
            prompt="p",
            attempts=2,
            wait_seconds=0,
            client=silent,
        )
    session_refused = _runtime(
        [
            httpx.Response(201, json={"id": "digest"}),
            _listed(),
            httpx.Response(409, json={"detail": "its code and its agent spec differ"}),
        ],
        seen,
    )
    with pytest.raises(SessionNotStarted, match=r"refused the session \(409\).*differ"):
        start_session(
            ingress="https://rt",
            token="t",
            payload=WOKEN_PAYLOAD,
            prompt="p",
            client=session_refused,
        )


def test_a_payload_not_made_for_the_session_api_is_refused_before_anything_is_asked():
    """Fail fast: a payload on Vercel AI comes from an ai-agents before
    agent-runtimes 1.3.83, and one nothing woke is not a woken session."""
    from agent_runtimes.agents.deployments import SessionNotStarted, start_session

    seen: list[httpx.Request] = []
    client = _runtime([], seen)
    with pytest.raises(SessionNotStarted, match="predates agent-runtimes 1.3.83"):
        start_session(
            ingress="https://rt",
            token="t",
            payload={**WOKEN_PAYLOAD, "transport": "vercel-ai"},
            prompt="p",
            client=client,
        )
    with pytest.raises(SessionNotStarted, match="nothing woke it"):
        start_session(
            ingress="https://rt",
            token="t",
            payload={
                **WOKEN_PAYLOAD,
                "agentspec_instance": {"deployment_uid": "dep-1"},
            },
            prompt="p",
            client=client,
        )
    assert seen == []


def test_a_kept_deployment_is_made_as_its_hosted_page_would_make_it():
    """The agent on the runtime a deployment is kept on is the
    one the hosted page's chat addresses — the agent's id, over AG-UI —
    with the deployment as its instance and nothing woken."""
    pytest.importorskip("agentspecs.agents")
    from agent_runtimes.agents.deployments import deployment_runtime_payload

    payload = deployment_runtime_payload(
        DIGEST,
        agentspec_uid="app-1",
        deployment_uid="dep-1",
        version=4,
        organization_uid="org-1",
    )
    assert (payload["name"], payload["transport"]) == ("digest", "ag-ui")
    assert payload["agentspec"] == DIGEST
    assert payload["agentspec_instance"] == {
        "agentspec_uid": "app-1",
        "deployment_uid": "dep-1",
        "version": 4,
        "organization_uid": "org-1",
    }
    # Made under the Operator Agent's own uid: its sessions are addressed
    # `<agentspec_uid>:<session_uid>`, as the Agent and the Runtime name it.
    assert payload["agent_uid"] == "app-1"
    assert (
        "organization_uid"
        not in deployment_runtime_payload(
            DIGEST, agentspec_uid="app-1", deployment_uid="dep-1", version=4
        )["agentspec_instance"]
    )
    # The deployment's spend limit travels in the instance.
    limited = deployment_runtime_payload(
        DIGEST,
        agentspec_uid="app-1",
        deployment_uid="dep-1",
        version=4,
        spend_limit=500,
    )
    assert limited["agentspec_instance"]["spend_limit"] == 500.0
    with pytest.raises(DeployRefused, match="below zero"):
        deployment_runtime_payload(
            DIGEST,
            agentspec_uid="app-1",
            deployment_uid="dep-1",
            version=4,
            spend_limit=-1,
        )
    with pytest.raises(DeployRefused, match="extends no agent of the catalogue"):
        deployment_runtime_payload(
            {
                **{k: v for k, v in DIGEST.items() if k != "extends"},
                "id": "digest-of-mine",
            },
            agentspec_uid="app-1",
            deployment_uid="dep-1",
            version=4,
        )


def test_a_kept_agent_is_created_once_and_one_already_there_is_kept():
    from agent_runtimes.agents.deployments import create_agent

    seen: list[httpx.Request] = []
    made = create_agent(
        ingress="https://run1.example/jupyter/server/rt-1",
        token="tok",
        payload={"name": "digest"},
        wait_seconds=0,
        client=_runtime(
            [httpx.Response(503), httpx.Response(201, json={"id": "digest"})], seen
        ),
    )
    assert made == "digest" and len(seen) == 2
    there = create_agent(
        ingress="https://run1.example/jupyter/server/rt-1",
        token="tok",
        payload={"name": "Digest"},
        client=_runtime([httpx.Response(409)], seen),
    )
    assert there == "digest"


def test_an_application_the_runtime_refuses_is_said_once_in_its_sentence():
    """A refusal is the agent's, not the runtime's: not asked again,
    and its sentence is the runtime's own."""
    from agent_runtimes.agents.deployments import (
        ApplicationRefused,
        SessionNotStarted,
        create_agent,
    )

    seen: list[httpx.Request] = []
    said = "digest runs its code in the browser: it is not started on a runtime."
    with pytest.raises(ApplicationRefused) as refused:
        create_agent(
            ingress="https://rt",
            token="t",
            payload={"name": "digest"},
            wait_seconds=0,
            client=_runtime([httpx.Response(422, json={"detail": said})], seen),
        )
    assert refused.value.reason == said and len(seen) == 1
    assert isinstance(refused.value, SessionNotStarted)
    with pytest.raises(ApplicationRefused) as problems:
        create_agent(
            ingress="https://rt",
            token="t",
            payload={"name": "digest"},
            client=_runtime(
                [httpx.Response(422, json={"detail": {"problems": ["a", "b"]}})], seen
            ),
        )
    assert problems.value.reason == "a b"
    with pytest.raises(SessionNotStarted) as silent:
        create_agent(
            ingress="https://rt",
            token="t",
            payload={"name": "digest"},
            attempts=2,
            wait_seconds=0,
            client=_runtime([httpx.Response(502)] * 2, seen),
        )
    assert not isinstance(silent.value, ApplicationRefused)
