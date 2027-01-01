# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's spec is the ceiling of what a request can make it do.

A chat request names, beside its messages, what the turn should be given:
tools the model provider runs itself (``builtinTools``: code execution, web
fetch and search, computer use), tools of its own that the page runs
(``tools``), and which tools of the agent's MCP servers are on (the MCP names
in ``builtinTools``). A create request names codemode, a sandbox, skills,
backend tools and MCP servers. For an agent that has a spec, each of these
may only narrow what the spec says:

- a native tool is offered only when the spec's permissions give its
  capability (:data:`NATIVE_PERMISSIONS`): the shell for code execution, the
  browser for web fetch and search, the whole computer for computer use. A
  native tool no permission gives is never offered to an agent that has a
  spec. A request naming one it may not have is refused in a sentence,
  never dropped in silence (:class:`RequestRefused`);
- a native tool that is offered is offered only when the Shield's documents
  in force on the runtime do not deny its class (:func:`policy_refusal`): the
  provider runs it, so no call of it is ever decided here;
- tools a request brings are kept only when the spec declares them — its
  frontend tool sets (all of the page's when one grants all), the tools of the
  UI plugins it names, and, for an embedded agent, its host page's — and left
  out otherwise: the turn goes on, and the model never sees them;
- a file a message attaches by its web address is refused to an agent that
  does not browse (``permissions.computer.browse``): the provider, or the
  runtime for it, would fetch it. A file sent with the message is taken;
- the MCP tools a request turns on are intersected with the spec's: a tool
  of a server the spec does not connect to, or outside what its connection
  reaches (`only:`), is not turned on (:func:`narrowed_mcp_selection`);
- an agent made for the platform's instance of a named spec, or on a runtime
  that serves a deployment, is made with nothing its spec does not name
  (:func:`create_refusal`).

Every transport asks :func:`narrow_request` before it runs a turn: Vercel AI,
AG-UI (the agent's own route included) and the Jupyter chat handler. An agent
with no spec — one made from a request's fields alone, on its owner's own
runtime — has no ceiling but the Shield's.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Any, Iterable, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

__all__ = [
    "NATIVE_CLASSES",
    "NATIVE_PERMISSIONS",
    "Ceiling",
    "Narrowed",
    "RequestRefused",
    "ceiling_of",
    "ceiling_of_spec",
    "create_refusal",
    "narrow_request",
    "narrowed_mcp_selection",
    "native_refusal",
    "policy_refusal",
    "within_spec",
]

#: The computer permissions each native tool needs, all of them
#: (``permissions.computer``): code runs in a shell, a fetch or a search is
#: browsing, computer use is the whole computer.
NATIVE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "code_execution": ("shell",),
    "web_fetch": ("browse",),
    "web_search": ("browse",),
    "x_search": ("browse",),
    "computer": ("browse", "files", "shell"),
}

#: What each native tool does, as the Shield classes an action (its ACP kind
#: and its class): what a policy that denies a class refuses. A native tool
#: not listed is a ``write``, as the Shield takes an unknown kind.
NATIVE_CLASSES: dict[str, tuple[str, str]] = {
    "code_execution": ("execute", "execute"),
    "computer": ("execute", "execute"),
    "web_fetch": ("fetch", "read"),
    "web_search": ("search", "read"),
    "x_search": ("search", "read"),
}

#: How a native tool is said in a sentence.
_NATIVE_WORDS: dict[str, str] = {
    "code_execution": "code execution",
    "web_fetch": "web fetch",
    "web_search": "web search",
    "x_search": "X search",
    "computer": "computer use",
}


class RequestRefused(Exception):
    """A request that would give an agent more than its spec does, in a sentence."""

    def __init__(self, sentence: str, status: int = 400) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.status = status


@dataclass(frozen=True)
class Ceiling:
    """What an agent's spec gives a request to choose from."""

    agent: str
    """How the agent is named in a sentence."""

    computer: frozenset[str] = frozenset()
    """The computer permissions its spec turns on (`browse`, `files`, `shell`)."""

    any_page_tool: bool = False
    """Whether its spec declares frontend tools without naming them: a set that
    grants all of its page's, a notebook or a document beside its chat."""

    page_tools: frozenset[str] = frozenset()
    """The tools of the page its spec declares, by name, an embedded agent's
    host page's among them."""

    servers: Optional[frozenset[str]] = None
    """The MCP servers it connects to, by id without version; ``None`` for
    no ceiling on them."""

    reaches: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """By server, the patterns of the tools its connection reaches (`only:`);
    a server missing, or empty patterns, reaches all its tools."""

    disabled: Mapping[str, frozenset[str]] = field(default_factory=dict)
    """By server, the tools its spec's server config turns off."""


@dataclass(frozen=True)
class Narrowed:
    """What a request is given, once narrowed to its agent's ceiling."""

    native: tuple[str, ...] = ()
    """The native tools offered, by kind."""

    mcp_selection: Optional[list[str]] = None
    """The MCP tools it turns on, ``None`` when it named none (no ``builtinTools``)."""

    frontend_tools: Optional[list[Any]] = None
    """The tools of its own it brings that the spec declares; ``None`` when it
    brought none (no ``tools``)."""


# --- the ceiling of an agent ------------------------------------------------------

#: The UI plugins whose page tools are their editor's own, named by no set:
#: a spec that places one declares them all.
_EDITORS = frozenset(
    {"document", "document-view", "notebook", "notebook-view", "page-notebook"}
)

#: The agent/v1 specs read from a creation record, by agent, with the record
#: they were read from: a record is replaced, never changed, when its agent is
#: made again.
_LOADED: dict[str, tuple[Any, Any]] = {}


def _version_less(ref: Any) -> str:
    """An id, or what has one, without its version: ``crawl:0.0.1`` → ``crawl``."""
    said = ref.get("id") if isinstance(ref, Mapping) else getattr(ref, "id", ref)
    text = str(said or "").strip()
    base, _, version = text.rpartition(":")
    return base if base and "." in version else text


def _declares_any_page_tool(spec: Any, run_view: Any = None) -> bool:
    """Whether a spec declares frontend tools without naming them."""
    from agent_runtimes.specs.frontend_tools import get_frontend_tool_spec
    from agent_runtimes.specs.toolsets import resolve_toolset

    sets = [str(each) for each in getattr(spec, "frontend_tools", None) or []]
    sets += [str(each) for each in getattr(run_view, "frontend_tools", None) or []]
    plugins = [
        str(getattr(choice, "plugin", "") or "")
        for choice in getattr(spec, "ui", None) or []
    ]
    return any(_version_less(plugin) in _EDITORS for plugin in plugins) or any(
        # A set the catalogue does not have declares nothing.
        get_frontend_tool_spec(each) is not None and resolve_toolset(each) is None
        for each in [*sets, *plugins]
    )


def ceiling_of_spec(agent_id: str, app: Any) -> Ceiling:
    """The ceiling of an agent/v1 spec."""
    from agent_runtimes.agents.host_user import host_tools
    from agent_runtimes.agents.loading import agent_id_of, connected_server_ids
    from agent_runtimes.agents.page_tools import page_tools_of
    from agent_runtimes.specs.library import get_library_agent_spec

    run_view = agent_id_of(app)
    computer = app.permissions.computer
    reaches: dict[str, tuple[str, ...]] = {}
    for connection in app.mcp_servers:
        reaches[_version_less(connection.server)] = tuple(connection.only or ())
    return Ceiling(
        agent=app.id or agent_id,
        computer=frozenset(
            name for name in ("browse", "files", "shell") if getattr(computer, name)
        ),
        any_page_tool=_declares_any_page_tool(
            app, get_library_agent_spec(run_view) if run_view else None
        ),
        page_tools=frozenset(page_tools_of(app)) | host_tools(app),
        servers=frozenset(connected_server_ids(app)),
        reaches=reaches,
    )


def _of_record(agent_id: str, stored: Mapping[str, Any]) -> Ceiling:
    """The ceiling of an agent made from a library spec: what it was made with.

    The library schema has no computer permission, so no native tool is ever
    offered to it; its servers are those it runs with, each with the tools its
    server config turns off.
    """
    from agent_runtimes.agents.page_tools import page_tools_of
    from agent_runtimes.mcp import get_mcp_manager
    from agent_runtimes.routes.acp import _agents
    from agent_runtimes.routes.agents import launch_over_library
    from agent_runtimes.specs.library import get_library_agent_spec

    spec_id = str(stored.get("agent_spec_id") or "")
    library = get_library_agent_spec(spec_id)
    if library is not None:
        library = launch_over_library(library, stored.get("agent_spec"))
    # The servers its owner attached since are its own too.
    adapter = _agents[agent_id][0] if agent_id in _agents else None
    selected = getattr(adapter, "_selected_mcp_servers", None)
    if selected is None:
        selected = stored.get("selected_mcp_servers") or stored.get("mcp_servers") or []
    servers = {
        str(item.get("id") if isinstance(item, Mapping) else getattr(item, "id", item))
        for item in selected
    }
    manager = get_mcp_manager()
    disabled: dict[str, frozenset[str]] = {}
    for server in servers:
        off = frozenset(
            str(tool.name)
            for tool in getattr(manager.get_server(server), "tools", None) or []
            if not getattr(tool, "enabled", True)
        )
        if off:
            disabled[server] = off
    return Ceiling(
        agent=spec_id or agent_id,
        any_page_tool=_declares_any_page_tool(library),
        page_tools=frozenset(page_tools_of(library)) if library else frozenset(),
        servers=frozenset(servers),
        disabled=disabled,
    )


def ceiling_of(agent_id: Optional[str]) -> Optional[Ceiling]:
    """The ceiling of an agent of this runtime, or ``None`` when it has no spec.

    An agent/v1 spec — the one its creation record holds, else the one it
    runs (`running_app`) — and a library spec (`agent_spec_id`). An agent made
    from a request's fields alone, or registered by hand, has none.
    """
    if not agent_id:
        return None
    from agent_runtimes.routes.agents import get_stored_agent_spec
    from agent_runtimes.routes.agentspecs import running_app

    stored = get_stored_agent_spec(agent_id)
    if stored and isinstance(stored.get("agentspec"), Mapping):
        held = _LOADED.get(agent_id)
        if held is None or held[0] is not stored:
            from agent_runtimes.agents.loading import load_agent

            held = (stored, load_agent(dict(stored["agentspec"])))
            _LOADED[agent_id] = held
        return ceiling_of_spec(agent_id, held[1])
    app = running_app(agent_id)
    if app is not None:
        return ceiling_of_spec(agent_id, app)
    if stored and stored.get("agent_spec_id"):
        return _of_record(agent_id, stored)
    return None


# --- native tools -----------------------------------------------------------------


def native_refusal(ceiling: Optional[Ceiling], kind: str) -> Optional[str]:
    """Why an agent may not be offered a native tool, or ``None`` when it may.

    Only a native tool its spec's permissions give, all of them
    (:data:`NATIVE_PERMISSIONS`); with no spec, any.
    """
    if ceiling is None:
        return None
    words = _NATIVE_WORDS.get(kind, kind.replace("_", " "))
    needs = NATIVE_PERMISSIONS.get(kind)
    if needs is None:
        return (
            f"The agent {ceiling.agent} is not given {words}: no permission of an "
            "agent spec gives it, so a request cannot add it. Nothing ran."
        )
    missing = [name for name in needs if name not in ceiling.computer]
    if not missing:
        return None
    off = ", ".join(f"permissions.computer.{name}" for name in missing)
    return (
        f"The agent {ceiling.agent} is not given {words}: its spec leaves {off} "
        "off, so a request cannot add it. Nothing ran."
    )


def _held_in_context(policy: Any, action_class: str, tool: str) -> Optional[str]:
    """The rule of a document that may hold, or change, such a call by what the session did, or ``None``.

    Whatever the session did so far: a tool once offered would not be stopped
    when the session comes to carry what the rule waits for.
    """
    section = policy.aarm
    if section is None:
        return None
    holding = [rule for rule in section.context if rule.decision != "allow"]
    for row in (*holding, *section.modify):
        if row.classes and action_class not in row.classes:
            continue
        if not row.tools or any(fnmatchcase(tool, pattern) for pattern in row.tools):
            return str(row.name)
    return None


def policy_refusal(kind: str) -> Optional[str]:
    """Why the Shield's documents in force here refuse a native tool, or ``None``.

    The provider runs it, so its calls never reach the runtime: it is
    offered only when no document denies its class, asks first about it,
    holds it after something the session did, or limits how many calls a
    session makes: nothing here would count it. A
    policy that cannot be read refuses it (fail closed).
    """
    from agent_shield.policy import Action, Context, decide
    from agent_shield.policy.files import PolicyRefused
    from agent_shield.policy.model import Limits
    from agent_shield.saas import PolicyUnavailable

    from agent_runtimes.guardrails.aarm import managed_documents
    from agent_runtimes.guardrails.levels import SAYS_NOTHING

    words = _NATIVE_WORDS.get(kind, kind.replace("_", " "))
    acp_kind, action_class = NATIVE_CLASSES.get(kind, ("other", "write"))
    try:
        documents = managed_documents()
    except (PolicyUnavailable, PolicyRefused) as unreadable:
        return f"{words.capitalize()} is not offered: {unreadable}. Nothing ran."
    action = Action(
        kind=acp_kind,
        action_class=action_class,
        title=f"`{kind}`",
        tool=f"native___{kind}",
    )
    context = Context(workspace=os.environ.get("AGENT_RUNTIMES_WORKSPACE_ROOT") or "")
    decision = decide(action, context, documents)
    if decision.verdict == "deny":
        return f"{words.capitalize()} is not offered: {decision.sentence}. Nothing ran."
    # Each level alone: one that asks first cannot ask here, the provider runs
    # it unseen, and one that lists hosts cannot hold a fetch of it to them.
    for policy in documents:
        rules = policy.model_copy(
            update={
                "rules": [*policy.rules, SAYS_NOTHING],
                "limits": Limits(),
                "authorize": [],
                "dogwood": None,
            }
        )
        said = decide(action, context, [rules])
        if said.verdict != "allow":
            return f"{words.capitalize()} is not offered: {said.sentence}. Nothing ran."
        held = _held_in_context(policy, action_class, f"native___{kind}")
        if held:
            return (
                f"{words.capitalize()} is not offered: the {policy.scope} policy's rule "
                f"{held!r} reads what the session did before such a call, and the "
                "model's provider runs this one unseen. Nothing ran."
            )
        if policy.limits.tool_calls is not None:
            return (
                f"{words.capitalize()} is not offered: the {policy.scope} policy limits "
                "the calls of a session, and the model's provider runs this one "
                "uncounted. Nothing ran."
            )
        if kind == "web_fetch" and policy.network.fetch:
            return (
                f"{words.capitalize()} is not offered: the {policy.scope} policy lists "
                "the hosts a fetch may reach, and the model's provider runs this one. "
                "Nothing ran."
            )
    return None


# --- the MCP tools turned on ------------------------------------------------------


def _tool_part(name: str) -> str:
    return name.split("__", 1)[1] if "__" in name else name


def _servers_of(name: str, by_server: Mapping[str, Iterable[str]]) -> list[str]:
    """The running servers a tool name is one of, by its name or `server__tool`."""
    if "__" in name:
        server = name.split("__", 1)[0]
        return [server] if server in by_server else []
    bare = _tool_part(name)
    return [
        server
        for server, names in by_server.items()
        if any(_tool_part(known) == bare for known in names)
    ]


def _allowed_on(ceiling: Ceiling, server: str, name: str) -> bool:
    from agent_runtimes.agents.rules import matches

    if ceiling.servers is not None and server not in ceiling.servers:
        return False
    tool = _tool_part(name)
    if tool in ceiling.disabled.get(server, frozenset()):
        return False
    patterns = ceiling.reaches.get(server, ())
    return not patterns or any(matches(tool, pattern) for pattern in patterns)


def narrowed_mcp_selection(agent_id: Optional[str], names: Sequence[str]) -> list[str]:
    """The MCP tools a selection turns on, intersected with the agent's spec.

    A name that is a tool of a running MCP server stays only when the
    agent's spec connects to that server and its connection reaches the tool
    (`only:`, a tool its server config turns off). A name that is no running
    server's tool stays: it turns nothing on here (a tool of the Datalayer
    gateway is given or not by the agent's rules, `enforcement.given`).
    """
    ceiling = ceiling_of(agent_id)
    selected = [name for name in names if isinstance(name, str) and name.strip()]
    if ceiling is None:
        return selected
    from agent_runtimes.streams.pubsub import _build_all_mcp_tools_by_server

    by_server = _build_all_mcp_tools_by_server()
    kept: list[str] = []
    for name in selected:
        servers = _servers_of(name.strip(), by_server)
        if not servers or any(
            _allowed_on(ceiling, server, name.strip()) for server in servers
        ):
            kept.append(name)
        else:
            logger.info(
                "The agent %s's spec does not reach the MCP tool %s: not turned on",
                ceiling.agent,
                name,
            )
    return kept


def within_spec(agent_id: Optional[str], toolsets: Sequence[Any]) -> list[Any]:
    """A run's toolsets, without the MCP tools its spec's server configs turn off.

    Whatever the selection says, such a tool never reaches the model. What an
    agent/v1 connection does not reach (`only:`) its rules leave out
    (`enforcement.given`).
    """
    ceiling = ceiling_of(agent_id)
    off = (
        frozenset().union(*ceiling.disabled.values())
        if ceiling is not None and ceiling.disabled
        else frozenset()
    )
    if not off:
        return list(toolsets)
    from pydantic_ai.toolsets import FilteredToolset

    return [
        FilteredToolset(
            wrapped=toolset,
            filter_func=lambda _ctx, tool: _tool_part(tool.name) not in off,
        )
        for toolset in toolsets
    ]


# --- a request --------------------------------------------------------------------


def _native_kinds() -> frozenset[str]:
    from pydantic_ai.native_tools import NATIVE_TOOL_TYPES

    return frozenset(NATIVE_TOOL_TYPES)


#: The page tools last left out, by agent: a page sends the same ones at every
#: turn, and they are logged once.
_LEFT_OUT: dict[str, frozenset[str]] = {}


def _declared_frontend_tools(ceiling: Ceiling, tools: Sequence[Any]) -> list[Any]:
    """The tools a request brings, without those the spec does not declare.

    A page sends its tools with every turn, whatever agent it talks to: one
    the spec does not declare is left out, so the model never sees it, and the
    turn goes on.
    """
    if ceiling.any_page_tool:
        return list(tools)

    def name_of(tool: Any) -> str:
        return str(tool.get("name") or "") if isinstance(tool, Mapping) else ""

    beyond = frozenset(name_of(tool) or "?" for tool in tools) - ceiling.page_tools
    if beyond and _LEFT_OUT.get(ceiling.agent) != beyond:
        _LEFT_OUT[ceiling.agent] = beyond
        logger.info(
            "The spec of the agent %s does not declare these page tools, left out "
            "of its turns: %s",
            ceiling.agent,
            ", ".join(sorted(beyond)),
        )
    return [tool for tool in tools if name_of(tool) in ceiling.page_tools]


#: What a tool's result is read back as, in a history a client sends: a URL
#: part of pydantic-ai, by its `kind`.
_URL_KINDS = frozenset({"image-url", "audio-url", "video-url", "document-url"})


def _rehydrated_urls(value: Any) -> Iterable[str]:
    if isinstance(value, Mapping):
        if value.get("kind") in _URL_KINDS:
            yield str(value.get("url") or "")
        for inner in value.values():
            yield from _rehydrated_urls(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from _rehydrated_urls(inner)


def _attached_urls(messages: Any) -> Iterable[str]:
    """Every URL the messages of a request attach as a file, in any protocol's shape.

    Vercel AI's file part, AG-UI's binary part and its media parts' `url`
    source. An address written in a message's text is text: nothing fetches it.
    """
    for message in messages if isinstance(messages, (list, tuple)) else ():
        if not isinstance(message, Mapping):
            continue
        yield from _rehydrated_urls(message)
        for key in ("parts", "content"):
            parts = message.get(key)
            for part in parts if isinstance(parts, (list, tuple)) else ():
                if not isinstance(part, Mapping):
                    continue
                if part.get("type") in ("file", "binary"):
                    yield str(part.get("url") or "")
                source = part.get("source")
                if isinstance(source, Mapping) and source.get("type") == "url":
                    yield str(source.get("value") or "")


def _attachment_refusal(ceiling: Ceiling, messages: Any) -> Optional[str]:
    """Why a message's files are refused: one is an address to fetch.

    The provider fetches it, or the runtime does for a provider that takes no
    URL: either is browsing, which the spec leaves off. A file sent with the
    message (a `data:` URL, its bytes) is fetched by nobody.
    """
    if "browse" in ceiling.computer:
        return None
    from urllib.parse import urlsplit

    for url in _attached_urls(messages):
        address = url.strip()
        if not address.lower().startswith(("http:", "https:")):
            continue
        try:
            host = urlsplit(address).hostname or "a web address"
        except ValueError:
            host = "a web address"
        # The host alone: a signed address is a secret.
        return (
            f"The agent {ceiling.agent} cannot open the file attached from {host}: "
            "its spec leaves permissions.computer.browse off. Attach the file "
            "itself, not its address. Nothing ran."
        )
    return None


def narrow_request(
    agent_id: Optional[str],
    *,
    builtin_tools: Optional[Sequence[Any]] = None,
    frontend_tools: Optional[Sequence[Any]] = None,
    messages: Any = None,
) -> Narrowed:
    """What a chat request is given, narrowed to its agent's spec.

    The one check every transport makes before a turn runs.

    Parameters
    ----------
    agent_id : str | None
        The agent the turn is of; ``None`` for one that has no spec.
    builtin_tools : Sequence | None
        The request's ``builtinTools``: native tool kinds and MCP tool names
        together. A name that is a running server's tool is that tool.
    frontend_tools : Sequence | None
        The request's ``tools``: the page's own. One the spec does not
        declare is left out.
    messages : Any
        The request's ``messages``, read for the files they attach by address.

    Raises
    ------
    RequestRefused
        When the request names a native tool the spec's permissions or the
        Shield's documents do not give, or attaches a file by its web address
        to an agent that does not browse.
    """
    ceiling = ceiling_of(agent_id)
    if frontend_tools and not isinstance(frontend_tools, (list, tuple)):
        raise RequestRefused("A request's tools is a list of tools.")
    if ceiling is not None:
        refused = _attachment_refusal(ceiling, messages)
        if refused:
            raise RequestRefused(refused)
    brought: Optional[list[Any]] = None
    if frontend_tools is not None:
        brought = (
            list(frontend_tools)
            if ceiling is None
            else _declared_frontend_tools(ceiling, frontend_tools)
        )
    if builtin_tools is None:
        return Narrowed(frontend_tools=brought)
    if not isinstance(builtin_tools, (list, tuple)):
        raise RequestRefused("A request's builtinTools is a list of tool names.")
    from agent_runtimes.streams.pubsub import get_known_mcp_tool_names

    kinds = _native_kinds()
    known = (
        get_known_mcp_tool_names()
        if any(isinstance(item, str) and item in kinds for item in builtin_tools)
        else set()
    )
    native: list[str] = []
    selection: list[str] = []
    for item in builtin_tools:
        if not isinstance(item, str):
            raise RequestRefused(
                "A request's builtinTools names each tool by a string."
            )
        if item in kinds and item not in known:
            if item not in native:
                native.append(item)
        else:
            selection.append(item)
    for kind in native:
        refused = native_refusal(ceiling, kind) or policy_refusal(kind)
        if refused:
            raise RequestRefused(refused)
    return Narrowed(
        native=tuple(native),
        mcp_selection=narrowed_mcp_selection(agent_id, selection),
        frontend_tools=brought,
    )


# --- a create request -------------------------------------------------------------

#: What of a platform instance says the agent is the platform's record of a
#: named spec: its item, its deployment, an evaluation, a visitor's agent.
_INSTANCE_KEYS = ("agentspec_uid", "deployment_uid", "purpose", "visitor_app")


def made_for_the_platform(instance: Optional[Mapping[str, Any]]) -> bool:
    """Whether a create makes the platform's instance of a named spec.

    The agent the platform keeps for an item of somebody's — a Preview, a
    shared agent, a test run of the Evals engine, a visitor's — that other
    people open sessions of and that is measured as its spec says.
    """
    return bool(instance) and any(
        str((instance or {}).get(key) or "").strip() for key in _INSTANCE_KEYS
    )


def create_refusal(
    made_with: Mapping[str, Any],
    *,
    app: Any = None,
    library: Any = None,
) -> Optional[str]:
    """Why an agent would be made with more than its spec names, or ``None``.

    Parameters
    ----------
    made_with : Mapping
        What the agent is about to be made with, the request's fields and
        every default laid over them resolved: ``enable_codemode``,
        ``sandbox_variant``, ``skills``, ``backend_tools``,
        ``selected_mcp_servers``. Where its Jupyter server is
        (``jupyter_sandbox``) is the pod's to say, and switches nothing on.
    app : AgentSpec | None
        Its agent/v1 spec. Its shell gives codemode and any sandbox.
    library : Agentspec | None
        The library spec, as the library has it: the one the agent is made
        from, or the run view its agent/v1 spec extends. It gives codemode
        with its ``codemode`` block or its codemode addons, and the one
        sandbox variant it names.
    """
    if app is None and library is None:
        return None

    def named(field_name: str) -> list[Any]:
        return [
            item
            for spec in (app, library)
            for item in getattr(spec, field_name, None) or []
        ]

    shell = app is not None and bool(app.permissions.computer.shell)
    block = getattr(library, "codemode", None)
    codemode = shell or (
        app is None
        and bool(
            (isinstance(block, Mapping) and block.get("enabled"))
            or getattr(library, "system_prompt_codemode_addons", None)
        )
    )
    beyond: list[str] = []
    if made_with.get("enable_codemode") and not codemode:
        beyond.append("codemode")
    variant = str(made_with.get("sandbox_variant") or "").strip()
    if variant and not shell and variant != getattr(library, "sandbox_variant", None):
        beyond.append(f"the sandbox {variant}")
    if app is not None:
        from agent_runtimes.agents.loading import connected_server_ids

        servers: list[Any] = list(connected_server_ids(app))
    else:
        servers = named("mcp_servers")
    for label, field_name, declared in (
        ("skills", "skills", named("skills")),
        ("backend tools", "backend_tools", named("backend_tools")),
        ("MCP servers", "selected_mcp_servers", servers),
    ):
        allowed = {_version_less(item) for item in declared}
        extra = sorted(
            {_version_less(item) for item in made_with.get(field_name) or []} - allowed
        )
        if extra:
            beyond.append(f"{label} {', '.join(extra)}")
    if not beyond:
        return None
    name = getattr(app, "id", None) or getattr(library, "id", None)
    return (
        f"The agent is made from the spec {name}, which does not declare "
        f"{'; '.join(beyond)}: a request cannot add to its spec. Nothing was made."
    )
