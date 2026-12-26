# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's memory routes behind both gates, as a runtime serves them.

The real routes (`routes.agents`) behind the real `OwnersOnly` and
`OwnRoutesOnly`, in the order `app.py` adds them, on a pod that serves a
deployment: its companion gave its secret, and the people talking to its agent
are not its owner. In both modes of the lock (``log`` and ``enforce``): what
the sandbox may reach of a memory does not depend on the mode.

Nothing a call says of itself makes it the owner's: a pod secret it makes up,
a credential the sandbox holds, a proxy's or a browser's headers. A turn's
script is answered by the handle of its code run, with what its turn's person
is remembered for, and never with the owner's memories.

$ pytest agent_runtimes/tests/test_memory_routes_behind_the_lock.py -v
"""

from __future__ import annotations

import contextvars
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent_runtimes.agents import enforcement, principal, record
from agent_runtimes.agents import memory as app_memories
from agent_runtimes.agents.callers import (
    CODE_RUN_HEADER,
    POD_SECRET_HEADER,
    Caller,
)
from agent_runtimes.agents.enforcement import CodeRun
from agent_runtimes.agents.memory import app_memory_capability, remember_for
from agent_runtimes.agents.own_routes import OwnersOnly, OwnRoutesOnly
from agent_runtimes.memory.registry import unregister_memory_backend
from agent_runtimes.routes import agents as agent_routes
from agent_runtimes.tests.test_memory_skills_in_their_turn import PersonsMemories

AGENT, KEY = "default", "app:marketer"
S1 = "01KS0000000000000000000001"
S3 = "01KS0000000000000000000003"
MEMORY = f"/api/v1/runtime-agents/{AGENT}/memory"
SECRET = "the-companions"

MODES = ["log", "enforce"]

#: Every call of an agent's memory: method, path, body.
CALLS = (
    ("GET", MEMORY, None),
    ("POST", f"{MEMORY}/search", {"query": "secret"}),
    ("POST", MEMORY, {"content": "x"}),
    ("DELETE", f"{MEMORY}/m1", None),
    ("DELETE", f"{MEMORY}?count=9", None),
)


@pytest.fixture()
def kept(monkeypatch: pytest.MonkeyPatch) -> Iterator[List[Dict[str, Any]]]:
    """A pod that serves a deployment, its owner Ada, who has one memory kept.

    Yields
    ------
    List[Dict[str, Any]]
        Every memory kept, for the test.
    """
    everything: List[Dict[str, Any]] = []
    monkeypatch.setenv("DATALAYER_USER_UID", "ada")
    for name in ("AGENT_RUNTIMES_MEMORY_USER_ID", "DATALAYER_USER_HANDLE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        app_memories,
        "app_memory",
        lambda key, user_id, token="": PersonsMemories(everything, user_id, token),
    )

    async def no_shares(url: str, token: str) -> List[Dict[str, Any]]:
        return []

    # Nothing here asks the runtimes service.
    monkeypatch.setitem(app_memories._asker, "ask", no_shares)
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "https://runtimes.example")
    monkeypatch.setattr(enforcement, "_CODE_RUNNING", [])
    monkeypatch.setattr(enforcement, "_PERSONS_WHOSE_CODE_RAN", set())
    monkeypatch.setattr(principal, "_PROOF", {"pod_secret": SECRET})
    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: True)
    app_memory_capability(KEY, register_as=AGENT)
    everything.append(
        {
            "id": "m1",
            "content": "the owner's secret",
            "user_id": "ada",
            "session_id": S1,
            "metadata": {},
        }
    )
    yield everything
    unregister_memory_backend(AGENT)


def served(mode: str, client: tuple[str, int] = ("127.0.0.1", 40000)) -> TestClient:
    """The routes behind both gates, as `app.py` adds them; the sandbox's by default."""
    app = FastAPI()
    app.include_router(agent_routes.router, prefix="/api/v1")
    app.add_middleware(OwnersOnly, mode=mode)
    app.add_middleware(OwnRoutesOnly)
    return TestClient(app, client=client)


def a_turn_runs_code(
    monkeypatch: pytest.MonkeyPatch,
    who: Caller = Caller(kind="person", uid="bob"),
    token: str = "token-bob",
    agent: str = AGENT,
) -> CodeRun:
    """A turn of somebody who is not the owner runs code: its code run, with its handle."""

    def entered() -> None:
        record._SESSION.set(S3)
        remember_for(who, token)

    turn = contextvars.Context()
    turn.run(entered)
    run = CodeRun(None, SimpleNamespace(), turn, {}, agent)
    monkeypatch.setattr(enforcement, "_CODE_RUNNING", [run])
    return run


def untouched(kept: List[Dict[str, Any]]) -> bool:
    """Whether the owner's memory is still there, and nothing else is."""
    return [(m["id"], m["user_id"]) for m in kept] == [("m1", "ada")]


@pytest.mark.parametrize("mode", MODES)
def test_with_no_code_running_the_sandbox_reaches_nothing(
    kept: List[Dict[str, Any]], mode: str
) -> None:
    for method, path, body in CALLS:
        assert served(mode).request(method, path, json=body).status_code == 404
    assert untouched(kept)


@pytest.mark.parametrize("mode", MODES)
def test_a_turns_script_reads_and_keeps_its_persons_never_the_owners(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    run = a_turn_runs_code(monkeypatch)
    said = {CODE_RUN_HEADER: run.handle}
    sandbox = served(mode)
    read = sandbox.get(MEMORY, headers=said)
    assert read.status_code == 200 and read.json() == {"memories": []}
    found = sandbox.post(f"{MEMORY}/search", json={"query": "secret"}, headers=said)
    assert found.status_code == 200 and found.json() == {"results": []}
    assert sandbox.delete(f"{MEMORY}/m1", headers=said).status_code == 404
    gone = sandbox.delete(f"{MEMORY}?count=9", headers=said)
    assert gone.status_code == 200 and gone.json() == {"forgotten": 0}
    assert untouched(kept)
    added = sandbox.post(MEMORY, json={"content": "likes quince"}, headers=said)
    assert added.status_code == 200, added.text
    assert [(m["user_id"], m["session_id"]) for m in kept] == [
        ("ada", S1),
        ("bob", S3),
    ]


@pytest.mark.parametrize("mode", MODES)
def test_a_turn_running_code_opens_nothing_to_a_call_without_its_handle(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """A process an earlier turn left in the sandbox knows no handle of this run."""
    a_turn_runs_code(monkeypatch)
    for headers in ({}, {CODE_RUN_HEADER: "not-a-handle"}, {CODE_RUN_HEADER: ""}):
        for method, path, body in CALLS:
            refused = served(mode).request(method, path, json=body, headers=headers)
            assert refused.status_code == 404, (headers, method, path, refused.text)
    assert untouched(kept)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("with_handle", [False, True])
def test_a_pod_secret_the_sandbox_makes_up_is_refused_never_read_as_the_owners(
    kept: List[Dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    with_handle: bool,
) -> None:
    """What the review found: any value of the header made the call the owner's."""
    run = a_turn_runs_code(monkeypatch)
    for wrong in ("anything", "", SECRET + " "):
        headers = {POD_SECRET_HEADER: wrong}
        if with_handle:
            headers[CODE_RUN_HEADER] = run.handle
        for method, path, body in CALLS:
            refused = served(mode).request(method, path, json=body, headers=headers)
            assert refused.status_code in (403, 404), (method, path, refused.text)
            assert "owner's secret" not in refused.text
    assert untouched(kept)


@pytest.mark.parametrize("mode", MODES)
def test_the_pods_own_secret_is_the_companions_and_reads_the_owners(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    a_turn_runs_code(monkeypatch)
    read = served(mode).get(MEMORY, headers={POD_SECRET_HEADER: SECRET})
    assert read.status_code == 200
    assert [m["content"] for m in read.json()["memories"]] == ["the owner's secret"]
    # From elsewhere than the pod's loopback, the secret is no proof.
    outside = served(mode, ("203.0.113.9", 50000))
    assert outside.get(MEMORY, headers={POD_SECRET_HEADER: SECRET}).status_code in (
        403,
        404,
    )


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    "more",
    [
        {"X-Forwarded-For": "203.0.113.9"},
        {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors"},
        {"Origin": "http://127.0.0.1:8888"},
        {"Origin": "https://evil.example"},
    ],
)
@pytest.mark.parametrize("with_handle", [False, True])
def test_a_proxys_or_a_browsers_call_on_the_loopback_is_no_turns_script(
    kept: List[Dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    more: Dict[str, str],
    with_handle: bool,
) -> None:
    run = a_turn_runs_code(monkeypatch)
    headers = {**more, **({CODE_RUN_HEADER: run.handle} if with_handle else {})}
    for method, path, body in CALLS:
        refused = served(mode).request(method, path, json=body, headers=headers)
        assert refused.status_code in (403, 404), (method, path, refused.text)
    assert untouched(kept)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    "headers,query",
    [
        ({"Authorization": "Bearer garbage"}, ""),
        ({"Authorization": "token garbage"}, ""),
        ({}, "token=garbage"),
        ({"Authorization": "Basic Zm9vOmJhcg=="}, ""),
    ],
)
@pytest.mark.parametrize("with_handle", [False, True])
def test_a_credential_that_proves_nothing_reads_nothing(
    kept: List[Dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    headers: Dict[str, str],
    query: str,
    with_handle: bool,
) -> None:
    run = a_turn_runs_code(monkeypatch)

    class Refuses:
        async def verify(self, token: str, app: str = "") -> Any:
            from agent_runtimes.agents.callers import CallerRefused

            raise CallerRefused(401, "Not a token of the platform.")

    from agent_runtimes.agents import callers

    # Nothing here asks the platform whose a token is.
    monkeypatch.setattr(callers, "VERIFIER", Refuses())
    monkeypatch.setattr(callers, "_PROOFS", {})
    sent = {**headers, **({CODE_RUN_HEADER: run.handle} if with_handle else {})}
    for method, path, body in CALLS:
        where = path + (("&" if "?" in path else "?") + query if query else "")
        answered = served(mode).request(method, where, json=body, headers=sent)
        assert "owner's secret" not in answered.text
        if with_handle and "Basic" in str(headers):
            # No credential the runtime reads: the turn's script, as it is.
            continue
        assert answered.status_code in (401, 403, 404), (method, where, answered.text)
    assert [m for m in kept if m["user_id"] == "ada"] == [kept[0]]
    assert kept[0]["id"] == "m1"


@pytest.mark.parametrize("mode", MODES)
def test_the_code_of_another_agents_turn_reaches_nothing_of_this_agent(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """The sandbox is the runtime's, and the address is the caller's to write."""
    kept.append(
        {"id": "m2", "content": "bob's own", "user_id": "bob", "session_id": S1}
    )
    run = a_turn_runs_code(monkeypatch, agent="another-agent")
    for method, path, body in CALLS:
        refused = served(mode).request(
            method, path, json=body, headers={CODE_RUN_HEADER: run.handle}
        )
        assert refused.status_code == 403, (method, path, refused.text)
        assert "another-agent's" in refused.json()["detail"]
    assert len(kept) == 2


@pytest.mark.parametrize("mode", MODES)
def test_two_turns_running_code_share_the_sandbox_and_neither_is_answered(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    first = a_turn_runs_code(monkeypatch)
    second = a_turn_runs_code(
        monkeypatch, Caller(kind="person", uid="carol"), "token-carol"
    )
    monkeypatch.setattr(enforcement, "_CODE_RUNNING", [first, second])
    for run in (first, second):
        for method, path, body in CALLS:
            refused = served(mode).request(
                method, path, json=body, headers={CODE_RUN_HEADER: run.handle}
            )
            assert refused.status_code == 409, (method, path, refused.text)
            assert refused.json()["detail"] == agent_routes.SEVERAL_TURNS
    assert untouched(kept)


@pytest.mark.parametrize("mode", MODES)
def test_a_handle_dies_with_its_run(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    earlier = a_turn_runs_code(monkeypatch)
    assert (
        served(mode).get(MEMORY, headers={CODE_RUN_HEADER: earlier.handle}).status_code
        == 200
    )
    # Its run ended; the next person's turn runs code.
    a_turn_runs_code(monkeypatch, Caller(kind="person", uid="carol"), "token-carol")
    for method, path, body in CALLS:
        refused = served(mode).request(
            method, path, json=body, headers={CODE_RUN_HEADER: earlier.handle}
        )
        assert refused.status_code == 404, (method, path, refused.text)
    assert untouched(kept)


@pytest.mark.parametrize("mode", MODES)
def test_the_lock_says_how_a_call_proved_itself_and_a_caller_cannot(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """The proof the route reads is the lock's own word (`PROOF_KIND_SCOPE_KEY`)."""
    from agent_runtimes.agents.own_routes import PROOF_KIND_SCOPE_KEY

    seen: List[Any] = []
    app = FastAPI()

    @app.get("/api/v1/runtime/status")
    async def status(request: Any = None) -> Dict[str, Any]:
        return {}

    class Reads:
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            seen.append(scope.get(PROOF_KIND_SCOPE_KEY))
            await self.inner(scope, receive, send)

    class Claims:
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            scope[PROOF_KIND_SCOPE_KEY] = "owner"
            await self.inner(scope, receive, send)

    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: False)
    app.add_middleware(Reads)
    app.add_middleware(OwnersOnly, mode=mode)
    app.add_middleware(Claims)
    client = TestClient(app, client=("127.0.0.1", 40000))
    client.get("/api/v1/runtime/status")
    client.get("/api/v1/runtime/status", headers={POD_SECRET_HEADER: SECRET})
    assert seen == ([""] if mode == "log" else []) + ["pod"]


# --- a person's own pod: not held to its own routes, a companion beside it -------


@pytest.fixture()
def own_pod(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> List[Dict[str, Any]]:
    """A pod that serves no deployment: its owner's own, with its companion's secret."""
    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: False)
    return kept


@pytest.mark.parametrize("mode", MODES)
def test_in_a_pod_code_without_its_handle_is_never_the_owners(
    own_pod: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """Somebody else's turn runs code on the owner's own pod: with its handle it
    reads its person's, without it nothing — and never the owner's."""
    run = a_turn_runs_code(monkeypatch)  # Bob, not the owner
    mine = served(mode).get(MEMORY, headers={CODE_RUN_HEADER: run.handle})
    assert mine.status_code == 200, mine.text
    assert mine.json()["memories"] == []
    for method, path, body in CALLS:
        refused = served(mode).request(method, path, json=body)
        assert refused.status_code == 409, (method, path, refused.text)
        assert refused.json()["detail"] == agent_routes.NO_TURN_RUNNING
        assert "secret" not in refused.text
    assert untouched(own_pod)


@pytest.mark.parametrize("mode", MODES)
def test_in_a_pod_a_call_that_says_nobody_is_refused_with_no_code_running(
    own_pod: List[Dict[str, Any]], mode: str
) -> None:
    """The loopback of a pod is its sandbox's too: saying nobody is not being the owner."""
    for method, path, body in CALLS:
        refused = served(mode).request(method, path, json=body)
        assert refused.status_code == 409, (method, path, refused.text)
        assert refused.json()["detail"] == agent_routes.NO_TURN_RUNNING
    assert untouched(own_pod)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("pod_secret", [SECRET, ""])
@pytest.mark.parametrize("deployment", [True, False])
def test_from_elsewhere_with_no_credential_nothing_is_read_whatever_the_locks_mode(
    kept: List[Dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    pod_secret: str,
    deployment: bool,
) -> None:
    """In ``log`` mode the lock serves an unproven call and says so: the memory
    routes refuse it themselves (401), as the lock does in ``enforce`` mode."""
    monkeypatch.setattr(principal, "_PROOF", {"pod_secret": pod_secret})
    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: deployment)
    elsewhere = served(mode, client=("10.1.2.3", 5555))
    for method, path, body in CALLS:
        refused = elsewhere.request(method, path, json=body)
        # Held to its own routes, the runtime has no memory route for a call
        # that is not a turn's script (404, before the lock); else 401, from
        # the lock in ``enforce`` mode and from the route itself in ``log``.
        assert refused.status_code == (404 if deployment else 401), (
            method,
            path,
            refused.text,
        )
        assert "secret" not in refused.text
        forwarded = served(mode).request(
            method, path, json=body, headers={"X-Forwarded-For": "203.0.113.9"}
        )
        assert forwarded.status_code in (401, 403, 404), (method, path, forwarded.text)
        assert "secret" not in forwarded.text
    assert untouched(kept)


@pytest.mark.parametrize("mode", MODES)
def test_in_a_pod_the_owner_by_hand_reads_with_the_runtimes_token(
    own_pod: List[Dict[str, Any]], mode: str
) -> None:
    from agent_runtimes.agents.callers import runtime_token

    theirs = {"Authorization": f"Bearer {runtime_token()}"}
    for client in (("127.0.0.1", 40000), ("10.1.2.3", 5555)):
        read = served(mode, client=client).get(MEMORY, headers=theirs)
        assert read.status_code == 200, read.text
        assert [m["id"] for m in read.json()["memories"]] == ["m1"]


@pytest.mark.parametrize("mode", MODES)
def test_on_a_persons_own_machine_the_machine_itself_is_the_owner(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """No companion beside it and no agent served to others: the loopback is the person's."""
    monkeypatch.setattr(principal, "_PROOF", {"pod_secret": ""})
    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: False)
    read = served(mode).get(MEMORY)
    assert read.status_code == 200, read.text
    assert [m["id"] for m in read.json()["memories"]] == ["m1"]


@pytest.mark.parametrize("mode", MODES)
def test_a_handle_is_a_script_s_alone_on_the_loopback_whole_and_alive(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    run = a_turn_runs_code(monkeypatch)
    here = ("127.0.0.1", 4)
    for label, client, headers, method in (
        ("from elsewhere", ("10.1.2.3", 5555), {CODE_RUN_HEADER: run.handle}, "GET"),
        (
            "forwarded",
            here,
            {CODE_RUN_HEADER: run.handle, "Forwarded": "for=1.2.3.4"},
            "GET",
        ),
        (
            "a page",
            here,
            {CODE_RUN_HEADER: run.handle, "Origin": "http://127.0.0.1:8888"},
            "GET",
        ),
        (
            "with a credential",
            here,
            {CODE_RUN_HEADER: run.handle, "Authorization": "Bearer x"},
            "GET",
        ),
        ("empty", here, {CODE_RUN_HEADER: ""}, "GET"),
        ("cut short", here, {CODE_RUN_HEADER: run.handle[:-1]}, "GET"),
        ("another method", here, {CODE_RUN_HEADER: run.handle}, "HEAD"),
    ):
        got = served(mode, client=client).request(method, MEMORY, headers=headers)
        assert got.status_code != 200, label
        assert run.handle not in got.text, label
    assert untouched(kept)


# --- one sandbox, several people --------------------------------------------------


def _turn_of(who: Caller, token: str, session: str) -> contextvars.Context:
    def entered() -> None:
        record._SESSION.set(session)
        remember_for(who, token)

    turn = contextvars.Context()
    turn.run(entered)
    return turn


def while_code_runs(who: Caller, token: str, session: str, calls: Any = None) -> Any:
    """Run code in a turn of ``who``, as every agent does (`code_run_entered`):
    what ``calls(run)`` answers while it runs; the run has ended on return.
    """
    import asyncio

    async def run() -> Any:
        async with enforcement.code_run_entered(AGENT, SimpleNamespace()) as code:
            return calls(code) if calls is not None else None

    return _turn_of(who, token, session).run(asyncio.run, run())


BOB = Caller(kind="person", uid="bob")
EVE = Caller(kind="person", uid="eve")


@pytest.mark.parametrize("mode", MODES)
def test_one_person_across_many_runs_and_sessions_is_answered(
    kept: List[Dict[str, Any]], mode: str
) -> None:
    def keeps(run: CodeRun) -> int:
        said = {CODE_RUN_HEADER: run.handle}
        return (
            served(mode)
            .post(MEMORY, json={"content": "bob likes tea"}, headers=said)
            .status_code
        )

    def reads(run: CodeRun) -> Any:
        return served(mode).get(MEMORY, headers={CODE_RUN_HEADER: run.handle})

    assert while_code_runs(BOB, "token-bob", S3, keeps) == 200
    for session in (S3, "01KS0000000000000000000004", "01KS0000000000000000000005"):
        for _ in range(3):
            read = while_code_runs(BOB, "token-bob", session, reads)
            assert read.status_code == 200, read.text
            assert [m["content"] for m in read.json()["memories"]] == ["bob likes tea"]
    assert not enforcement.sandbox_has_run_code_for_several()


@pytest.mark.parametrize("mode", MODES)
def test_once_the_sandbox_ran_code_for_another_person_no_handle_is_answered(
    kept: List[Dict[str, Any]], mode: str
) -> None:
    """Eve's code ran here and may have left something that reads the next
    handle: Bob, alone and with the right handle, is refused — read, keep and
    forget — and stays refused, for the life of the sandbox."""

    def every_call(run: CodeRun) -> List[Any]:
        said = {CODE_RUN_HEADER: run.handle}
        return [
            served(mode).request(method, path, json=body, headers=said)
            for method, path, body in CALLS
        ]

    def keeps(run: CodeRun) -> Any:
        return served(mode).post(
            MEMORY, json={"content": "bob's own"}, headers={CODE_RUN_HEADER: run.handle}
        )

    assert while_code_runs(BOB, "token-bob", S3, keeps).status_code == 200
    while_code_runs(EVE, "token-eve", "01KS0000000000000000000006")
    assert enforcement.sandbox_has_run_code_for_several()
    before = [dict(m) for m in kept]
    for _ in range(2):
        for (method, path, _), refused in zip(
            CALLS, while_code_runs(BOB, "token-bob", S3, every_call)
        ):
            assert refused.status_code == 409, (method, path, refused.text)
            assert refused.json()["detail"] == agent_routes.SEVERAL_PEOPLE
            assert "bob's own" not in refused.text
    assert kept == before


@pytest.mark.parametrize("mode", MODES)
def test_the_owner_and_a_visitor_are_two_people_and_two_visitors_too(
    kept: List[Dict[str, Any]], mode: str
) -> None:
    owner = Caller(kind="person", uid="ada")
    while_code_runs(owner, "token-ada", S1)
    while_code_runs(Caller(kind="local"), "", S1)
    assert not enforcement.sandbox_has_run_code_for_several()  # both the owner
    while_code_runs(Caller(kind="visitor"), "", "01KS0000000000000000000007")
    assert enforcement.sandbox_has_run_code_for_several()

    def reads(run: CodeRun) -> Any:
        return served(mode).get(MEMORY, headers={CODE_RUN_HEADER: run.handle})

    refused = while_code_runs(owner, "token-ada", S1, reads)
    assert refused.status_code == 409
    assert "secret" not in refused.text
