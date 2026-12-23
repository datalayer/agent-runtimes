# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The memory skills, run as a turn runs them: what one session keeps, a later one finds.

A memory skill's script (datalayer-skills) runs in the sandbox and calls the
runtime on the pod's loopback. It holds no credential and knows no session:
it says which code run it is of, with the handle that run's code was given,
and the runtime acts for it in that run's turn — its session, and whoever
that session is of, with their token.

The scripts here are the real ones, their requests passed to the runtime's own
routes: a script on a route the runtime does not serve to it fails here (on 23
December 2026 every memory script asked ``/api/v1/agents``, a signed-in
person's routes, and was answered "Who is calling is not said: send a
token.").

$ pytest agent_runtimes/tests/test_memory_skills_in_their_turn.py -v
"""

from __future__ import annotations

import asyncio
import contextvars
import importlib.util
import io
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent_runtimes.agents import enforcement, principal, record
from agent_runtimes.agents import memory as app_memories
from agent_runtimes.agents.callers import (
    CODE_RUN_HEADER,
    Caller,
    is_a_skills_call,
)
from agent_runtimes.agents.enforcement import CODE_RUN_ENV, CodeRun, CodeRunning
from agent_runtimes.agents.memory import (
    NOT_SIGNED_IN,
    AgentMemory,
    app_memory_capability,
    remember_for,
)
from agent_runtimes.memory import MemoryCapability, get_memory_backend
from agent_runtimes.memory.base import BaseMemoryBackend, session_of, sessions_of
from agent_runtimes.memory.registry import unregister_memory_backend
from agent_runtimes.routes import agents as agent_routes
from agent_runtimes.routes import agentspecs as person_routes

datalayer_skills = pytest.importorskip("datalayer_skills")

#: The agent's name on the runtime, and where its memories are kept.
AGENT = "default"
KEY = "app:marketer"

#: Three sessions of the agent (their ULIDs).
S1 = "01KS0000000000000000000001"
S2 = "01KS0000000000000000000002"
S3 = "01KS0000000000000000000003"

#: The sandbox, on the pod's loopback; and somewhere else.
SANDBOX = ("127.0.0.1", 40000)

SKILLS = Path(datalayer_skills.__file__).resolve().parent / "skills"
SCRIPTS = {
    "add": SKILLS / "memory_add" / "scripts" / "add.py",
    "search": SKILLS / "memory_search" / "scripts" / "search.py",
    "list": SKILLS / "memory_list" / "scripts" / "list_memories.py",
    "delete": SKILLS / "memory_delete" / "scripts" / "delete.py",
    "delete_all": SKILLS / "memory_delete" / "scripts" / "delete_all.py",
}


class PersonsMemories(BaseMemoryBackend):
    """One person's memories of one agent, as the runtimes service keeps them."""

    def __init__(self, kept: List[Dict[str, Any]], user_id: str, token: Any) -> None:
        self.kept = kept
        self.user_id = user_id
        self.token = token

    def _asked_as(self) -> str:
        """The token the service is asked with, read at each call."""
        return str(self.token() if callable(self.token) else self.token)

    def _mine(self, session: Optional[str]) -> List[Dict[str, Any]]:
        wanted = sessions_of(session)
        return [
            entry
            for entry in self.kept
            if entry["user_id"] == self.user_id
            and wanted in (None, entry["session_id"])
        ]

    async def add(
        self,
        messages: list[dict],
        metadata: dict[str, Any] | None = None,
        *,
        session: str,
    ) -> None:
        for message in messages:
            self.kept.append(
                {
                    "id": f"m{len(self.kept) + 1}",
                    "content": message["content"],
                    "user_id": self.user_id,
                    "session_id": session_of(session),
                    "metadata": metadata or {},
                    "asked_as": self._asked_as(),
                }
            )

    async def search(
        self, query: str, limit: int = 10, *, session: str | None
    ) -> list[dict[str, Any]]:
        words = query.lower().split()
        return [
            entry
            for entry in self._mine(session)
            if any(word in entry["content"].lower() for word in words)
        ][:limit]

    async def list_all(
        self, limit: int = 50, *, session: str | None = None
    ) -> list[dict[str, Any]]:
        return list(reversed(self._mine(session)))[:limit]

    async def forget(self, memory_id: str) -> bool:
        mine = [entry for entry in self._mine(None) if entry["id"] == memory_id]
        for entry in mine:
            self.kept.remove(entry)
        return bool(mine)

    async def forget_all(self, batch: int = 500, *, session: str | None = None) -> int:
        mine = self._mine(session)
        for entry in mine:
            self.kept.remove(entry)
        return len(mine)


@pytest.fixture()
def kept(monkeypatch: pytest.MonkeyPatch) -> Iterator[List[Dict[str, Any]]]:
    """An agent that remembers, on a runtime whose owner is Ada: what is kept, of everybody."""
    everything: List[Dict[str, Any]] = []
    monkeypatch.setenv("DATALAYER_USER_UID", "ada")
    for name in ("AGENT_RUNTIMES_MEMORY_USER_ID", "DATALAYER_USER_HANDLE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        app_memories,
        "app_memory",
        lambda key, user_id, token="": PersonsMemories(everything, user_id, token),
    )
    # Nothing here asks the runtimes service: nobody allowed another agent.
    monkeypatch.delenv("DATALAYER_RUNTIMES_URL", raising=False)

    async def no_shares(url: str, token: str) -> List[Dict[str, Any]]:
        return []

    monkeypatch.setitem(app_memories._asker, "ask", no_shares)
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "https://runtimes.example")
    monkeypatch.setattr(enforcement, "_CODE_RUNNING", [])
    monkeypatch.delenv(CODE_RUN_ENV, raising=False)
    monkeypatch.setattr(enforcement, "_PERSONS_WHOSE_CODE_RAN", set())
    monkeypatch.setattr(principal, "_PROOF", {})
    app_memory_capability(KEY, register_as=AGENT)
    yield everything
    unregister_memory_backend(AGENT)


@pytest.fixture()
def runtime() -> TestClient:
    """The runtime's routes, as the sandbox reaches them: its agents', and a person's."""
    app = FastAPI()
    app.include_router(agent_routes.router, prefix="/api/v1")
    app.include_router(person_routes.router, prefix="/api/v1")
    return TestClient(app, client=SANDBOX)


def a_turn(session: str, opener: Caller, token: str, agent: str = AGENT) -> CodeRun:
    """A turn of a session running code, as its runner and the hook leave it
    (`_start_turn`, `enforcement.code_run_entered`): its context, and its handle."""

    def entered() -> None:
        record._SESSION.set(session)
        remember_for(opener, token)

    turn = contextvars.Context()
    turn.run(entered)
    return CodeRun(None, SimpleNamespace(), turn, {}, agent)  # type: ignore[arg-type]


class _Answer(io.BytesIO):
    """An answer as urllib hands one to a script."""

    def __enter__(self) -> "_Answer":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


class _ToTheRuntime:
    """urllib's opener, its requests passed to the runtime's routes as the sandbox's."""

    def __init__(self, runtime: TestClient, asked: List[Tuple[str, str, Any]]) -> None:
        self.runtime = runtime
        self.asked = asked

    def open(self, request: urllib.request.Request, timeout: float = 0) -> _Answer:
        url = request.full_url
        path = url[url.index("/api/") :]
        body = json.loads(request.data) if request.data else None
        self.asked.append((request.get_method(), path, body))
        # What the script sends, and nothing more: its headers are its own.
        answered = self.runtime.request(
            request.get_method(),
            path,
            content=request.data,
            headers=dict(request.header_items()),
        )
        if answered.status_code >= 400:
            raise urllib.error.HTTPError(
                url,
                answered.status_code,
                "refused",
                answered.headers,  # type: ignore[arg-type]
                io.BytesIO(answered.content),
            )
        return _Answer(answered.content)


class Skills:
    """The memory scripts of datalayer-skills, run against the runtime's routes."""

    def __init__(self, runtime: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        self.runtime = runtime
        self.monkeypatch = monkeypatch
        self.asked: List[Tuple[str, str, Any]] = []
        self.loaded: Dict[str, Any] = {}
        #: The code run the scripts are of: what its code finds in its environment.
        self.of: Optional[CodeRun] = None

    def module(self, script: str) -> Any:
        """A script, loaded from its file as the sandbox runs it: once."""
        if script in self.loaded:
            return self.loaded[script]
        spec = importlib.util.spec_from_file_location(
            f"memory_skill_{script}", SCRIPTS[script]
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.loaded[script] = module
        return module

    def run(self, script: str, *args: str) -> Dict[str, Any]:
        """A script's answer; its refusal, in its sentence, raised."""
        module = self.module(script)
        self.monkeypatch.setattr(
            module.urllib.request,
            "build_opener",
            lambda *_: _ToTheRuntime(self.runtime, self.asked),
        )
        self.monkeypatch.setattr(
            sys,
            "argv",
            [script, "--agent", AGENT, "--runtime-url", "http://127.0.0.1:8765", *args],
        )
        if self.of is None:
            self.monkeypatch.delenv(CODE_RUN_ENV, raising=False)
        else:
            self.monkeypatch.setenv(CODE_RUN_ENV, self.of.handle)
        return module.main()


@pytest.fixture()
def skills(runtime: TestClient, monkeypatch: pytest.MonkeyPatch) -> Skills:
    return Skills(runtime, monkeypatch)


def running(monkeypatch: pytest.MonkeyPatch, *runs: CodeRun) -> None:
    """The code runs under way on the runtime, of every agent."""
    monkeypatch.setattr(enforcement, "_CODE_RUNNING", list(runs))


def in_turn(
    monkeypatch: pytest.MonkeyPatch, skills: "Skills", run: CodeRun, *others: CodeRun
) -> CodeRun:
    """The scripts are of ``run``, the code run under way (beside ``others``)."""
    running(monkeypatch, run, *others)
    skills.of = run
    return run


BOB = Caller(kind="person", uid="bob")
CAROL = Caller(kind="person", uid="carol")
ADA = Caller(kind="person", uid="ada")


# --- what failed on 23 December 2026 ---------------------------------------------

MEMORY = f"/api/v1/runtime-agents/{AGENT}/memory"


def test_every_script_asks_a_route_the_runtime_serves_a_skill(
    kept: List[Dict[str, Any]], skills: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each request of each script is one of the runtime's skill routes
    (`callers.SKILL_ROUTES`), which the sandbox reaches with no credential."""
    in_turn(monkeypatch, skills, a_turn(S1, BOB, "token-bob"))
    skills.run("add", "--content", "likes quince")
    skills.run("search", "--query", "quince")
    skills.run("list")
    skills.run("delete", "--id", kept[0]["id"])
    skills.run("delete_all", "--count", "5")
    assert len(skills.asked) == 5
    for method, path, _ in skills.asked:
        assert is_a_skills_call(method, path.split("?")[0], SANDBOX[0], {}), (
            method,
            path,
        )
    # And how a script finds the runtime's only agent.
    for script in SCRIPTS:
        assert is_a_skills_call("GET", skills.module(script).API, SANDBOX[0], {})


def test_a_persons_routes_refuse_the_sandbox_which_sends_no_token(
    kept: List[Dict[str, Any]], runtime: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where the scripts asked until datalayer-skills 0.7.13: in a pod, whose
    companion holds its secret, the loopback proves nothing there."""
    monkeypatch.setattr(principal, "_PROOF", {"pod_secret": "the-companions"})
    refused = runtime.get("/api/v1/agents")
    assert refused.status_code == 401
    assert refused.json()["detail"] == "Who is calling is not said: send a token."


# --- a turn's skill keeps and reads in its turn -----------------------------------


def test_what_one_session_kept_is_found_from_another_of_the_same_person(
    kept: List[Dict[str, Any]], skills: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    in_turn(monkeypatch, skills, a_turn(S1, BOB, "token-bob-1"))
    added = skills.run("add", "--content", "My favourite fruit is quince")
    assert added == {
        "agent": AGENT,
        "added": 1,
        "content": "My favourite fruit is quince",
    }
    # Kept in the turn's session, for whoever opened it, with their token:
    # the script said none of the three.
    assert skills.asked[-1][2] == {
        "content": "My favourite fruit is quince",
        "metadata": {"source": "datalayer-memory-add"},
    }
    [memory] = kept
    assert (memory["user_id"], memory["session_id"]) == ("bob", S1)
    assert memory["asked_as"] == "token-bob-1"

    # A later session of the same person: the skill reads every session's.
    in_turn(monkeypatch, skills, a_turn(S2, BOB, "token-bob-2"))
    found = skills.run("search", "--query", "favourite fruit")
    assert [m["content"] for m in found["memories"]] == ["My favourite fruit is quince"]
    assert found["memories"][0]["session_id"] == S1
    assert skills.run("list")["total"] == 1


def test_the_agents_own_tool_reads_its_session_and_the_skill_every_session(
    kept: List[Dict[str, Any]], skills: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`search_memory` is of the session; the skill is how a later session finds it."""
    in_turn(monkeypatch, skills, a_turn(S1, BOB, "token-bob"))
    skills.run("add", "--content", "My favourite fruit is quince")
    later = a_turn(S2, BOB, "token-bob")
    backend = get_memory_backend(AGENT)
    assert isinstance(backend, AgentMemory)
    toolset = MemoryCapability(backend=backend, withheld=app_memories.withheld)
    search_memory = toolset.get_toolset().tools["search_memory"].function  # type: ignore[union-attr]

    async def asked() -> str:
        return await asyncio.get_running_loop().create_task(
            search_memory("favourite fruit"), context=later.context.copy()
        )

    assert asyncio.run(asked()) == "No relevant memories found."
    in_turn(monkeypatch, skills, later)
    assert skills.run("search", "--query", "favourite fruit")["count"] == 1


def test_another_persons_session_reads_and_keeps_its_own_never_the_first_ones(
    kept: List[Dict[str, Any]], skills: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    in_turn(monkeypatch, skills, a_turn(S1, BOB, "token-bob"))
    skills.run("add", "--content", "My favourite fruit is quince")
    in_turn(monkeypatch, skills, a_turn(S3, CAROL, "token-carol"))
    assert skills.run("search", "--query", "favourite fruit")["count"] == 0
    assert skills.run("list")["total"] == 0
    skills.run("add", "--content", "My favourite fruit is pear")
    assert [(m["user_id"], m["asked_as"]) for m in kept] == [
        ("bob", "token-bob"),
        ("carol", "token-carol"),
    ]
    # Forgetting everything of hers leaves his.
    assert skills.run("delete_all", "--count", "1")["forgotten"] == 1
    assert [m["user_id"] for m in kept] == ["bob"]
    # And his is not hers to forget by its id.
    with pytest.raises(
        skills.module("delete").MemoryRefused, match="remembers nothing"
    ):
        skills.run("delete", "--id", kept[0]["id"])
    assert len(kept) == 1


def test_the_runtimes_owner_remembers_as_the_owner(
    kept: List[Dict[str, Any]], skills: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The flow of the drill: the owner launches the agent and talks to it."""
    in_turn(monkeypatch, skills, a_turn(S1, ADA, "token-ada"))
    skills.run("add", "--content", "My favourite fruit is quince")
    assert [(m["user_id"], m["session_id"], m["asked_as"]) for m in kept] == [
        ("ada", S1, "token-ada")
    ]
    in_turn(monkeypatch, skills, a_turn(S2, ADA, "token-ada"))
    assert skills.run("search", "--query", "quince")["count"] == 1


def test_a_visitor_nobody_knows_has_nothing_kept_and_is_told_why(
    kept: List[Dict[str, Any]], skills: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    in_turn(monkeypatch, skills, a_turn(S1, Caller(kind="visitor", uid="tab-1"), ""))
    with pytest.raises(skills.module("add").MemoryRefused) as said:
        skills.run("add", "--content", "My favourite fruit is quince")
    assert str(said.value) == NOT_SIGNED_IN
    # A search says why too: never an empty memory.
    with pytest.raises(skills.module("search").MemoryRefused) as unread:
        skills.run("search", "--query", "quince")
    assert str(unread.value) == NOT_SIGNED_IN
    assert kept == []


def test_a_turn_forgets_what_its_own_session_kept_and_nothing_of_another(
    kept: List[Dict[str, Any]], skills: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later session finds what an earlier one kept, and cannot forget it."""
    in_turn(monkeypatch, skills, a_turn(S1, BOB, "token-bob"))
    skills.run("add", "--content", "My favourite fruit is quince")
    in_turn(monkeypatch, skills, a_turn(S2, BOB, "token-bob"))
    skills.run("add", "--content", "I work in French")
    earlier = next(m for m in kept if m["session_id"] == S1)
    with pytest.raises(skills.module("delete").MemoryRefused) as said:
        skills.run("delete", "--id", earlier["id"])
    assert "in this session" in str(said.value)
    # Everything, of a turn, is everything its session kept.
    assert skills.run("delete_all", "--count", "1")["forgotten"] == 1
    assert [(m["session_id"], m["content"]) for m in kept] == [
        (S1, "My favourite fruit is quince")
    ]
    # Its own it forgets by its id.
    skills.run("add", "--content", "I work in French")
    mine = next(m for m in kept if m["session_id"] == S2)
    assert skills.run("delete", "--id", mine["id"])["forgotten"] == 1
    assert [m["session_id"] for m in kept] == [S1]


def test_a_turn_keeps_and_forgets_nothing_in_another_session_it_names(
    kept: List[Dict[str, Any]], runtime: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = a_turn(S1, BOB, "token-bob")
    running(monkeypatch, run)
    said = {CODE_RUN_HEADER: run.handle}
    refused = runtime.post(
        MEMORY, json={"session": S2, "content": "a fact"}, headers=said
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"] == agent_routes.ANOTHER_SESSIONS
    gone = runtime.delete(f"{MEMORY}?count=9&session={S2}", headers=said)
    assert gone.status_code == 403, gone.text
    # Its own, named by its address, is the same session.
    named = runtime.post(
        MEMORY,
        json={"session": f"01KA0000000000000000000001:{S1}", "content": "a fact"},
        headers=said,
    )
    assert named.status_code == 200, named.text
    assert [(m["user_id"], m["session_id"]) for m in kept] == [("bob", S1)]


def test_a_turn_in_no_session_remembers_nothing_and_is_told_so(
    kept: List[Dict[str, Any]], runtime: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.memory.base import NO_SESSION

    run = a_turn("", BOB, "token-bob")
    running(monkeypatch, run)
    said = {CODE_RUN_HEADER: run.handle}
    for method, path, body in (
        ("POST", MEMORY, {"content": "a fact"}),
        ("DELETE", f"{MEMORY}/m1", None),
        ("DELETE", f"{MEMORY}?count=9", None),
    ):
        refused = runtime.request(method, path, json=body, headers=said)
        assert refused.status_code == 409, (method, path, refused.text)
        assert refused.json()["detail"] == NO_SESSION
    assert kept == []


# --- whose code run it is: the handle, and nothing else ---------------------------


def test_several_runs_at_once_share_the_sandbox_and_nothing_is_answered(
    kept: List[Dict[str, Any]], skills: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another session's, or another agent's: one sandbox, where one run's code
    reads what another's was given."""
    for other in (
        a_turn(S3, CAROL, "token-carol"),
        a_turn(S3, CAROL, "token-carol", agent="another-agent"),
    ):
        in_turn(monkeypatch, skills, a_turn(S1, BOB, "token-bob"), other)
        for script, args in (
            ("add", ("--content", "x")),
            ("search", ("--query", "x")),
            ("list", ()),
            ("delete", ("--id", "m1")),
            ("delete_all", ("--count", "0")),
        ):
            with pytest.raises(skills.module(script).MemoryRefused) as said:
                skills.run(script, *args)
            assert str(said.value) == agent_routes.SEVERAL_TURNS
    assert kept == []


def test_the_code_of_another_agents_turn_reaches_nothing_this_one_remembers(
    kept: List[Dict[str, Any]], skills: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The agent in the address is the caller's to write: the run's agent is not."""
    in_turn(monkeypatch, skills, a_turn(S1, BOB, "token-bob"))
    skills.run("add", "--content", "My favourite fruit is quince")
    # Carol talks to another agent of the runtime; its code names this one.
    in_turn(monkeypatch, skills, a_turn(S3, BOB, "token-bob", agent="another-agent"))
    for script, args in (
        ("search", ("--query", "quince")),
        ("list", ()),
        ("add", ("--content", "x")),
        ("delete", ("--id", kept[0]["id"])),
        ("delete_all", ("--count", "9")),
    ):
        with pytest.raises(skills.module(script).MemoryRefused) as said:
            skills.run(script, *args)
        assert "another-agent's" in str(said.value), (script, str(said.value))
    assert len(kept) == 1


def test_a_handle_that_is_wrong_or_whose_run_ended_is_nobodys(
    kept: List[Dict[str, Any]], runtime: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A process a turn left behind keeps its handle and nothing else: the next
    person's turn is not its turn."""
    earlier = a_turn(S1, BOB, "token-bob")
    running(monkeypatch, earlier)
    assert (
        runtime.get(MEMORY, headers={CODE_RUN_HEADER: earlier.handle}).status_code
        == 200
    )
    # Bob's run ended; Carol's turn runs code now.
    kept.append(
        {"id": "m1", "content": "carol's", "user_id": "carol", "session_id": S3}
    )
    running(monkeypatch, a_turn(S3, CAROL, "token-carol"))
    for handle in (earlier.handle, "not-a-handle", ""):
        for method, path, body in (
            ("GET", MEMORY, None),
            ("POST", f"{MEMORY}/search", {"query": "carol"}),
            ("POST", MEMORY, {"content": "x"}),
            ("DELETE", f"{MEMORY}/m1", None),
            ("DELETE", f"{MEMORY}?count=9", None),
        ):
            refused = runtime.request(
                method, path, json=body, headers={CODE_RUN_HEADER: handle}
            )
            assert refused.status_code == 403, (handle, method, path, refused.text)
            assert refused.json()["detail"] == agent_routes.NO_SUCH_CODE_RUN
    assert [m["user_id"] for m in kept] == ["carol"]
    # With no code running at all, the same.
    running(monkeypatch)
    assert (
        runtime.get(MEMORY, headers={CODE_RUN_HEADER: earlier.handle}).status_code
        == 403
    )


@pytest.mark.parametrize(
    "more",
    [
        {"Authorization": "Bearer the-sandboxes"},
        {"Authorization": "token the-sandboxes"},
        {"X-Forwarded-For": "203.0.113.9"},
        {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors"},
        {"Origin": "http://127.0.0.1:8888"},
    ],
)
def test_a_handle_is_taken_from_a_skills_script_and_nobody_else(
    more: Dict[str, str],
    kept: List[Dict[str, Any]],
    runtime: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whatever the lock in front lets through: a credential beside it, a
    proxy's header or a browser's make the call no script's."""
    run = a_turn(S1, BOB, "token-bob")
    running(monkeypatch, run)
    refused = runtime.get(MEMORY, headers={CODE_RUN_HEADER: run.handle, **more})
    assert refused.status_code == 403, refused.text
    kept_now = runtime.post(
        MEMORY, json={"content": "x"}, headers={CODE_RUN_HEADER: run.handle, **more}
    )
    assert kept_now.status_code == 403 and kept == []


def test_a_handle_from_elsewhere_than_the_loopback_is_no_scripts(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    run = a_turn(S1, BOB, "token-bob")
    running(monkeypatch, run)
    app = FastAPI()
    app.include_router(agent_routes.router, prefix="/api/v1")
    outside = TestClient(app, client=("203.0.113.9", 50000))
    refused = outside.get(MEMORY, headers={CODE_RUN_HEADER: run.handle})
    assert refused.status_code == 403
    assert refused.json()["detail"] == agent_routes.NOT_A_SKILLS_SCRIPT


def test_a_refusal_is_said_before_an_empty_answer(
    kept: List[Dict[str, Any]], runtime: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent without memory, or an empty question: who asks is settled first."""
    running(monkeypatch, a_turn(S1, BOB, "token-bob"))
    wrong = {CODE_RUN_HEADER: "not-a-handle"}
    assert (
        runtime.get(
            "/api/v1/runtime-agents/no-memory/memory", headers=wrong
        ).status_code
        == 403
    )
    assert (
        runtime.post(f"{MEMORY}/search", json={"query": ""}, headers=wrong).status_code
        == 403
    )


# --- the pod's secret is the companion's ------------------------------------------


def test_the_pods_secret_makes_the_call_the_owners_and_any_other_is_refused(
    kept: List[Dict[str, Any]], runtime: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.agents.callers import POD_SECRET_HEADER

    kept.append(
        {"id": "m1", "content": "the owner's", "user_id": "ada", "session_id": S1}
    )
    running(monkeypatch, a_turn(S3, BOB, "token-bob"))
    monkeypatch.setattr(principal, "_PROOF", {"pod_secret": "the-companions"})
    right = runtime.get(MEMORY, headers={POD_SECRET_HEADER: "the-companions"})
    assert right.status_code == 200
    assert [m["content"] for m in right.json()["memories"]] == ["the owner's"]
    for wrong in ("anything", "", "the-companions "):
        for method, path in (("GET", MEMORY), ("DELETE", f"{MEMORY}?count=9")):
            refused = runtime.request(method, path, headers={POD_SECRET_HEADER: wrong})
            assert refused.status_code == 403, (wrong, method, refused.text)
            assert refused.json()["detail"] == agent_routes.NOT_THE_POD
    # A runtime that holds none takes no header for one.
    monkeypatch.setattr(principal, "_PROOF", {})
    assert (
        runtime.get(MEMORY, headers={POD_SECRET_HEADER: "anything"}).status_code == 403
    )
    assert len(kept) == 1


# --- outside a turn ---------------------------------------------------------------


def test_outside_a_turn_a_memory_names_its_session_or_is_refused(
    kept: List[Dict[str, Any]], skills: Skills, runtime: TestClient
) -> None:
    """A script run by hand on a person's own runtime: the owner's, in a session it names."""
    with pytest.raises(skills.module("add").MemoryRefused) as said:
        skills.run("add", "--content", "a fact")
    assert str(said.value) == agent_routes.NO_SESSION_NAMED
    assert kept == []
    named = runtime.post(MEMORY, json={"session": S1, "content": "a fact"})
    assert named.status_code == 200, named.text
    assert [(m["user_id"], m["session_id"]) for m in kept] == [("ada", S1)]


@pytest.mark.parametrize("proof", ["", "skill", "sandbox-token", "handle"])
def test_where_others_talk_to_the_agent_the_owners_memory_needs_the_owners_proof(
    proof: str,
    kept: List[Dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On a runtime that serves a deployment: a call that says nobody, or that the
    lock passed for what the sandbox holds, is never answered with the owner's."""
    from agent_runtimes.agents import own_routes

    monkeypatch.setattr(own_routes, "held_to_own_routes", lambda: True)
    kept.append(
        {"id": "m1", "content": "the owner's", "user_id": "ada", "session_id": S1}
    )
    runtime = _behind_a_lock_that_said(proof)
    for method, path, body in (
        ("GET", MEMORY, None),
        ("POST", f"{MEMORY}/search", {"query": "owner"}),
        ("POST", MEMORY, {"session": S1, "content": "x"}),
        ("DELETE", f"{MEMORY}/m1", None),
        ("DELETE", f"{MEMORY}?count=9", None),
    ):
        refused = runtime.request(method, path, json=body)
        assert refused.status_code == 409, (method, path, refused.text)
        assert refused.json()["detail"] == agent_routes.NO_TURN_RUNNING
    assert len(kept) == 1


@pytest.mark.parametrize("proof", ["owner", "pod", "runtime-token"])
def test_where_others_talk_to_the_agent_its_owner_still_reads_their_own(
    proof: str, kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.agents import own_routes

    monkeypatch.setattr(own_routes, "held_to_own_routes", lambda: True)
    kept.append(
        {"id": "m1", "content": "the owner's", "user_id": "ada", "session_id": S1}
    )
    answered = _behind_a_lock_that_said(proof).get(MEMORY)
    assert answered.status_code == 200
    assert [m["content"] for m in answered.json()["memories"]] == ["the owner's"]


def _behind_a_lock_that_said(proof: str) -> TestClient:
    """The routes, behind a lock that verified ``proof`` (`own_routes.OwnersOnly`)."""
    from agent_runtimes.agents.own_routes import PROOF_KIND_SCOPE_KEY

    app = FastAPI()
    app.include_router(agent_routes.router, prefix="/api/v1")

    class Lock:
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            scope[PROOF_KIND_SCOPE_KEY] = proof
            await self.inner(scope, receive, send)

    app.add_middleware(Lock)
    return TestClient(app, client=SANDBOX)


# --- a memory that is its runtime owner's alone ------------------------------------


class OwnersMemory(PersonsMemories):
    """A memory bound to the runtime's owner, whoever the turn is of
    (`memory.registry.runtime_memory`): not an `AgentMemory`."""


def test_a_memory_that_is_the_owners_alone_is_not_read_from_somebody_elses_turn(
    kept: List[Dict[str, Any]], runtime: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.agents import own_routes
    from agent_runtimes.memory import register_memory_backend

    register_memory_backend(AGENT, OwnersMemory(kept, "ada", "token-ada"))
    kept.append(
        {"id": "m1", "content": "the owner's", "user_id": "ada", "session_id": S1}
    )
    calls = (
        ("GET", MEMORY, None),
        ("POST", f"{MEMORY}/search", {"query": "owner"}),
        ("POST", MEMORY, {"content": "x"}),
        ("DELETE", f"{MEMORY}/m1", None),
        ("DELETE", f"{MEMORY}?count=9", None),
    )

    def refused_all(run: CodeRun) -> None:
        running(monkeypatch, run)
        for method, path, body in calls:
            refused = runtime.request(
                method, path, json=body, headers={CODE_RUN_HEADER: run.handle}
            )
            assert refused.status_code == 409, (method, path, refused.text)
            assert refused.json()["detail"] == agent_routes.OWNERS_MEMORY_ONLY

    # Somebody else's turn, or a visitor's: never the owner's memories.
    refused_all(a_turn(S3, BOB, "token-bob"))
    refused_all(a_turn(S3, Caller(kind="visitor", uid="tab-1"), ""))
    # The owner's own turn, on their own runtime: theirs.
    mine = a_turn(S2, ADA, "token-ada")
    running(monkeypatch, mine)
    read = runtime.get(MEMORY, headers={CODE_RUN_HEADER: mine.handle})
    assert [m["content"] for m in read.json()["memories"]] == ["the owner's"]
    # On a runtime that serves an agent to others, no turn reads it at all.
    monkeypatch.setattr(own_routes, "held_to_own_routes", lambda: True)
    refused_all(mine)
    assert len(kept) == 1


# --- the gate of a runtime held to its agent's routes ------------------------------


def test_the_gate_of_a_held_runtime_opens_to_a_runs_script_and_nothing_else(
    kept: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.agents.own_routes import sandbox_may_remember

    def asked(
        method: str,
        path: str,
        host: str = SANDBOX[0],
        **headers: str,
    ) -> Dict[str, Any]:
        return {
            "type": "http",
            "method": method,
            "path": path,
            "client": (host, 40000),
            "headers": [
                (name.replace("_", "-").lower().encode(), value.encode())
                for name, value in headers.items()
            ],
            "query_string": b"",
        }

    run = a_turn(S1, BOB, "token-bob")
    said = {"x_datalayer_code_run": run.handle}
    assert not sandbox_may_remember(asked("POST", MEMORY, **said))
    running(monkeypatch, run)
    for method, path in (
        ("GET", MEMORY),
        ("POST", MEMORY),
        ("POST", MEMORY + "/search"),
        ("DELETE", MEMORY + "/m1"),
        ("DELETE", MEMORY),
    ):
        assert sandbox_may_remember(asked(method, path, **said)), (method, path)
    # No handle, or a wrong one: shut.
    assert not sandbox_may_remember(asked("GET", MEMORY))
    assert not sandbox_may_remember(asked("GET", MEMORY, x_datalayer_code_run="no"))
    # What the sandbox holds opens nothing, nor a pod secret it makes up.
    assert not sandbox_may_remember(
        asked("GET", MEMORY, authorization="token the-sandboxes", **said)
    )
    assert not sandbox_may_remember(
        asked("GET", MEMORY, x_datalayer_pod_secret="anything", **said)
    )
    # A proxy's call, a browser's, or one from elsewhere is no script's.
    assert not sandbox_may_remember(
        asked("GET", MEMORY, x_forwarded_for="203.0.113.9", **said)
    )
    assert not sandbox_may_remember(
        asked("GET", MEMORY, origin="http://127.0.0.1:8888", **said)
    )
    assert not sandbox_may_remember(asked("GET", MEMORY, sec_fetch_site="none", **said))
    assert not sandbox_may_remember(asked("GET", MEMORY, host="203.0.113.9", **said))
    # Another route, or a websocket, stays shut.
    assert not sandbox_may_remember(
        asked("GET", f"/api/v1/runtime-agents/{AGENT}", **said)
    )
    assert not sandbox_may_remember(asked("PUT", MEMORY, **said))
    assert not sandbox_may_remember(
        {**asked("GET", MEMORY, **said), "type": "websocket"}
    )


# --- how a turn comes to be one whose code is running ------------------------------


def _call(tool: str) -> Any:
    return SimpleNamespace(tool_name=tool)


def test_a_turn_is_held_while_it_runs_a_script_which_is_given_its_handle(
    kept: List[Dict[str, Any]], skills: Skills, runtime: TestClient
) -> None:
    """Through the hook every agent has, as `run_skill_script` is executed: the
    handle reaches the script the way a turn's variables do
    (`context.identities.get_identity_env`), and dies with the run."""
    from agent_runtimes.context.identities import get_identity_env

    capability = CodeRunning(agent_id=AGENT)
    given: List[str] = []
    answers: List[Dict[str, Any]] = []

    def as_the_sandbox_runs_it(env: Dict[str, str], content: str) -> Dict[str, Any]:
        skills.monkeypatch.setenv(CODE_RUN_ENV, env[CODE_RUN_ENV])
        module = skills.module("add")
        skills.monkeypatch.setattr(
            module.urllib.request,
            "build_opener",
            lambda *_: _ToTheRuntime(runtime, skills.asked),
        )
        skills.monkeypatch.setattr(
            sys,
            "argv",
            [
                "add",
                "--agent",
                AGENT,
                "--runtime-url",
                "http://127.0.0.1:8765",
                "--content",
                content,
            ],
        )
        return module.main()

    async def the_script(args: Any) -> str:
        [run] = enforcement._CODE_RUNNING
        # What the executor sends the sandbox with the code (`envs=`).
        env = get_identity_env()
        assert env == {CODE_RUN_ENV: run.handle}
        given.append(env[CODE_RUN_ENV])
        answers.append(
            await asyncio.to_thread(as_the_sandbox_runs_it, env, args["content"])
        )
        return "done"

    async def reads(args: Any) -> str:
        assert enforcement._CODE_RUNNING == [] and get_identity_env() == {}
        return "read"

    async def the_turn() -> None:
        record._SESSION.set(S1)
        remember_for(BOB, "token-bob")
        said = await capability.wrap_tool_execute(
            SimpleNamespace(),  # type: ignore[arg-type]
            call=_call("run_skill_script"),
            tool_def=None,  # type: ignore[arg-type]
            args={"content": "My favourite fruit is quince"},
            handler=the_script,
        )
        assert said == "done"
        # A tool that runs no code holds nothing, and is given no handle.
        await capability.wrap_tool_execute(
            SimpleNamespace(),  # type: ignore[arg-type]
            call=_call("search_memory"),
            tool_def=None,  # type: ignore[arg-type]
            args={},
            handler=reads,
        )
        assert get_identity_env() == {}

    asyncio.run(the_turn())
    assert enforcement._CODE_RUNNING == []
    assert answers and answers[0]["added"] == 1
    assert [(m["user_id"], m["session_id"], m["asked_as"]) for m in kept] == [
        ("bob", S1, "token-bob")
    ]
    # The run ended: its handle is nobody's.
    again = runtime.get(MEMORY, headers={CODE_RUN_HEADER: given[0]})
    assert again.status_code == 403
    assert again.json()["detail"] == agent_routes.NO_SUCH_CODE_RUN


def test_each_run_has_a_handle_of_its_own() -> None:
    capability = CodeRunning(agent_id=AGENT)
    handles: List[str] = []

    async def the_code(args: Any) -> str:
        handles.append(enforcement.code_run_handle())
        return "ran"

    async def twice() -> None:
        for _ in range(2):
            await capability.wrap_tool_execute(
                SimpleNamespace(),  # type: ignore[arg-type]
                call=_call("execute_code"),
                tool_def=None,  # type: ignore[arg-type]
                args={},
                handler=the_code,
            )

    asyncio.run(twice())
    assert len(set(handles)) == 2 and all(len(handle) >= 32 for handle in handles)
    assert "handle" not in repr(a_turn(S1, BOB, "token-bob"))


def test_an_agent_with_rules_runs_one_code_run_not_two(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its rules and the hook every agent has wrap the same call: one run, with
    its rules, whichever is outside."""
    monkeypatch.setattr(enforcement, "_CODE_RUNNING", [])
    rules: Any = SimpleNamespace(agent_id=AGENT)
    seen: List[Tuple[int, Any, Any]] = []

    async def the_code(args: Any) -> str:
        [run] = enforcement._CODE_RUNNING
        seen.append((len(enforcement.code_runs()), run.rules, dict(run.passed)))
        return "ran"

    async def rules_outside() -> None:
        async with enforcement.code_run_entered(
            AGENT, SimpleNamespace(), rules, {"a": ("read",)}
        ):  # type: ignore[arg-type]
            async with enforcement.code_run_entered(AGENT, SimpleNamespace()):  # type: ignore[arg-type]
                await the_code({})
        assert enforcement._CODE_RUNNING == []

    async def rules_inside() -> None:
        async with enforcement.code_run_entered(AGENT, SimpleNamespace()):  # type: ignore[arg-type]
            async with enforcement.code_run_entered(
                AGENT, SimpleNamespace(), rules, {"a": ("read",)}
            ):  # type: ignore[arg-type]
                await the_code({})
        assert enforcement._CODE_RUNNING == []

    asyncio.run(rules_outside())
    asyncio.run(rules_inside())
    assert seen == [(1, rules, {"a": ("read",)}), (1, rules, {"a": ("read",)})]


def test_a_code_run_ends_when_its_code_fails_or_its_turn_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(enforcement, "_CODE_RUNNING", [])
    capability = CodeRunning(agent_id=AGENT)
    handles: List[str] = []

    async def fails(args: Any) -> str:
        handles.append(enforcement.code_run_handle())
        raise RuntimeError("the script failed")

    async def never_ends(args: Any) -> str:
        handles.append(enforcement.code_run_handle())
        await asyncio.Event().wait()
        return "never"

    async def wrapped(handler: Any) -> Any:
        return await capability.wrap_tool_execute(
            SimpleNamespace(),  # type: ignore[arg-type]
            call=_call("execute_code"),
            tool_def=None,  # type: ignore[arg-type]
            args={},
            handler=handler,
        )

    async def the_turns() -> None:
        with pytest.raises(RuntimeError):
            await wrapped(fails)
        assert enforcement._CODE_RUNNING == []
        # A turn stopped while its code runs: cancelled, not failed.
        turn = asyncio.get_running_loop().create_task(wrapped(never_ends))
        while len(handles) < 2:
            await asyncio.sleep(0)
        assert len(enforcement._CODE_RUNNING) == 1
        assert enforcement.code_run_of(handles[1]) is not None
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn
        assert enforcement._CODE_RUNNING == []

    asyncio.run(the_turns())
    assert all(enforcement.code_run_of(handle) is None for handle in handles)


def test_every_agent_is_given_the_hook_that_holds_its_code_runs() -> None:
    from agent_runtimes.capabilities.factory import build_default_choice_guardrails

    [held] = [
        capability
        for capability in build_default_choice_guardrails(agent_id="any-agent")
        if isinstance(capability, CodeRunning)
    ]
    assert held.agent_id == "any-agent"


# --- its memory is looked up by the agent's name -----------------------------------


def test_an_agents_memory_is_found_by_its_name_on_the_runtime_never_its_key(
    kept: List[Dict[str, Any]],
) -> None:
    """What the memory routes and a paused session look it up by (`default`
    on a Datalayer runtime); its key says where its memories are kept."""
    backend = get_memory_backend(AGENT)
    assert isinstance(backend, AgentMemory) and backend.key == KEY
    assert get_memory_backend(KEY) is None
    with pytest.raises(ValueError, match="its name on this runtime"):
        app_memory_capability(KEY, register_as="")
