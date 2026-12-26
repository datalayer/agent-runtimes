# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Files attached in the chat's composer.

An agent whose spec names no ``interface.uploads`` takes the default
kinds (images, recordings, PDFs, text files); the files sent at once weigh
25 MB together at most. A chat with no session upload route puts the files
in its AG-UI message, and the runtime gives its model an image, a
recording or a PDF whole — or refuses, in a sentence, what its model would
never see.
"""

from __future__ import annotations

import base64
from typing import Any, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from pydantic_ai import Agent
from pydantic_ai.messages import BinaryContent, ModelMessage, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from agent_runtimes.agents import UploadedFile, uploads
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.routes import agents
from agent_runtimes.routes.agui import (
    ensure_agui_dispatch,
    register_agui_agent,
    unregister_agui_agent,
)
from agent_runtimes.sessions import (
    MemoryConversationStore,
    forget_sessions,
    new_sessions,
)
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    REPORT,
    Runtime,
    Said,
    answer_of,
    as_,
    data_url,
    events_of,
    remote,
    runtime,
    uid,
    uploaded,
)

AGENT = "attachments"
AGUI = f"/api/v1/ag-ui/{AGENT}/"
MB = 1024 * 1024


class Seeing(Said):
    """A model that keeps the media type of each file it is given whole."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: List[str] = []
        self.read: List[str] = []

    def said(self, messages: List[ModelMessage]) -> str:
        for message in messages:
            for part in getattr(message, "parts", []):
                if isinstance(part, UserPromptPart) and isinstance(part.content, list):
                    self.seen.extend(
                        item.media_type
                        for item in part.content
                        if isinstance(item, BinaryContent)
                    )
                    self.read.extend(
                        item for item in part.content if isinstance(item, str)
                    )
        return super().said(messages)


@pytest.fixture()
def seeing(runtime: Runtime) -> Iterator[Seeing]:  # noqa: F811 - the fixture
    """An agent made as such, served over AG-UI at its own address."""
    from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
    from agent_runtimes.transports import AGUITransport

    kept = new_sessions(AGENT, "attacher", store=MemoryConversationStore())
    model = Seeing()
    agent = Agent(
        FunctionModel(model, stream_function=model.stream), capabilities=[kept]
    )
    adapter = PydanticAIAdapter(agent, agent_id=AGENT)
    register_agui_agent(AGENT, AGUITransport(adapter, agent_id=AGENT))
    agents._agentspecs[AGENT] = {"agent_spec_id": "attacher", "name": "Attacher"}
    try:
        yield model
    finally:
        unregister_agui_agent(AGENT)
        agents._agentspecs.pop(AGENT, None)
        forget_sessions(AGENT)


@pytest.fixture()
def web(seeing: Seeing) -> Iterator[TestClient]:
    from agent_runtimes.app import create_app

    app = create_app()
    with TestClient(app, client=("10.0.0.4", 50000)) as client:
        ensure_agui_dispatch(app, f"/api/v1/ag-ui/{AGENT}", AGENT)
        yield client


def part(kind: str, media_type: str, content: bytes = b"x") -> Dict[str, Any]:
    """A file as the chat puts it in its message."""
    return {
        "type": kind,
        "source": {
            "type": "data",
            "value": base64.b64encode(content).decode("ascii"),
            "mimeType": media_type,
        },
    }


def run(web: TestClient, thread: str, content: Any) -> Any:
    return web.post(
        AGUI,
        headers=as_("ada"),
        json={
            "threadId": thread,
            "runId": "run-1",
            "messages": [{"id": "u0", "role": "user", "content": content}],
            "tools": [],
            "context": [],
            "state": None,
            "forwardedProps": None,
        },
    )


# --- the rules --------------------------------------------------------------------


def test_an_agent_that_names_no_uploads_takes_the_default_kinds() -> None:
    plain = load_agent({**ASSISTANT, "interface": {}})
    assert uploads.uploads_of(plain) is uploads.DEFAULT_UPLOADS
    taken = [
        UploadedFile("p.png", "image/png", b"x"),
        UploadedFile("a.pdf", "application/pdf", b"x"),
        UploadedFile("notes.md", "", b"x"),
        UploadedFile("talk.webm", "audio/webm", b"x"),
    ]
    assert uploads.unasked_refused(plain, taken) is None
    assert uploads.unasked_refused(
        plain, [UploadedFile("a.zip", "application/zip", b"x")]
    ) == (
        "a.zip is not a kind of file Notes Assistant takes: it takes image/*, "
        "audio/*, application/pdf, " + ", ".join(uploads.TEXT_KINDS) + "."
    )
    assert uploads.unasked_refused(
        plain, [UploadedFile("big.png", "image/png", b"x" * (11 * MB))]
    ) == ("big.png is 11.0 MB: Notes Assistant takes image/* of at most 10 MB.")
    assert uploads.unasked_refused(
        plain, [UploadedFile(f"{i}.png", "image/png", b"x") for i in range(6)]
    ) == ("6 files were sent at once: Notes Assistant takes at most 5.")


def test_an_agent_whose_page_asks_for_its_files_takes_none_in_its_composer() -> None:
    report = load_agent(REPORT)
    assert uploads.uploads_of(report) is None
    assert uploads.unasked_refused(
        report, [UploadedFile("a.csv", "text/csv", b"a")]
    ) == (
        "File Reporter takes no file sent with a message: its page asks for the "
        "files it takes."
    )


def test_the_files_sent_at_once_weigh_25_mb_together_at_most() -> None:
    plain = load_agent({**ASSISTANT, "interface": {}})
    heavy = [UploadedFile(f"{i}.png", "image/png", b"x" * (9 * MB)) for i in range(3)]
    assert uploads.unasked_refused(plain, heavy) == (
        "The files sent at once are 27.0 MB together: at most 25 MB go with "
        "one message."
    )


def test_the_parts_of_a_message_are_refused_when_the_model_would_not_see_them() -> None:
    said = [{"type": "text", "text": "Look."}]
    assert uploads.inline_refused([{"role": "user", "content": "Hi"}]) is None
    assert (
        uploads.inline_refused(
            [{"role": "user", "content": [*said, part("image", "image/png")]}]
        )
        is None
    )
    assert uploads.inline_refused(
        [{"role": "user", "content": [*said, part("video", "video/mp4")]}]
    ) == (
        "Part 2 (video/mp4) is not a file an agent is given: it takes images, "
        "recordings and PDFs, and text files as text."
    )
    assert uploads.inline_refused(
        [{"role": "user", "content": [*said, part("document", "application/zip")]}]
    ) == (
        "Part 2 (application/zip) is not a document an agent is given: it takes "
        "application/pdf."
    )
    assert (
        uploads.inline_refused(
            [{"role": "user", "content": [part("image", "image/png", b"x" * 26 * MB)]}]
        )
        == "Part 1 (image/png) is 26.0 MB: a file is 25 MB at most."
    )
    # A URL its model's provider fetches: nothing to weigh.
    assert (
        uploads.inline_refused(
            [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "url",
                                "value": "https://example.org/p.png",
                                "mimeType": "image/png",
                            },
                        }
                    ],
                }
            ]
        )
        is None
    )


# --- over AG-UI, with no session upload route ---------------------------------------


def test_an_image_in_the_message_goes_to_the_model_whole(
    seeing: Seeing, web: TestClient
) -> None:
    events = events_of(
        run(
            web,
            uid("attach-0001"),
            [
                {"type": "text", "text": "What is in it?"},
                part("image", "image/png", b"\x89PNG\r\n\x1a\n"),
                part("document", "application/pdf", b"%PDF-1.4"),
            ],
        )
    )
    assert "RUN_ERROR" not in [event["type"] for event in events]
    assert answer_of(events)
    assert seeing.seen == ["image/png", "application/pdf"]


def test_a_part_its_model_would_never_see_is_refused(
    seeing: Seeing, web: TestClient
) -> None:
    events = events_of(
        run(
            web,
            uid("attach-0002"),
            [{"type": "text", "text": "Watch."}, part("video", "video/mp4")],
        )
    )
    # Said as the run's error, in the runtime's sentence; the model never run.
    assert [(event["type"], event.get("message")) for event in events] == [
        (
            "RUN_ERROR",
            "The agent refused the turn (422): Part 2 (video/mp4) is not a file "
            "an agent is given: it takes images, recordings and PDFs, and text "
            "files as text.",
        )
    ]
    assert seeing.prompts == []


# --- an agent made as such, through its session path ----------------------------------


def test_an_agent_made_as_such_is_given_the_files_uploaded_for_its_turn(
    seeing: Seeing,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """The session path's agent run as such (``runtime-agent``): the files
    uploaded for its conversation reach its model, an image whole and a
    text file in the message."""
    thread = uid("attach-0003")
    refs = uploaded(
        remote,
        AGENT,
        thread,
        [
            {
                "name": "p.png",
                "type": "image/png",
                "data_url": data_url(b"\x89PNG\r\n\x1a\n", "image/png"),
            },
            {
                "name": "notes.md",
                "type": "text/markdown",
                "data_url": data_url(b"# Tea\n", "text/markdown"),
            },
        ],
        headers=as_("ada"),
    )
    events = events_of(
        remote.post(
            f"/api/v1/agents/agents/{AGENT}/ag-ui/",
            headers=as_("ada"),
            json={
                "threadId": thread,
                "runId": "run-1",
                "messages": [{"id": "u0", "role": "user", "content": "Read them."}],
                "tools": [],
                "context": [],
                "state": None,
                "forwardedProps": {"agent": {"files": refs}},
            },
        )
    )
    assert "RUN_ERROR" not in [event["type"] for event in events]
    assert seeing.seen == ["image/png"]
    assert seeing.read == [
        "Read them.\n\nThe file p.png (image/png) is attached.\n\n"
        "The file notes.md (text/markdown):\n```\n# Tea\n```"
    ]
