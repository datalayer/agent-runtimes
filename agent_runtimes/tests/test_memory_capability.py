# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Tests for the in-repo memory capability."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Iterator

import pytest

from agent_runtimes.agents import record
from agent_runtimes.memory import (
    NO_SESSION,
    EphemeralMemory,
    MemoryCapability,
    build_memory_capability,
    get_memory_backend,
    session_of,
)
from agent_runtimes.memory.config import MemoryNotConfigured

#: Two sessions of one agent: their ULIDs.
S1 = "01KS0000000000000000000001"
S2 = "01KS0000000000000000000002"
AGENT = "01KA0000000000000000000001"


@pytest.fixture()
def in_session() -> Iterator[None]:
    """The run under way is in session S1.

    Yields
    ------
    None
        While the test runs.
    """
    token = record._SESSION.set(S1)
    yield
    record._SESSION.reset(token)


def _tool(cap: MemoryCapability, name: str):
    toolset = cap.get_toolset()
    assert toolset is not None
    return toolset.tools[name].function


def test_build_returns_none_for_ephemeral() -> None:
    assert build_memory_capability(None) is None
    assert build_memory_capability("ephemeral") is None


def test_build_returns_capability_for_mem0() -> None:
    cap = build_memory_capability("mem0", user_id="u1", agent_id="a1")
    assert isinstance(cap, MemoryCapability)


def test_capability_registers_backend_by_agent_id() -> None:
    backend = EphemeralMemory()
    MemoryCapability(backend=backend, agent_id="agent-mem-1")
    assert get_memory_backend("agent-mem-1") is backend


@pytest.mark.asyncio
async def test_list_all_returns_recent_entries() -> None:
    backend = EphemeralMemory()
    await backend.add([{"role": "user", "content": "first fact"}], session=S1)
    await backend.add([{"role": "user", "content": "second fact"}], session=S1)
    entries = await backend.list_all()
    contents = [entry["content"] for entry in entries]
    assert "first fact" in contents
    assert "second fact" in contents


@pytest.mark.asyncio
async def test_retrieval_injects_stored_memory(in_session: None) -> None:
    backend = EphemeralMemory()
    await backend.add(
        [{"role": "user", "content": "the user prefers dark mode"}], session=S1
    )
    cap = MemoryCapability(backend=backend)
    ctx = SimpleNamespace(prompt="dark mode", run_id="run-1")

    await cap.before_run(ctx)
    instructions = cap.get_instructions()
    text = await instructions(ctx)
    assert "dark mode" in text.lower()


@pytest.mark.asyncio
async def test_after_run_persists_turn_and_clears_cache(in_session: None) -> None:
    backend = EphemeralMemory()
    cap = MemoryCapability(backend=backend, auto_store=True)
    ctx = SimpleNamespace(prompt="remember blue", run_id="run-2")

    await cap.before_run(ctx)
    result = SimpleNamespace(output="stored blue")
    returned = await cap.after_run(ctx, result=result)
    assert returned is result

    # The user prompt and assistant answer are now searchable.
    stored = await backend.search("blue", session=S1)
    contents = " ".join(entry["content"] for entry in stored)
    assert "remember blue" in contents
    assert "stored blue" in contents

    # Cache for the run is cleared so later requests get no stale context.
    instructions = cap.get_instructions()
    assert await instructions(ctx) == ""


@pytest.mark.asyncio
async def test_no_persistence_when_auto_store_disabled(in_session: None) -> None:
    backend = EphemeralMemory()
    cap = MemoryCapability(backend=backend, auto_store=False)
    ctx = SimpleNamespace(prompt="do not store", run_id="run-3")

    result = SimpleNamespace(output="answer")
    await cap.after_run(ctx, result=result)

    assert await backend.search("store", session=S1) == []


@pytest.mark.asyncio
async def test_no_auto_store_by_default(in_session: None) -> None:
    backend = EphemeralMemory()
    cap = MemoryCapability(backend=backend)
    ctx = SimpleNamespace(prompt="my colour is blue", run_id="run-4")

    result = SimpleNamespace(output="Nice, I've remembered that!")
    await cap.after_run(ctx, result=result)

    # Verbatim turns are not stored; only the remember tool persists facts.
    assert await backend.list_all() == []


def test_a_session_is_named_by_its_ulid_or_its_address() -> None:
    assert session_of(S1.lower()) == S1
    assert session_of(f"{AGENT}:{S1}") == S1
    with pytest.raises(MemoryNotConfigured, match="outside a session"):
        session_of("")
    with pytest.raises(MemoryNotConfigured, match="outside a session"):
        session_of(None)


@pytest.mark.asyncio
async def test_a_session_reads_its_own_memories_only() -> None:
    """Memory belongs to the session it was made in."""
    backend = EphemeralMemory()
    await backend.add([{"role": "user", "content": "tea in session one"}], session=S1)
    await backend.add([{"role": "user", "content": "tea in session two"}], session=S2)
    assert [e["content"] for e in await backend.search("tea", session=S1)] == [
        "tea in session one"
    ]
    assert [e["content"] for e in await backend.list_all(session=S2)] == [
        "tea in session two"
    ]
    # Listed without a session: every session's, each with its own.
    assert {e["session_id"] for e in await backend.list_all()} == {S1, S2}
    with pytest.raises(TypeError):
        await backend.add([{"role": "user", "content": "x"}])  # type: ignore[call-arg]
    with pytest.raises(MemoryNotConfigured):
        await backend.add([{"role": "user", "content": "x"}], session="")


@pytest.mark.asyncio
async def test_the_tools_remember_in_the_runs_session() -> None:
    backend = EphemeralMemory()
    cap = MemoryCapability(backend=backend)
    remember, search = _tool(cap, "remember"), _tool(cap, "search_memory")

    # Outside a session nothing is remembered, and the model is told why.
    assert await remember("I like green tea") == NO_SESSION
    assert await search("tea") == NO_SESSION
    assert await backend.list_all() == []

    token = record._SESSION.set(S1)
    try:
        assert await remember("I like green tea") == "Stored in memory."
        assert "green tea" in await search("tea")
    finally:
        record._SESSION.reset(token)
    token = record._SESSION.set(S2)
    try:
        # Another session of the same agent does not see it.
        assert await search("tea") == "No relevant memories found."
        ctx = SimpleNamespace(prompt="tea", run_id="run-s2")
        await cap.before_run(ctx)
        assert await cap.get_instructions()(ctx) == ""
    finally:
        record._SESSION.reset(token)
    assert [e["session_id"] for e in await backend.list_all()] == [S1]


def test_tools_absent_when_disabled() -> None:
    cap = MemoryCapability(backend=EphemeralMemory(), expose_tools=False)
    assert cap.get_toolset() is None


def test_tools_present_when_enabled() -> None:
    cap = MemoryCapability(backend=EphemeralMemory())
    toolset = cap.get_toolset()
    assert toolset is not None
    tool_names = set(getattr(toolset, "tools", {}).keys())
    assert {"search_memory", "remember"} <= tool_names


def test_build_forwards_memory_config(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class FakeBackend(EphemeralMemory):
        pass

    def _fake_create(
        memory_type: str | None,
        user_id: str = "default",
        agent_id: str | None = None,
        config: dict[str, object] | None = None,
    ) -> FakeBackend:
        seen["memory_type"] = memory_type
        seen["user_id"] = user_id
        seen["agent_id"] = agent_id
        seen["config"] = config
        return FakeBackend()

    monkeypatch.setattr(
        "agent_runtimes.memory.capability.create_memory_backend", _fake_create
    )

    cfg = {
        "vector_store": {
            "provider": "faiss",
            "config": {"path": "/tmp/mem0/faiss", "collection_name": "u2_a2"},
        }
    }
    cap = build_memory_capability("mem0", user_id="u2", agent_id="a2", config=cfg)
    assert isinstance(cap, MemoryCapability)
    assert seen["memory_type"] == "mem0"
    assert seen["user_id"] == "u2"
    assert seen["agent_id"] == "a2"
    assert seen["config"] == cfg
