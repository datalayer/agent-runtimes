# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Credentials are never shown to the model.

A connection uses a stored secret through the tool: the runtime holds the
secret (an environment variable, a value a configure gave it, the header an
MCP server is started with) and the tool sends it where it goes. What the
model reads — its instructions, the prompt, a tool's description, a tool's
result, a tool's error — never holds it, nor does what is kept of a run (the
record, the transcript, the spans) or a sentence an error is said in.

What a secret is, the secrets this runtime holds and the redaction are the
Shield's (:mod:`agent_shield.guardrails.credentials`), the same the audit and
the receipts are written through. Two things are redacted, each as
``REDACTED`` (``[redacted]``):

- **a secret this runtime holds**, by its value: every environment variable
  whose name says it is one (``is_secret_name``: ``*_KEY``, ``*_TOKEN``,
  ``*_SECRET``, ``*_PASSWORD``, ``*_SECRET_<UID>``…), and every value given to
  it as one (``hold``) — an MCP server's expanded header, a deployment's
  user secret;
- **what looks like a credential**, by its shape: a private key, an AWS key,
  a GitHub or Slack token, an API key, a signed token — the built-in check
  of every agent. The shapes are the precise ones: what a model reads is
  files, commands' output and documentation, where ``token = load()`` is
  code, not a credential.

:class:`CredentialsWithheldCapability` is given to every agent the runtime
makes; :func:`redact` is what everything else said or kept goes through.

What it cannot do: code the model writes runs in a sandbox that has the
skills' declared secrets in its environment (a skill's script needs them;
only what the specs declare is given, :mod:`.declared_secrets`), and code can
print a secret changed — reversed, encoded — which no value matches.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Mapping

from agent_shield.guardrails import credentials as shield
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import (
    ToolFailed,
    ToolFailedError,
    ToolRetryError,
)
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    SystemPromptPart,
    TextPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.tools import ToolDefinition

__all__ = [
    "CredentialsWithheldCapability",
    "ToolErrorWithheld",
    "credentials_in",
    "credentials_withheld",
    "cut",
    "redact",
    "redact_messages",
    "redacted",
]

#: What looks like a credential and the Shield's shapes pass over: one written
#: right after a hyphen (``backup-AKIA…``), and a Google key a hyphen follows.
_BY_KIND = (
    ("an AWS access key", r"(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("a GitHub token", r"gh[pousr]_[A-Za-z0-9]{36,}\b"),
    ("a Slack token", r"xox[abposr]-[A-Za-z0-9-]{10,}\b"),
    ("an API key", r"sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}\b"),
    ("a Google API key", r"AIza[0-9A-Za-z_-]{35}\b"),
    (
        "a signed token",
        r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
    ),
)
_PASSED_OVER = re.compile(r"\b(?:" + "|".join(f"({p})" for _, p in _BY_KIND) + ")")
#: One of these is in a text that holds one: the pattern is put to no other.
_NEEDS = ("AIza", "-AKIA", "-ASIA", "-gh", "-xox", "-sk-", "-eyJ")


def _passed_over(text: str) -> bool:
    return any(need in text for need in _NEEDS)


def redact(text: str) -> str:
    """A text with every credential in it redacted, as a model or a person reads it.

    The secrets this runtime holds, by their value, then what has a
    credential's own shape; a key block to its end.
    """
    text = shield.redact(text, precise=True)
    if text and _passed_over(text):
        text = _PASSED_OVER.sub(shield.REDACTED, text)
    return text


#: How much of a text is read beyond where it is cut: more than a credential
#: is long, but one this runtime holds, whose own length is taken then.
_BEYOND = 8192


def cut(text: str, limit: int, more: str = "") -> str:
    """The start of a text, every credential in it redacted.

    Redacted, then cut: the start of a credential that runs over the cut has
    its shape no longer, and would be shown. Only what is shown, and as much
    after it as a credential may be long, is read.

    Parameters
    ----------
    text : str
        The text.
    limit : int
        How many characters of it to keep.
    more : str
        What to end it with when there was more.

    Returns
    -------
    str
        Its start, without a credential.
    """
    held = shield.held_secrets()
    beyond = max(_BEYOND, len(held[0]) if held else 0)
    window = limit + beyond
    said = redact(text[:window])
    if len(text) > window and len(said) - beyond < limit:
        # What was redacted brought nearer what may be half a credential.
        said = redact(text)
    return said[:limit] + more if len(said) > limit else said


def redacted(value: Any) -> Any:
    """``value`` with every credential in it redacted, its shape kept.

    Text, and the text of a list, a tuple or a mapping, is redacted in place
    of its own; any other value that holds one is said as its redacted text.
    """
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Mapping):
        return {key: redacted(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [redacted(inner) for inner in value]
    if isinstance(value, tuple):
        return tuple(redacted(inner) for inner in value)
    text = str(value)
    said = redact(text)
    return value if said == text else said


def credentials_in(value: Any) -> List[str]:
    """The kinds of credential a value holds, in order, each once."""
    found = shield.credentials_in(value, precise=True)
    text = value if isinstance(value, str) else str(value)
    if _passed_over(text):
        for match in _PASSED_OVER.finditer(text):
            kind = _BY_KIND[(match.lastindex or 1) - 1][0]
            if kind not in found:
                found.append(kind)
    return found


# --- what the model reads ------------------------------------------------------------


class ToolErrorWithheld(RuntimeError):
    """A tool's error that held a credential, said with it withheld.

    Raised from nothing (``from None``): the original, which holds it, is
    neither chained nor logged with the traceback.
    """

    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind


def _redact_part(part: Any) -> None:
    """Redact what a part of a message says, in place."""
    if isinstance(part, (SystemPromptPart, TextPart)):
        part.content = redact(part.content)
    elif isinstance(part, UserPromptPart):
        if isinstance(part.content, str):
            part.content = redact(part.content)
        else:
            part.content = [
                redact(item) if isinstance(item, str) else item for item in part.content
            ]
    elif isinstance(part, ToolReturnPart):
        part.content = redacted(part.content)
    elif isinstance(part, RetryFeedbackPart):
        # What a retry tells the model of an answer it could not use; a tool
        # asked again is its ToolReturnPart, redacted above.
        part.content = redacted(part.content)


def redact_messages(messages: Iterable[Any]) -> None:
    """Redact a conversation's messages in place: what it keeps is what was sent."""
    for message in messages:
        if isinstance(message, (ModelRequest, ModelResponse)):
            for part in message.parts:
                _redact_part(part)
            instructions = getattr(message, "instructions", None)
            if isinstance(instructions, str):
                message.instructions = redact(instructions)


def _redacted_tool(tool: ToolDefinition) -> ToolDefinition:
    description = tool.description
    schema = tool.parameters_json_schema
    said = redact(description) if description else description
    shown = redacted(schema) if schema else schema
    if said == description and shown == schema:
        return tool
    return replace(tool, description=said, parameters_json_schema=shown)


class CredentialsWithheldCapability(AbstractCapability[Any]):
    """Nothing the model reads holds a credential.

    - **a tool's result and its error** are redacted as the tool returns,
      before anything else reads them — the other capabilities, the record,
      the stream to the browser, the span of the call;
    - **a tool's description and parameters** as the tools are given;
    - **every request to the model** — its instructions, the prompt, what
      came back from the page (``host_context``), a retry — as it is sent,
      the conversation kept as it was sent.

    Placed last among an agent's capabilities: it then wraps each tool call
    innermost, and reads each request after every other capability added to it.
    """

    async def prepare_tools(
        self, ctx: RunContext[Any], tool_defs: list[ToolDefinition]
    ) -> list[ToolDefinition]:
        return [_redacted_tool(tool) for tool in tool_defs]

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: Any
    ) -> Any:
        redact_messages(request_context.messages)
        parameters = request_context.model_request_parameters
        parts = getattr(parameters, "instruction_parts", None)
        tools = getattr(parameters, "function_tools", None)
        changes: Dict[str, Any] = {}
        if parts:
            changes["instruction_parts"] = [
                replace(part, content=redact(part.content)) for part in parts
            ]
        if tools:
            changes["function_tools"] = [_redacted_tool(tool) for tool in tools]
        if changes:
            request_context = replace(
                request_context,
                model_request_parameters=replace(parameters, **changes),
            )
        return request_context

    async def wrap_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: Any,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: Callable[[dict[str, Any]], Awaitable[Any]],
    ) -> Any:
        try:
            result = await handler(args)
        except ToolRetryError as error:
            part = error.tool_retry
            said = redacted(part.content)
            if said == part.content:
                raise
            raise ToolRetryError(replace(part, content=said)) from None
        except ToolFailedError as error:
            part = error.tool_failed
            said = redacted(part.content)
            if said == part.content:
                raise
            raise ToolFailedError(replace(part, content=said)) from None
        except ModelRetry as error:
            said = redact(error.message)
            if said == error.message:
                raise
            raise ModelRetry(said) from None
        except ToolFailed as error:
            said = redact(error.message)
            if said == error.message:
                raise
            raise ToolFailed(said) from None
        except Exception as error:
            text = str(error)
            said = redact(text)
            if said == text:
                raise
            raise ToolErrorWithheld(said, type(error).__name__) from None
        return redacted(result)


def credentials_withheld(capabilities: List[Any]) -> List[Any]:
    """``capabilities`` with :class:`CredentialsWithheldCapability` last, once.

    Before it, once, :class:`~agent_runtimes.context.eviction.ToolResultsBoundedCapability`:
    every agent the runtime makes ends with both, so no tool result the model
    reads holds a credential or is larger than the limit. It wraps the
    redaction, so what it cuts is already redacted.
    """
    from ..context.eviction import ToolResultsBoundedCapability

    kept = [
        capability
        for capability in capabilities
        if not isinstance(
            capability, (CredentialsWithheldCapability, ToolResultsBoundedCapability)
        )
    ]
    return [*kept, ToolResultsBoundedCapability(), CredentialsWithheldCapability()]
