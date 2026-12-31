# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A tool's display, kept for the page; its model view, for the model.

An MCP tool may answer with a Reactor UI display beside its result, in the
result's ``_meta["reactor.ui/display"]`` — the gateway's ``pap_sign_in`` with
a ``PapSignIn``. pydantic-ai's MCP client maps a result to what the model reads
and drops ``_meta``, so the display would never reach the page.

:class:`DisplayMCPToolset` is the MCP toolset agent-runtimes builds everywhere.
A call whose result carries a display returns a ``ToolReturn``:

- the model reads the display's model view — its type, its text and its
  ``both`` fields, never a ``page`` one (a device sign-in's page and code);
  a display whose type is not registered here gives the model its text only,
  since nothing here can tell which of its fields are for the page;
- the page receives the whole wire display, as the return's ``metadata``
  (:func:`page_meta`), which the AG-UI stream puts beside the result the page
  draws (``agent_runtimes.transports.agui_displays``).

A result without a display passes through as pydantic-ai maps it.

A tool that ships an MCP App (its ``_meta.ui.resourceUri`` names a ``ui://``
page) answers the same way: pydantic-ai keeps the server's whole result beside
what the model reads, and the toolset hands it to the page as a display
(``agent_runtimes.mcp.apps.app_display``), which the chat's ``mcp-apps``
renderer draws. The toolset's client declares the MCP Apps extension to its
server at ``initialize``.

A server that no longer knows the toolset's session (its process restarted,
its replica changed, or it reaped the session as idle) answers 404 "Session
not found". The MCP spec says the client then opens a new session; the SDK's
client gives up instead, and the run failed with ``RuntimeError: Session not
found``. The toolset opens a new session once and asks that one call again
(:func:`session_lost`); a second loss, or any other error, surfaces as before.

A deployment's principal token is narrowed to its execution, which ends when
the deployment moves to a new spec version; the gateway then refuses every call
made with it (:func:`execution_ended`). A toolset given ``renew_token`` asks it
for a new token once and asks the call again; no new token, or the same
refusal again, is the tool's answer in a sentence, with no third call.
"""

from __future__ import annotations

import dataclasses
import logging
from contextlib import AsyncExitStack
from contextvars import ContextVar
from typing import Any

# The display types the runtime's tools answer with: importing them registers
# them in `DISPLAY_TYPES` (PAP's sign-in, from the gateway's `pap_sign_in`).
import personal_agent_protocol.ui  # noqa: F401
from fastmcp.client.client import CallToolResult
from fastmcp.exceptions import McpError, ToolError
from mcp.types import INVALID_REQUEST, TextContent
from pydantic_ai._mcp_apps import MCP_APP_METADATA_KEY
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ToolReturn, ToolReturnPart
from reactor.ui import DISPLAY_META_KEY, DISPLAY_TYPES, DisplayWire

from agent_runtimes.mcp.apps import app_display, apps_extension
from agent_runtimes.mcp.held_calls import HELD_META_KEY

__all__ = [
    "MCP_INIT_TIMEOUT",
    "CODE_CALL_SERVER",
    "CONTENTS_SERVER",
    "ConnectionNotRenewed",
    "DisplayMCPToolset",
    "McpServerUnreachable",
    "execution_ended",
    "mcp_server_of",
    "model_view_of",
    "page_meta",
    "page_view",
    "returned",
    "session_lost",
]

logger = logging.getLogger(__name__)


#: The MCP server a call of the agent's code goes to, as the sandbox's proxy
#: names it, with the tool it calls: ``(tool, server)``. The code's calls are
#: made outside the run's tool manager (``CodeRun.call``), so their server is
#: said here, in the call's own context, and nowhere guessed.
CODE_CALL_SERVER: ContextVar[tuple[str, str]] = ContextVar(
    "code_call_server", default=("", "")
)

#: The server a Contents MCP session's tools are called on, as the sandbox's
#: proxy names it (``contents__<tool>``).
CONTENTS_SERVER = "contents"


def mcp_server_of(ctx: Any, tool_name: str) -> str:
    """The MCP server a tool of the run is called on: its toolset's id
    (``odoo-accounting``, the id `MCPServerLifecycle` gives each server's
    toolset), ``contents`` for a Contents MCP session's, the server the
    sandbox's proxy names for a call of the agent's code
    (`CODE_CALL_SERVER`); ``""`` for a tool that is no MCP server's, the
    agent's own.

    Read off the toolset the run holds the tool from, through the toolsets
    that combine and wrap it, never off the tool's name: a server's tool
    needs no prefix and no entry in its spec to be the server's.
    """
    from agent_runtimes.mcp.contents_toolset import ContentsMcpToolset

    called, server = CODE_CALL_SERVER.get()
    if called and called == tool_name:
        return server
    manager = getattr(ctx, "tool_manager", None)
    tool = (getattr(manager, "tools", None) or {}).get(tool_name)
    while tool is not None:
        toolset = getattr(tool, "toolset", None)
        while toolset is not None:
            if isinstance(toolset, MCPToolset):
                return str(toolset.id or "")
            if isinstance(toolset, ContentsMcpToolset):
                return CONTENTS_SERVER
            toolset = getattr(toolset, "wrapped", None)
        tool = getattr(tool, "source_tool", None)
    return ""


#: What the SDK's client raises when the server answers 404 to a request on a
#: session it does not know: the body the SDK's server sends ("Session not
#: found"), the client's own wording for a 404 without a JSON-RPC body
#: ("Session terminated"), and a terminated transport's body.
SESSION_LOST_MESSAGES = frozenset(
    {
        "Session not found",
        "Session terminated",
        "Not Found: Session has been terminated",
    }
)


def session_lost(error: BaseException) -> bool:
    """
    Whether an MCP call failed because the server no longer knows the session.

    Parameters
    ----------
    error : BaseException
        What the call raised.

    Returns
    -------
    bool
        True for the SDK's protocol error with code ``INVALID_REQUEST`` and one
        of :data:`SESSION_LOST_MESSAGES`, bare or the only kind in a group;
        False for anything else.
    """
    if isinstance(error, BaseExceptionGroup):
        return all(session_lost(leaf) for leaf in error.exceptions)
    return (
        isinstance(error, McpError)
        and error.error.code == INVALID_REQUEST
        and error.error.message in SESSION_LOST_MESSAGES
    )


#: The JSON-RPC code of the Datalayer gateway's refusals (its enforcement's
#: ``JSON_RPC_FORBIDDEN``), answered with HTTP 200 as an answer to the call.
GATEWAY_REFUSED = -32000


def execution_ended(error: BaseException) -> bool:
    """
    Whether the gateway refused a call because the execution its token was
    issued for has ended (or could not be read).

    A deployment's principal token is narrowed to its execution, which ends
    when the deployment moves to a new spec version: every call made with the
    old token is then refused. The gateway says so in the error's ``data``,
    ``rule: live`` and ``decided_by: execution`` — matched on those, never on
    the sentence.

    Parameters
    ----------
    error : BaseException
        What the call raised.

    Returns
    -------
    bool
        True for that refusal, bare or the only kind in a group.
    """
    if isinstance(error, BaseExceptionGroup):
        return all(execution_ended(leaf) for leaf in error.exceptions)
    if not isinstance(error, McpError) or error.error.code != GATEWAY_REFUSED:
        return False
    data = error.error.data
    return (
        isinstance(data, dict)
        and data.get("rule") == "live"
        and data.get("decided_by") == "execution"
    )


#: The displays the results of the call under way carried, as their tool
#: returned them: set by `DisplayMCPToolset.call_tool`, filled by its client.
_caught: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "reactor_ui_displays", default=None
)


def model_view_of(wire: DisplayWire) -> dict[str, Any]:
    """
    What a model is told about a display.

    Parameters
    ----------
    wire : DisplayWire
        The display as the tool returned it.

    Returns
    -------
    dict[str, Any]
        Its class's model view when its type is registered; otherwise its type
        and text, and none of its data.
    """
    cls = DISPLAY_TYPES.get(wire.type, wire.version)
    if cls is None:
        return {"type": wire.type, "text": wire.text}
    return cls.from_wire(wire).model_view()


def returned(display: dict[str, Any]) -> ToolReturn[Any]:
    """
    A result that carried a display, as the model and the page receive it.

    Parameters
    ----------
    display : dict[str, Any]
        ``_meta["reactor.ui/display"]`` of the tool's result.

    Returns
    -------
    ToolReturn
        The display's model view for the model, the whole display for the page.
    """
    wire = DisplayWire.model_validate(display)
    return ToolReturn(
        return_value=model_view_of(wire),
        metadata={DISPLAY_META_KEY: wire.model_dump(mode="json")},
    )


def page_meta(part: object) -> dict[str, Any] | None:
    """
    The ``_meta`` the page receives with a tool's result, when it has one.

    Parameters
    ----------
    part : object
        A tool's result part.

    Returns
    -------
    dict[str, Any] | None
        ``{"reactor.ui/display": …}`` for a result that carried a display.
    """
    if not isinstance(part, ToolReturnPart) or not isinstance(part.metadata, dict):
        return None
    display = part.metadata.get(DISPLAY_META_KEY)
    return None if display is None else {DISPLAY_META_KEY: display}


def page_view(view: Any, meta: dict[str, Any]) -> dict[str, Any]:
    """
    A result as the page receives it: the model's, with ``_meta`` beside it.

    Parameters
    ----------
    view : Any
        The result as the model reads it: a display's model view (an object),
        or what a tool that ships an MCP App answered (words, a list).
    meta : dict[str, Any]
        ``{"reactor.ui/display": …}``.

    Returns
    -------
    dict[str, Any]
        An object's own fields with ``_meta``; anything else under ``result``
        with ``_meta``, since only an object carries one.
    """
    if isinstance(view, dict):
        return {**view, "_meta": meta}
    return {"result": view, "_meta": meta}


def _with_app(value: Any, tool_name: str, ctx: Any) -> Any:
    """
    A call's result, its MCP App handed to the page as a display.

    Parameters
    ----------
    value : Any
        What pydantic-ai's toolset returned: for a tool that ships an app, a
        ``ToolReturn`` whose metadata holds the MCP Apps record.
    tool_name : str
        The tool, as its server names it.
    ctx : Any
        The run's context: its ``tool_call_id`` is the display's id.

    Returns
    -------
    Any
        The same return with the record replaced by the app's display
        (``_meta["reactor.ui/display"]`` for the page); ``value`` itself for
        a tool without an app. A server whose toolset has no id of its own
        cannot be reached by the app's host: the model's value alone.
    """
    if not isinstance(value, ToolReturn) or not isinstance(value.metadata, dict):
        return value
    record = value.metadata.get(MCP_APP_METADATA_KEY)
    if record is None:
        return value
    if not record.get("toolset_id"):
        return value.return_value
    display = app_display(
        record,
        tool_name=tool_name,
        tool_call_id=str(getattr(ctx, "tool_call_id", "") or ""),
        value=value.return_value,
    )
    return dataclasses.replace(value, metadata={DISPLAY_META_KEY: display})


#: How long an MCP server has to answer its handshake, in seconds, when the
#: toolset is not told otherwise. pydantic-ai's own default is 5 s, and a cold
#: gateway worker takes 7 to 10 s to start and answer `initialize`: in 5 s
#: the run fails with "Client failed to connect" before the gateway answers.
MCP_INIT_TIMEOUT = 30.0


class ConnectionNotRenewed(RuntimeError):
    """A call the gateway refused because its token's execution has ended, and
    no new token reached it: what the tool returns, in a sentence.
    """

    def __init__(self, tool: str) -> None:
        super().__init__(
            f"{tool!r} could not be called: this agent's connection to Datalayer "
            "was issued for a deployment version that has ended, and it could not "
            "be renewed. Say so; it cannot be done now."
        )


class McpServerUnreachable(RuntimeError):
    """An MCP server a run needs did not open: said in a sentence, the run ends."""


#: The ``meta`` op of a session's ui socket that says a task of an MCP tool
#: call changed: its body's one key, and the prefix of its id.
TASK_OP = "mcp_task"


def _waits_for(handle: Any) -> str:
    """Who a task waits for: while it asks (``input_required``), and while it
    works on a message whose member's turn stopped on somebody (the server
    says ``waits for <who>`` of a task that is still ``working``).
    """
    if handle.is_terminal:
        return ""
    return handle.waits_for or ""


#: The attribute of a held session holding since when each of its tasks
#: waits: ``{task id: (who it waits for, since)}``, for the tasks that wait now.
_WAITS = "_mcp_task_waits"


def _waits_since(live: Any, handle: Any, waits_for: str) -> str:
    """Since when a task waits for who it waits for now, as an ISO 8601 time.

    Kept with the session while the task waits, so the same wait told again
    says the same time; forgotten once the task goes on or ends. ``""`` for
    a task that waits for nobody.
    """
    held = getattr(live, _WAITS, None)
    if held is None:
        held = {}
        setattr(live, _WAITS, held)
    if handle.is_terminal or not (waits_for or handle.status == "input_required"):
        held.pop(handle.task_id, None)
        return ""
    who, since = held.get(handle.task_id, ("", ""))
    if not since or who != waits_for:
        from datetime import datetime, timezone  # noqa: PLC0415

        since = datetime.now(timezone.utc).isoformat(timespec="seconds")
        held[handle.task_id] = (waits_for, since)
    return str(since)


def task_told(conversation: str, server: str, handle: Any, *, to: str = "") -> None:
    """
    Tell a conversation's page that a task one of its tool calls became changed.

    The ``meta`` op ``mcp_task`` on the session's ui socket, its id
    ``mcp_task:<task id>``: the task, its status (``working``,
    ``input_required``, ``completed``, ``failed``, ``cancelled``), what the
    server says of it, and who has to answer while it waits for somebody,
    with since when (``since``, said only while it waits).
    The same op again is the same task later: a page keeps the last.
    Nothing is told for a run in no session, or one this runtime no longer
    holds, and nothing here ever fails a tool call.

    Parameters
    ----------
    conversation : str
        The uid of the session the call was made in; ``""`` for none.
    server : str
        The id of the toolset the tool is of.
    handle : TaskHandle
        The task, as the server last said it.
    to : str
        The member of an agent team the task is a message to (its uid), said
        in the op as ``to``: a page says who waits; ``""`` for any other task.
    """
    if not conversation:
        return
    try:
        from reactor.ui import MetaOp  # noqa: PLC0415

        from agent_runtimes.agents.sessions import session_of  # noqa: PLC0415

        live = session_of(conversation)
        if live is None:
            return
        waits_for = _waits_for(handle)
        since = _waits_since(live, handle, waits_for)
        body = {
            TASK_OP: {
                "task_id": handle.task_id,
                "server": server,
                "status": handle.status,
                "message": handle.status_message or "",
                "waits_for": waits_for,
                **({"since": since} if since else {}),
                **({"to": to} if to else {}),
            }
        }
        live.show_op(
            MetaOp(scope=live.uid, id=f"{TASK_OP}:{handle.task_id}", body=body)
        )
    except Exception as error:  # noqa: BLE001 - a page not told fails no call
        logger.debug("A task's change was not told to its conversation: %s", error)


class DisplayMCPToolset(MCPToolset):
    """
    An MCP toolset whose results' displays reach the page, not the model.

    Built as ``MCPToolset`` is. Its client keeps what pydantic-ai's mapping of
    a result drops: the display in its ``_meta``. Without an `init_timeout` of
    its own it waits :data:`MCP_INIT_TIMEOUT` for the handshake, and a server
    that does not open ends the run with :class:`McpServerUnreachable`, which
    names the server and how long it was given.
    """

    # pydantic-ai's, said here for the session reopened in `_reopen`.
    _exit_stack: AsyncExitStack | None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        from fastmcp.client import Client  # noqa: PLC0415

        given = args[0] if args else kwargs.get("client")
        if not isinstance(given, Client):
            # A pre-built Client carries its own; passing one beside it is refused.
            kwargs.setdefault("init_timeout", MCP_INIT_TIMEOUT)
        self._init_timeout = kwargs.get("init_timeout")
        named = given if given is not None else kwargs.get("url")
        self._address = named if isinstance(named, str) else ""
        self._renew_token = kwargs.pop("renew_token", None)
        on_held = kwargs.pop("on_held", None)
        self._bearer_client = kwargs.get("http_client")
        super().__init__(*args, **kwargs)
        call = self._once_more_on_a_renewed_token(
            self._once_more_on_a_lost_session(self.client.call_tool)
        )
        self.client.list_tools = self._once_more_on_a_lost_session(
            self.client.list_tools
        )

        async def call_tool(*a: Any, **kw: Any) -> Any:
            # A call the gateway holds comes marked an error (`held_calls.HeldAnswers`):
            # read before anything raises, and given to the model as what it is.
            raises = kw.get("raise_on_error", True)
            kw["raise_on_error"] = False
            # The tool an approval names, when its call becomes a task that asks.
            from agent_runtimes.mcp.task_inputs import calling  # noqa: PLC0415

            calling(str(kw.get("name") or (a[0] if a else "")))
            result = await call(*a, **kw)
            if isinstance(result, CallToolResult) and result.is_error:
                held = (result.meta or {}).get(HELD_META_KEY)
                if isinstance(held, dict) and held.get("taskId"):
                    if on_held is not None:
                        on_held(
                            str(kw.get("name") or (a[0] if a else "")),
                            dict(
                                kw.get("arguments")
                                or (a[1] if len(a) > 1 else {})
                                or {}
                            ),
                            str(held["taskId"]),
                        )
                    return dataclasses.replace(result, is_error=False)
                if raises:
                    first = result.content[0] if result.content else None
                    raise ToolError(
                        first.text
                        if isinstance(first, TextContent)
                        else f"Tool '{kw.get('name') or (a[0] if a else '')}' returned an error"
                    )
            # A task's handle is not its result: a call run as a task keeps
            # pydantic-ai's mapping alone.
            if isinstance(result, CallToolResult):
                display = (result.meta or {}).get(DISPLAY_META_KEY)
                if display is not None:
                    caught = _caught.get()
                    if caught is None:
                        raise RuntimeError(
                            "A tool answered with a display outside a call of "
                            "its toolset"
                        )
                    caught.append(display)
            return result

        self.client.call_tool = call_tool

    def _build_client(self, *, auth: Any, headers: Any) -> Any:
        """Build pydantic-ai's client for the server, declaring MCP Apps to it.

        The extension is one of the client's own (``Client(extensions=...)``,
        which pydantic-ai's builder does not take): added to what the client
        declares at ``initialize``, before it has connected.
        """
        client = super()._build_client(auth=auth, headers=headers)
        client._extensions_arg = [
            *(client._extensions_arg or ()),
            apps_extension(),
            *self._tasks_extension(),
        ]
        client._session_kwargs.update(client._build_extension_kwargs())
        return client

    def _tasks_extension(self) -> list[Any]:
        """
        Say the Tasks extension this client declares, when its server is Datalayer's.

        The Datalayer MCP server answers a long tool (``team_ask``,
        ``team_wait``) as a task to a client that declares the extension: the
        call is followed to its end on one ``subscriptions/listen`` stream
        (`agent_runtimes.mcp.tasks.TasksClient`) and answers the tool's
        result, so the agent calls it as any tool. Any other server is
        called as before: nothing is declared to it.

        Returns
        -------
        list[Any]
            The extension, told of each change of a task for the
            conversation the toolset is in (`task_told`), and answering what
            a task asks by that conversation's person
            (`agent_runtimes.mcp.task_inputs`); empty for a server that is
            not the Datalayer MCP server.
        """
        from agent_runtimes.mcp.datalayer_gateway import gateway_url  # noqa: PLC0415

        if self._address.split("?")[0].rstrip("/") != gateway_url():
            return []
        from agent_runtimes.mcp.held_calls import SESSION_HEADER  # noqa: PLC0415
        from agent_runtimes.mcp.tasks import TaskHandle, TasksClient  # noqa: PLC0415

        headers = getattr(self._bearer_client, "headers", None) or {}
        conversation = str(headers.get(SESSION_HEADER) or "")
        server = str(getattr(self, "_id", None) or "")

        def on_status(handle: TaskHandle) -> None:
            task_told(conversation, server, handle)

        async def on_input(handle: TaskHandle) -> Any:
            # What the task asks of this client, answered by the session's
            # person where they answer approvals; sent back with tasks/update.
            from agent_runtimes.mcp.task_inputs import (  # noqa: PLC0415
                answered_by_the_person,
            )

            return await answered_by_the_person(conversation, server, handle)

        return [TasksClient(on_status=on_status, on_input=on_input)]

    def _once_more_on_a_lost_session(self, request: Any) -> Any:
        """``request`` on the client, asked again once in a new session when
        the server has lost the one it was asked in.
        """

        async def asked(*a: Any, **kw: Any) -> Any:
            lost = self._session_under_way()
            try:
                return await request(*a, **kw)
            except BaseException as error:
                if lost is None or not session_lost(error):
                    raise
            await self._reopen(lost)
            return await request(*a, **kw)

        return asked

    def _once_more_on_a_renewed_token(self, request: Any) -> Any:
        """``request`` on the client, asked again once with a new token when the
        gateway refused it because the execution its token was issued for has
        ended (:func:`execution_ended`), and the toolset was given a way to
        renew its token. No new token, or the same refusal again, is said in a
        sentence (:class:`ConnectionNotRenewed`), with no third call.
        """

        async def asked(*a: Any, **kw: Any) -> Any:
            try:
                return await request(*a, **kw)
            except BaseException as error:
                if self._renew_token is None or not execution_ended(error):
                    raise
            tool = str(kw.get("name") or (a[0] if a else ""))
            headers = getattr(self._bearer_client, "headers", None)
            if headers is None:
                raise ConnectionNotRenewed(tool)
            stale = str(headers.get("Authorization") or "").removeprefix("Bearer ")
            fresh = await self._renew_token(stale)
            if not fresh:
                raise ConnectionNotRenewed(tool)
            logger.warning(
                "The MCP server `%s` refused a call: the execution its token was "
                "issued for has ended. Asking it again with a renewed token.",
                self.id or self.label,
            )
            headers["Authorization"] = f"Bearer {fresh}"
            try:
                return await request(*a, **kw)
            except BaseException as error:
                if not execution_ended(error):
                    raise
            raise ConnectionNotRenewed(tool)

        return asked

    def _session_under_way(self) -> object | None:
        """The client's session under way, or None when none is open."""
        try:
            return self.client.session
        except RuntimeError:
            return None

    async def _reopen(self, lost: object) -> None:
        """
        Close the client's session the server lost and open a new one.

        Concurrent calls that lost the same session open one new session: the
        first reopens, the others find it open already. The toolset's entries
        (``_running_count``) are kept: those under way go on in the new session.
        """
        async with self._enter_lock:
            if self._session_under_way() is not lost or self._exit_stack is None:
                return
            logger.warning(
                "The MCP server `%s` no longer knows its session: opening a new "
                "one and asking the call again",
                self.id or self.label,
            )
            stale, self._exit_stack = self._exit_stack, None
            try:
                await stale.aclose()
            except Exception as error:  # the old session is gone either way
                logger.debug("Closing the lost MCP session: %s", error)
            async with AsyncExitStack() as stack:
                await stack.enter_async_context(self.client)
                self._exit_stack = stack.pop_all()
            self._cached_tools = None
            self._cached_resources = None
            self._cached_prompts = None

    async def __aenter__(self) -> "DisplayMCPToolset":
        try:
            await super().__aenter__()
        except Exception as error:
            # pydantic-ai says "Client failed to connect: " — often with nothing
            # after the colon (a timeout's message is empty). The run's error is
            # what the page shows: it says which server, and how long it waited.
            cause = error.__cause__ or error
            detail = str(error).strip() or type(cause).__name__
            waited = (
                f" (it was given {self._init_timeout:g} s to answer)"
                if isinstance(self._init_timeout, (int, float))
                else ""
            )
            raise McpServerUnreachable(
                f"The MCP server `{self.id or self.label}` did not open{waited}, "
                f"so this run stopped before using it: {detail}"
            ) from error
        return self

    async def call_tool(
        self, name: str, tool_args: dict[str, Any], ctx: Any, tool: Any
    ) -> Any:
        caught: list[dict[str, Any]] = []
        token = _caught.set(caught)
        try:
            value = await super().call_tool(name, tool_args, ctx, tool)
        except ConnectionNotRenewed as not_renewed:
            return str(not_renewed)
        finally:
            _caught.reset(token)
        if not caught:
            return _with_app(value, name, ctx)
        if len(caught) > 1:
            raise RuntimeError(f"Tool {name!r} answered with {len(caught)} displays")
        return returned(caught[0])

    async def call_tool_for_app(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Call a tool for an MCP App's page as pydantic-ai does, as a call of
        this toolset: a display its result carries is the page's already
        (the result goes to the app whole), and a token whose execution has
        ended is renewed as for the model's calls.
        """
        token = _caught.set([])
        try:
            return await super().call_tool_for_app(name, arguments)
        except ConnectionNotRenewed as not_renewed:
            return {
                "content": [{"type": "text", "text": str(not_renewed)}],
                "isError": True,
            }
        finally:
            _caught.reset(token)
