# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What holds an attached agent in a session, where its posts are admitted:
one answer and a few progress posts per mention, a limit an hour, and a
presence read from its open wait alone. The clock is the test's: nothing
sleeps.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Iterator, List

import pytest
from agent_teams.mentions.contract import (
    ATTACHED_POSTS_PER_HOUR,
    ATTACHED_PRESENT_S,
    ATTACHED_PROGRESS_POSTS,
    MENTION_OP,
)
from agent_teams.mentions.safeguards import (
    MENTION_ANSWERED,
    NO_MENTION,
    PROGRESS_SPENT,
    TOO_MANY_AN_HOUR,
)
from fastapi.testclient import TestClient

from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.sessions import attached
from agent_runtimes.sessions.presence import SessionPresence
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    as_,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    owned,
)
from agent_runtimes.tests.test_team_attached import (  # noqa: F401 - fixtures
    CLAUDE,
    CODEX,
    AttachedVerifier,
    Live,
    _attached,
    _mention,
    _session,
    invited,
)


class Clock:
    """A clock a test moves."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    said = Clock()
    monkeypatch.setattr(attached, "clock", said)
    return said


@pytest.fixture()
def live() -> Iterator[Live]:
    held = Live()
    yield held
    attached.forget()
    held_sessions.forget_sessions()


def _refused(live: Live) -> List[Dict[str, Any]]:
    """What the session's people were shown beside mentions and working lines."""
    return [op for op in live.ops if "said" in op.body]


# --- posts ---------------------------------------------------------------------------------


def test_the_fourth_progress_post_is_refused_and_the_people_see_nothing(
    live: Live, clock: Clock
) -> None:
    async def run() -> None:
        caller = _attached(live.address)
        attached.connected(live, caller, object())
        assert attached.deliver_attached(live, _mention(live, "a1"))
        for n in range(ATTACHED_PROGRESS_POSTS):
            await attached.post(live, caller, f"Step {n}")
        kept, shown = len(live.said), len(live.ops)
        with pytest.raises(attached.AttachedRefused) as refused:
            await attached.post(live, caller, "One more step")
        assert refused.value.status == 429
        assert refused.value.reason == PROGRESS_SPENT.format(
            most=ATTACHED_PROGRESS_POSTS
        )
        # Nothing kept, nothing told: the agent alone reads the sentence.
        assert (len(live.said), len(live.ops)) == (kept, shown)
        assert _refused(live) == []
        # Its answer still goes.
        assert (await attached.post(live, caller, "Fixed.", "a1"))["replayed"] is False

    asyncio.run(run())


def test_a_post_after_the_answer_is_refused_and_a_retry_is_the_same_message(
    live: Live, clock: Clock
) -> None:
    async def run() -> None:
        caller = _attached(live.address)
        attached.connected(live, caller, object())
        assert attached.deliver_attached(live, _mention(live, "a1"))
        first = await attached.post(live, caller, "Fixed.", "a1")
        with pytest.raises(attached.AttachedRefused) as refused:
            await attached.post(live, caller, "And another thing")
        assert (refused.value.status, refused.value.reason) == (429, MENTION_ANSWERED)
        # The same answer sent again is the message kept, never a new post.
        assert await attached.post(live, caller, "Fixed.", "a1") == {
            "id": first["id"],
            "replayed": True,
        }
        assert len(live.said) == 1

    asyncio.run(run())


def test_a_post_with_no_open_mention_is_refused(live: Live, clock: Clock) -> None:
    async def run() -> None:
        caller = _attached(live.address)
        attached.connected(live, caller, object())
        with pytest.raises(attached.AttachedRefused) as refused:
            await attached.post(live, caller, "Hello, I am here.")
        assert (refused.value.status, refused.value.reason) == (429, NO_MENTION)
        # A mention whose deadline passed is open no more.
        assert attached.deliver_attached(live, _mention(live, "late", in_s=0))
        await asyncio.sleep(0.01)
        with pytest.raises(attached.AttachedRefused) as late:
            await attached.post(live, caller, "Fixed.", "late")
        assert (late.value.status, late.value.reason) == (429, NO_MENTION)
        assert live.said == []

    asyncio.run(asyncio.wait_for(run(), 10))


def test_a_new_mention_opens_the_count_again(live: Live, clock: Clock) -> None:
    async def run() -> None:
        caller = _attached(live.address)
        attached.connected(live, caller, object())
        for mention in ("a1", "a2"):
            assert attached.deliver_attached(live, _mention(live, mention))
            for n in range(ATTACHED_PROGRESS_POSTS):
                await attached.post(live, caller, f"Step {n}")
            await attached.post(live, caller, "Fixed.", mention)
            clock.now += 120.0
        assert len(live.said) == 2 * (ATTACHED_PROGRESS_POSTS + 1)
        # The next that waited is opened by the answer to the one before.
        assert attached.deliver_attached(live, _mention(live, "b1"))
        assert attached.deliver_attached(live, _mention(live, "b2"))
        await attached.post(live, caller, "First.", "b1")
        await attached.post(live, caller, "Looking at the second.")
        await attached.post(live, caller, "Second.", "b2")

    asyncio.run(run())


def test_the_hourly_limit_holds_across_mentions(live: Live, clock: Clock) -> None:
    async def run() -> None:
        caller = _attached(live.address)
        attached.connected(live, caller, object())
        start = clock.now
        for n in range(ATTACHED_POSTS_PER_HOUR):
            assert attached.deliver_attached(live, _mention(live, f"m{n}"))
            await attached.post(live, caller, "Done.", f"m{n}")
            clock.now += 30.0
        assert clock.now - start < 3600.0
        assert attached.deliver_attached(live, _mention(live, "over"))
        with pytest.raises(attached.AttachedRefused) as refused:
            await attached.post(live, caller, "Done.", "over")
        assert refused.value.status == 429
        assert refused.value.reason == TOO_MANY_AN_HOUR.format(
            most=ATTACHED_POSTS_PER_HOUR
        )
        assert len(live.said) == ATTACHED_POSTS_PER_HOUR
        clock.now = start + 3600.0
        await attached.post(live, caller, "Done.", "over")

    asyncio.run(run())


def test_another_agents_count_is_untouched(live: Live, clock: Clock) -> None:
    async def run() -> None:
        claude = _attached(live.address)
        codex = _attached(live.address, CODEX, name="Codex", sponsor="ann")
        attached.connected(live, claude, object())
        attached.connected(live, codex, object())
        assert attached.deliver_attached(live, _mention(live, "a1"))
        assert attached.deliver_attached(live, _mention(live, "a1", CODEX))
        for n in range(ATTACHED_PROGRESS_POSTS):
            await attached.post(live, claude, f"Step {n}")
        with pytest.raises(attached.AttachedRefused):
            await attached.post(live, claude, "One more step")
        for n in range(ATTACHED_PROGRESS_POSTS):
            await attached.post(live, codex, f"Step {n}")
        await attached.post(live, codex, "Fixed.", "a1")

    asyncio.run(run())


def test_what_is_counted_is_dropped_when_the_agent_leaves_and_the_session_ends(
    live: Live, clock: Clock
) -> None:
    async def run() -> None:
        attached.connected(live, _attached(live.address), object())
        attached.connected(live, _attached(live.address, CODEX), object())
        assert set(attached.LEDGER[live.uid]) == {CLAUDE, CODEX}
        assert await attached.kick(live, CLAUDE)
        assert set(attached.LEDGER[live.uid]) == {CODEX}
        attached.forget(live.uid)
        assert live.uid not in attached.LEDGER
        assert held_sessions.PRESENCE.away(live.uid) == []

    asyncio.run(run())


def test_a_session_that_ends_forgets_its_attached_agents(
    invited: AttachedVerifier,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _session(remote, invited, "own-ended")
    assert remote.get(f"{at}/messages", headers=as_("attached")).status_code == 200
    live = held_sessions.session_of(uid("own-ended"))
    assert live is not None
    attached._entry(live, _attached(invited.invited))
    assert uid("own-ended") in attached.LEDGER
    assert remote.delete(at, headers=as_("bob")).status_code in (200, 204)
    assert uid("own-ended") not in attached.LEDGER


def test_a_refused_post_is_a_429_with_its_sentence_through_the_route(
    invited: AttachedVerifier,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _session(remote, invited, "own-limited")
    before = remote.get(f"{at}/messages", headers=as_("bob")).json()["messages"]
    refused = remote.post(
        f"{at}/messages", headers=as_("attached"), json={"text": "Hello."}
    )
    assert refused.status_code == 429, refused.text
    assert refused.json()["detail"] == NO_MENTION
    after = remote.get(f"{at}/messages", headers=as_("bob")).json()["messages"]
    assert after == before


# --- a post admitted where it is kept ---------------------------------------------------------


class Slow(Live):
    """A session whose save waits until the test lets it go."""

    def __init__(self) -> None:
        super().__init__()
        self.saving = asyncio.Event()
        self.saved = asyncio.Event()

    async def _sync(self) -> None:
        self.saving.set()
        await self.saved.wait()


@pytest.fixture()
def slow() -> Iterator[Slow]:
    held = Slow()
    yield held
    attached.forget()
    held_sessions.forget_sessions()


def test_a_progress_post_sent_while_the_answer_is_saved_is_refused(
    slow: Slow, clock: Clock
) -> None:
    async def run() -> None:
        caller = _attached(slow.address)
        attached.connected(slow, caller, object())
        assert attached.deliver_attached(slow, _mention(slow, "a1"))
        answer = asyncio.ensure_future(attached.post(slow, caller, "Fixed.", "a1"))
        await slow.saving.wait()
        # Sent while the answer is saved: it waits its turn behind it.
        progress = asyncio.ensure_future(attached.post(slow, caller, "Still on it"))
        await asyncio.sleep(0)
        slow.saved.set()
        assert (await answer)["replayed"] is False
        with pytest.raises(attached.AttachedRefused) as refused:
            await progress
        assert (refused.value.status, refused.value.reason) == (429, MENTION_ANSWERED)
        assert [m["content"].count("Fixed.") for m in slow.said] == [1]
        guard = attached.LEDGER[slow.uid][CLAUDE].guard
        assert (guard.progress, len(guard.posts)) == (0, 1)

    asyncio.run(asyncio.wait_for(run(), 10))


def test_a_deadline_that_passes_while_the_answer_is_saved_ends_nothing(
    slow: Slow, clock: Clock
) -> None:
    async def run() -> None:
        caller = _attached(slow.address)
        attached.connected(slow, caller, object())
        # Its deadline is now: the loop runs it as soon as the post waits.
        assert attached.deliver_attached(slow, _mention(slow, "a1", in_s=0))
        answer = asyncio.ensure_future(attached.post(slow, caller, "Fixed.", "a1"))
        await slow.saving.wait()
        for _ in range(3):
            await asyncio.sleep(0)
        slow.saved.set()
        assert (await answer)["replayed"] is False
        entry = attached.LEDGER[slow.uid][CLAUDE]
        # Answered, once: nobody is told it did not answer in time.
        assert _refused(slow) == []
        assert (entry.guard.answered, entry.pending, entry.late) == (True, None, set())

    asyncio.run(asyncio.wait_for(run(), 10))


def test_a_deadline_that_passes_while_a_post_waits_its_turn_refuses_it(
    live: Live, clock: Clock
) -> None:
    from agent_runtimes.sessions.team_sends import posting_lock

    async def run() -> None:
        caller = _attached(live.address)
        attached.connected(live, caller, object())
        assert attached.deliver_attached(live, _mention(live, "a1"))
        entry = attached.LEDGER[live.uid][CLAUDE]
        async with posting_lock(live):
            progress = asyncio.ensure_future(attached.post(live, caller, "Step"))
            await asyncio.sleep(0)
            attached._expired(live, entry, "a1")
        with pytest.raises(attached.AttachedRefused) as refused:
            await progress
        assert (refused.value.status, refused.value.reason) == (429, NO_MENTION)
        assert live.said == []
        assert (entry.guard.progress, len(entry.guard.posts)) == (0, 0)

    asyncio.run(asyncio.wait_for(run(), 10))


def test_a_post_refused_for_its_session_counts_for_nothing(
    live: Live, clock: Clock
) -> None:
    async def run() -> None:
        caller = _attached(live.address)
        attached.connected(live, caller, object())
        assert attached.deliver_attached(live, _mention(live, "a1"))
        live.state = "paused"
        for _ in range(ATTACHED_PROGRESS_POSTS + 1):
            with pytest.raises(attached.AttachedRefused) as refused:
                await attached.post(live, caller, "Step")
            assert refused.value.status == 409
        guard = attached.LEDGER[live.uid][CLAUDE].guard
        assert (guard.progress, len(guard.posts)) == (0, 0)
        live.state = "open"
        await attached.post(live, caller, "Step")
        assert (guard.progress, len(guard.posts)) == (1, 1)

    asyncio.run(asyncio.wait_for(run(), 10))


# --- presence ------------------------------------------------------------------------------


def test_a_join_with_no_wait_is_away(live: Live, clock: Clock) -> None:
    # Its token is good for ten minutes more, and says nothing of it.
    caller = _attached(live.address)
    entry = attached._entry(live, caller)
    assert caller.expires_at > 0 and entry.present() is False
    assert attached.mentionables(live) == []
    assert attached.offline_mentions(live) >= {"claude-code", "claude-code-bob"}


def test_present_during_a_wait_then_59_seconds_and_away_at_61(
    live: Live, clock: Clock
) -> None:
    caller = _attached(live.address)
    socket = object()
    attached.connected(live, caller, socket)
    entry = attached.LEDGER[live.uid][CLAUDE]
    clock.now += 10_000.0
    assert entry.present() is True
    assert [m["mention"] for m in attached.mentionables(live)] == ["@claude-code"]
    attached.left(live, caller, socket)
    closed = clock.now
    clock.now = closed + ATTACHED_PRESENT_S - 1
    assert entry.present() is True
    assert [m["mention"] for m in attached.mentionables(live)] == ["@claude-code"]
    clock.now = closed + ATTACHED_PRESENT_S + 1
    assert entry.present() is False
    assert attached.mentionables(live) == []
    # Its bridge waits again: present at once.
    attached.connected(live, caller, object())
    assert entry.present() is True


def test_a_bridge_that_connects_again_before_its_socket_closed_never_left(
    live: Live, clock: Clock
) -> None:
    caller = _attached(live.address)
    old, new = object(), object()
    attached.connected(live, caller, old)
    attached.connected(live, caller, new)
    attached.left(live, caller, old)
    # A close heard twice, or of a socket never held, closes nothing.
    attached.left(live, caller, old)
    attached.left(live, caller, object())
    clock.now += 10_000.0
    assert attached.LEDGER[live.uid][CLAUDE].present() is True


# --- presence is the wait itself ---------------------------------------------------------------


def _codex(live: Live) -> Any:
    """Make Ann's Codex: a client that calls a wait, said by its bridge."""
    return _attached(live.address, CODEX, name="Codex", sponsor="ann", client="codex")


def test_a_bridge_that_is_up_and_not_waiting_is_away_after_60_seconds(
    live: Live, clock: Clock
) -> None:
    caller, socket = _codex(live), object()
    # Its bridge holds the socket and nothing waits: its socket says nothing.
    attached.connected(live, caller, socket)
    entry = attached.LEDGER[live.uid][CODEX]
    assert entry.present() is False
    assert attached.mentionables(live) == []
    # It waited, and its wait returned: the bridge is still up.
    attached.waiting(live, caller, socket, 1)
    attached.waiting(live, caller, socket, 0)
    closed = clock.now
    clock.now = closed + ATTACHED_PRESENT_S - 1
    assert entry.present() is True
    clock.now = closed + ATTACHED_PRESENT_S + 1
    assert entry.present() is False
    assert socket in entry.sockets
    assert attached.mentionables(live) == []
    assert "codex" in attached.offline_mentions(live)


def test_a_wait_opened_makes_it_present_at_once(live: Live, clock: Clock) -> None:
    told: List[Any] = []
    held_sessions.PRESENCE = SessionPresence(
        tell=lambda uid, people: told.append([p["uid"] for p in people])
    )
    caller, socket = _codex(live), object()
    attached.connected(live, caller, socket)
    clock.now += 10_000.0
    assert attached.LEDGER[live.uid][CODEX].present() is False
    attached.waiting(live, caller, socket, 1)
    assert attached.LEDGER[live.uid][CODEX].present() is True
    assert [m["mention"] for m in attached.mentionables(live)] == ["@codex"]
    # Told once known (away), then once present: the wait is what told it.
    assert told == [[], [CODEX]]
    # The same number said again changes nothing, and tells nothing.
    attached.waiting(live, caller, socket, 1)
    assert attached.LEDGER[live.uid][CODEX].guard.waits == 1
    assert told == [[], [CODEX]]


def test_two_waits_one_closed_is_still_present(live: Live, clock: Clock) -> None:
    caller, socket = _codex(live), object()
    attached.connected(live, caller, socket)
    attached.waiting(live, caller, socket, 2)
    attached.waiting(live, caller, socket, 1)
    clock.now += 10_000.0
    entry = attached.LEDGER[live.uid][CODEX]
    assert (entry.guard.waits, entry.present()) == (1, True)
    # A second bridge of the same agent waits too: each socket has its own.
    other = object()
    attached.connected(live, caller, other)
    attached.waiting(live, caller, other, 1)
    attached.waiting(live, caller, socket, 0)
    clock.now += 10_000.0
    assert (entry.guard.waits, entry.present()) == (1, True)
    # A socket that closes takes its waits with it.
    attached.left(live, caller, other)
    closed = clock.now
    assert entry.guard.waits == 0
    clock.now = closed + ATTACHED_PRESENT_S + 1
    assert entry.present() is False


def test_a_mention_of_a_bridge_that_is_up_and_not_waiting_is_refused_at_once(
    live: Live, clock: Clock
) -> None:
    async def run() -> None:
        caller, socket = _codex(live), object()
        attached.connected(live, caller, socket)
        attached.waiting(live, caller, socket, 1)
        attached.waiting(live, caller, socket, 0)
        clock.now += ATTACHED_PRESENT_S + 1
        assert attached.deliver_attached(live, _mention(live, "a1", CODEX)) is False
        entry = attached.LEDGER[live.uid][CODEX]
        assert entry.pending is None and not entry.queued and entry.deadline is None
        assert [op for op in live.ops if MENTION_OP in op.body] == []
        # It waits again: the next mention is handed over, never the one refused.
        attached.waiting(live, caller, socket, 1)
        assert attached.deliver_attached(live, _mention(live, "a2", CODEX))
        assert [
            op.body[MENTION_OP]["uid"] for op in live.ops if MENTION_OP in op.body
        ] == ["a2"]

    asyncio.run(run())


def test_it_is_present_while_it_holds_a_mention_and_a_minute_after_its_answer(
    live: Live, clock: Clock
) -> None:
    async def run() -> None:
        caller, socket = _codex(live), object()
        attached.connected(live, caller, socket)
        attached.waiting(live, caller, socket, 1)
        assert attached.deliver_attached(live, _mention(live, "a1", CODEX))
        # Its wait returned the mention: it works, with no wait open.
        attached.waiting(live, caller, socket, 0)
        clock.now += 300.0
        entry = attached.LEDGER[live.uid][CODEX]
        assert entry.present() is True
        # A mention of it meanwhile waits its turn, as before.
        assert attached.deliver_attached(live, _mention(live, "a2", CODEX))
        await attached.post(live, caller, "Fixed.", "a1")
        await attached.post(live, caller, "Fixed too.", "a2")
        answered = clock.now
        clock.now = answered + ATTACHED_PRESENT_S - 1
        assert entry.present() is True
        clock.now = answered + ATTACHED_PRESENT_S + 1
        assert entry.present() is False

    asyncio.run(run())


def test_a_mention_it_never_answers_ends_the_ones_that_waited_behind_it(
    live: Live, clock: Clock
) -> None:
    async def run() -> None:
        caller, socket = _codex(live), object()
        attached.connected(live, caller, socket)
        attached.waiting(live, caller, socket, 1)
        assert attached.deliver_attached(live, _mention(live, "a1", CODEX))
        attached.waiting(live, caller, socket, 0)
        assert attached.deliver_attached(live, _mention(live, "a2", CODEX))
        clock.now += 600.0
        entry = attached.LEDGER[live.uid][CODEX]
        attached._expired(live, entry, "a1")
        # Away now: what waited behind is not handed to nobody for ten
        # minutes more; each poster is told, once.
        assert entry.present() is False
        assert entry.pending is None and not entry.queued and entry.deadline is None
        assert entry.late == {"a1", "a2"}
        assert [
            op.body[MENTION_OP]["uid"] for op in live.ops if MENTION_OP in op.body
        ] == ["a1"]

    asyncio.run(run())


def test_claude_codes_socket_is_its_wait(live: Live, clock: Clock) -> None:
    # Loaded as a channel it is pushed each mention and calls no wait.
    caller, socket = _attached(live.address), object()
    attached.connected(live, caller, socket)
    entry = attached.LEDGER[live.uid][CLAUDE]
    clock.now += 10_000.0
    assert (entry.guard.waits, entry.present()) == (1, True)
    # What its bridge says of a wait it also calls changes nothing.
    attached.waiting(live, caller, socket, 2)
    attached.waiting(live, caller, socket, 0)
    clock.now += 10_000.0
    assert (entry.guard.waits, entry.present()) == (1, True)
    attached.left(live, caller, socket)
    clock.now += ATTACHED_PRESENT_S + 1
    assert (entry.guard.waits, entry.present()) == (0, False)


def test_the_socket_reads_the_waits_its_bridge_says(
    invited: AttachedVerifier,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.tests import test_team_attached as scaffolding
    from agent_runtimes.tests.test_team_e2e import _hello, _receive

    monkeypatch.setattr(
        scaffolding,
        "_attached",
        lambda session: _attached(
            session, CODEX, name="Codex", sponsor="ann", client="codex"
        ),
    )
    at = _session(remote, invited, "own-waits")
    scope = uid("own-waits")

    def here() -> List[str]:
        said = remote.get(f"{at}/presence", headers=as_("bob")).json()
        return [p["uid"] for p in said["people"] if p["uid"] == CODEX]

    def waits() -> int:
        return attached.LEDGER[scope][CODEX].guard.waits

    def heard(wanted: int) -> None:
        for _ in range(200):
            if waits() == wanted:
                return
            time.sleep(0.01)
        raise AssertionError(f"The socket holds {waits()} waits, not {wanted}.")

    with remote.websocket_connect("/api/v1/agents/ui") as socket:
        assert _hello(socket, "attached", scope)["t"] == "welcome"
        # Its bridge is up and nothing waits: away.
        assert here() == []
        socket.send_text('{"t":"wait","open":1}')
        heard(1)
        assert here() == [CODEX]
        socket.send_text('{"t":"wait","open":0}')
        heard(0)
        clock.now += ATTACHED_PRESENT_S + 1
        assert here() == []
        # The socket is still served: a ping is answered, after its ops.
        socket.send_text('{"t":"ping"}')
        while _receive(socket)["t"] != "pong":
            pass
        # What is no number of waits closes it.
        socket.send_text('{"t":"wait","open":99}')
        with pytest.raises(Exception) as closed:
            while True:
                _receive(socket)
        assert getattr(closed.value, "code", None) == 4400


def test_a_mention_of_an_away_agent_is_refused_at_once_and_never_held(
    live: Live, clock: Clock
) -> None:
    async def run() -> None:
        caller = _attached(live.address)
        socket = object()
        attached.connected(live, caller, socket)
        attached.left(live, caller, socket)
        clock.now += ATTACHED_PRESENT_S + 1
        assert attached.deliver_attached(live, _mention(live, "a1")) is False
        entry = attached.LEDGER[live.uid][CLAUDE]
        assert entry.pending is None and not entry.queued and entry.deadline is None
        assert [op for op in live.ops if MENTION_OP in op.body] == []
        # Back, it is handed the next mention, never the one refused.
        attached.connected(live, caller, object())
        assert attached.deliver_attached(live, _mention(live, "a2"))
        assert [
            op.body[MENTION_OP]["uid"] for op in live.ops if MENTION_OP in op.body
        ] == ["a2"]

    asyncio.run(run())


def test_the_roster_carries_the_one_value(live: Live, clock: Clock) -> None:
    told: List[Any] = []
    presence = SessionPresence(tell=lambda uid, people: told.append(people))
    held_sessions.PRESENCE = presence
    caller = _attached(live.address)
    socket = object()
    attached.connected(live, caller, socket)
    [here] = presence.people(live.uid)
    assert (here["uid"], here["kind"], here["client"]) == (
        CLAUDE,
        "agent",
        "claude-code",
    )
    assert here["sponsor"] == {"uid": "bob", "name": "Bob"}
    assert presence.away(live.uid) == []
    # Told twice: known to the session (away until it waits), then present.
    assert [[p["uid"] for p in people] for people in told] == [[], [CLAUDE]]
    # Its wait closed: present for a minute more, nothing told.
    attached.left(live, caller, socket)
    clock.now += ATTACHED_PRESENT_S - 1
    presence.sweep()
    assert [p["uid"] for p in presence.people(live.uid)] == [CLAUDE]
    assert len(told) == 2
    # Then away: read so at once, and told at the next sweep, once.
    clock.now += 2
    assert presence.people(live.uid) == []
    [away] = presence.away(live.uid)
    assert (away["uid"], away["client"], away["away"]) == (CLAUDE, "claude-code", True)
    presence.sweep()
    presence.sweep()
    assert told[2:] == [[]]
    # Taken out of the session, it is listed nowhere.
    asyncio.run(attached.kick(live, CLAUDE))
    assert presence.away(live.uid) == [] and presence.people(live.uid) == []


def test_an_agent_away_during_its_mention_is_never_listed_present_too(
    live: Live, clock: Clock
) -> None:
    presence = SessionPresence(tell=lambda uid, people: None)
    held_sessions.PRESENCE = presence
    caller = _attached(live.address)
    socket = object()
    attached.connected(live, caller, socket)
    # At work on a mention: a second connection of the same agent.
    presence.agent_working(
        live.uid, {"uid": CLAUDE, "name": "Claude Code", "session": live.address}
    )
    [here] = presence.people(live.uid)
    assert (here["uid"], here["connections"]) == (CLAUDE, 2)
    # Its bridge goes while the mention is open: away a minute later, and
    # its working line does not keep it with who is here.
    attached.left(live, caller, socket)
    clock.now += ATTACHED_PRESENT_S + 1
    assert presence.people(live.uid) == []
    assert presence.count(live.uid) == 0
    assert [p["uid"] for p in presence.away(live.uid)] == [CLAUDE]
    # Back, it is here once more, with both.
    attached.connected(live, caller, object())
    [back] = presence.people(live.uid)
    assert (back["uid"], back["connections"]) == (CLAUDE, 2)
    assert presence.away(live.uid) == []


def test_the_presence_route_and_the_socket_say_who_is_away(
    invited: AttachedVerifier,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    clock: Clock,
) -> None:
    from agent_runtimes.tests.test_team_e2e import _hello

    at = _session(remote, invited, "own-roster")
    scope = uid("own-roster")
    with remote.websocket_connect("/api/v1/agents/ui") as socket:
        assert _hello(socket, "attached", scope)["t"] == "welcome"
        said = remote.get(f"{at}/presence", headers=as_("bob")).json()
        assert CLAUDE in [p["uid"] for p in said["people"]]
        assert said["away"] == []
    # Its socket closed: a minute more, then away.
    for _ in range(200):
        if attached.LEDGER[scope][CLAUDE].guard.waits == 0:
            break
        time.sleep(0.01)
    clock.now += ATTACHED_PRESENT_S + 1
    said = remote.get(f"{at}/presence", headers=as_("bob")).json()
    assert CLAUDE not in [p["uid"] for p in said["people"]]
    assert [(p["uid"], p["away"]) for p in said["away"]] == [(CLAUDE, True)]
    assert said["connected"] == len(said["people"])
