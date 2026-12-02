# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
MCP module for agent-runtimes.

Provides MCP (Model Context Protocol) server management and tools integration
that can be used by both Jupyter and FastAPI servers.

Each name is loaded from its module when first asked for: `datalayer mcp`
imports ``mcp.hosted_client`` alone, and must not load the servers' lifecycle,
the guardrails and pydantic_ai under them when the agent CLI's groups register.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

#: Where each exported name lives.
_EXPORTS: dict[str, str] = {
    "MCP_SERVER_CATALOG": "catalog_mcp_servers",
    "check_env_vars_available": "catalog_mcp_servers",
    "get_catalog_server": "catalog_mcp_servers",
    "list_catalog_servers": "catalog_mcp_servers",
    "MCPClient": "client",
    "MCPToolManager": "client",
    "create_mcp_servers_with_tools": "config_mcp_servers",
    "discover_mcp_server_tools": "config_mcp_servers",
    "expand_config_env_vars": "config_mcp_servers",
    "expand_env_vars": "config_mcp_servers",
    "get_config_mcp_servers": "config_mcp_servers",
    "get_config_mcp_servers_sync": "config_mcp_servers",
    "get_mcp_config_path": "config_mcp_servers",
    "get_mcp_servers_from_config": "config_mcp_servers",
    "initialize_config_mcp_servers": "config_mcp_servers",
    "load_mcp_config": "config_mcp_servers",
    "HostedMCPClient": "hosted_client",
    "MCPConnectError": "hosted_client",
    "MCPToolError": "hosted_client",
    "connect": "hosted_client",
    "MCPLifecycleManager": "lifecycle",
    "MCPServerInstance": "lifecycle",
    "get_mcp_lifecycle_manager": "lifecycle",
    "set_mcp_lifecycle_manager": "lifecycle",
    "MCPManager": "manager",
    "get_mcp_manager": "manager",
    "set_mcp_manager": "manager",
    "TASKS_EXTENSION": "tasks",
    "TaskCancelled": "tasks",
    "TaskFailed": "tasks",
    "TaskHandle": "tasks",
    "TaskTimeout": "tasks",
    "TaskUnsupported": "tasks",
    "TaskWatcher": "tasks",
    "await_task": "tasks",
    "call_tool_and_wait": "tasks",
    "call_tool_as_task": "tasks",
    "cancel_task": "tasks",
    "client_extensions": "tasks",
    "durable_call_tool": "tasks",
    "get_task": "tasks",
    "list_tasks": "tasks",
    "task_result": "tasks",
    "create_mcp_server": "tools",
    "extract_tool_names": "tools",
    "generate_name_from_id": "tools",
    "get_available_tools": "tools",
    "get_tools_from_mcp": "tools",
    "tools_to_builtin_list": "tools",
    "ensure_config_mcp_toolsets_event": "toolsets",
    "get_config_mcp_toolsets": "toolsets",
    "get_config_mcp_toolsets_info": "toolsets",
    "get_config_mcp_toolsets_status": "toolsets",
    "initialize_config_mcp_toolsets": "toolsets",
    "is_config_mcp_toolsets_initialized": "toolsets",
    "shutdown_config_mcp_toolsets": "toolsets",
    "wait_for_config_mcp_toolsets": "toolsets",
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{module}", __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
