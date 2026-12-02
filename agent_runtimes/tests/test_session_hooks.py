# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The `session.hook` point and its first two hooks.

Each operation reaches every hook with the session and its facts; a hook
that refuses stops the operation with its sentence, one that fails stops it
naming the hook; the audit hook writes the record's rows, the OTEL hook a
span per operation under the session's trace.
"""

from __future__ import annotations

import asyncio
import contextvars
from dataclasses import dataclass, field
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient
from reactor import PluginManifest, PluginPlatform, hookimpl

from agent_runtimes.agents import plugins as runtime_plugins
from agent_runtimes.agents.record import AgentRecorder
from agent_runtimes.agents.session_hooks import (
    AuditHook,
    HookFailed,
    OtelHook,
    fire,
    hooks,
)
from agent_runtimes.plugins import host
from agent_runtimes.plugins.points import HOOK_EVENTS, SESSION_HOOKS, HookRefused
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)


class Seen:
    def __init__(self) -> None:
        self.events: List[tuple[str, str, Dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("on_"):
            return lambda session, facts: self.events.append(
                (name[3:], session.uid, dict(facts))
            )
        raise AttributeError(name)


class Refusing:
    name = "iam-sharing"

    async def on_end(self, session: Any, facts: Dict[str, Any]) -> None:
        raise HookRefused(
            403,
            f"Session {session.uid} is shared with two people: only its owner ends it.",
        )


class Failing:
    name = "broken"

    def on_export(self, session: Any, facts: Dict[str, Any]) -> None:
        raise RuntimeError("the audit store is down")


def _platform(*plugins: tuple[str, Any, str]) -> PluginPlatform:
    platform = PluginPlatform(extension_group="agent-runtimes.tests.extensions")

    for name, hook, cid in plugins:

        class Contributing:
            def __init__(self, hook: Any, cid: str) -> None:
                self.hook, self.cid = hook, cid

            @hookimpl
            def provide_contributions(self, contributions: Any) -> None:
                contributions.contribute(
                    SESSION_HOOKS, self.hook, contribution_id=self.cid, order=-1
                )

        platform.register_plugin(
            PluginManifest(name=name, version="0.0.1"), Contributing(hook, cid)
        )
    host.session_platform(platform, discover_installed=False)
    return platform


@dataclass
class Fake:
    uid: str = "session-h001"
    agent_id: str = "notes-assistant"
    recorder: Any = None
    _facts: Dict[str, Any] = field(default_factory=dict)

    def facts(self) -> Dict[str, Any]:
        return dict(self._facts)


def test_each_operation_reaches_its_hook_in_order() -> None:
    seen = Seen()
    platform = _platform(("seeing", seen, "seeing"))
    assert [getattr(h, "name", "") for h in hooks(platform)] == ["", "audit", "otel"]
    for event in HOOK_EVENTS:
        asyncio.run(fire(event, Fake(recorder=None), {"n": 1}, platform))
    assert [e for e, _, _ in seen.events] == list(HOOK_EVENTS)
    with pytest.raises(ValueError, match="There is no session operation 'rename'"):
        asyncio.run(fire("rename", Fake(), {}, platform))


def test_a_refusing_hook_stops_the_operation_with_its_sentence_on_the_route(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = _platform(("iam-sharing", Refusing(), "iam-sharing"))
    monkeypatch.setattr(runtime_plugins, "PLATFORM", platform)
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    events_of(
        remote.post(
            S(),
            headers=as_("ada"),
            json={
                "agentspec_uid": "app-1",
                "version": 3,
                "opener": "One",
                "session_uid": uid("session-h002"),
            },
        )
    )
    refused = remote.delete(f"{S()}/{uid('session-h002')}", headers=as_("ada"))
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        f"Session {uid('session-h002')} is shared with two people: only its owner ends it.",
    )
    assert (
        remote.get(f"{S()}/{uid('session-h002')}", headers=as_("ada")).json()["state"]
        == "open"
    )


def test_a_failing_hook_stops_the_operation_naming_it() -> None:
    platform = _platform(("broken", Failing(), "broken"))
    with pytest.raises(
        HookFailed,
        match="The hook broken refused on_export by failing: RuntimeError: the audit store is down",
    ):
        asyncio.run(fire("export", Fake(), {}, platform))


def test_the_audit_hook_writes_the_rows_and_the_otel_hook_a_span_each(
    runtime: Runtime,  # noqa: F811 - the fixture
) -> None:
    from agent_runtimes.agents.loading import load_agent

    recorder = AgentRecorder(app=load_agent(ASSISTANT), agentspec_uid="app-1")
    recorder.opened(uid("session-h003"), "ada")
    session = Fake(
        uid=uid("session-h003"),
        recorder=recorder,
        _facts={"agent": "a", "harness": None},
    )
    audit, otel = AuditHook(), OtelHook(spans=[])
    swap = {
        "from_agent": "a",
        "to_agent": "b",
        "from_harness": "claude-code",
        "to_harness": "codex",
        "at_turn": 4,
        "said": "S",
        "carried": {"turns": 4},
        "dropped": {"allow_always": 1},
    }

    def rows_written() -> None:
        audit.on_swap(session, swap)
        audit.on_fork(session, {"to": uid("session-h004"), "at": 2})
        audit.on_export(session, {"by": "ada", "messages": 9})
        audit.on_import(session, {"by": "bob", "source": "elsewhere", "messages": 3})

    # In a context of their own: the session a row is written under is not
    # left as the current one for what runs after.
    contextvars.copy_context().run(rows_written)
    asyncio.run(recorder.flush(uid("session-h003")))
    entries = recorder.entries_of(uid("session-h003"))
    rows = {e["kind"]: e["payload"] for e in entries}
    assert (
        rows["swapped"]["said"] == "S"
        and rows["swapped"]["agent"] == "b"
        and rows["swapped"]["at_turn"] == 4
    )
    assert rows["forked"] == {"to": uid("session-h004"), "at": 2}
    assert rows["exported"] == {"by": "ada", "messages": 9}
    assert rows["imported"] == {"by": "bob", "source": "elsewhere", "messages": 3}
    [imported] = [e for e in entries if e["kind"] == "imported"]
    assert imported["summary"] == "Imported 3 messages from elsewhere"
    for event in HOOK_EVENTS:
        asyncio.run(
            fire(
                event,
                session,
                {"at_turn": 1, "carried": {"x": 1}},
                _platform(("otel-test", otel, "otel-test")),
            )
        )
    assert otel.spans is not None
    assert [s["name"] for s in otel.spans] == [f"session.{e}" for e in HOOK_EVENTS]
    assert (
        otel.spans[0]["session"] == uid("session-h003")
        and otel.spans[0]["session.at_turn"] == 1
        and otel.spans[0]["session.carried"] == '{"x": 1}'
    )
