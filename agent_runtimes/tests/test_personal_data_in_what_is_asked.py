# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``pii_action``: what is done of the personal data in what a person asks.

``block`` stops the message, ``redact`` takes the data out of what the model
is given and of what the conversation keeps, ``warn`` lets it through and says
so.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import (
    BinaryContent,
    ImageUrl,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextContent,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.capabilities import build_input_checks
from agent_runtimes.compaction.capability import CompactionCapability
from agent_runtimes.context.delegation import (
    SteerCapability,
    close_steering,
    deliver_steer,
    open_steering,
)
from agent_runtimes.guardrails.common import InputBlockedError
from agent_runtimes.guardrails.input_output_safety import PiiDetectorCapability
from agent_runtimes.memory.capability import MemoryCapability
from agent_runtimes.memory.ephemeral import EphemeralMemory
from agent_runtimes.tests.test_apps_record import app, recorded

MAIL = "write to ada@example.org"
REDACTED = "write to [email]"


def _agent(capabilities: list[Any], call_first: bool = False) -> tuple[Any, list[str]]:
    """An agent, and what its model was given at each request."""
    seen: list[str] = []

    def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(str(messages))
        if call_first and len(seen) == 1:
            return ModelResponse(parts=[ToolCallPart("look", {})])
        return ModelResponse(parts=[TextPart("Done")])

    return Agent(FunctionModel(answer), capabilities=capabilities), seen


def _action(action: str | None) -> list[Any]:
    entry: dict[str, Any] = {"pii_detection": True}
    if action is not None:
        entry["pii_action"] = action
    return build_input_checks([{"data_handling": entry}])


@pytest.mark.asyncio
@pytest.mark.parametrize("action", [None, "block"])
async def test_block_is_what_is_done_when_nothing_is_said(action: str | None) -> None:
    agent, seen = _agent(_action(action))
    with pytest.raises(InputBlockedError, match="PII detected in input: email"):
        await agent.run(MAIL)
    assert seen == []


@pytest.mark.parametrize("action", ["log", "Redact", "mask"])
def test_an_action_that_is_none_is_refused(action: str) -> None:
    with pytest.raises(ValueError, match="one of block, redact, warn"):
        _action(action)


@pytest.mark.asyncio
@pytest.mark.parametrize("way", ["prompt", "session"])
async def test_redact_is_what_the_model_reads_and_the_conversation_keeps(
    way: str,
) -> None:
    agent, seen = _agent(_action("redact"))
    if way == "prompt":
        ran = await agent.run(MAIL)
    else:
        ran = await agent.run(
            message_history=[ModelRequest(parts=[UserPromptPart(MAIL)])]
        )
    kept = ran.all_messages()
    assert REDACTED in seen[0] and "ada@" not in seen[0]
    assert REDACTED in str(kept) and "ada@" not in str(kept)
    # A conversation that went on before the spec asked for it is read too.
    old = [
        ModelRequest(parts=[UserPromptPart("I am bob@example.org")]),
        ModelResponse(parts=[TextPart("Hello")]),
    ]
    await agent.run("And?", message_history=old)
    assert "I am [email]" in seen[1] and "bob@" not in seen[1]


@pytest.mark.asyncio
async def test_redact_reads_an_attachment_that_is_text_and_leaves_the_others() -> None:
    agent, seen = _agent(_action("redact"))
    image = ImageUrl("https://example.org/a.png")
    picture = BinaryContent(data=b"ada@example.org", media_type="image/png")
    note = BinaryContent(data=b"call 06 12 34 56 78", media_type="text/plain")
    ran = await agent.run(["a", TextContent(MAIL), note, image, picture])
    [part] = ran.all_messages()[0].parts
    assert part.content[1].content == REDACTED
    assert part.content[2].data == b"call [phone]"
    assert part.content[3] is image and part.content[4] is picture
    # The very message it was given, when there is nothing to take out.
    words = "nothing personal"
    assert PiiDetectorCapability(action="redact").as_given(words) is words


@pytest.mark.asyncio
async def test_redact_reads_what_is_steered_and_a_text_it_knows_only_once() -> None:
    [check] = _action("redact")
    read: list[str] = []
    redact = check._check.redact

    class Counted:
        def check(self, text: str) -> Any:
            return None

        def redact(self, text: str) -> str:
            read.append(text)
            return redact(text)

    agent, seen = _agent([check, SteerCapability(run_id="steered")], call_first=True)

    @agent.tool_plain
    def look() -> str:
        assert deliver_steer("steered", MAIL)
        return "the tool says bob@example.org"

    check._check = Counted()
    open_steering("steered")
    try:
        await agent.run("Hello")
    finally:
        close_steering("steered")
    assert REDACTED in seen[1] and "ada@" not in seen[1]
    # What a tool gives is not what a person asks.
    assert "bob@example.org" in seen[1]
    assert read.count("Hello") == 1


@pytest.mark.asyncio
async def test_a_conversation_redacted_is_still_compacted_once() -> None:
    """The data is taken out of the conversation itself, not of a copy of it."""
    compaction = CompactionCapability(
        max_tokens=60,
        min_messages=2,
        trigger_fraction=0.5,
        keep_fraction=0.2,
        keep_messages=2,
    )
    asked: list[str] = []

    async def summarize(messages: Any, *_: Any) -> str:
        asked.append(str(messages))
        return "They met."

    compaction._summarize = summarize  # type: ignore[method-assign]
    agent, seen = _agent([*_action("redact"), compaction])
    history: list[ModelMessage] = []
    for _ in range(6):
        history.append(ModelRequest(parts=[UserPromptPart(MAIL + " please" * 8)]))
        history.append(ModelResponse(parts=[TextPart("Sure, done as you said.")]))
    ran = await agent.run("And?", message_history=history)
    assert len(asked) == 1 and "ada@" not in asked[0]
    assert len(ran.all_messages()) < len(history)


@pytest.mark.asyncio
@pytest.mark.parametrize(("action", "given"), [("redact", REDACTED), ("warn", MAIL)])
async def test_what_is_let_through_is_said_in_the_record(
    action: str, given: str
) -> None:
    agent, sent = recorded(app(["conversations", "checks"]), "done")
    await agent.run(MAIL, capabilities=_action(action))
    entries = sent[0]["entries"]
    [turn] = [entry for entry in entries if entry["kind"] == "turn"]
    assert turn["payload"]["asked"] == given
    [check] = [entry for entry in entries if entry["kind"] == "check"]
    assert check["payload"] == {"stage": "input", "action": action, "kinds": ["email"]}
    assert "ada@" not in str(check)


@pytest.mark.asyncio
async def test_memory_keeps_what_the_model_was_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kept: list[Any] = []

    class Backend(EphemeralMemory):
        async def add(self, messages: list[dict], *_: Any, **__: Any) -> Any:
            kept.append(messages)

    monkeypatch.setattr("agent_runtimes.memory.capability.run_session", lambda: "s")
    memory = MemoryCapability(backend=Backend(), auto_store=True, expose_tools=False)
    agent, _ = _agent([*_action("redact"), memory])
    await agent.run(MAIL)
    assert kept[0][0] == {"role": "user", "content": REDACTED}
