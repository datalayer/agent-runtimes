# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Sessions as a capability on one Agent: addresses, the file and memory
stores (a fork shares history, a lost race is a conflict, a delete leaves
nothing, a local session is written from its first turn), `sessions.run` and the save hook, export and import, the agents'
ULIDs kept on the machine.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, List

import pytest
from pydantic_ai import Agent
from pydantic_ai.conversation_store import ConversationConflict
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.sessions import (
    CLOUD,
    LOCAL,
    FileConversationStore,
    MemoryConversationStore,
    NotAnAddress,
    SessionsCapability,
    SessionsRefused,
    address_of,
    agents,
    is_address,
    parse_address,
)
from agent_runtimes.sessions.stores import ENTRIES_FILE, RECORDS_FILE
from agent_runtimes.utils.ulid import new_ulid

AGENT = new_ulid()


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


class Echo:
    """A model that says how many turns it has heard, and keeps the last prompt."""

    def __init__(self) -> None:
        self.heard: List[str] = []

    def __call__(self, messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        prompts = [
            part.content
            for message in messages
            for part in getattr(message, "parts", [])
            if isinstance(part, UserPromptPart) and isinstance(part.content, str)
        ]
        self.heard.append(prompts[-1] if prompts else "")
        return ModelResponse(parts=[TextPart(f"Turn {len(prompts)}: {prompts[-1]}")])


def _agent(sessions: SessionsCapability) -> tuple[Agent, Echo]:
    model = Echo()
    return Agent(FunctionModel(model), capabilities=[sessions]), model


# --- addresses -----------------------------------------------------------------


def test_an_address_is_two_ulids_compared_case_insensitively() -> None:
    session = new_ulid()
    parsed = parse_address(f"{AGENT.lower()}:{session.lower()}")
    assert (parsed.agent_uid, parsed.session_uid) == (AGENT, session)
    assert str(parsed) == address_of(AGENT, session)
    assert is_address(f"{AGENT}:{session}")
    for wrong in ("", AGENT, f"{AGENT}:s-1", "a:b", f"{AGENT}:{session}:more"):
        assert not is_address(wrong)
        with pytest.raises(NotAnAddress):
            parse_address(wrong)


# --- the stores -----------------------------------------------------------------


@pytest.fixture()
def folder(tmp_path: Path) -> Path:
    return tmp_path / "sessions" / AGENT


def test_the_file_store_keeps_each_message_once_and_a_fork_shares_them(
    folder: Path,
) -> None:
    sessions = SessionsCapability(
        AGENT, store=FileConversationStore(folder), locality=LOCAL
    )
    agent, _ = _agent(sessions)
    opened = _run(sessions.open(scope="ada", name="Billing"))
    assert opened.locality == LOCAL and opened.state == "open" and opened.turns == 0
    _run(sessions.run(opened.address, "One"))
    _run(sessions.run(opened.address, "Two"))
    forked = _run(sessions.fork(opened.address))
    assert forked.session_uid != opened.session_uid
    assert forked.forked_from == opened.session_uid
    assert forked.turns == 2 and forked.name == "Billing"
    # Four messages (two turns), stored once, read by the fork and the source alike.
    lines = [
        line
        for line in (folder / ENTRIES_FILE).read_text().splitlines()
        if line.strip()
    ]
    assert len(lines) == 4
    assert len(_run(sessions.conversation(forked.address)).messages) == 4
    # The fork goes its own way: its turn is not the source's.
    _run(sessions.run(forked.address, "Three"))
    assert _run(sessions.get(forked.address)).turns == 3
    assert _run(sessions.get(opened.address)).turns == 2
    assert len(_run(sessions.conversation(opened.address)).messages) == 4
    # Another store over the same folder reads the same.
    again = SessionsCapability(AGENT, store=FileConversationStore(folder))
    listed = _run(again.list(scope="ada"))
    assert {one.session_uid for one in listed} == {
        opened.session_uid,
        forked.session_uid,
    }
    assert listed[0].session_uid == forked.session_uid  # the most recently active first


def test_a_local_session_is_written_from_its_first_turn_not_as_it_opens(
    folder: Path,
) -> None:
    # A runtime's store; another over the same folder is what `agent sessions ls` reads.
    sessions = SessionsCapability(
        AGENT,
        store=FileConversationStore(folder, from_first_message=True),
        locality=LOCAL,
    )
    agent, _ = _agent(sessions)
    another = SessionsCapability(AGENT, store=FileConversationStore(folder))
    # Opened, renamed, given details, paused: the process that opened it reads it as any
    # other, and nothing of it is on the machine (what `agent sessions ls` reads).
    opened = _run(sessions.open(scope="ada", name="Session 1"))
    left = _run(sessions.open(scope="ada"))
    assert _run(sessions.rename(opened.address, "Billing")).name == "Billing"
    assert _run(sessions.set_details(opened.address, state="paused")).state == "paused"
    assert _run(sessions.set_details(opened.address, state="open")).state == "open"
    assert len(_run(sessions.conversation(opened.address)).messages) == 0
    assert {one.session_uid for one in _run(sessions.list(scope="ada"))} == {
        opened.session_uid,
        left.session_uid,
    }
    assert not (folder / RECORDS_FILE).exists() and not (folder / ENTRIES_FILE).exists()
    assert _run(another.list()) == []
    assert _run(another.find(opened.address)) is None
    # The same uid cannot be opened twice meanwhile.
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.open(scope="ada", session_uid=opened.session_uid))
    assert refused.value.status == 409
    # Its first turn writes it, with the title and the details it was given before.
    _run(sessions.run(opened.address, "One"))
    [kept] = _run(another.list())
    assert (kept.session_uid, kept.name, kept.turns, kept.state) == (
        opened.session_uid,
        "Billing",
        1,
        "open",
    )
    assert kept.opened_at == opened.opened_at and kept.scope == "ada"
    assert len(_run(another.conversation(opened.address)).messages) == 2
    # One opened and left is deleted as any other, and never reached the files.
    assert _run(sessions.delete(left.address))["messages"] == []
    assert [one.session_uid for one in _run(sessions.list())] == [opened.session_uid]
    assert list(json.loads((folder / RECORDS_FILE).read_text())) != []
    assert left.session_uid not in (folder / RECORDS_FILE).read_text()
    # The CLI's own store writes what it is asked to open at once (`agent sessions new`).
    asked = _run(another.open(scope="local", name="Asked for"))
    assert asked.session_uid in (folder / RECORDS_FILE).read_text()


def test_a_session_two_stores_opened_unsaid_is_whose_wrote_it_first(
    folder: Path,
) -> None:
    # Two runtimes over one folder: neither writes a session before its first turn, so
    # both can open the same one. What the files hold is the truth from then on.
    one = SessionsCapability(
        AGENT,
        store=FileConversationStore(folder, from_first_message=True),
        locality=LOCAL,
    )
    two = SessionsCapability(
        AGENT,
        store=FileConversationStore(folder, from_first_message=True),
        locality=LOCAL,
    )
    agent_one, _ = _agent(one)
    agent_two, _ = _agent(two)
    opened = _run(one.open(scope="ada", name="Mine"))
    _run(two.open(scope="ada", session_uid=opened.session_uid, name="Theirs"))
    unsaid = _run(two.conversation(opened.address))
    _run(one.run(opened.address, "One"))
    # A save from the copy the other still held is a conflict, not the head's overwrite.
    with pytest.raises(SessionsRefused) as refused:
        _run(two.save(_run(agent_two.run("Two", conversation=unsaid))))
    assert refused.value.status == 409
    for sessions in (one, two):
        kept = _run(sessions.get(opened.address))
        assert (kept.turns, kept.name) == (1, "Mine")
        said = _run(sessions.conversation(opened.address)).messages
        assert len(said) == 2 and said[0].parts[0].content == "One"
        assert [s.session_uid for s in _run(sessions.list())] == [opened.session_uid]
    # Its copy is gone from every read and change: the other goes on from what is written,
    # and neither a rename nor a delete acts on what it held.
    assert two.store._unsaid == {}
    _run(two.run(opened.address, "Two"))
    assert _run(one.get(opened.address)).turns == 2
    assert len(_run(one.conversation(opened.address)).messages) == 4
    # Opened unsaid again in a third, written meanwhile: its details and its delete conflict.
    three = FileConversationStore(folder, from_first_message=True)
    other = new_ulid()
    stale = SessionsCapability(AGENT, store=three, locality=LOCAL)
    held = _run(stale.open(scope="ada", session_uid=other))
    _run(one.open(scope="ada", session_uid=other))
    _run(one.run(held.address, "First"))
    record = three._unsaid[other]
    for change in (
        three.write_details(
            other, {"name": "Stale"}, expected_revision=record.revision
        ),
        three.delete_record(other, expected_revision=record.revision),
    ):
        with pytest.raises(ConversationConflict):
            _run(change)
    assert _run(one.get(held.address)).turns == 1


def test_a_save_that_lost_a_race_is_a_conflict_in_a_sentence(folder: Path) -> None:
    sessions = SessionsCapability(AGENT, store=FileConversationStore(folder))
    agent, _ = _agent(sessions)
    opened = _run(sessions.open(scope="ada"))
    first = _run(sessions.conversation(opened.address))
    second = _run(sessions.conversation(opened.address))
    _run(sessions.save(_run(agent.run("One", conversation=first))))
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.save(_run(agent.run("Two", conversation=second))))
    assert refused.value.status == 409
    assert "was not saved" in refused.value.reason
    # The session holds the first turn alone.
    assert _run(sessions.get(opened.address)).turns == 1


def test_a_delete_answers_the_export_and_leaves_nothing_of_the_session(
    folder: Path,
) -> None:
    sessions = SessionsCapability(AGENT, store=FileConversationStore(folder))
    _agent(sessions)
    opened = _run(sessions.open(scope="ada", name="Gone"))
    _run(sessions.run(opened.address, "One"))
    other = _run(sessions.open(scope="ada"))
    _run(sessions.run(other.address, "Kept"))
    exported = _run(sessions.delete(opened.address))
    assert exported["address"] == opened.address
    assert exported["details"]["name"] == "Gone"
    assert len(exported["messages"]) == 2
    assert _run(sessions.find(opened.address)) is None
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.get(opened.address))
    assert refused.value.status == 404
    # Its entries are gone from the file; the other session's stay.
    lines = [
        line
        for line in (folder / ENTRIES_FILE).read_text().splitlines()
        if line.strip()
    ]
    assert len(lines) == 2
    assert "Gone" not in (folder / RECORDS_FILE).read_text()
    assert _run(sessions.get(other.address)).turns == 1


def test_the_memory_store_is_the_cloud_s_and_forks_and_deletes_the_same() -> None:
    sessions = SessionsCapability(
        AGENT, store=MemoryConversationStore(), locality=CLOUD
    )
    _agent(sessions)
    opened = _run(sessions.open(scope="ada"))
    assert opened.locality == CLOUD
    _run(sessions.run(opened.address, "One"))
    forked = _run(sessions.fork(opened.address, at=1, name="Half"))
    assert forked.name == "Half"
    assert len(_run(sessions.conversation(forked.address)).messages) == 1
    _run(sessions.delete(opened.address))
    # The fork keeps the entry it shares with what was deleted.
    assert len(_run(sessions.conversation(forked.address)).messages) == 1


# --- the capability on its agent ----------------------------------------------------


def test_sessions_run_is_one_call_and_a_plain_run_is_saved_by_the_hook(
    folder: Path,
) -> None:
    sessions = SessionsCapability(AGENT, store=FileConversationStore(folder))
    agent, model = _agent(sessions)
    opened = _run(sessions.open(scope="ada"))
    result = _run(sessions.run(opened.address, "Hello"))
    assert result.output == "Turn 1: Hello"
    # Two: `agent.run` with the session's conversation, saved as the run ends.
    conversation = _run(sessions.conversation(opened.address))
    result = _run(agent.run("Again", conversation=conversation))
    assert result.output == "Turn 2: Again"
    info = _run(sessions.get(opened.address))
    assert info.turns == 2
    assert info.usage["requests"] == 2
    assert info.last_activity_at >= info.opened_at
    # The third turn is given both: the hook saved the second.
    _run(sessions.run(opened.address, "Third"))
    assert model.heard == ["Hello", "Again", "Third"]
    assert _run(sessions.get(opened.address)).turns == 3


def test_a_run_outside_any_session_saves_nothing(folder: Path) -> None:
    sessions = SessionsCapability(AGENT, store=FileConversationStore(folder))
    agent, _ = _agent(sessions)
    result = _run(agent.run("Nobody's"))
    assert result.output == "Turn 1: Nobody's"
    assert _run(sessions.list()) == []
    assert not (folder / RECORDS_FILE).exists()


def test_rename_and_what_is_refused(folder: Path) -> None:
    sessions = SessionsCapability(AGENT, store=FileConversationStore(folder))
    opened = _run(sessions.open(scope="ada"))
    assert _run(sessions.rename(opened.address, "Billing")).name == "Billing"
    assert _run(sessions.rename(opened.address, "")).name == ""
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.rename(opened.address, "x" * 201))
    assert refused.value.status == 422 and "at most 200" in refused.value.reason
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.get(f"{new_ulid()}:{opened.session_uid}"))
    assert (
        refused.value.status == 404 and "not a session of agent" in refused.value.reason
    )
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.get("s-1"))
    assert refused.value.status == 422
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.open(scope="ada", session_uid=opened.session_uid))
    assert refused.value.status == 409 and "kept already" in refused.value.reason
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.open(scope="ada", locality="moon"))
    assert refused.value.status == 422
    # Somebody else's is not found.
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.get(opened.address, scope="bob"))
    assert refused.value.status == 404
    with pytest.raises(SessionsRefused) as refused:
        _run(sessions.set_details(opened.address, state="stopped"))
    assert refused.value.status == 422
    assert (
        _run(
            sessions.set_details(opened.address, state="paused", files=[{"name": "a"}])
        ).state
        == "paused"
    )
    assert _run(sessions.get(opened.address)).metadata["files"] == [{"name": "a"}]


def test_export_and_import_round_trip_through_json(
    folder: Path, tmp_path: Path
) -> None:
    sessions = SessionsCapability(
        AGENT, store=FileConversationStore(folder), agent_spec_id="notes"
    )
    _agent(sessions)
    opened = _run(sessions.open(scope="ada", name="Trip"))
    _run(sessions.run(opened.address, "One"))
    exported = json.loads(json.dumps(_run(sessions.export(opened.address))))
    assert set(exported) == {
        "address",
        "agent_uid",
        "session_uid",
        "details",
        "revision",
        "messages",
        "usage",
    }
    assert exported["details"]["scope"] == "ada"
    assert exported["details"]["agent_spec_id"] == "notes"
    assert [m["kind"] for m in exported["messages"]] == ["request", "response"]
    # Into another agent, in memory (the cloud): the same session uid, this agent's address.
    cloud = SessionsCapability(
        new_ulid(), store=MemoryConversationStore(), locality=CLOUD
    )
    cloud_agent, model = _agent(cloud)
    imported = _run(cloud.import_(exported))
    assert imported.session_uid == opened.session_uid
    assert imported.agent_uid == cloud.agent_uid
    assert imported.name == "Trip" and imported.turns == 1 and imported.scope == "ada"
    assert (
        imported.locality == LOCAL
    )  # it says what it was; the importer may say otherwise
    _run(cloud.run(imported.address, "Two"))
    assert model.heard == ["Two"]
    assert _run(cloud.get(imported.address)).turns == 2
    with pytest.raises(SessionsRefused) as refused:
        _run(cloud.import_(exported))
    assert refused.value.status == 409
    replaced = _run(cloud.import_(exported, replace=True, locality=CLOUD))
    assert replaced.turns == 1 and replaced.locality == CLOUD
    with pytest.raises(SessionsRefused) as refused:
        _run(cloud.import_({"session_uid": "nope", "messages": []}))
    assert refused.value.status == 422
    with pytest.raises(SessionsRefused) as refused:
        _run(cloud.import_({"session_uid": new_ulid(), "messages": [{"kind": "what"}]}))
    assert refused.value.status == 422


def test_every_session_of_an_agent_is_exported_and_imported_whole(folder: Path) -> None:
    sessions = SessionsCapability(
        AGENT, store=MemoryConversationStore(), locality=CLOUD, agent_spec_id="notes"
    )
    _agent(sessions)
    first = _run(sessions.open(scope="ada", name="A"))
    second = _run(sessions.open(scope="bob", name="B"))
    _run(sessions.run(first.address, "One"))
    used = {"": {"asked": [["team:5:9", "tool_calls"]], "tool_calls": 7}}
    _run(sessions.set_details(first.address, used=used))
    everything = _run(sessions.export_all())
    assert everything["agent_uid"] == AGENT and everything["agent_spec_id"] == "notes"
    assert {one["session_uid"] for one in everything["conversations"]} == {
        first.session_uid,
        second.session_uid,
    }
    # A new runtime, the same agent ULID: the sessions are back, their addresses the same.
    resumed = SessionsCapability(AGENT, store=MemoryConversationStore(), locality=CLOUD)
    back = _run(resumed.import_all(everything))
    assert {one.address for one in back} == {first.address, second.address}
    assert _run(resumed.get(first.address, scope="ada")).turns == 1
    # What it used of its limits comes back, and not the yes: the token this
    # is done with is one the agent's own code can read.
    kept = _run(resumed.get(first.address)).metadata["used"]
    # Its counts, never its yes; and what it did is not known up to the import.
    assert set(kept) == {""} and set(kept[""]) == {
        "tool_calls",
        "until",
        "incomplete",
    }
    assert kept[""]["tool_calls"] == 7
    assert _run(resumed.get(second.address, scope="bob")).name == "B"
    assert _run(resumed.list(scope="ada")) == [_run(resumed.get(first.address))]


# --- the agents' ULIDs ----------------------------------------------------------------


def test_a_local_agent_keeps_its_ulid_across_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "kept"))
    monkeypatch.delenv("DATALAYER_RUNTIME_ID", raising=False)
    assert agents.runtime_locality() == LOCAL
    first = agents.kept_agent_uid("notes-assistant")
    assert first == agents.kept_agent_uid("notes-assistant")
    assert first != agents.kept_agent_uid("other-agent")
    assert agents.local_agent_uids() == {
        "notes-assistant": first,
        "other-agent": agents.kept_agent_uid("other-agent"),
    }
    made = agents.new_sessions("notes", "notes-assistant")
    try:
        assert made.agent_uid == first and made.locality == LOCAL
        assert isinstance(made.store, FileConversationStore)
        # A runtime's: its sessions are written from their first turn.
        assert made.store.from_first_message
        assert made.store.folder == tmp_path / "kept" / first
        assert agents.sessions_of("notes") is made
        assert agents.agent_id_of(first.lower()) == "notes"
        assert agents.agent_uid_of("notes") == first
    finally:
        agents.forget_sessions("notes")
    assert agents.sessions_of("notes") is None


def test_a_cloud_agent_is_minted_unless_the_create_names_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "kept"))
    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "01RUNTIME")
    assert agents.runtime_locality() == CLOUD
    recorded = new_ulid()
    try:
        minted = agents.new_sessions("a", "notes-assistant")
        assert minted.locality == CLOUD and isinstance(
            minted.store, MemoryConversationStore
        )
        assert minted.agent_uid != recorded
        named = agents.new_sessions("b", "notes-assistant", agent_uid=recorded.lower())
        assert named.agent_uid == recorded
        with pytest.raises(NotAnAddress):
            agents.new_sessions("c", "notes-assistant", agent_uid="not-a-ulid")
    finally:
        agents.forget_sessions("a")
        agents.forget_sessions("b")
    assert not (tmp_path / "kept").exists()


def test_a_runtime_on_this_machine_keeps_a_session_from_its_first_turn(
    tmp_path: Path,
) -> None:
    """Through the session API of a runtime whose agent's store is the machine's:
    a session opened, paused and left writes nothing; one with a turn is kept.
    """
    from fastapi.testclient import TestClient

    from agent_runtimes.tests import test_app_sessions as apps

    folder = tmp_path / "sessions" / AGENT
    listed = SessionsCapability(AGENT, store=FileConversationStore(folder))
    made = apps.Runtime()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(apps.plugins, "PLATFORM", apps.PluginPlatform())
    monkeypatch.setattr(apps.routes, "VERIFIER", apps.Verifier())
    apps.opening.use_opener(apps._lets_everybody_in)
    try:
        made.make(
            "notes-assistant",
            apps.ASSISTANT,
            {"agentspec_uid": "app-1"},
            store=FileConversationStore(folder, from_first_message=True),
        )
        from agent_runtimes.app import create_app

        with TestClient(create_app(), client=("127.0.0.1", 50000)) as local:
            base = apps.S()
            left, said = apps.uid("left-0001"), apps.uid("said-0001")
            # Opened with nothing to say, renamed, paused: held by the runtime, not on the machine.
            apps.events_of(local.post(base, json={"session_uid": left}))
            assert local.post(f"{base}/{left}/stop").status_code == 200
            assert [one["uid"] for one in local.get(base).json()["sessions"]] == [left]
            assert not (folder / RECORDS_FILE).exists()
            assert _run(listed.list()) == []
            # A turn: written, and listed by another reader of the machine's files.
            apps.events_of(
                local.post(base, json={"session_uid": said, "opener": "Hello"})
            )
            assert [one.session_uid for one in _run(listed.list())] == [said]
            assert _run(listed.get(said)).turns == 1
    finally:
        for agent_id in list(made.models):
            apps.unregister_agui_agent(agent_id)
            apps.agents._agentspecs.pop(agent_id, None)
            apps.keep_agent_recorder(agent_id, None)
            apps.forget_sessions(agent_id)
        apps.sessions.forget_sessions()
        apps.opening.use_opener(None)
        monkeypatch.undo()


def test_a_session_says_its_mode_from_its_creation_and_keeps_it(folder: Path) -> None:
    """Team mode unless one is said; said once, kept by a rename, a pause, a
    save and an export; a change is refused in a sentence that names the fork."""
    sessions = SessionsCapability(agent_uid=AGENT, store=FileConversationStore(folder))

    async def go() -> None:
        plain = await sessions.open(scope="ada")
        shared = await sessions.open(scope="ada", mode="session", name="Shared")
        assert plain.mode == "team" and plain.as_dict()["mode"] == "team"
        assert shared.mode == "session" and shared.as_dict()["mode"] == "session"
        assert (await sessions.rename(shared.address, "Renamed")).mode == "session"
        assert (
            await sessions.set_details(shared.address, state="paused")
        ).mode == "session"
        assert [one.mode for one in await sessions.list(scope="ada")].count(
            "session"
        ) == 1
        assert (await sessions.export(shared.address))["details"]["mode"] == "session"
        for change in (sessions.set_details, sessions.touch):
            with pytest.raises(SessionsRefused) as refused:
                await change(shared.session_uid, mode="team")
            assert refused.value.status == 409
            assert "fixed for its life" in refused.value.reason
            assert f"fork {shared.address} --mode team" in refused.value.reason
        # Said again as it is, nothing is refused.
        assert (
            await sessions.set_details(shared.address, mode="session")
        ).mode == "session"
        with pytest.raises(SessionsRefused) as wrong:
            await sessions.open(scope="ada", mode="shared")
        assert wrong.value.status == 422 and "team, session" in wrong.value.reason

    _run(go())


def test_a_fork_takes_its_sources_mode_or_the_one_said(folder: Path) -> None:
    sessions = SessionsCapability(agent_uid=AGENT, store=FileConversationStore(folder))

    async def go() -> None:
        source = await sessions.open(scope="ada", mode="session")
        same = await sessions.fork(source.address)
        other = await sessions.fork(source.address, mode="team")
        assert (same.mode, other.mode) == ("session", "team")
        # The source is as it was.
        assert (await sessions.get(source.address)).mode == "session"
        with pytest.raises(SessionsRefused) as wrong:
            await sessions.fork(source.address, mode="solo")
        assert wrong.value.status == 422

    _run(go())


def test_a_kept_session_that_says_no_mode_is_an_error_never_read_as_team(
    folder: Path,
) -> None:
    sessions = SessionsCapability(agent_uid=AGENT, store=FileConversationStore(folder))

    async def go() -> None:
        opened = await sessions.open(scope="ada")
        record = await sessions.store.read_record(opened.session_uid)
        metadata = {k: v for k, v in dict(record.metadata).items() if k != "mode"}
        await sessions.store.update(opened.session_uid, metadata=metadata)
        with pytest.raises(SessionsRefused) as refused:
            await sessions.get(opened.address)
        assert refused.value.status == 422 and "says no mode" in refused.value.reason
        # An export with no mode is refused as it is imported.
        exported = await sessions.export(
            (await sessions.open(scope="ada", mode="session")).address
        )
        exported["details"].pop("mode")
        exported["session_uid"] = new_ulid()
        with pytest.raises(SessionsRefused) as unsaid:
            await sessions.import_(exported, scope="ada")
        assert unsaid.value.status == 422 and "says no mode" in unsaid.value.reason

    _run(go())
