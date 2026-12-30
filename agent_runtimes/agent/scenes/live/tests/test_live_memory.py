# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The main actor's memory space: four kinds, each change one event, content read by id."""

from __future__ import annotations

import json
from typing import Any, Dict

import pytest

from agent_runtimes.agent.scenes.live.memory_space import (
    MAX_ITEMS,
    MemoryRefused,
    MemorySpace,
)
from agent_runtimes.agent.scenes.live.stream import LiveStream


def _space(
    kinds: tuple = ("document", "spreadsheet", "notebook", "deck"),
) -> MemorySpace:
    return MemorySpace(LiveStream(cast=[], props=[]), kinds)


def _events(space: MemorySpace) -> list:
    return [json.loads(f.decode().split("data: ", 1)[1]) for f in space.stream.after(0)]


def _read(space: Any, uid: str) -> Dict[str, Any]:
    read = space.read(uid)
    assert read is not None
    return read


def test_each_kind_is_created_and_read_by_id_and_told_without_its_content() -> None:
    space = _space()
    doc = space.create("document", "Incident report", "# What happened\nKeys rotated.")
    sheet = space.create(
        "spreadsheet",
        "Findings",
        {"columns": ["prop", "state"], "rows": [["customer-data", "protected"]]},
    )
    notebook = space.create(
        "notebook",
        "Churn",
        {
            "cells": [
                {"cell_type": "markdown", "source": "# Churn"},
                {"cell_type": "code", "source": "df.describe()"},
            ]
        },
    )
    deck = space.create(
        "deck", "Brief", {"slides": [{"title": "Summary", "body": "Contained."}]}
    )
    assert _read(space, doc.id)["content"].startswith("# What happened")
    assert _read(space, sheet.id)["content"]["rows"] == [["customer-data", "protected"]]
    assert _read(space, notebook.id)["content"]["nbformat"] == 4
    assert [c["cell_type"] for c in _read(space, notebook.id)["content"]["cells"]] == [
        "markdown",
        "code",
    ]
    assert _read(space, deck.id)["content"] == {
        "slides": [{"title": "Summary", "body": "Contained."}]
    }
    events = _events(space)
    assert [(e["type"], e["kind"], e["op"]) for e in events] == [
        ("memory", "document", "create"),
        ("memory", "spreadsheet", "create"),
        ("memory", "notebook", "create"),
        ("memory", "deck", "create"),
    ]
    assert all("content" not in e for e in events)
    assert doc.updated_seq == events[0]["seq"]


def test_an_update_is_one_event_and_the_snapshot_says_its_seq() -> None:
    space = _space()
    doc = space.create("document", "Report", "draft")
    space.update(doc.id, "final", title="Report v2")
    assert space.read(doc.id) == {
        "id": doc.id,
        "kind": "document",
        "title": "Report v2",
        "content": "final",
    }
    assert _events(space)[-1]["op"] == "update"
    assert json.loads(space.stream.snapshot())["memory"] == [
        {"id": doc.id, "kind": "document", "title": "Report v2", "updated_seq": 2}
    ]


@pytest.mark.parametrize(
    "kind, content",
    [
        ("spreadsheet", {"columns": ["a", "b"], "rows": [["only one"]]}),
        ("spreadsheet", {"rows": []}),
        ("notebook", {"cells": [{"cell_type": "raw", "source": "x"}]}),
        ("deck", {"slides": []}),
        ("document", ""),
    ],
)
def test_a_badly_shaped_item_is_refused(kind: str, content: object) -> None:
    with pytest.raises(MemoryRefused):
        _space().create(kind, "Item", content)


def test_a_kind_the_actor_does_not_keep_and_too_many_items_are_refused() -> None:
    space = _space(("document",))
    with pytest.raises(MemoryRefused):
        space.create("deck", "Brief", {"slides": [{"title": "t", "body": ""}]})
    for index in range(MAX_ITEMS):
        space.create("document", f"Note {index}", "text")
    with pytest.raises(MemoryRefused):
        space.create("document", "One more", "text")


def test_the_tools_tell_the_actor_a_refusal_in_words() -> None:
    create, update, listed = _space(("document",)).tools()
    made = create("document", "Note", "hello")
    assert listed() == [{"id": made, "kind": "document", "title": "Note"}]
    assert update("nope", "x").startswith("refused:")
    assert create("deck", "Brief", {}).startswith("refused:")


RUNBOOK: Dict[str, Any] = {
    "id": "runbook",
    "kind": "document",
    "title": "Runbook",
    "content": "# Who decides",
}
SPEND: Dict[str, Any] = {
    "id": "spend",
    "kind": "spreadsheet",
    "title": "Spend",
    "content": {"columns": ["Service", "USD"], "rows": [["EC2", 6200]]},
}


def test_the_initial_items_are_there_before_anything_is_written_and_again_at_each_start() -> (
    None
):
    initial = [RUNBOOK, SPEND]
    space = MemorySpace(
        LiveStream(cast=[], props=[], memory=initial),
        ("document", "spreadsheet"),
        initial,
    )
    entries = [
        {
            "id": i["id"],
            "kind": i["kind"],
            "title": i["title"],
            "updated_seq": 0,
            "initial": True,
        }
        for i in initial
    ]
    # Read by their own ids at once, in the snapshot, and no event told them.
    assert space.read("runbook") == RUNBOOK and space.read("spend") == SPEND
    assert json.loads(space.stream.snapshot())["memory"] == entries
    assert _events(space) == []
    # What the actor writes comes after them; a new version of one is no longer initial.
    report = space.create("document", "Report", "draft")
    space.update("runbook", "# Who decides\nA person.")
    assert json.loads(space.stream.snapshot())["memory"] == [
        {"id": "runbook", "kind": "document", "title": "Runbook", "updated_seq": 2},
        entries[1],
        {"id": report.id, "kind": "document", "title": "Report", "updated_seq": 1},
    ]
    assert [i["id"] for i in space.tools()[2]()] == ["runbook", "spend", report.id]
    # The next episode: the initial items as the scene wrote them, nothing else.
    space.clear()
    space.stream.begin_episode("Stage", 1)
    assert space.read("runbook") == RUNBOOK and space.read(report.id) is None
    assert json.loads(space.stream.snapshot())["memory"] == entries
    assert _events(space)[-1]["memory"] == entries


def test_a_scene_without_initial_items_starts_on_an_empty_memory() -> None:
    space = _space()
    space.create("document", "Report", "draft")
    space.clear()
    start = space.stream.begin_episode("Stage", 1)
    assert space.items == {} and json.loads(space.stream.snapshot())["memory"] == []
    assert "memory" not in _events(space)[start - 1]
