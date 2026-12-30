# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The main actor's memory space on a live stage: documents, spreadsheets, notebooks and decks, in memory.

Never persisted, started afresh at each episode: emptied, or back to the
scene's initial items (``memory.initial``), which the stream holds in its
snapshot and in each episode's start. Each change is one ``memory``
event (its id, kind, title, op); the content is read by id
(``/live/memory/<id>``), never sent in the stream. Everything is bounded:
the items, their size, a spreadsheet's rows, a deck's slides.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from agent_runtimes.agent.scenes.live.plan import MEMORY_KINDS
from agent_runtimes.agent.scenes.live.stream import LiveStream, cut

#: The items an episode may make.
MAX_ITEMS = 24

#: The largest item, encoded, in bytes.
MAX_BYTES = 64 * 1024

MAX_ROWS = 200
MAX_SLIDES = 20
MAX_CELLS = 40


class MemoryRefused(ValueError):
    """Why an item was not written, in a sentence the actor reads."""


@dataclass
class MemoryItem:
    id: str
    kind: str
    title: str
    content: Any
    updated_seq: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "content": self.content,
        }


def _spreadsheet(content: Any) -> Dict[str, Any]:
    if not isinstance(content, Mapping):
        raise MemoryRefused("A spreadsheet is {columns, rows}.")
    columns = content.get("columns")
    rows = content.get("rows")
    if (
        not isinstance(columns, list)
        or not columns
        or not all(isinstance(c, str) for c in columns)
    ):
        raise MemoryRefused("A spreadsheet's columns are a list of names.")
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise MemoryRefused(f"A spreadsheet's rows are a list of at most {MAX_ROWS}.")
    for row in rows:
        if not isinstance(row, list) or len(row) != len(columns):
            raise MemoryRefused(f"Each row has {len(columns)} cells, one per column.")
    return {"columns": list(columns), "rows": [list(row) for row in rows]}


def _notebook(content: Any) -> Dict[str, Any]:
    import nbformat

    if not isinstance(content, Mapping) or not isinstance(content.get("cells"), list):
        raise MemoryRefused(
            "A notebook is {cells: [{cell_type: markdown|code, source}]}."
        )
    cells = content["cells"]
    if len(cells) > MAX_CELLS:
        raise MemoryRefused(f"A notebook has at most {MAX_CELLS} cells.")
    notebook = nbformat.v4.new_notebook()
    for cell in cells:
        kind = cell.get("cell_type") if isinstance(cell, Mapping) else None
        source = str(cell.get("source") or "") if isinstance(cell, Mapping) else ""
        if kind == "markdown":
            notebook.cells.append(nbformat.v4.new_markdown_cell(source))
        elif kind == "code":
            made = nbformat.v4.new_code_cell(source)
            outputs = cell.get("outputs") or []
            if outputs:
                made.outputs = [
                    nbformat.v4.new_output(
                        "stream", name="stdout", text=str(outputs[0])
                    )
                ]
            notebook.cells.append(made)
        else:
            raise MemoryRefused("A cell is markdown or code.")
    nbformat.validate(notebook)
    return json.loads(nbformat.writes(notebook))


def _deck(content: Any) -> Dict[str, Any]:
    slides = content.get("slides") if isinstance(content, Mapping) else None
    if not isinstance(slides, list) or not slides or len(slides) > MAX_SLIDES:
        raise MemoryRefused(
            f"A deck is {{slides: [{{title, body}}]}}, 1 to {MAX_SLIDES} slides."
        )
    made = []
    for slide in slides:
        if not isinstance(slide, Mapping) or not str(slide.get("title") or "").strip():
            raise MemoryRefused("Each slide has a title and a body.")
        made.append(
            {"title": str(slide["title"]), "body": str(slide.get("body") or "")}
        )
    return {"slides": made}


def _document(content: Any) -> str:
    if not isinstance(content, str) or not content.strip():
        raise MemoryRefused("A document is markdown text.")
    return content


SHAPES: Dict[str, Callable[[Any], Any]] = {
    "document": _document,
    "spreadsheet": _spreadsheet,
    "notebook": _notebook,
    "deck": _deck,
}


class MemorySpace:
    """The main actor's items, by id, each change told to the stream."""

    def __init__(
        self,
        stream: LiveStream,
        kinds: tuple = MEMORY_KINDS,
        initial: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        """``initial``: the items it holds when an episode starts, as they are
        served (``{id, kind, title, content}``); the stream was told of them."""
        self.stream = stream
        self.kinds = tuple(kinds)
        self.initial = tuple(initial)
        self.items: Dict[str, MemoryItem] = {}
        self.clear()

    def clear(self) -> None:
        """Afresh: the initial items, as the scene wrote them, and nothing else.

        Their content is shared, never copied: an update replaces an item's
        content, it does not change it in place.
        """
        self.items = {
            str(item["id"]): MemoryItem(
                id=str(item["id"]),
                kind=str(item["kind"]),
                title=str(item["title"]),
                content=item["content"],
            )
            for item in self.initial
        }

    def read(self, item_id: str) -> Optional[Dict[str, Any]]:
        item = self.items.get(item_id)
        return item.as_dict() if item is not None else None

    def _shaped(self, kind: str, content: Any) -> Any:
        if kind not in self.kinds:
            raise MemoryRefused(
                f"This memory space holds {', '.join(self.kinds)}, not {kind}."
            )
        shaped = SHAPES[kind](content)
        if len(json.dumps(shaped)) > MAX_BYTES:
            raise MemoryRefused(f"An item is at most {MAX_BYTES // 1024} KB.")
        return shaped

    def create(self, kind: str, title: str, content: Any) -> MemoryItem:
        if len(self.items) >= MAX_ITEMS:
            raise MemoryRefused(
                f"The memory space holds {MAX_ITEMS} items an episode; update one instead."
            )
        title = cut(title, 120)
        if not title:
            raise MemoryRefused("An item has a title.")
        item = MemoryItem(
            id=uuid.uuid4().hex[:12],
            kind=kind,
            title=title,
            content=self._shaped(kind, content),
        )
        self.items[item.id] = item
        item.updated_seq = self.stream.append(
            "memory", id=item.id, kind=kind, title=title, op="create"
        )
        return item

    def update(self, item_id: str, content: Any, title: str = "") -> MemoryItem:
        item = self.items.get(item_id)
        if item is None:
            raise MemoryRefused(f"No item {item_id} in the memory space.")
        item.content = self._shaped(item.kind, content)
        if title.strip():
            item.title = cut(title, 120)
        item.updated_seq = self.stream.append(
            "memory", id=item.id, kind=item.kind, title=item.title, op="update"
        )
        return item

    def tools(self) -> List[Callable[..., Any]]:
        """The actor's tools: create and update an item, list them."""
        space = self

        def memory_create(kind: str, title: str, content: Any) -> str:
            """Create an item of the memory space the audience sees.

            kind: document (markdown text), spreadsheet ({columns, rows}),
            notebook ({cells: [{cell_type: markdown|code, source}]}) or deck
            ({slides: [{title, body}]}). Returns its id.
            """
            try:
                return space.create(kind, title, content).id
            except MemoryRefused as refused:
                return f"refused: {refused}"

        def memory_update(item_id: str, content: Any, title: str = "") -> str:
            """Replace an item's content (and its title, when given), by its id."""
            try:
                return space.update(item_id, content, title).id
            except MemoryRefused as refused:
                return f"refused: {refused}"

        def memory_list() -> List[Dict[str, str]]:
            """The items of the memory space: id, kind, title."""
            return [
                {"id": i.id, "kind": i.kind, "title": i.title}
                for i in space.items.values()
            ]

        return [memory_create, memory_update, memory_list]
