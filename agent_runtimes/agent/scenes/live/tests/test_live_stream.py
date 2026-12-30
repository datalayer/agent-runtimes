# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The live stream: numbered once, a ring, a snapshot, resumed after a seq, never replayed whole."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict

import httpx
import pytest
from starlette.applications import Starlette

from agent_runtimes.agent.scenes.live.stream import (
    SNAPSHOT_MESSAGES,
    CursorGone,
    LiveStream,
    live_routes,
)
from agent_runtimes.guardrails.credentials import hold, release


def _stream(ring_size: int = 64) -> LiveStream:
    return LiveStream(
        cast=[{"id": "lead", "name": "Lead"}],
        props=[{"id": "bucket", "state": "ok"}],
        ring_size=ring_size,
    )


def _frames(chunks: list) -> list:
    return [
        json.loads(line[len("data: ") :])
        for chunk in chunks
        for line in chunk.decode().splitlines()
        if line.startswith("data: ")
    ]


def test_each_event_has_a_monotonic_seq_and_its_episode() -> None:
    stream = _stream()
    stream.begin_episode("Stage", 2)
    stream.append("beat", beat_id="b1", cue="Go")
    events = _frames(stream.after(0))
    assert [(e["type"], e["seq"], e["episode"]) for e in events] == [
        ("episode", 1, 1),
        ("beat", 2, 1),
    ]
    assert (
        all(isinstance(e["at"], int) for e in events)
        and events[0]["at"] <= events[1]["at"]
    )
    with pytest.raises(ValueError):
        stream.append("gossip", text="?")


def test_a_message_is_cut_to_600_characters_and_withholds_held_secrets() -> None:
    stream = _stream()
    hold("sk-live-never-shown-123456")
    try:
        stream.append(
            "message",
            id="m1",
            to="b",
            over="a2a",
            text="key sk-live-never-shown-123456 " + "x" * 900,
            **{"from": "a"},
        )
    finally:
        release("sk-live-never-shown-123456")
    event = _frames(stream.after(0))[0]
    assert len(event["text"]) == 600 and event["text"].endswith("…")
    assert "sk-live-never-shown-123456" not in event["text"]


def test_a_message_s_a2a_payload_is_bounded_as_its_text() -> None:
    stream = _stream()
    sent: Dict[str, Any] = {
        "method": "SendStreamingMessage",
        "params": {
            "message": {
                "parts": [{"text": "sk-live-never-shown-123456 " + "x" * 900}] * 30
            }
        },
    }
    hold("sk-live-never-shown-123456")
    try:
        stream.append(
            "message", id="m1", to="b", over="a2a", text="Go", a2a=sent, **{"from": "a"}
        )
    finally:
        release("sk-live-never-shown-123456")
    parts = _frames(stream.after(0))[0]["a2a"]["params"]["message"]["parts"]
    assert len(parts) == 20 and all(len(part["text"]) == 600 for part in parts)
    assert "sk-live-never-shown-123456" not in json.dumps(parts)
    # What the caller sent is left as it was.
    assert len(sent["params"]["message"]["parts"]) == 30


def test_the_snapshot_keeps_the_last_200_messages_props_and_memory_and_is_encoded_once_per_seq() -> (
    None
):
    stream = _stream(ring_size=1024)
    stream.begin_episode("Stage", 1)
    for index in range(250):
        stream.append(
            "message",
            id=f"m{index}",
            to="b",
            over="a2a",
            text=f"line {index}",
            **{"from": "a"},
        )
    stream.append("prop", id="bucket", state="probed", by="a", reason="listed")
    stream.append("memory", id="d1", kind="document", title="Report", op="create")
    first = stream.snapshot()
    assert stream.snapshot() is first
    snapshot = json.loads(first)
    assert len(snapshot["messages"]) == SNAPSHOT_MESSAGES
    assert snapshot["messages"][0]["id"] == "m50"
    assert snapshot["props"] == [{"id": "bucket", "state": "probed", "initial": "ok"}]
    assert snapshot["memory"] == [
        {"id": "d1", "kind": "document", "title": "Report", "updated_seq": stream.seq}
    ]
    assert snapshot["seq"] == stream.seq and snapshot["episode"] == 1
    stream.begin_episode("Stage", 1)
    snapshot = json.loads(stream.snapshot())
    assert snapshot["messages"] == [] and snapshot["memory"] == []
    assert "memory" not in _frames(stream.after(stream.seq - 1))[0]


def test_the_initial_memory_is_in_the_snapshot_from_the_first_second_and_in_each_start() -> (
    None
):
    stream = LiveStream(
        cast=[],
        props=[],
        memory=[
            {"id": "runbook", "kind": "document", "title": "Runbook", "content": "#"}
        ],
    )
    entry = {
        "id": "runbook",
        "kind": "document",
        "title": "Runbook",
        "updated_seq": 0,
        "initial": True,
    }
    # Its entry only: the content is read by its id, never sent in the stream.
    assert json.loads(stream.snapshot())["memory"] == [entry]
    stream.begin_episode("Stage", 1)
    stream.append("memory", id="runbook", kind="document", title="Runbook", op="update")
    stream.append("memory", id="d1", kind="document", title="Report", op="create")
    assert json.loads(stream.snapshot())["memory"] == [
        {"id": "runbook", "kind": "document", "title": "Runbook", "updated_seq": 2},
        {"id": "d1", "kind": "document", "title": "Report", "updated_seq": 3},
    ]
    stream.begin_episode("Stage", 1)
    assert json.loads(stream.snapshot())["memory"] == [entry]
    assert _frames(stream.after(stream.seq - 1))[0]["memory"] == [entry]


def test_a_cursor_behind_the_ring_or_ahead_of_it_is_gone() -> None:
    stream = _stream(ring_size=8)
    for index in range(20):
        stream.append("beat", beat_id=f"b{index}", cue="c")
    assert [e["seq"] for e in _frames(stream.after(12))] == list(range(13, 21))
    with pytest.raises(CursorGone):
        stream.after(11)
    with pytest.raises(CursorGone):
        stream.after(21)


@pytest.mark.asyncio
async def test_frames_resume_after_a_seq_and_wait_for_new_ones() -> None:
    stream = _stream()
    for index in range(5):
        stream.append("beat", beat_id=f"b{index}", cue="c")
    frames = stream.frames(3, heartbeat_s=0.05)
    assert [e["seq"] for e in _frames([await frames.__anext__()])] == [4, 5]
    waiting = asyncio.ensure_future(frames.__anext__())
    await asyncio.sleep(0.01)
    stream.append("working", member="lead", on=True)
    assert [e["seq"] for e in _frames([await waiting])] == [6]
    assert await frames.__anext__() == b": quiet\n\n"
    await frames.aclose()


@pytest.mark.asyncio
async def test_the_routes_snapshot_memory_events_and_410_for_a_gone_cursor() -> None:
    stream = _stream(ring_size=8)
    items = {"d1": {"id": "d1", "kind": "document", "title": "R", "content": "# R"}}
    app = Starlette(routes=live_routes(stream, items.get))
    for index in range(12):
        stream.append("beat", beat_id=f"b{index}", cue="c")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://stage"
    ) as client:
        assert (await client.get("/live/snapshot")).json()["seq"] == 12
        assert (await client.get("/live/memory/d1")).json()["content"] == "# R"
        assert (await client.get("/live/memory/nope")).status_code == 404
        assert (await client.get("/live/events")).status_code == 400
        gone = await client.get("/live/events", params={"after": 1})
        assert gone.status_code == 410 and gone.json()["seq"] == 12
        assert (
            await client.get("/live/events", headers={"Last-Event-ID": "99"})
        ).status_code == 410


def test_the_snapshot_carries_the_title_full_props_positions_and_the_feed_of_messages_and_actions() -> (
    None
):
    prop = {
        "id": "bucket",
        "kind": "resource",
        "icon": "AwsAmazonSimpleStorageServiceIcon",
        "label": "S3",
        "attached_to": "guard",
        "details": {"region": "eu-west-1"},
        "state": "ok",
    }
    member = {
        "id": "guard",
        "name": "Guard",
        "icon": "ShieldIcon",
        "face": "",
        "color": "indigo",
        "group": "Defenders",
        "line": "I guard.",
        "talks_to": [],
        "main": True,
    }
    stream = LiveStream(
        cast=[member],
        props=[prop],
        positions={"guard": {"x": 0.5, "y": 0.5}, "bucket": {"x": 0.2, "y": 0.2}},
    )
    assert json.loads(stream.snapshot())["title"] == ""
    stream.begin_episode("AI Cloud Operations", 5)
    stream.append(
        "message",
        id="m1",
        to="guard",
        over="a2a",
        text="Lock it.",
        **{"from": "audience"},
    )
    stream.append(
        "action",
        id="a1",
        to="bucket",
        over="http",
        method="POST",
        target="s3:PutPublicAccessBlock:bucket",
        status=200,
        outcome="protected",
        duration_ms=3,
        skill="aws-policy-guard",
        **{"from": "guard"},
    )
    stream.append("prop", id="bucket", state="protected", by="guard", reason="blocked")
    stream.append("working", member="guard", on=False)
    snapshot = json.loads(stream.snapshot())
    assert set(snapshot) == {
        "episode",
        "seq",
        "title",
        "cast",
        "props",
        "positions",
        "messages",
        "memory",
        "waiting",
    }
    assert snapshot["title"] == "AI Cloud Operations"
    assert snapshot["cast"] == [member]
    assert snapshot["props"] == [{**prop, "state": "protected", "initial": "ok"}]
    assert snapshot["positions"] == {
        "guard": {"x": 0.5, "y": 0.5},
        "bucket": {"x": 0.2, "y": 0.2},
    }
    assert [(e["type"], e["id"]) for e in snapshot["messages"]] == [
        ("message", "m1"),
        ("action", "a1"),
    ]
    # snake_case, as the stream is.
    assert (
        snapshot["messages"][1]["duration_ms"] == 3
        and snapshot["props"][0]["attached_to"] == "guard"
    )
    stream.append("episode", phase="end", title="AI Cloud Operations", beat_count=5)
    assert json.loads(stream.snapshot())["title"] == ""
    assert "positions" not in json.loads(LiveStream(cast=[], props=[]).snapshot())


@pytest.mark.asyncio
async def test_an_open_events_client_watches_the_stage_until_it_leaves() -> None:
    from starlette.requests import Request

    stream = _stream()
    events = next(
        route for route in live_routes(stream, {}.get) if route.path == "/live/events"
    ).endpoint
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/live/events",
            "query_string": b"after=0",
            "headers": [],
        }
    )
    assert stream.clients == 0 and not stream.watched.is_set()
    first = (await events(request)).body_iterator
    second = (await events(request)).body_iterator
    stream.append("beat", beat_id="b1", cue="c")
    await first.__anext__()
    await second.__anext__()
    assert stream.clients == 2 and stream.watched.is_set()
    await first.aclose()
    assert stream.clients == 1 and stream.watched.is_set()
    await second.aclose()
    assert stream.clients == 0 and not stream.watched.is_set()


def test_the_snapshot_says_why_the_stage_waits_until_it_plays_again() -> None:
    stream = _stream()
    stream.begin_episode("Stage", 1)
    assert json.loads(stream.snapshot())["waiting"] is None
    seq = stream.append("waiting", reason="spend limit")
    # A visitor arriving now reads it, whatever the ring still holds.
    assert json.loads(stream.snapshot())["waiting"] == {
        "reason": "spend limit",
        "seq": seq,
    }
    stream.begin_episode("Stage", 1)
    assert json.loads(stream.snapshot())["waiting"] is None
