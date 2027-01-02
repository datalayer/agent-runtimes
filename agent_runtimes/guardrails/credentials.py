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

from dataclasses import replace
from typing import Any, Awaitable, Callable, Dict, Iterable, List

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

from .redaction import credentials_in, cut, redact, redacted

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
