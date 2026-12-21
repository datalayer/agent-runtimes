# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's memories outlive its runtime, and the runtime holds no database credential.

Pausing an agent stops its runtime; resuming it launches a new one, with a
new uid, for the same agent, user and session: memory belongs to the session
it was made in, so the resumed session reads back what it was told, and
another session of the agent reads none of it. On a Datalayer runtime the memories are
kept by the runtimes service (``/api/runtimes/v1/memories``), asked with the
runtime's token: the service decides whose they are from the token, under the
agent's own id — its agentspec's, never the runtime's — so the new runtime
reads back what the old one was told, and another user reads none of it. No
Mem0 store, and no PostgreSQL credential, is ever made on the runtime.

Here the runtimes service is a small HTTP server keeping its rows by the
person its tokens name; its SQL is tested in the services repository.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, Iterator, List
from urllib.parse import parse_qs, urlparse

import pytest

from agent_runtimes.agents import record
from agent_runtimes.capabilities.factory import build_capabilities_from_agent_spec
from agent_runtimes.memory import (
    MemoryCapability,
    create_memory_backend,
    get_memory_backend,
)
from agent_runtimes.memory import config as memory_config
from agent_runtimes.memory.config import MemoryNotConfigured
from agent_runtimes.memory.datalayer_backend import DatalayerMemory

BRAND_FACT = "Our brand voice is playful and we never use emojis."

#: The session the turns run in, and another of the same agent (their ULIDs).
S1 = "01KS0000000000000000000001"
S2 = "01KS0000000000000000000002"


@pytest.fixture(autouse=True)
def in_session() -> Iterator[None]:
    """Every turn here runs in session S1.

    Yields
    ------
    None
        While the test runs.
    """
    token = record._SESSION.set(S1)
    yield
    record._SESSION.reset(token)


# ── The runtimes service, keeping each person's memories by their token ──


class _Memories(BaseHTTPRequestHandler):
    """``/api/runtimes/v1/memories`` as the runtimes service answers it."""

    rows: Dict[str, Dict[str, Any]] = {}
    asked: List[Dict[str, Any]] = []

    def _person(self) -> str:
        bearer = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        return bearer.removeprefix("token-") if bearer.startswith("token-") else ""

    def _answer(self, status: int, body: Dict[str, Any]) -> None:
        encoded = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length)) if length else {}

    def _route(self, method: str) -> None:
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        person = self._person()
        self.asked.append({"method": method, "path": url.path, "person": person})
        if not person:
            return self._answer(401, {"detail": "Invalid authentication token"})
        mine = [row for row in self.rows.values() if row["user_id"] == person]
        base = "/api/runtimes/v1/memories"
        if method == "POST" and url.path == base:
            body = self._body()
            row = {
                "id": str(uuid.uuid4()),
                "memory": body["content"],
                "user_id": person,
                "agent_id": body["agent_id"],
                "session_id": body["session_id"],
                "metadata": body.get("metadata") or {},
                "created_at": f"{time.time():.6f}",
            }
            self.rows[row["id"]] = row
            return self._answer(200, {"memory": row})
        if method == "POST" and url.path == base + "/search":
            body = self._body()
            words = {w.strip(".,?").lower() for w in body["query"].split()}
            found = [
                {**row, "score": 1.0}
                for row in mine
                if row["agent_id"] == body["agent_id"]
                and body["session_id"] in (None, row["session_id"])
                and words & {w.strip(".,?").lower() for w in row["memory"].split()}
            ]
            return self._answer(200, {"results": found[: body.get("limit", 10)]})
        if method == "GET" and url.path == base:
            listed = [
                row
                for row in mine
                if row["agent_id"] == query.get("agent_id")
                and query.get("session_id") in (None, row["session_id"])
            ]
            return self._answer(200, {"memories": listed})
        if method == "DELETE" and url.path.startswith(base + "/"):
            memory_id = url.path.rsplit("/", 1)[1]
            found_row = self.rows.get(memory_id)
            if found_row is None or found_row["user_id"] != person:
                return self._answer(404, {"detail": "not found"})
            del self.rows[memory_id]
            return self._answer(200, {"forgotten": 1})
        return self._answer(404, {"detail": "no such route"})

    def do_GET(self) -> None:  # noqa: N802 - the handler's name
        self._route("GET")

    def do_POST(self) -> None:  # noqa: N802 - the handler's name
        self._route("POST")

    def do_DELETE(self) -> None:  # noqa: N802 - the handler's name
        self._route("DELETE")

    def log_message(self, *args: Any) -> None:
        return


@pytest.fixture()
def runtimes_service(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[_Memories]]:
    _Memories.rows = {}
    _Memories.asked = []
    server = HTTPServer(("127.0.0.1", 0), _Memories)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv(
        "DATALAYER_RUNTIMES_URL", f"http://127.0.0.1:{server.server_address[1]}"
    )
    yield _Memories
    server.shutdown()


# ── A Datalayer runtime: inference through ai-inference, its token given ──


@pytest.fixture()
def datalayer_runtime(
    monkeypatch: pytest.MonkeyPatch, runtimes_service: type[_Memories]
) -> Dict[str, str]:
    """A runtime routing its inference through ai-inference, its owner's token given."""
    from agent_runtimes.models import models, offered

    token = {"value": "token-user-ada"}
    monkeypatch.setattr(models, "effective_inference_provider", lambda: "datalayer")
    monkeypatch.setattr(offered, "inference_token", lambda: token["value"])
    for name in ("URI", "PASSWORD", "USER", "HOST"):
        monkeypatch.delenv(f"DATALAYER_POSTGRESQL_AGENT_MEMORIES_{name}", raising=False)
    monkeypatch.delenv("AGENT_RUNTIMES_MEM0_CONFIG_JSON", raising=False)
    return token


def test_a_runtime_resolves_no_mem0_store_of_its_own(
    datalayer_runtime: Dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Even told of a database, a Datalayer runtime makes no store of its own.
    monkeypatch.setenv(
        "DATALAYER_POSTGRESQL_AGENT_MEMORIES_URI", "postgres://mem0:x@pg.test:5432/mem0"
    )
    with pytest.raises(MemoryNotConfigured, match="through the runtimes service"):
        memory_config.resolve_mem0_config("u1", "marketer")


def test_a_runtime_s_memory_is_the_runtimes_service_s(
    datalayer_runtime: Dict[str, str],
) -> None:
    backend = create_memory_backend("mem0", user_id="user-ada", agent_id="marketer")
    assert isinstance(backend, DatalayerMemory)
    # And what a runtime on Kubernetes once kept in a local file.
    backend = create_memory_backend("sqlite", user_id="user-ada", agent_id="marketer")
    assert isinstance(backend, DatalayerMemory)


def test_a_runtime_without_its_token_is_refused(
    datalayer_runtime: Dict[str, str], runtimes_service: type[_Memories]
) -> None:
    datalayer_runtime["value"] = ""
    backend = create_memory_backend("mem0", user_id="user-ada", agent_id="marketer")
    with pytest.raises(MemoryNotConfigured, match="no token"):
        asyncio.run(backend.search("voice", session=S1))
    assert runtimes_service.asked == []


def test_a_runtime_nobody_was_named_the_owner_of_keeps_no_memories(
    datalayer_runtime: Dict[str, str],
) -> None:
    # Every user's memories would meet under the one id a runtime falls back to.
    with pytest.raises(MemoryNotConfigured, match="not told whose it is"):
        create_memory_backend("mem0", user_id="default", agent_id="marketer")


def test_off_datalayer_the_local_defaults_stay(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_runtimes.models import models

    monkeypatch.setattr(models, "effective_inference_provider", lambda: "local")
    monkeypatch.delenv("DATALAYER_POSTGRESQL_AGENT_MEMORIES_URI", raising=False)
    monkeypatch.delenv("DATALAYER_POSTGRESQL_AGENT_MEMORIES_PASSWORD", raising=False)
    monkeypatch.delenv("AGENT_RUNTIMES_MEM0_CONFIG_JSON", raising=False)
    monkeypatch.setenv("AGENT_RUNTIMES_MEM0_BACKEND", "auto")
    resolved = memory_config.resolve_mem0_config("u1", "a1")
    assert resolved is not None and "embedder" not in resolved


#: The catalogue agents that keep the person's memories across a pause: the
#: Marketer and the Crawler.
REMEMBERING_AGENTS = ["marketer", "crawler"]


def _spec(agent_spec_id: str = "marketer") -> Any:
    from agent_runtimes.routes.agents import get_library_agent_spec

    spec = get_library_agent_spec(agent_spec_id)
    assert spec is not None
    return spec


def _marketer() -> Any:
    return _spec("marketer")


def _runtime(
    monkeypatch: pytest.MonkeyPatch,
    runtime_uid: str,
    user_uid: str,
    agent_spec_id: str = "marketer",
) -> MemoryCapability:
    """An agent's memory on a runtime launched for a user: its agent is `default`."""
    monkeypatch.setenv("DATALAYER_RUNTIME_ID", runtime_uid)
    monkeypatch.setenv("DATALAYER_USER_UID", user_uid)
    # The token the platform gives the runtime: its owner's.
    from agent_runtimes.models import offered

    monkeypatch.setattr(offered, "inference_token", lambda: f"token-{user_uid}")
    monkeypatch.delenv("AGENT_RUNTIMES_MEMORY_USER_ID", raising=False)
    monkeypatch.delenv("DATALAYER_USER_HANDLE", raising=False)
    capabilities = build_capabilities_from_agent_spec(
        _spec(agent_spec_id),
        agent_id="default",
        model="bedrock:us.anthropic.claude-sonnet-4-6",
    )
    [memory] = [c for c in capabilities if isinstance(c, MemoryCapability)]
    assert get_memory_backend("default") is memory.backend
    return memory


def _tool(memory: MemoryCapability, name: str) -> Any:
    toolset = memory.get_toolset()
    assert toolset is not None
    return toolset.tools[name].function


def test_the_marketer_s_spec_carries_mem0() -> None:
    from agent_runtimes.specs.catalogue import get_catalogue_agent

    assert _marketer().memory == "mem0"
    app = get_catalogue_agent("marketer")
    assert app is not None and app.memory == "mem0"


@pytest.mark.parametrize("agent_spec_id", REMEMBERING_AGENTS)
def test_the_agent_s_spec_carries_mem0(agent_spec_id: str) -> None:
    assert _spec(agent_spec_id).memory == "mem0"


@pytest.mark.parametrize("agent_spec_id", REMEMBERING_AGENTS)
def test_the_agent_can_list_and_forget_what_it_remembers(agent_spec_id: str) -> None:
    # The datalayer-memory skills, the Marketer's as the Crawler's.
    skills = {str(skill).split(":", 1)[0] for skill in _spec(agent_spec_id).skills}
    for skill in (
        "datalayer-memory-add",
        "datalayer-memory-search",
        "datalayer-memory-list",
        "datalayer-memory-delete",
    ):
        assert skill in skills


@pytest.mark.parametrize("agent_spec_id", REMEMBERING_AGENTS)
def test_a_resumed_agent_reads_back_what_it_was_told_before_its_pause(
    datalayer_runtime: Dict[str, str],
    runtimes_service: type[_Memories],
    monkeypatch: pytest.MonkeyPatch,
    agent_spec_id: str,
) -> None:
    before = _runtime(
        monkeypatch, "01runtimebeforepause000000", "user-ada", agent_spec_id
    )
    said = asyncio.run(_tool(before, "remember")(BRAND_FACT))
    assert said == "Stored in memory."
    [row] = runtimes_service.rows.values()
    # Kept under the user the token names and the agent's own id: nothing of the runtime's.
    assert (row["user_id"], row["agent_id"], row["session_id"]) == (
        "user-ada",
        agent_spec_id,
        S1,
    )
    assert "01runtimebeforepause000000" not in json.dumps(row)

    # Paused: the runtime stops, its process with it.
    asyncio.run(before.backend.close())

    after = _runtime(
        monkeypatch, "01runtimeafterresume000000", "user-ada", agent_spec_id
    )
    assert after.backend is not before.backend
    answer = asyncio.run(_tool(after, "search_memory")("What is the brand voice?"))
    assert BRAND_FACT in answer
    listed = asyncio.run(after.backend.list_all(session=S1))
    assert [entry["content"] for entry in listed] == [BRAND_FACT]
    # Another session of the same agent reads none of it.
    token = record._SESSION.set(S2)
    try:
        assert asyncio.run(_tool(after, "search_memory")("brand voice")) == (
            "No relevant memories found."
        )
    finally:
        record._SESSION.reset(token)


def test_another_user_reads_none_of_it(
    datalayer_runtime: Dict[str, str],
    runtimes_service: type[_Memories],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ada = _runtime(monkeypatch, "01runtimeofada0000000000000", "user-ada")
    asyncio.run(_tool(ada, "remember")(BRAND_FACT))
    [memory_id] = runtimes_service.rows

    bob = _runtime(monkeypatch, "01runtimeofbob0000000000000", "user-bob")
    assert asyncio.run(_tool(bob, "search_memory")("brand voice")) == (
        "No relevant memories found."
    )
    assert asyncio.run(bob.backend.list_all()) == []
    # Nor by its id: not forgotten across people.
    assert asyncio.run(bob.backend.forget(memory_id)) is False
    assert runtimes_service.rows[memory_id]["memory"] == BRAND_FACT


def test_another_agent_of_the_same_user_reads_none_of_it(
    datalayer_runtime: Dict[str, str],
) -> None:
    marketer = create_memory_backend("mem0", user_id="user-ada", agent_id="marketer")
    other = create_memory_backend(
        "mem0", user_id="user-ada", agent_id="worker-researcher"
    )
    asyncio.run(marketer.add([{"role": "user", "content": BRAND_FACT}], session=S1))
    assert asyncio.run(other.search("brand voice", session=S1)) == []
    assert len(asyncio.run(marketer.search("brand voice", session=S1))) == 1


def test_the_renewed_token_is_the_one_asked_with(
    datalayer_runtime: Dict[str, str], runtimes_service: type[_Memories]
) -> None:
    backend = create_memory_backend("mem0", user_id="user-ada", agent_id="marketer")
    asyncio.run(backend.add([{"role": "user", "content": BRAND_FACT}], session=S1))
    datalayer_runtime["value"] = "token-user-ada-renewed"
    asyncio.run(backend.search("voice", session=S1))
    assert [asked["person"] for asked in runtimes_service.asked] == [
        "user-ada",
        "user-ada-renewed",
    ]


def test_a_runtime_that_cannot_keep_memories_tells_the_model_why(
    datalayer_runtime: Dict[str, str],
    runtimes_service: type[_Memories],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    memory = _runtime(monkeypatch, "01runtimewithnotoken0000000", "user-ada")
    from agent_runtimes.models import offered

    monkeypatch.setattr(offered, "inference_token", lambda: "")
    said = asyncio.run(_tool(memory, "remember")(BRAND_FACT))
    assert "no token" in said
    assert runtimes_service.rows == {}
