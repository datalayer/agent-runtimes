# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""WebSocket pub/sub infrastructure and monitoring snapshot builder.

This module provides the generic streaming loop used by the agent-runtimes
WebSocket endpoints.  It was extracted from routes/tool_approvals.py so that
the common logic (subscriber management, snapshot assembly, stream loop) is
decoupled from the tool-approval CRUD routes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Awaitable, Callable
from urllib.parse import urlencode

from fastapi import WebSocket, WebSocketDisconnect

from agent_runtimes.context.costs import get_cost_store
from agent_runtimes.otel.prompt_turn_metrics import extract_jwt_token
from agent_runtimes.streams.messages import (
    AgentMonitoringSnapshotPayload,
    AgentStreamMessage,
)

logger = logging.getLogger(__name__)


# ─── Pub/Sub ──────────────────────────────────────────────────────────

_STREAM_SUBSCRIBERS: dict[str, set[asyncio.Queue[AgentStreamMessage]]] = {}
_MCP_ENABLED_TOOLS_BY_AGENT: dict[str, dict[str, set[str]]] = {}
# Tracks the tools a person approved per agent per server. A tool the
# catalogue classes read only is approved without being listed here
# (`guardrails.read_only_tools`); every other tool asks until it is.
_MCP_APPROVED_TOOLS_BY_AGENT: dict[str, dict[str, set[str]]] = {}
# Tracks the tools a person said must ask, per agent per server: over the
# read-only default, and over an approval given inline in the chat.
_MCP_ASKED_TOOLS_BY_AGENT: dict[str, dict[str, set[str]]] = {}
_SKILLS_BY_AGENT: dict[str, dict[str, dict[str, Any]]] = {}


def _stream_key(agent_id: str | None) -> str:
    return agent_id or "__global__"


def subscribe_stream(agent_id: str | None) -> asyncio.Queue[AgentStreamMessage]:
    """Register a subscriber queue for *agent_id* (or global)."""
    key = _stream_key(agent_id)
    queue: asyncio.Queue[AgentStreamMessage] = asyncio.Queue(maxsize=32)
    _STREAM_SUBSCRIBERS.setdefault(key, set()).add(queue)
    return queue


def unsubscribe_stream(
    agent_id: str | None, queue: asyncio.Queue[AgentStreamMessage]
) -> None:
    """Remove a previously registered subscriber queue."""
    key = _stream_key(agent_id)
    subscribers = _STREAM_SUBSCRIBERS.get(key)
    if not subscribers:
        return
    subscribers.discard(queue)
    if not subscribers:
        _STREAM_SUBSCRIBERS.pop(key, None)


def enqueue_stream_message(agent_id: str | None, message: AgentStreamMessage) -> None:
    """Push *message* to every queue subscribed to *agent_id*.

    Never an agent's that serves a deployment: its events are every visitor's
    (`serves_a_deployment`), and anybody reaches this stream.
    """
    from agent_runtimes.agents.principal import serves_a_deployment

    if serves_a_deployment(agent_id):
        return
    keys = [_stream_key(agent_id)]
    if keys[0] != "__global__":
        keys.append("__global__")
    total_sent = 0
    for key in keys:
        subscribers = _STREAM_SUBSCRIBERS.get(key)
        if not subscribers:
            continue
        for queue in list(subscribers):
            if queue.full():
                continue
            queue.put_nowait(message)
            total_sent += 1
    logger.debug(
        "[ws:emit] type=%s agent_id=%s subscribers=%d",
        message.type,
        agent_id,
        total_sent,
    )


# ─── Snapshot builders ────────────────────────────────────────────────


def build_context_snapshot(agent_id: str) -> dict[str, Any] | None:
    """Build the lightweight context snapshot dict for *agent_id*."""
    from agent_runtimes.context.session import get_agent_context_snapshot

    snapshot = get_agent_context_snapshot(agent_id)
    if snapshot is None:
        return None
    data = snapshot.to_dict()
    data["costUsage"] = get_cost_store().get_agent_usage_dict(agent_id)
    return data


def build_full_context(agent_id: str) -> dict[str, Any] | None:
    """Build the full context snapshot (tools, messages, model config)."""
    try:
        from agent_runtimes.context.session import get_agent_full_context_snapshot

        snapshot = get_agent_full_context_snapshot(agent_id)
        if snapshot is None:
            return None
        return snapshot.to_dict()
    except Exception:
        return None


def build_mcp_status() -> dict[str, Any] | None:
    """Build MCP toolsets status dict."""
    try:
        from agent_runtimes.mcp import get_config_mcp_toolsets_status

        return get_config_mcp_toolsets_status()
    except Exception:
        return None


def _iter_codemode_registries(agent_id: str | None = None) -> list[Any]:
    """Return codemode tool registries for registered agents.

    Under codemode the MCP servers are managed by each agent's
    ``CodemodeToolset`` (which owns its own ``ToolRegistry``) rather than the
    MCP lifecycle manager.  This surfaces those registries so MCP tool names
    remain discoverable for listing commands and the tool-selection guardrail.
    """
    registries: list[Any] = []
    try:
        from agent_runtimes.routes.acp import _agents as _agent_registry
    except Exception:
        return registries

    if agent_id:
        entry = _agent_registry.get(agent_id)
        entries = [entry] if entry is not None else []
    else:
        entries = list(_agent_registry.values())

    for entry in entries:
        adapter_obj = entry[0] if entry else None
        toolsets = getattr(adapter_obj, "_non_mcp_toolsets", None)
        if not toolsets:
            continue
        for toolset in toolsets:
            if "Codemode" not in type(toolset).__name__:
                continue
            registry = getattr(toolset, "registry", None)
            if registry is not None and hasattr(registry, "list_tools"):
                registries.append(registry)
    return registries


def _codemode_registry_tools(registry: Any) -> list[Any]:
    """Return all tools (including deferred) from a codemode registry."""
    try:
        return list(registry.list_tools(include_deferred=True))
    except TypeError:
        try:
            return list(registry.list_tools())
        except Exception:
            return []
    except Exception:
        return []


def _build_codemode_mcp_tools_by_server(
    agent_id: str | None = None,
) -> dict[str, list[str]]:
    """Build enabled MCP tools per server from codemode registries."""
    result: dict[str, set[str]] = {}
    for registry in _iter_codemode_registries(agent_id):
        for tool in _codemode_registry_tools(registry):
            name = getattr(tool, "name", "") or ""
            if not name:
                continue
            server = getattr(tool, "server_name", "") or ""
            bare = name.split("__", 1)[1] if "__" in name else name
            server_id = server or (name.split("__", 1)[0] if "__" in name else "")
            if not server_id:
                continue
            result.setdefault(server_id, set()).add(bare)
    return {server_id: sorted(names) for server_id, names in result.items()}


def get_codemode_mcp_tools_detailed(
    agent_id: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Return codemode-discovered MCP tools grouped by server for display.

    Each tool dict carries ``name`` (bare tool name), ``description``,
    ``enabled`` and ``inputSchema`` keys so listing commands and the
    ``/mcp/servers`` route can surface codemode-managed servers, which the MCP
    lifecycle manager does not track.
    """
    result: dict[str, list[dict[str, Any]]] = {}
    seen: dict[str, set[str]] = {}
    for registry in _iter_codemode_registries(agent_id):
        for tool in _codemode_registry_tools(registry):
            name = getattr(tool, "name", "") or ""
            if not name:
                continue
            server = getattr(tool, "server_name", "") or (
                name.split("__", 1)[0] if "__" in name else ""
            )
            if not server:
                continue
            bare = name.split("__", 1)[1] if "__" in name else name
            server_seen = seen.setdefault(server, set())
            if bare in server_seen:
                continue
            server_seen.add(bare)
            result.setdefault(server, []).append(
                {
                    "name": bare,
                    "description": getattr(tool, "description", "") or "",
                    "enabled": True,
                    "inputSchema": getattr(tool, "input_schema", {}) or {},
                }
            )
    return result


def _build_default_mcp_enabled_tools_by_server(
    agent_id: str | None = None,
) -> dict[str, list[str]]:
    """Build default enabled MCP tools per server from lifecycle state.

    Includes codemode-managed MCP servers, which are not tracked by the MCP
    lifecycle manager (codemode owns its own tool registry).
    """
    result: dict[str, list[str]] = {}
    try:
        from agent_runtimes.mcp.lifecycle import get_mcp_lifecycle_manager

        manager = get_mcp_lifecycle_manager()
        for instance in manager.get_all_running_servers():
            enabled_tool_names = [
                t.name for t in instance.config.tools if getattr(t, "enabled", True)
            ]
            if not enabled_tool_names:
                enabled_tool_names = [t.name for t in instance.tools]
            result[instance.server_id] = sorted(set(enabled_tool_names))
    except Exception:
        result = {}

    for server_id, tool_names in _build_codemode_mcp_tools_by_server(agent_id).items():
        merged = set(result.get(server_id, [])) | set(tool_names)
        result[server_id] = sorted(merged)

    return result


def _get_agent_mcp_enabled_tools_by_server(
    agent_id: str | None,
) -> dict[str, list[str]]:
    """Get effective enabled MCP tools per server for an agent.

    During a conversation's turn, as that conversation switched them
    (``agents.switches``): never written to the agent's state.
    """
    from agent_runtimes.agents.switches import enabled_tools_in_force

    return enabled_tools_in_force(agent_id, _agent_mcp_enabled_tools(agent_id))


def _agent_mcp_enabled_tools(agent_id: str | None) -> dict[str, list[str]]:
    """The agent's own enabled MCP tools per server, whoever's turn is under way."""
    key = _stream_key(agent_id)
    overrides = _MCP_ENABLED_TOOLS_BY_AGENT.get(key)

    # When the agent has an explicit per-turn selection recorded, it is
    # authoritative: return exactly that selection (servers with at least one
    # enabled tool). Do NOT merge lifecycle-derived defaults, which would
    # re-introduce servers/tools (e.g. github) the user did not select.
    if overrides:
        projected = {
            server_id: sorted(set(tool_names))
            for server_id, tool_names in overrides.items()
            if tool_names
        }
        if projected:
            return projected

    return _build_default_mcp_enabled_tools_by_server(agent_id)


def get_agent_mcp_enabled_tools_by_server(
    agent_id: str | None,
) -> dict[str, list[str]]:
    """Public accessor for effective MCP enabled tools by server."""
    return _get_agent_mcp_enabled_tools_by_server(agent_id)


def _get_agent_mcp_approved_tools_by_server(
    agent_id: str | None,
) -> dict[str, list[str]]:
    """Get approved MCP tools per server for an agent.

    The universe of tools for each server is the set of currently *enabled*
    tools. A tool the catalogue classes read only is approved by default
    (`guardrails.read_only_tools`); any other is approved once a person
    approves it. A tool the person said must ask is not approved, whatever
    its class. The same with nobody in the conversation: an always-on
    runtime's scheduled run follows the same rule.
    """
    from agent_runtimes.agents.switches import approved_tools_in_force
    from agent_runtimes.guardrails.read_only_tools import read_only_tools_by_server

    key = _stream_key(agent_id)
    approved_by_server = _MCP_APPROVED_TOOLS_BY_AGENT.get(key, {})
    asked_by_server = _MCP_ASKED_TOOLS_BY_AGENT.get(key, {})
    enabled_by_server = _get_agent_mcp_enabled_tools_by_server(agent_id)
    by_default = read_only_tools_by_server(enabled_by_server)
    result: dict[str, list[str]] = {}
    for server_id, enabled_tool_names in enabled_by_server.items():
        approved = approved_by_server.get(server_id, set()) | by_default.get(
            server_id, set()
        )
        approved -= asked_by_server.get(server_id, set())
        result[server_id] = sorted(set(enabled_tool_names) & approved)
    return approved_tools_in_force(agent_id, result, enabled_by_server, by_default)


def is_mcp_tool_asked(agent_id: str | None, tool_name: str) -> bool:
    """Whether the person said this tool asks before it runs, on any server of the agent.

    The name may carry its server (``tavily__tavily_search``, ``tavily.tavily_search``).
    """
    bare = str(tool_name or "")
    for separator in ("__", "."):
        if separator in bare:
            bare = bare.split(separator, 1)[1]
    asked = _MCP_ASKED_TOOLS_BY_AGENT.get(_stream_key(agent_id), {})
    return any(bare in tools or tool_name in tools for tools in asked.values())


def get_agent_read_only_mcp_tools_by_server(
    agent_id: str | None,
) -> dict[str, list[str]]:
    """
    The enabled MCP tools that run without asking by default, by server.

    Those the catalogue classes read only, on a server it vouches for.
    """
    from agent_runtimes.guardrails.read_only_tools import read_only_tools_by_server

    enabled_by_server = _get_agent_mcp_enabled_tools_by_server(agent_id)
    return {
        server_id: sorted(tools)
        for server_id, tools in read_only_tools_by_server(enabled_by_server).items()
    }


def get_agent_approved_mcp_tool_names(agent_id: str | None) -> set[str]:
    """Return the set of approved MCP tool names for an agent.

    The names are bare, across servers: a name two enabled servers share is
    approved only when each of them approves it, so a tool of one server is
    never let run on the approval of another's tool of the same name.
    """
    by_server = _get_agent_mcp_approved_tools_by_server(agent_id)
    names: set[str] = set()
    for tool_names in by_server.values():
        for tool_name in tool_names:
            if isinstance(tool_name, str) and tool_name.strip():
                names.add(tool_name.strip())
    for server_id, enabled in _get_agent_mcp_enabled_tools_by_server(agent_id).items():
        approved_here = set(by_server.get(server_id, []))
        for tool_name in enabled:
            if tool_name not in approved_here:
                names.discard(tool_name)
    return names


def get_agent_enabled_mcp_tool_names(agent_id: str | None) -> set[str]:
    """Return the set of enabled MCP tool names for an agent."""
    by_server = _get_agent_mcp_enabled_tools_by_server(agent_id)
    names: set[str] = set()
    for tool_names in by_server.values():
        for tool_name in tool_names:
            if isinstance(tool_name, str) and tool_name.strip():
                names.add(tool_name.strip())
    return names


def has_agent_mcp_tool_selection(agent_id: str | None) -> bool:
    """Return True when an explicit MCP tool selection exists for an agent.

    This indicates the user/client has intentionally sent a selection update
    (for example via ``builtinTools`` or monitoring websocket controls). When
    False, callers may seed a sensible default selection for first-turn flows.
    """
    return _stream_key(agent_id) in _MCP_ENABLED_TOOLS_BY_AGENT


def get_known_mcp_tool_names() -> set[str]:
    """Return all known MCP tool names currently discovered by lifecycle manager."""
    names: set[str] = set()
    try:
        from agent_runtimes.mcp.lifecycle import get_mcp_lifecycle_manager

        manager = get_mcp_lifecycle_manager()
        for instance in manager.get_all_running_servers():
            for tool in instance.tools:
                tool_name = getattr(tool, "name", None)
                if isinstance(tool_name, str) and tool_name.strip():
                    names.add(tool_name.strip())
            for tool in getattr(instance.config, "tools", []):
                tool_name = getattr(tool, "name", None)
                if isinstance(tool_name, str) and tool_name.strip():
                    names.add(tool_name.strip())
    except Exception:
        names = set()

    # Codemode-managed MCP tools are not tracked by the lifecycle manager.
    # Include both the qualified ``server__tool`` name and the bare tool name
    # so guardrail resolution (which matches either form) works reliably.
    for registry in _iter_codemode_registries():
        for tool in _codemode_registry_tools(registry):
            name = getattr(tool, "name", None)
            if not isinstance(name, str) or not name.strip():
                continue
            stripped = name.strip()
            names.add(stripped)
            if "__" in stripped:
                names.add(stripped.split("__", 1)[1])

    return names


def _normalize_skill_ref(skill_ref: str) -> str:
    """Normalize version-qualified skill references to base skill IDs."""
    if not isinstance(skill_ref, str):
        return ""
    base, _, ver = skill_ref.rpartition(":")
    if base and "." in ver:
        return base.strip()
    return skill_ref.strip()


def _build_unknown_skill_entry(skill_id: str) -> dict[str, Any]:
    """Build a skill entry when discovery did not provide metadata."""
    name = skill_id
    description = ""
    try:
        from agent_runtimes.specs.skills import get_skill_spec

        spec = get_skill_spec(skill_id)
        if spec is not None:
            name = str(spec.name or skill_id)
            description = str(spec.description or "")
    except Exception:
        pass

    return {
        "id": skill_id,
        "name": name,
        "description": description,
        "tags": [],
        "has_scripts": False,
        "has_resources": False,
        "status": "available",
        "approved": False,
        "skill_definition": None,
        "source_variant": "unknown",
        "module": None,
        "package": None,
        "method": None,
        "path": None,
    }


def _seed_agent_skills(agent_id: str | None) -> None:
    """Ensure a per-agent skills map exists and is seeded from discovery."""
    key = _stream_key(agent_id)
    if key in _SKILLS_BY_AGENT:
        return

    seeded: dict[str, dict[str, Any]] = {}
    try:
        from agent_runtimes.routes.configure import _get_available_skills

        for skill in _get_available_skills():
            skill_id = _normalize_skill_ref(
                str(skill.get("id") or skill.get("name") or "")
            )
            if not skill_id:
                continue
            seeded[skill_id] = {
                "id": skill_id,
                "name": str(skill.get("name") or skill_id),
                "description": str(skill.get("description") or ""),
                "tags": list(skill.get("tags") or []),
                "has_scripts": bool(skill.get("has_scripts", False)),
                "has_resources": bool(skill.get("has_resources", False)),
                "status": "available",
                "approved": False,
                "skill_definition": skill.get("skill_definition"),
                "source_variant": skill.get("source_variant"),
                "module": skill.get("module"),
                "package": skill.get("package"),
                "method": skill.get("method"),
                "path": str(skill["path"]) if skill.get("path") is not None else None,
            }
    except Exception as exc:
        logger.debug("[skills:seed] failed for agent %s: %s", agent_id, exc)

    _SKILLS_BY_AGENT[key] = seeded


def get_agent_skills_snapshot(agent_id: str | None) -> list[dict[str, Any]]:
    """Return serialized skills state for an agent."""
    _seed_agent_skills(agent_id)
    key = _stream_key(agent_id)
    skills = _SKILLS_BY_AGENT.get(key, {})
    return [dict(v) for v in skills.values()]


def get_agent_enabled_skill_ids(agent_id: str | None) -> set[str]:
    """Return enabled (enabled/loaded) skill IDs for an agent.

    During a conversation's turn, as that conversation switched them.
    """
    from agent_runtimes.agents.switches import skills_in_force

    _seed_agent_skills(agent_id)
    enabled: set[str] = set()
    for skill_id, entry in _SKILLS_BY_AGENT.get(_stream_key(agent_id), {}).items():
        if entry.get("status") in {"enabled", "loaded"}:
            enabled.add(skill_id)
    return skills_in_force(agent_id, enabled, approvals=False)


def get_agent_tracked_skill_ids(agent_id: str | None) -> set[str]:
    """Return all skill IDs tracked for an agent (available + enabled + loaded).

    These are the skills declared by the agent's spec. The guardrail uses
    this as the "in-scope" set — anything in it is allowed to run pending
    user approval; anything outside is rejected as unknown.
    """
    _seed_agent_skills(agent_id)
    return set(_SKILLS_BY_AGENT.get(_stream_key(agent_id), {}).keys())


def set_agent_enabled_skills(
    agent_id: str | None,
    skill_refs: list[str],
) -> list[dict[str, Any]]:
    """Set enabled skills for an agent (single source of truth)."""
    _seed_agent_skills(agent_id)
    key = _stream_key(agent_id)
    enabled_ids = {_normalize_skill_ref(ref) for ref in skill_refs if ref}

    # Ensure all requested skills exist, even when discovery missed them.
    for skill_id in enabled_ids:
        if not skill_id:
            continue
        if skill_id not in _SKILLS_BY_AGENT[key]:
            _SKILLS_BY_AGENT[key][skill_id] = _build_unknown_skill_entry(skill_id)

    # Prune the per-agent snapshot to the skills this agent's spec declares.
    # This ensures the UI skills dropdown reflects exactly the skills available
    # to this agent, not the global catalog of all discoverable skills.
    # Spec-declared skills start as enabled by default.
    if enabled_ids:
        _SKILLS_BY_AGENT[key] = {
            skill_id: entry
            for skill_id, entry in _SKILLS_BY_AGENT[key].items()
            if skill_id in enabled_ids
        }
        for entry in _SKILLS_BY_AGENT[key].values():
            entry["status"] = "enabled"
    else:
        # Spec declares no skills: clear the snapshot entirely.
        _SKILLS_BY_AGENT[key] = {}

    return get_agent_skills_snapshot(agent_id)


def set_agent_turn_enabled_skills(
    agent_id: str | None,
    skill_refs: list[str],
) -> list[dict[str, Any]]:
    """Apply per-turn skill enablement without changing tracked skill scope.

    A skill its organization, team or person withholds is never enabled.
    """
    from agent_runtimes.guardrails.agent_permissions import withheld_of

    _seed_agent_skills(agent_id)
    key = _stream_key(agent_id)
    withheld = withheld_of(agent_id)
    enabled_ids = {
        _normalize_skill_ref(ref)
        for ref in skill_refs
        if ref and _normalize_skill_ref(ref) not in withheld
    }

    for skill_id in enabled_ids:
        if not skill_id:
            continue
        if skill_id not in _SKILLS_BY_AGENT[key]:
            _SKILLS_BY_AGENT[key][skill_id] = _build_unknown_skill_entry(skill_id)

    for skill_id, entry in _SKILLS_BY_AGENT[key].items():
        entry["status"] = "enabled" if skill_id in enabled_ids else "available"

    return get_agent_skills_snapshot(agent_id)


def get_agent_approved_skill_ids(agent_id: str | None) -> set[str]:
    """Return approved skill IDs for an agent.

    During a conversation's turn, as that conversation switched them.
    """
    from agent_runtimes.agents.switches import skills_in_force

    _seed_agent_skills(agent_id)
    approved: set[str] = set()
    for skill_id, entry in _SKILLS_BY_AGENT.get(_stream_key(agent_id), {}).items():
        if bool(entry.get("approved", False)):
            approved.add(skill_id)
    return skills_in_force(agent_id, approved, approvals=True)


def _build_all_mcp_tools_by_server() -> dict[str, set[str]]:
    """Build all known MCP tool names per running server."""
    result: dict[str, set[str]] = {}
    try:
        from agent_runtimes.mcp.lifecycle import get_mcp_lifecycle_manager

        manager = get_mcp_lifecycle_manager()
        for instance in manager.get_all_running_servers():
            names: set[str] = set()
            for tool in instance.tools:
                tool_name = getattr(tool, "name", None)
                if isinstance(tool_name, str) and tool_name.strip():
                    names.add(tool_name.strip())
            for tool in getattr(instance.config, "tools", []):
                tool_name = getattr(tool, "name", None)
                if isinstance(tool_name, str) and tool_name.strip():
                    names.add(tool_name.strip())
            result[instance.server_id] = names
    except Exception:
        result = {}

    # Codemode-managed MCP servers are not tracked by the lifecycle manager.
    for server_id, tool_names in _build_codemode_mcp_tools_by_server().items():
        result.setdefault(server_id, set()).update(tool_names)

    return result


def mark_agent_mcp_tool_approved(
    agent_id: str | None,
    tool_name: str,
) -> bool:
    """Mark an MCP tool as approved for an agent.

    Looks up which MCP server hosts the tool and adds it to the agent's
    approved set so the dropdown reflects the new state. Returns True if the
    tool was matched to a known MCP server.

    Accepts both bare tool names (``tavily_extract``) and qualified names
    (``tavily__tavily_extract``).
    """
    if not isinstance(tool_name, str):
        return False
    raw = tool_name.strip()
    if not raw:
        return False
    normalized = raw.split("__", 1)[1] if "__" in raw else raw

    all_by_server = _build_all_mcp_tools_by_server()
    matched_server: str | None = None
    for server_id, server_tools in all_by_server.items():
        if normalized in server_tools or raw in server_tools:
            matched_server = server_id
            break
    if matched_server is None:
        return False

    key = _stream_key(agent_id)
    approved_map = _MCP_APPROVED_TOOLS_BY_AGENT.setdefault(key, {})
    approved_map.setdefault(matched_server, set()).add(normalized)
    return True


def set_agent_enabled_mcp_tool_names(
    agent_id: str | None,
    tool_names: list[str],
) -> dict[str, list[str]]:
    """Set enabled MCP tools from a flat per-turn tool-name list.

    This is used by request transports that only receive a flat list of tool
    names for a turn (e.g. ``builtinTools`` in chat payloads). The mapping is
    projected back to per-server enabled tool sets.
    """
    key = _stream_key(agent_id)

    def _normalize_tool_name(name: str) -> str:
        stripped = name.strip()
        if "__" in stripped:
            return stripped.split("__", 1)[1]
        return stripped

    selected = {
        name.strip() for name in tool_names if isinstance(name, str) and name.strip()
    }
    selected_normalized = {_normalize_tool_name(name) for name in selected}

    all_by_server = _build_all_mcp_tools_by_server()

    # If the request does not carry any MCP tool names (e.g. empty list,
    # or only unrelated builtins), keep existing server-side MCP selection.
    # This avoids accidentally disabling all MCP tools at startup before the
    # dropdown state has synchronized.
    known_aliases: set[str] = set()
    for names in all_by_server.values():
        for name in names:
            known_aliases.add(name)
            known_aliases.add(_normalize_tool_name(name))

    if not (selected & known_aliases or selected_normalized & known_aliases):
        # Preserve explicit per-agent MCP state when the incoming payload does
        # not include MCP tools (e.g. only builtins). Falling back to
        # lifecycle defaults here can re-introduce unrelated servers/tools
        # such as github into a prior explicit selection.
        existing = _MCP_ENABLED_TOOLS_BY_AGENT.get(key)
        if existing is not None:
            return {
                server_id: sorted(set(tool_set))
                for server_id, tool_set in existing.items()
                if tool_set
            }
        return _get_agent_mcp_enabled_tools_by_server(agent_id)

    enabled_map: dict[str, set[str]] = {}

    for server_id, all_names in all_by_server.items():
        enabled_map[server_id] = {
            name
            for name in all_names
            if name in selected or _normalize_tool_name(name) in selected_normalized
        }

    _MCP_ENABLED_TOOLS_BY_AGENT[key] = enabled_map

    # Keep approvals consistent with enabled state.
    approved_map = _MCP_APPROVED_TOOLS_BY_AGENT.setdefault(key, {})
    for server_id, approved in list(approved_map.items()):
        approved_map[server_id] = approved & enabled_map.get(server_id, set())

    # Project directly from the per-turn selection rather than merging with
    # lifecycle-derived defaults. Merging defaults here would re-introduce
    # unrelated servers/tools (e.g. github) that the request did not select.
    return {
        server_id: sorted(tool_set)
        for server_id, tool_set in enabled_map.items()
        if tool_set
    }


def enable_agent_skill(agent_id: str | None, skill_ref: str) -> None:
    """Enable one skill for an agent."""
    _seed_agent_skills(agent_id)
    key = _stream_key(agent_id)
    skill_id = _normalize_skill_ref(skill_ref)
    if not skill_id:
        return
    entry = _SKILLS_BY_AGENT[key].get(skill_id)
    if entry is None:
        entry = _build_unknown_skill_entry(skill_id)
        _SKILLS_BY_AGENT[key][skill_id] = entry
    entry["status"] = "enabled"


def disable_agent_skill(agent_id: str | None, skill_ref: str) -> None:
    """Disable one skill for an agent."""
    _seed_agent_skills(agent_id)
    key = _stream_key(agent_id)
    skill_id = _normalize_skill_ref(skill_ref)
    entry = _SKILLS_BY_AGENT.get(key, {}).get(skill_id)
    if entry is None:
        return
    entry["status"] = "available"
    entry["skill_definition"] = None


def approve_agent_skill(agent_id: str | None, skill_ref: str) -> None:
    """Mark one skill as approved for an agent."""
    _seed_agent_skills(agent_id)
    key = _stream_key(agent_id)
    skill_id = _normalize_skill_ref(skill_ref)
    entry = _SKILLS_BY_AGENT.get(key, {}).get(skill_id)
    if entry is not None:
        entry["approved"] = True


def unapprove_agent_skill(agent_id: str | None, skill_ref: str) -> None:
    """Mark one skill as unapproved for an agent."""
    _seed_agent_skills(agent_id)
    key = _stream_key(agent_id)
    skill_id = _normalize_skill_ref(skill_ref)
    entry = _SKILLS_BY_AGENT.get(key, {}).get(skill_id)
    if entry is not None:
        entry["approved"] = False


def purge_agent_stream_state(agent_id: str | None) -> None:
    """Purge per-agent in-memory stream state for skills/MCP/subscribers."""
    key = _stream_key(agent_id)
    _SKILLS_BY_AGENT.pop(key, None)
    _MCP_ENABLED_TOOLS_BY_AGENT.pop(key, None)
    _MCP_APPROVED_TOOLS_BY_AGENT.pop(key, None)
    _MCP_ASKED_TOOLS_BY_AGENT.pop(key, None)
    _STREAM_SUBSCRIBERS.pop(key, None)


def build_codemode_status(
    agent_id: str | None = None, with_credentials: bool = False
) -> dict[str, Any] | None:
    """Build codemode status dict (sync — safe to call from async context).

    Uses the stream-layer per-agent skills state. Each skill in the ``skills`` list carries
    a ``status`` field (``available`` | ``enabled`` | ``loaded``).

    The sandbox block carries none of the sandbox's own credentials unless
    ``with_credentials`` is asked: a snapshot goes to every subscriber of a
    stream, and only a route that knows its caller says them
    (`callers.sandbox_answer`).
    """
    from agent_runtimes.routes.configure import (
        _codemode_state,
        _get_sandbox_status,
    )

    try:
        from agent_runtimes.routes.agui import get_all_agui_adapters

        adapters = get_all_agui_adapters()
        codemode_enabled = _codemode_state["enabled"]
        resolved = False

        # 1. Prefer the per-agent pydantic-ai adapter from the acp registry.
        #    This works for all transports (vercel-ai, ag-ui, acp, ...).
        if agent_id:
            try:
                from agent_runtimes.routes.acp import _agents as _agent_registry

                entry = _agent_registry.get(agent_id)
                if entry is not None:
                    adapter_obj = entry[0]
                    if hasattr(adapter_obj, "codemode_enabled"):
                        codemode_enabled = adapter_obj.codemode_enabled
                        resolved = True
            except Exception:
                pass

        # 2. Fallback: look up the AG-UI adapter by agent_id.
        if not resolved and agent_id and adapters and agent_id in adapters:
            try:
                agent_adapter = adapters[agent_id].agent
                if hasattr(agent_adapter, "codemode_enabled"):
                    codemode_enabled = agent_adapter.codemode_enabled
                    resolved = True
            except Exception:
                pass

        # 3. Last resort: pick the first available AG-UI adapter. Only used
        #    when no agent_id is provided.
        if not resolved and not agent_id and adapters:
            for _agent_id, agui_transport in adapters.items():
                try:
                    agent_adapter = agui_transport.agent
                    if hasattr(agent_adapter, "codemode_enabled"):
                        codemode_enabled = agent_adapter.codemode_enabled
                        break
                except Exception:
                    pass
        sandbox_status = _get_sandbox_status()
        skills_snapshot = get_agent_skills_snapshot(agent_id)

        sandbox = sandbox_status.model_dump() if sandbox_status else None
        if sandbox is not None and not with_credentials:
            from agent_runtimes.agents.callers import without_sandbox_credentials

            sandbox = without_sandbox_credentials(sandbox)
        return {
            "enabled": codemode_enabled,
            "skills": skills_snapshot,
            "available_skills": skills_snapshot,
            "sandbox": sandbox,
        }
    except Exception:
        return None


# ─── Monitoring payload assembly ──────────────────────────────────────


def push_snapshot(agent_id: str) -> None:
    """Push a fresh monitoring snapshot to whoever watches *agent_id*.

    Best effort and fire-and-forget: scheduled on the running loop, and a
    quiet no-op when there is none. For the moments the agent's state changes
    outside a run — a rewind to a checkpoint, a history restore — so the
    watching chat and sidebars do not wait for the next turn to learn it.
    """

    async def _push() -> None:
        try:
            snapshot = await build_monitoring_snapshot_payload(agent_id)
            enqueue_stream_message(
                agent_id,
                AgentStreamMessage.create(
                    type="agent.snapshot",
                    payload=snapshot.model_dump(by_alias=True),
                    agent_id=agent_id,
                ),
            )
        except Exception:
            logger.debug("Snapshot push failed for agent %s", agent_id, exc_info=True)

    try:
        asyncio.get_running_loop().create_task(_push())
    except RuntimeError:
        logger.debug("No running loop to push a snapshot for agent %s", agent_id)


async def build_monitoring_snapshot_payload(
    agent_id: str | None,
    *,
    list_approvals: Any | None = None,
) -> AgentMonitoringSnapshotPayload:
    """Assemble a full monitoring snapshot for *agent_id*.

    Parameters
    ----------
    list_approvals : callable, optional
        An async callable ``(agent_id, status) -> list[Record]`` that returns
        the current pending tool approvals.  When ``None`` the approval fields
        are left empty (useful when the caller does not have access to the
        approval store).
    """
    from agent_runtimes.agents.principal import serves_a_deployment

    approvals: list[dict[str, Any]] = []
    if list_approvals is not None:
        records = await list_approvals(agent_id=agent_id, status="pending")
        # An agent's that serves a deployment are every visitor's: in nobody's snapshot.
        approvals = [
            a.model_dump() for a in records if not serves_a_deployment(a.agent_id)
        ]

    context_snapshot: dict[str, Any] | None = None
    cost_usage: dict[str, Any] | None = None
    full_context: dict[str, Any] | None = None
    # What an agent that serves a deployment holds — its messages, its context —
    # is every visitor's (`serves_a_deployment`): not in the snapshot.
    if agent_id and not serves_a_deployment(agent_id):
        context_snapshot = build_context_snapshot(agent_id)
        cost_usage = get_cost_store().get_agent_usage_dict(agent_id)
        full_context = build_full_context(agent_id)

    mcp_status = build_mcp_status()
    if mcp_status is not None:
        enabled_tools_by_server = _get_agent_mcp_enabled_tools_by_server(agent_id)
        mcp_status["enabled_tools_by_server"] = enabled_tools_by_server
        mcp_status["enabled_tools_count"] = sum(
            len(tool_names) for tool_names in enabled_tools_by_server.values()
        )
        mcp_status["approved_tools_by_server"] = (
            _get_agent_mcp_approved_tools_by_server(agent_id)
        )
        # The tools that run without asking unless the person says otherwise.
        mcp_status["read_only_tools_by_server"] = (
            get_agent_read_only_mcp_tools_by_server(agent_id)
        )
    codemode_status = build_codemode_status(agent_id)

    graph_telemetry: dict[str, Any] | None = None
    if agent_id and not serves_a_deployment(agent_id):
        from ..monitoring.graph_telemetry import get_graph_telemetry_dict

        graph_telemetry = get_graph_telemetry_dict(agent_id)

    return AgentMonitoringSnapshotPayload(
        agentId=agent_id,
        approvals=approvals,
        pendingApprovalCount=len(approvals),
        contextSnapshot=context_snapshot,
        costUsage=cost_usage,
        mcpStatus=mcp_status,
        codemodeStatus=codemode_status,
        fullContext=full_context,
        graphTelemetry=graph_telemetry,
    )


async def publish_stream_event(
    *,
    event_type: str,
    payload: dict[str, Any],
    agent_id: str | None,
    list_approvals: Any | None = None,
) -> None:
    """Publish a stream event and follow it with a fresh snapshot."""
    message = AgentStreamMessage.create(
        type=event_type,
        payload=payload,
        agent_id=agent_id,
    )
    enqueue_stream_message(agent_id, message)

    snapshot_payload = (
        await build_monitoring_snapshot_payload(agent_id, list_approvals=list_approvals)
    ).model_dump(by_alias=True)
    snapshot = AgentStreamMessage.create(
        type="agent.snapshot",
        payload=snapshot_payload,
        agent_id=agent_id,
    )
    enqueue_stream_message(agent_id, snapshot)


# ─── OTEL flush helper ────────────────────────────────────────────────


async def _flush_otel_service(auth_token: str | None = None) -> None:
    """Nudge the OTEL websocket stream to deliver fresh telemetry.

    The OTEL service contract for live delivery is websocket-based
    (``/api/otel/v1/ws``).  We intentionally avoid a REST flush call here.
    """
    otel_url = (
        os.environ.get("DATALAYER_OTEL_URL")
        or os.environ.get("DATALAYER_OTEL_RUN_URL")
        or "https://core1.datalayer.run"
    )
    token = auth_token or os.environ.get("DATALAYER_API_KEY")

    otel_url = otel_url.strip().rstrip("/")
    if otel_url.startswith("https://"):
        ws_base = "wss://" + otel_url[len("https://") :]
    elif otel_url.startswith("http://"):
        ws_base = "ws://" + otel_url[len("http://") :]
    elif otel_url.startswith("ws://") or otel_url.startswith("wss://"):
        ws_base = otel_url
    else:
        ws_base = "wss://" + otel_url

    params: dict[str, str] = {}
    if token:
        params["token"] = token
    query = f"?{urlencode(params)}" if params else ""
    ws_url = f"{ws_base}/api/otel/v1/ws{query}"

    try:
        from websockets.asyncio.client import connect as ws_connect

        async with ws_connect(ws_url, open_timeout=5.0, close_timeout=3.0) as websocket:
            # Wait briefly for one event/keepalive. This keeps the flow websocket-only
            # and avoids emitting REST 404 warnings when /flush is unavailable.
            try:
                await asyncio.wait_for(websocket.recv(), timeout=1.5)
            except asyncio.TimeoutError:
                pass
    except Exception as exc:
        logger.debug("[otel:flush] failed: %s", exc)


# ─── Skill enable/disable via WebSocket ───────────────────────────────


async def _handle_skill_enable(
    skill_id: str,
    agent_id: str | None,
    websocket: Any,
    list_approvals: Any | None,
) -> None:
    """Handle a skill_enable WS message.

    Enables the skill. Loading happens lazily when building the prompt,
    so the UI can reflect the intermediate ``enabled`` state.
    """
    enable_agent_skill(agent_id, skill_id)
    logger.info("[ws:skill_enable] skill_id=%s agent_id=%s", skill_id, agent_id)
    # Push an immediate snapshot so the frontend sees the change
    await _push_fresh_snapshot(agent_id, websocket, list_approvals)


async def _handle_skill_disable(
    skill_id: str,
    agent_id: str | None,
    websocket: Any,
    list_approvals: Any | None,
) -> None:
    """Handle a skill_disable WS message."""
    disable_agent_skill(agent_id, skill_id)
    logger.info("[ws:skill_disable] skill_id=%s agent_id=%s", skill_id, agent_id)
    await _push_fresh_snapshot(agent_id, websocket, list_approvals)


async def _handle_skill_approve(
    skill_id: str,
    agent_id: str | None,
    websocket: Any,
    list_approvals: Any | None,
) -> None:
    """Handle a skill_approve WS message."""
    approve_agent_skill(agent_id, skill_id)
    logger.info("[ws:skill_approve] skill_id=%s agent_id=%s", skill_id, agent_id)
    await _push_fresh_snapshot(agent_id, websocket, list_approvals)


async def _handle_skill_unapprove(
    skill_id: str,
    agent_id: str | None,
    websocket: Any,
    list_approvals: Any | None,
) -> None:
    """Handle a skill_unapprove WS message."""
    unapprove_agent_skill(agent_id, skill_id)
    logger.info("[ws:skill_unapprove] skill_id=%s agent_id=%s", skill_id, agent_id)
    await _push_fresh_snapshot(agent_id, websocket, list_approvals)


async def _handle_mcp_server_tools_set(
    server_id: str,
    enabled_tool_names: list[str],
    agent_id: str | None,
    websocket: Any,
    list_approvals: Any | None,
) -> None:
    """Handle an MCP tools selection update for a specific server."""
    key = _stream_key(agent_id)
    agent_map = _MCP_ENABLED_TOOLS_BY_AGENT.setdefault(key, {})
    normalized = sorted(
        {
            name.strip()
            for name in enabled_tool_names
            if isinstance(name, str) and name.strip()
        }
    )
    agent_map[server_id] = set(normalized)
    approved_map = _MCP_APPROVED_TOOLS_BY_AGENT.setdefault(key, {})
    approved_map[server_id] = approved_map.get(server_id, set()) & set(normalized)
    logger.info(
        "[ws:mcp_server_tools_set] agent_id=%s server_id=%s enabled_count=%d",
        agent_id,
        server_id,
        len(normalized),
    )
    await _push_fresh_snapshot(agent_id, websocket, list_approvals)


async def _handle_mcp_server_tool_approve(
    server_id: str,
    tool_name: str,
    approved: bool,
    agent_id: str | None,
    websocket: Any,
    list_approvals: Any | None,
) -> None:
    """Handle a per-tool approval toggle for a specific MCP server.

    The person's word over the default both ways: approved, the tool runs
    without asking; not approved, it asks, even a tool that only reads.
    """
    key = _stream_key(agent_id)
    server_approved = _MCP_APPROVED_TOOLS_BY_AGENT.setdefault(key, {}).setdefault(
        server_id, set()
    )
    server_asked = _MCP_ASKED_TOOLS_BY_AGENT.setdefault(key, {}).setdefault(
        server_id, set()
    )
    if approved:
        server_approved.add(tool_name)
        server_asked.discard(tool_name)
    else:
        server_approved.discard(tool_name)
        server_asked.add(tool_name)
    logger.info(
        "[ws:mcp_server_tool_approve] agent_id=%s server_id=%s tool=%s approved=%s",
        agent_id,
        server_id,
        tool_name,
        approved,
    )
    await _push_fresh_snapshot(agent_id, websocket, list_approvals)


async def _push_fresh_snapshot(
    agent_id: str | None,
    websocket: Any,
    list_approvals: Any | None,
) -> None:
    """Build and send a fresh snapshot over the websocket."""
    fresh = (
        await build_monitoring_snapshot_payload(agent_id, list_approvals=list_approvals)
    ).model_dump(by_alias=True)
    snap_msg = AgentStreamMessage.create(
        type="agent.snapshot",
        payload=fresh,
        agent_id=agent_id,
    ).model_dump(by_alias=True)
    await websocket.send_json(snap_msg)
    logger.debug("[ws:send] type=agent.snapshot (skill-update) agent_id=%s", agent_id)


# ─── WebSocket stream loop ───────────────────────────────────────────


#: What a client asks of the stream without changing anything.
_READS = frozenset({"request_snapshot", "request_otel_flush"})


async def stream_loop(
    websocket: WebSocket,
    agent_id: str | None,
    *,
    list_approvals: Any | None = None,
    decide_approval: Callable[[str, bool, str | None, str | None], Awaitable[Any]]
    | None = None,
    delete_approval: Callable[[str], Awaitable[Any]] | None = None,
) -> None:
    """Run the main WebSocket stream loop.

    Accepts the connection, streams an initial snapshot, then pushes
    periodic diffs and reactive messages until the client disconnects.
    """
    from agent_runtimes.agents.principal import serves_a_deployment

    await websocket.accept()
    logger.info("[ws:connect] agent_id=%s", agent_id)
    websocket_user_jwt_token = extract_jwt_token(
        websocket.headers.get("authorization"),
        websocket.headers.get("x-external-token"),
        websocket.query_params.get("token"),
    )
    queue = subscribe_stream(agent_id)
    try:
        initial_payload = (
            await build_monitoring_snapshot_payload(
                agent_id, list_approvals=list_approvals
            )
        ).model_dump(by_alias=True)
        msg = AgentStreamMessage.create(
            type="agent.snapshot",
            payload=initial_payload,
            agent_id=agent_id,
        ).model_dump(by_alias=True)
        await websocket.send_json(msg)
        logger.debug("[ws:send] type=agent.snapshot (initial) agent_id=%s", agent_id)

        last_snapshot = initial_payload
        while True:
            recv_task = asyncio.create_task(websocket.receive_text())
            msg_task = asyncio.create_task(queue.get())
            try:
                done, pending = await asyncio.wait(
                    {recv_task, msg_task},
                    timeout=2.0,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()

                if not done:
                    next_snapshot = (
                        await build_monitoring_snapshot_payload(
                            agent_id, list_approvals=list_approvals
                        )
                    ).model_dump(by_alias=True)
                    if next_snapshot != last_snapshot:
                        last_snapshot = next_snapshot
                        msg = AgentStreamMessage.create(
                            type="agent.snapshot",
                            payload=next_snapshot,
                            agent_id=agent_id,
                        ).model_dump(by_alias=True)
                        await websocket.send_json(msg)
                        logger.debug(
                            "[ws:send] type=agent.snapshot (periodic) agent_id=%s",
                            agent_id,
                        )
                    continue

                if recv_task in done:
                    raw_text = recv_task.result()
                    logger.debug(
                        "[ws:recv] agent_id=%s raw=%s", agent_id, raw_text[:200]
                    )
                    try:
                        payload = json.loads(raw_text)
                        if isinstance(payload, dict):
                            msg_type = payload.get("type")
                            if msg_type not in _READS and serves_a_deployment(agent_id):
                                # Every visitor's agent: nobody changes it here.
                                logger.warning(
                                    "[ws:recv] %s refused for %s, which serves a deployment",
                                    msg_type,
                                    agent_id,
                                )
                                msg_type = None

                            if (
                                msg_type == "tool_approval_decision"
                                and decide_approval is not None
                            ):
                                approval_id = payload.get("approvalId")
                                approved = payload.get("approved")
                                note = payload.get("note")
                                tool_call_id = payload.get("toolCallId") or payload.get(
                                    "tool_call_id"
                                )
                                if isinstance(approval_id, str) and isinstance(
                                    approved, bool
                                ):
                                    logger.info(
                                        "[ws:tool_approval_decision] agent_id=%s approval_id=%s approved=%s tool_call_id=%s",
                                        agent_id,
                                        approval_id,
                                        approved,
                                        tool_call_id
                                        if isinstance(tool_call_id, str)
                                        else None,
                                    )
                                    await decide_approval(
                                        approval_id,
                                        approved,
                                        note if isinstance(note, str) else None,
                                        tool_call_id
                                        if isinstance(tool_call_id, str)
                                        else None,
                                    )
                                else:
                                    logger.warning(
                                        "[ws:tool_approval_decision] dropped invalid payload agent_id=%s approval_id=%r approved=%r",
                                        agent_id,
                                        approval_id,
                                        approved,
                                    )

                            elif (
                                msg_type == "tool_approval_delete"
                                and delete_approval is not None
                            ):
                                approval_id = payload.get("approvalId")
                                if isinstance(approval_id, str):
                                    await delete_approval(approval_id)

                            elif msg_type == "request_snapshot":
                                fresh = (
                                    await build_monitoring_snapshot_payload(
                                        agent_id,
                                        list_approvals=list_approvals,
                                    )
                                ).model_dump(by_alias=True)
                                last_snapshot = fresh
                                snap_msg = AgentStreamMessage.create(
                                    type="agent.snapshot",
                                    payload=fresh,
                                    agent_id=agent_id,
                                ).model_dump(by_alias=True)
                                await websocket.send_json(snap_msg)
                                logger.debug(
                                    "[ws:send] type=agent.snapshot (requested) agent_id=%s",
                                    agent_id,
                                )

                            elif msg_type == "request_otel_flush":
                                await _flush_otel_service(websocket_user_jwt_token)

                            elif msg_type == "skill_enable":
                                skill_id = payload.get("skillId")
                                if isinstance(skill_id, str):
                                    await _handle_skill_enable(
                                        skill_id, agent_id, websocket, list_approvals
                                    )

                            elif msg_type == "skill_disable":
                                skill_id = payload.get("skillId")
                                if isinstance(skill_id, str):
                                    await _handle_skill_disable(
                                        skill_id, agent_id, websocket, list_approvals
                                    )

                            elif msg_type == "skill_approve":
                                skill_id = payload.get("skillId")
                                if isinstance(skill_id, str):
                                    await _handle_skill_approve(
                                        skill_id, agent_id, websocket, list_approvals
                                    )

                            elif msg_type == "skill_unapprove":
                                skill_id = payload.get("skillId")
                                if isinstance(skill_id, str):
                                    await _handle_skill_unapprove(
                                        skill_id, agent_id, websocket, list_approvals
                                    )

                            elif msg_type == "mcp_server_tools_set":
                                server_id = payload.get("serverId")
                                enabled_tool_names = payload.get("enabledToolNames")
                                if isinstance(server_id, str) and isinstance(
                                    enabled_tool_names, list
                                ):
                                    await _handle_mcp_server_tools_set(
                                        server_id,
                                        [
                                            n
                                            for n in enabled_tool_names
                                            if isinstance(n, str)
                                        ],
                                        agent_id,
                                        websocket,
                                        list_approvals,
                                    )

                            elif msg_type == "mcp_server_tool_approve":
                                server_id = payload.get("serverId")
                                tool_name = payload.get("toolName")
                                approved = payload.get("approved")
                                if (
                                    isinstance(server_id, str)
                                    and isinstance(tool_name, str)
                                    and isinstance(approved, bool)
                                ):
                                    await _handle_mcp_server_tool_approve(
                                        server_id,
                                        tool_name,
                                        approved,
                                        agent_id,
                                        websocket,
                                        list_approvals,
                                    )

                    except Exception as exc:
                        logger.debug(
                            "[ws:recv] client message handling error agent_id=%s: %s",
                            agent_id,
                            exc,
                            exc_info=True,
                        )

                if msg_task in done:
                    message = msg_task.result()
                    await websocket.send_json(message.model_dump(by_alias=True))
                    logger.debug(
                        "[ws:send] type=%s agent_id=%s", message.type, agent_id
                    )
            finally:
                if not recv_task.done():
                    recv_task.cancel()
                if not msg_task.done():
                    msg_task.cancel()
    except WebSocketDisconnect:
        logger.info("[ws:disconnect] agent_id=%s", agent_id)
        return
    finally:
        unsubscribe_stream(agent_id, queue)
