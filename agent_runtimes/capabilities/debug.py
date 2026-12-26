# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What a model is sent and what it answers, dumped for `agent --debug`.

Two capabilities, one per side of a model call:

- `ModelRequestDumpCapability` says, before each request to the model, the
  context it goes with (instructions, the conversation so far, the tools
  offered, the settings) and the message being sent.
- `ModelResponseDumpCapability` says, after each answer, the response as
  received: its parts, why it stopped, its tokens.

Both write to the runtime's standard error, credentials withheld
(`redact`), and are built only when `DEBUG_DUMP_ENV` is set: `agent --debug`
sets it for the runtime it starts on this machine. They are placed last, so
the request dumped is the one sent, after every other capability changed it:
last among an agent's capabilities, and last again among a run's own when it
has some (`with_debug_dump`), where only the last of each kind writes. The
inner agents (the specialists, the compaction's summary) carry them too.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, List

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.tools import RunContext

from ..guardrails.credentials import redact, redacted

#: The environment variable that turns both dumps on in a runtime.
DEBUG_DUMP_ENV = "AGENT_RUNTIMES_ENABLE_CAPABILITY_DEBUG_DUMP"

_RULE = "━" * 12

#: The light gray a dump is printed in on a terminal.
SUBTLE = "\033[38;5;245m"
_RESET = "\033[0m"


def debug_dump_enabled() -> bool:
    """Whether this runtime dumps its model calls.

    Returns
    -------
    bool
        True when `DEBUG_DUMP_ENV` says so.
    """
    return os.environ.get(DEBUG_DUMP_ENV, "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def to_stderr(text: str) -> None:
    """Write a dump to standard error, in a light gray on a terminal.

    Parameters
    ----------
    text : str
        The dump.
    """
    sys.stderr.write(subtle(text, sys.stderr.isatty()) + "\n")
    sys.stderr.flush()


def subtle(text: str, colored: bool) -> str:
    """A dump in a light gray, apart from the conversation it is printed in.

    Each line carries its own colour, so a line of another writer printed
    between two of them keeps its own.

    Parameters
    ----------
    text : str
        The dump.
    colored : bool
        Whether the writer is a terminal; ``NO_COLOR`` leaves it plain too.

    Returns
    -------
    str
        The text, each line in `SUBTLE` when coloured.
    """
    if not colored or os.environ.get("NO_COLOR"):
        return text
    return "\n".join(f"{SUBTLE}{line}{_RESET}" for line in text.splitlines())


def _said(value: Any) -> str:
    """A part's content in words: a string as it is, anything else as JSON.

    Credentials are withheld in the value itself, before it is written: one
    with a quote or a backslash would be escaped by JSON, and one of several
    lines broken by the indentation, and neither then recognised in the text.
    """
    value = redacted(value)
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, indent=2, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def _indented(text: str, by: str) -> str:
    return "\n".join(by + line for line in text.splitlines()) or by


def part_lines(part: Any) -> str:
    """One part of a message, its kind first.

    Parameters
    ----------
    part : Any
        A request's or a response's part.

    Returns
    -------
    str
        ``kind [tool] [call id]:`` then the content, indented.
    """
    kind = getattr(part, "part_kind", type(part).__name__)
    name = getattr(part, "tool_name", None)
    call = getattr(part, "tool_call_id", None)
    head = kind + (f" {name}" if name else "") + (f" ({call})" if call else "")
    content = getattr(part, "args", None) if kind == "tool-call" else None
    if content is None:
        content = getattr(part, "content", None)
    return f"{head}:\n{_indented(_said(content), '      ')}"


def message_lines(message: ModelMessage) -> str:
    """A message of the conversation: whose it is, then its parts.

    Parameters
    ----------
    message : ModelMessage
        A request sent to the model or a response of it.

    Returns
    -------
    str
        The message, one block per part.
    """
    whose = "response" if isinstance(message, ModelResponse) else "request"
    parts = "\n".join("    " + part_lines(part) for part in message.parts)
    return f"  {whose}\n{parts}" if parts else f"  {whose} (no part)"


def _of(agent: str) -> str:
    return f" {agent} ·" if agent else ""


def _agent_name(ctx: RunContext[Any]) -> str:
    return str(getattr(getattr(ctx, "agent", None), "name", None) or "")


def _last_of_its_kind(
    capability: AbstractCapability[Any], ctx: RunContext[Any]
) -> bool:
    """Whether a dump is the last of its kind among the run's capabilities.

    Only the last writes. A run's own capabilities come after the agent's
    and change the request after them (what is steered into a run is added
    there): a run that has some ends its list with the dumps
    (`with_debug_dump`), which then see the request as sent, and the agent's
    stay silent rather than dump the same call twice.
    """
    same = [
        other
        for other in (getattr(ctx, "capabilities", None) or {}).values()
        if type(other) is type(capability)
    ]
    return not same or same[-1] is capability


def request_dump(
    step: int, request_context: ModelRequestContext, agent: str = ""
) -> str:
    """What a model is about to be sent.

    Parameters
    ----------
    step : int
        The run's step: its model calls, counted from 1.
    request_context : ModelRequestContext
        The request, as the model will receive it.
    agent : str
        The agent's name, said when it has one: an inner agent's calls (a
        specialist's, the compaction's) are told from the outer agent's.

    Returns
    -------
    str
        The context (instructions, earlier messages, tools, settings), then
        the message being sent, credentials withheld.
    """
    messages: List[ModelMessage] = list(request_context.messages)
    sent = messages[-1] if messages else None
    earlier = messages[:-1]
    parameters = request_context.model_request_parameters
    instructions = [
        _said(part.content) for part in (parameters.instruction_parts or [])
    ] or (
        [sent.instructions]
        if isinstance(sent, ModelRequest) and sent.instructions
        else []
    )
    tools = [tool.name for tool in parameters.function_tools]
    model = request_context.model_id or getattr(request_context.model, "model_name", "")
    lines = [
        f"{_RULE}{_of(agent)} step {step} · request to {model}"
        f" (attempt {request_context.attempt}) {_RULE}",
        "context",
        "  instructions:",
        _indented("\n\n".join(instructions) or "(none)", "    "),
        f"  tools ({len(tools)}): {', '.join(tools) or '(none)'}",
        f"  settings: {_said(dict(request_context.model_settings or {}))}",
        f"  earlier messages ({len(earlier)}):",
    ]
    lines += [_indented(message_lines(message), "  ") for message in earlier]
    lines += ["message being sent", message_lines(sent) if sent else "  (none)"]
    return redact("\n".join(lines))


def response_dump(step: int, response: ModelResponse, agent: str = "") -> str:
    """What a model answered.

    Parameters
    ----------
    step : int
        The run's step the response answers.
    response : ModelResponse
        The response, as received.
    agent : str
        The agent's name, said when it has one.

    Returns
    -------
    str
        The model, why it stopped, its tokens, then its parts, credentials
        withheld.
    """
    usage = response.usage
    lines = [
        f"{_RULE}{_of(agent)} step {step} · response of {response.model_name or '?'} {_RULE}",
        f"  finish reason: {response.finish_reason or '?'}"
        f" · tokens in {usage.input_tokens}, out {usage.output_tokens}",
        message_lines(response),
    ]
    return redact("\n".join(lines))


@dataclass
class ModelRequestDumpCapability(AbstractCapability[Any]):
    """Dump, before each model request, its context and the message sent."""

    sink: Callable[[str], None] = field(default=to_stderr, repr=False)

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Dump the request, and leave it as it is.

        Parameters
        ----------
        ctx : RunContext
            The run.
        request_context : ModelRequestContext
            The request about to be sent.

        Returns
        -------
        ModelRequestContext
            The same request.
        """
        if _last_of_its_kind(self, ctx):
            self.sink(request_dump(ctx.run_step, request_context, _agent_name(ctx)))
        return request_context


@dataclass
class ModelResponseDumpCapability(AbstractCapability[Any]):
    """Dump, after each model request, the response received."""

    sink: Callable[[str], None] = field(default=to_stderr, repr=False)

    async def after_model_request(
        self,
        ctx: RunContext[Any],
        *,
        request_context: ModelRequestContext,
        response: ModelResponse,
    ) -> ModelResponse:
        """Dump the response, and leave it as it is.

        Parameters
        ----------
        ctx : RunContext
            The run.
        request_context : ModelRequestContext
            The request the response answers.
        response : ModelResponse
            The response received.

        Returns
        -------
        ModelResponse
            The same response.
        """
        if _last_of_its_kind(self, ctx):
            self.sink(response_dump(ctx.run_step, response, _agent_name(ctx)))
        return response


def build_debug_dump_capabilities() -> List[AbstractCapability[Any]]:
    """The two dumps, when this runtime is asked for them.

    Returns
    -------
    list
        `ModelRequestDumpCapability` and `ModelResponseDumpCapability` when
        `DEBUG_DUMP_ENV` is set, else none.
    """
    if not debug_dump_enabled():
        return []
    return [ModelRequestDumpCapability(), ModelResponseDumpCapability()]


def with_debug_dump(capabilities: List[Any]) -> List[Any]:
    """Capabilities with the two dumps after them, when this runtime dumps.

    For every list of capabilities built apart from an agentspec's: an inner
    agent's (a specialist's, the compaction's) and a run's own.

    Parameters
    ----------
    capabilities : list
        The capabilities, in their order.

    Returns
    -------
    list
        The same, the dumps last when `DEBUG_DUMP_ENV` is set.
    """
    return [*capabilities, *build_debug_dump_capabilities()]
