# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What a task asks of the person, answered where they answer approvals.

A task of an MCP tool call may stop and ask something before it goes on
(``input_required``, with `TaskHandle.input_requests`): the server asks the
client that holds the task. The client here is a turn of a session, so the
one who answers is that session's person, and they answer where they answer
every other approval: one tool approval per request, shown in the chat and
in the approvals of the platform (`guardrails.tool_approvals`), decided
once. What they decided goes back with one ``tasks/update``
(`agent_runtimes.mcp.tasks.await_task`).

- A confirmation (``elicitation/create`` that asks for no field) is one
  approval: approved is ``accept``, rejected ``decline``, not decided in
  time ``cancel``.
- A request an approval cannot answer (a form with fields to fill, a
  sampling request) is answered ``cancel`` for a form, and left for any
  other method: nothing is made up in the person's name.
- A task that asks nothing of this client (it waits for somebody else, at
  another runtime) is answered by nobody here: the ``mcp_task`` op says who
  it waits for, and nothing more is done.

No request is made here but the approval's own; a task in no session asks
nobody.

@module agent_runtimes.mcp.task_inputs
"""

from __future__ import annotations

import logging
from contextvars import ContextVar
from typing import Any, Awaitable, Callable, Dict, Mapping, Optional

logger = logging.getLogger(__name__)

__all__ = [
    "ACCEPT",
    "CANCEL",
    "DECLINE",
    "ELICITATION",
    "answered_by_the_person",
    "calling",
]

#: The method of a request a person answers.
ELICITATION = "elicitation/create"

#: What an elicitation is answered with.
ACCEPT = "accept"
DECLINE = "decline"
CANCEL = "cancel"

#: The tool whose call is under way in the current task: what an approval names.
_CALLING: ContextVar[str] = ContextVar("agent_runtimes_mcp_tool_calling", default="")

#: ``(conversation, tool, arguments, key) -> bool``: asks the person, True when approved.
Ask = Callable[[str, str, Dict[str, Any], str], Awaitable[bool]]


def calling(tool: Optional[str] = None) -> str:
    """
    Say the tool whose call is under way, or that one is.

    Parameters
    ----------
    tool : str, optional
        Given, it is kept for the rest of the current task.

    Returns
    -------
    str
        The tool's name; ``""`` outside a call.
    """
    if tool is not None:
        _CALLING.set(tool)
    return _CALLING.get()


def _asks_fields(params: Mapping[str, Any]) -> bool:
    """Whether an elicitation asks for fields to fill: more than a yes or a no."""
    schema = params.get("requestedSchema")
    if not isinstance(schema, Mapping):
        return False
    return bool(schema.get("properties"))


async def _approved(
    conversation: str, tool: str, arguments: Dict[str, Any], key: str
) -> bool:
    """Ask the session's person through a tool approval; True when approved.

    Raises
    ------
    TimeoutError
        When nobody decided in the approval's time.
    """
    from agent_runtimes.agents.sessions import session_of  # noqa: PLC0415
    from agent_runtimes.guardrails.approved_calls import filed  # noqa: PLC0415
    from agent_runtimes.guardrails.tool_approvals import (  # noqa: PLC0415
        ToolApprovalConfig,
        ToolApprovalManager,
        ToolApprovalRejectedError,
        ToolApprovalTimeoutError,
    )

    live = session_of(conversation)
    config = ToolApprovalConfig.from_env()
    config.agent_id = str(getattr(live, "agent_id", "") or config.agent_id)
    try:
        await ToolApprovalManager(config).request_and_wait(
            tool_name=tool,
            tool_args=filed(arguments),
            tool_call_id=key,
            arguments=arguments,
        )
    except ToolApprovalRejectedError:
        return False
    except ToolApprovalTimeoutError as late:
        raise TimeoutError(str(late)) from None
    return True


async def answered_by_the_person(
    conversation: str,
    server: str,
    handle: Any,
    *,
    ask: Optional[Ask] = None,
) -> Optional[Dict[str, Any]]:
    """
    Answer what a task asks, by the person of the session its call was made in.

    Parameters
    ----------
    conversation : str
        The uid of the session the call was made in; ``""`` for none.
    server : str
        The id of the toolset the tool is of.
    handle : TaskHandle
        The task, as the server last said it: what it asks, by key.
    ask : Callable, optional
        What asks the person (a test's stand-in); a tool approval by default.

    Returns
    -------
    dict or None
        The responses by key, for ``tasks/update``; None when nothing is
        asked of this client, or nobody is there to answer.
    """
    requests = handle.input_requests or {}
    if not conversation or not requests:
        return None
    tool = calling() or f"{server or 'mcp'} task"
    answers: Dict[str, Any] = {}
    for key, request in requests.items():
        if not isinstance(request, Mapping) or request.get("method") != ELICITATION:
            logger.info(
                "Task %s asks %s, which no person answers here.",
                handle.task_id,
                (request or {}).get("method")
                if isinstance(request, Mapping)
                else type(request).__name__,
            )
            continue
        params = request.get("params")
        params = params if isinstance(params, Mapping) else {}
        if _asks_fields(params):
            # Nothing is filled in the person's name: said not answered.
            answers[key] = {"action": CANCEL}
            continue
        arguments = {
            "asks": str(params.get("message") or handle.status_message or ""),
            "task": handle.task_id,
            "server": server,
        }
        try:
            approved = await (ask or _approved)(
                conversation, tool, arguments, f"mcp_task:{handle.task_id}:{key}"
            )
        except TimeoutError:
            answers[key] = {"action": CANCEL}
            continue
        answers[key] = {"action": ACCEPT if approved else DECLINE}
    return answers or None
