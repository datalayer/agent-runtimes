# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""MCP Apps (``io.modelcontextprotocol/ui``): the runtime is a client of the
servers and the relay of the page that hosts their apps.

An MCP server ships an interface with a tool: the tool's ``_meta.ui.resourceUri``
names a ``ui://`` resource, an HTML document served as
``text/html;profile=mcp-app``, which a host draws in a sandboxed frame. The
frame reaches nothing by itself: what the app asks of its server (a tool call,
a resource) it asks of its host, and the host of the runtime.

What the runtime does:

- **declares the extension** to every server it connects to
  (:func:`apps_extension`, added to the client `DisplayMCPToolset` builds), so
  a server that degrades without it answers with its interface;
- **carries a call's app to the page** as a Reactor display beside the result
  (:func:`app_display`), the way every tool's display travels
  (``_meta["reactor.ui/display"]``): on the AG-UI stream, on the Vercel AI
  stream and in a reloaded history, with no event and no request of its own.
  The model reads what it read before, never the app's markup;
- **relays what the app asks** to the server the app came from, and to no
  other (:func:`app_tool_call`, :func:`app_resource_read`). The server is the
  agent's own, found among the toolsets its run would have — its selection,
  its spec's ceiling, the token of whoever asks — and a tool call takes the
  path of any tool call of the agent: every capability's hooks, so its rules
  and the Shield's mediator decide it, the person is asked when they say so,
  and it is recorded (:func:`through_the_agent`). A call an app makes is its
  person's act: it is decided in their session, with their token.

A tool a server hides from apps (``_meta.ui.visibility`` without ``"app"``) is
refused before anything is decided. An app's page is read without a decision
(it is what the host draws); any other resource an app asks for is decided as
a call named :data:`RESOURCE_READ` on its server, which no rule allows until
one names it.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable, Iterator, Sequence
from typing import TYPE_CHECKING, Any, Optional

from pydantic_ai.exceptions import ModelRetry, SkipToolExecution
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import RunContext, ToolDefinition
from pydantic_ai.usage import RunUsage

from agent_runtimes.guardrails.common import GuardrailBlockedError

if TYPE_CHECKING:
    from mcp.client.extension import ClientExtension

    from agent_runtimes.mcp.displays import DisplayMCPToolset

__all__ = [
    "APP_DISPLAY_TYPE",
    "APP_MIME_TYPE",
    "EXTENSION_ID",
    "RESOURCE_READ",
    "UI_SCHEME",
    "AppRefused",
    "app_display",
    "app_resource_read",
    "app_tool_call",
    "apps_extension",
    "apps_of_agent",
    "through_the_agent",
    "toolset_of_agent",
]

logger = logging.getLogger(__name__)

#: The extension's identifier, as a client and a server declare it.
EXTENSION_ID = "io.modelcontextprotocol/ui"

#: The MIME type of an app's page, and what a client says it can draw.
APP_MIME_TYPE = "text/html;profile=mcp-app"

#: The scheme of an app's page.
UI_SCHEME = "ui://"

#: The Reactor display a tool call's app travels as; drawn by the chat's
#: ``mcp-apps`` renderer.
APP_DISPLAY_TYPE = "application/vnd.datalayer.mcp-app+json"

#: What an app's read of a resource that is not a page is decided as, on its server.
RESOURCE_READ = "resources/read"


class AppRefused(Exception):
    """What an app asked is not done, and why: the route answers it as a sentence.

    Parameters
    ----------
    status : int
        The HTTP status the route answers.
    reason : str
        The sentence.
    """

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


def apps_extension() -> "ClientExtension":
    """
    The MCP Apps capability a client declares at ``initialize``.

    Returns
    -------
    ClientExtension
        ``io.modelcontextprotocol/ui`` with the page type the host draws, for
        ``Client(extensions=[...])`` (MCP SDK 2.4).
    """
    from mcp.client.extension import advertise

    return advertise(EXTENSION_ID, {"mimeTypes": [APP_MIME_TYPE]})


def _text_of(value: Any) -> str:
    """A tool's answer as words: what a host that cannot draw the app shows."""
    if isinstance(value, str):
        return value
    import json

    try:
        return json.dumps(value, default=str)
    except (TypeError, ValueError):
        return str(value)


def app_display(
    record: dict[str, Any], *, tool_name: str, tool_call_id: str, value: Any
) -> dict[str, Any]:
    """
    A tool call's app, as the display the page receives beside the result.

    Parameters
    ----------
    record : dict[str, Any]
        The MCP Apps record pydantic-ai makes of the call (``MCPAppToolResult``): the
        page's ``resource_uri``, the ``tool_input`` the model sent, the
        server's whole ``result`` in wire form, the ``toolset_id``.
    tool_name : str
        The tool, as its server names it.
    tool_call_id : str
        The call, the display's id.
    value : Any
        What the model reads of the result: the display's text.

    Returns
    -------
    dict[str, Any]
        A Reactor display in wire form, of type :data:`APP_DISPLAY_TYPE`; its
        ``data`` is ``serverId``, ``resourceUri``, ``toolName``, ``toolInput``
        and ``result``.
    """
    return {
        "type": APP_DISPLAY_TYPE,
        "version": 1,
        "id": tool_call_id or tool_name,
        "text": _text_of(value),
        "data": {
            "serverId": record["toolset_id"],
            "resourceUri": record["resource_uri"],
            "toolName": tool_name,
            "toolInput": record["tool_input"],
            "result": record["result"],
        },
        "actions": [],
    }


# --- the agent's server ---------------------------------------------------------


def _adapter_of(agent_id: str) -> Any:
    """The agent as this runtime runs it, or a refusal: 404 for none by that id."""
    from agent_runtimes.routes.acp import _agents

    held = _agents.get(agent_id)
    if held is None:
        raise AppRefused(404, f"No agent `{agent_id}` runs here.")
    return held[0]


def _pydantic_agent_of(adapter: Any) -> Any:
    """The pydantic-ai agent under an adapter and its wrappers; None for a harness."""
    agent = getattr(adapter, "pydantic_agent", None)
    while agent is not None and not hasattr(agent, "_root_capability"):
        agent = getattr(agent, "wrapped", None)
    return agent


def _walk(
    toolset: Any, filters: tuple[Any, ...]
) -> Iterator[tuple[Any, tuple[Any, ...]]]:
    """Each MCP toolset under ``toolset``, with the filters that wrap it."""
    from pydantic_ai.toolsets import FilteredToolset

    from agent_runtimes.mcp.displays import DisplayMCPToolset

    if isinstance(toolset, DisplayMCPToolset):
        yield toolset, filters
        return
    if isinstance(toolset, FilteredToolset):
        filters = (*filters, toolset.filter_func)
    wrapped = getattr(toolset, "wrapped", None)
    if wrapped is not None:
        yield from _walk(wrapped, filters)
    for inner in getattr(toolset, "toolsets", None) or ():
        yield from _walk(inner, filters)


async def toolset_of_agent(
    agent_id: str, server_id: str, *, bearer: str = "", conversation: str = ""
) -> tuple[Any, "DisplayMCPToolset", tuple[Any, ...]]:
    """
    An agent's MCP server, as a run of the agent would reach it.

    Never the runtime's server by its id alone: the toolsets are those the
    agent's run has — the servers it selected, reached with the token of
    whoever asks (`principal._gateway_toolsets`), without what its spec turns
    off (`ceiling.within_spec`).

    Parameters
    ----------
    agent_id : str
        The agent, by its name on this runtime.
    server_id : str
        The server, by its toolset's id: the ``serverId`` of the app's display.
    bearer : str
        The token of whoever asks; ``""`` for none.
    conversation : str
        The session the app is drawn in; ``""`` for none.

    Returns
    -------
    tuple
        The run's toolset that holds the server (entered around a request),
        the server's `DisplayMCPToolset`, and the filters that wrap it.

    Raises
    ------
    AppRefused
        404 when the agent has no such server: an app reaches the server it
        came from, and that server is the agent's or nobody's.
    """
    from agent_runtimes.agents.ceiling import within_spec
    from agent_runtimes.agents.principal import _gateway_toolsets

    adapter = _adapter_of(agent_id)
    held = getattr(adapter, "_get_runtime_toolsets", None)
    if held is None:
        raise AppRefused(404, f"The agent `{agent_id}` has no MCP server of its own.")
    toolsets = await _gateway_toolsets(agent_id, held(), bearer or None, conversation)
    for outer in within_spec(agent_id, toolsets):
        for server, filters in _walk(outer, ()):
            if server.id and str(server.id) == server_id:
                refusal = str(getattr(outer, "refusal", "") or "")
                if refusal:
                    raise AppRefused(403, refusal)
                return outer, server, filters
    raise AppRefused(404, f"The agent `{agent_id}` has no MCP server `{server_id}`.")


async def apps_of_agent(
    agent_id: str, *, bearer: str = "", conversation: str = ""
) -> list[dict[str, Any]]:
    """
    The apps an agent's MCP servers ship: each tool with a page, by server.

    What a host lists to draw an app without the model calling its tool: a
    tool the agent is given, of a server that has an id, whose
    ``_meta.ui.resourceUri`` names a ``ui://`` page. A server that does not
    answer lists nothing.

    Parameters
    ----------
    agent_id : str
        The agent, by its name on this runtime.
    bearer : str
        The token of whoever asks; ``""`` for none.
    conversation : str
        The session it is asked in; ``""`` for none.

    Returns
    -------
    list[dict[str, Any]]
        ``serverId``, ``toolName``, ``title``, ``description``, ``inputSchema``,
        ``resourceUri`` and ``visibility`` (``["model", "app"]`` when unsaid)
        of each.
    """
    from agent_runtimes.agents.ceiling import within_spec
    from agent_runtimes.agents.principal import _gateway_toolsets

    adapter = _adapter_of(agent_id)
    held = getattr(adapter, "_get_runtime_toolsets", None)
    if held is None:
        return []
    toolsets = await _gateway_toolsets(agent_id, held(), bearer or None, conversation)
    apps: list[dict[str, Any]] = []
    for outer in within_spec(agent_id, toolsets):
        if str(getattr(outer, "refusal", "") or ""):
            continue
        servers = [(s, f) for s, f in _walk(outer, ()) if s.id]
        if not servers:
            continue
        try:
            async with outer:
                for server, filters in servers:
                    server_id = str(server.id)
                    for tool in await server.list_tools():
                        ui = (getattr(tool, "meta", None) or {}).get("ui")
                        uri = ui.get("resourceUri") if isinstance(ui, dict) else None
                        if not isinstance(uri, str) or not uri.startswith(UI_SCHEME):
                            continue
                        if not await _passes(
                            filters, _definition_of(tool, server_id), agent_id
                        ):
                            continue
                        visibility = (
                            ui.get("visibility") if isinstance(ui, dict) else None
                        )
                        apps.append(
                            {
                                "serverId": server_id,
                                "toolName": tool.name,
                                "title": getattr(tool, "title", None) or tool.name,
                                "description": getattr(tool, "description", None) or "",
                                "inputSchema": dict(
                                    getattr(tool, "input_schema", None) or {}
                                ),
                                "resourceUri": uri,
                                "visibility": visibility
                                if isinstance(visibility, list)
                                else ["model", "app"],
                            }
                        )
        except Exception as failed:  # noqa: BLE001 - a server that is down ships no app today
            logger.warning(
                "The apps of a server of %s were not listed: %s", agent_id, failed
            )
    return apps


# --- a call decided as the agent's ---------------------------------------------


def _refusal_result(sentence: str) -> dict[str, Any]:
    """A refusal as the app reads it: a tool result marked an error."""
    return {"content": [{"type": "text", "text": sentence}], "isError": True}


async def through_the_agent(
    agent_id: str,
    server_id: str,
    definition: ToolDefinition,
    arguments: dict[str, Any],
    forward: Callable[[dict[str, Any]], Awaitable[Any]],
    *,
    conversation: str = "",
) -> Any:
    """
    Make a call an app asked for as a tool call of the agent, outside a run.

    The agent's root capability runs around it in pydantic-ai's order
    (``wrap_tool_execute`` around ``before_tool_execute``, the call,
    ``on_tool_execute_error`` and ``after_tool_execute``): its rules and the
    Shield's mediator, its approvals, its guardrails, its record — whatever
    decides a tool call of a turn. The context under way is the caller's: the
    session entered (`LiveSession.acted_in`), the person's token.

    Parameters
    ----------
    agent_id : str
        The agent, by its name on this runtime.
    server_id : str
        The server the call goes to.
    definition : ToolDefinition
        The tool as its server lists it: its name, its ``toolset_id`` the
        server, its annotations.
    arguments : dict[str, Any]
        What the app sends.
    forward : Callable[[dict], Awaitable[Any]]
        What makes the call, with the arguments as the hooks leave them.
    conversation : str
        The session it is decided in; ``""`` for an agent without sessions.

    Returns
    -------
    Any
        What the hooks leave of the result.

    Raises
    ------
    AppRefused
        For an agent that is no pydantic-ai agent (a harness decides its own
        calls), or one whose rules cannot place the server.
    GuardrailBlockedError
        What a capability refuses; nothing is made then.
    """
    from pydantic_ai.capabilities.abstract import leaf_capabilities

    from agent_runtimes.agents.enforcement import AgentRulesCapability
    from agent_runtimes.mcp.displays import CODE_CALL_SERVER

    agent = _pydantic_agent_of(_adapter_of(agent_id))
    if agent is None:
        raise AppRefused(
            409,
            f"The agent `{agent_id}` hosts no MCP App: its harness calls its tools.",
        )
    root = agent._root_capability
    if root is None:
        # An agent with no capability decides nothing of its tool calls: this one neither.
        return await forward(arguments)
    for capability in leaf_capabilities(root):
        if (
            isinstance(capability, AgentRulesCapability)
            and capability.server_of(definition) is None
        ):
            # A tool of no server its rules know would be decided by its bare
            # name, as one of the runtime's own.
            raise AppRefused(
                403,
                f"`{definition.name}` was not called: the agent's rules do not "
                f"know the server `{server_id}`.",
            )
    call = ToolCallPart(definition.name, arguments)
    ctx: RunContext[Any] = RunContext(
        deps=None,
        model=agent.model,
        usage=RunUsage(),
        agent=agent,
        conversation_id=conversation or None,
        run_id=str(uuid.uuid4()),
        root_capability=root,
        tool_name=definition.name,
        tool_call_id=call.tool_call_id,
    )
    # No tool manager holds the call: its server is said for what records it.
    CODE_CALL_SERVER.set((definition.name, server_id))

    async def lifecycle(args: dict[str, Any]) -> Any:
        args = await root.before_tool_execute(
            ctx, call=call, tool_def=definition, args=args
        )
        try:
            result = await forward(args)
        except (SkipToolExecution, ModelRetry, GuardrailBlockedError):
            raise
        except Exception as error:  # noqa: BLE001 - the capabilities are told of any failure
            result = await root.on_tool_execute_error(
                ctx, call=call, tool_def=definition, args=args, error=error
            )
        return await root.after_tool_execute(
            ctx, call=call, tool_def=definition, args=args, result=result
        )

    return await root.wrap_tool_execute(
        ctx, call=call, tool_def=definition, args=arguments, handler=lifecycle
    )


def _visible_to_apps(tool: Any) -> bool:
    """Whether a server lets its apps call a tool: ``_meta.ui.visibility`` has ``"app"``, or is unsaid."""
    ui = (getattr(tool, "meta", None) or {}).get("ui")
    visibility = ui.get("visibility") if isinstance(ui, dict) else None
    return not isinstance(visibility, list) or "app" in visibility


def _definition_of(tool: Any, server_id: str) -> ToolDefinition:
    """A listed tool as the capabilities read one: its server, its annotations."""
    annotations = getattr(tool, "annotations", None)
    return ToolDefinition(
        name=tool.name,
        description=getattr(tool, "description", None),
        parameters_json_schema=dict(getattr(tool, "input_schema", None) or {}),
        toolset_id=server_id,
        metadata={
            "meta": getattr(tool, "meta", None),
            "annotations": annotations.model_dump(by_alias=True, exclude_none=True)
            if annotations is not None
            else None,
        },
    )


async def _passes(
    filters: Sequence[Any], definition: ToolDefinition, agent_id: str
) -> bool:
    """Whether the filters that wrap the server leave the tool to the agent."""
    import inspect

    for filter_func in filters:
        kept = filter_func(None, definition)
        if inspect.isawaitable(kept):
            kept = await kept
        if not kept:
            logger.info(
                "An app asked for %s, which the agent %s is not given.",
                definition.name,
                agent_id,
            )
            return False
    return True


async def _decided(
    agent_id: str,
    server_id: str,
    definition: ToolDefinition,
    arguments: dict[str, Any],
    forward: Callable[[dict[str, Any]], Awaitable[Any]],
    conversation: str,
) -> dict[str, Any]:
    """`through_the_agent`, its refusals as the tool result the app reads."""
    try:
        return await through_the_agent(
            agent_id,
            server_id,
            definition,
            arguments,
            forward,
            conversation=conversation,
        )
    except SkipToolExecution as said:
        return {
            "content": [{"type": "text", "text": _text_of(said.result)}],
            "isError": False,
        }
    except (GuardrailBlockedError, ModelRetry) as refused:
        logger.info("`%s` from an app of %s: %s", definition.name, agent_id, refused)
        return _refusal_result(str(refused))


async def app_tool_call(
    agent_id: str,
    server_id: str,
    name: str,
    arguments: Optional[dict[str, Any]] = None,
    *,
    bearer: str = "",
    conversation: str = "",
) -> dict[str, Any]:
    """
    A tool call an app makes, relayed to the server the app came from.

    Parameters
    ----------
    agent_id : str
        The agent the app's tool call was of.
    server_id : str
        The server the app came from (its display's ``serverId``).
    name : str
        The tool the app calls, as the server names it.
    arguments : dict[str, Any] | None
        What it sends.
    bearer : str
        The token of the person in front of the app.
    conversation : str
        The session the app is drawn in.

    Returns
    -------
    dict[str, Any]
        The MCP ``CallToolResult`` in wire form, handed to the app as it is; a
        refusal is one marked ``isError`` whose text is the sentence.

    Raises
    ------
    AppRefused
        404 for a server that is not the agent's, 403 for a tool the server
        hides from apps or the agent is not given, 422 for arguments that are
        no object.
    """
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise AppRefused(422, "A tool's arguments are an object.")
    outer, server, filters = await toolset_of_agent(
        agent_id, server_id, bearer=bearer, conversation=conversation
    )
    async with outer:
        tool = next((t for t in await server.list_tools() if t.name == name), None)
        if tool is None or not _visible_to_apps(tool):
            raise AppRefused(
                403, f"The tool `{name}` of `{server_id}` is not available to apps."
            )
        definition = _definition_of(tool, server_id)
        if not await _passes(filters, definition, agent_id):
            raise AppRefused(
                403, f"The agent `{agent_id}` is not given the tool `{name}`."
            )

        async def forward(args: dict[str, Any]) -> Any:
            return await server.call_tool_for_app(name, args)

        return await _decided(
            agent_id, server_id, definition, arguments, forward, conversation
        )


async def app_resource_read(
    agent_id: str,
    server_id: str,
    uri: str,
    *,
    bearer: str = "",
    conversation: str = "",
) -> dict[str, Any]:
    """
    A resource an app's host or an app reads, from the server the app came from.

    An app's page (``ui://``) is what the host draws: read without a decision.
    Any other resource is decided as a call named :data:`RESOURCE_READ` on
    the server, with the URI as its argument.

    Parameters
    ----------
    agent_id : str
        The agent the app's tool call was of.
    server_id : str
        The server the app came from.
    uri : str
        The resource.
    bearer : str
        The token of the person in front of the app.
    conversation : str
        The session the app is drawn in.

    Returns
    -------
    dict[str, Any]
        The MCP ``ReadResourceResult`` in wire form, each item with its MIME
        type and its ``_meta`` (a page's ``_meta.ui`` holds its content
        security policy and its permissions).

    Raises
    ------
    AppRefused
        404 for a server that is not the agent's; 403 for a resource that is
        not a page and that the agent's capabilities do not let an app read.
    """
    outer, server, _ = await toolset_of_agent(
        agent_id, server_id, bearer=bearer, conversation=conversation
    )
    async with outer:
        if uri.startswith(UI_SCHEME):
            return await server.read_resource_for_app(uri)
        definition = ToolDefinition(name=RESOURCE_READ, toolset_id=server_id)

        async def forward(args: dict[str, Any]) -> Any:
            return await server.read_resource_for_app(str(args["uri"]))

        try:
            return await through_the_agent(
                agent_id,
                server_id,
                definition,
                {"uri": uri},
                forward,
                conversation=conversation,
            )
        except SkipToolExecution as said:
            raise AppRefused(403, _text_of(said.result)) from None
        except (GuardrailBlockedError, ModelRetry) as refused:
            raise AppRefused(403, str(refused)) from None
