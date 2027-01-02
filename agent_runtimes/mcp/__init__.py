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
from typing import TYPE_CHECKING, Any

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
    "TaskHeld": "tasks",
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


# The names, for type checkers and readers of the source (the docs' checks):
# loaded at runtime by `__getattr__` above, on first use.
if TYPE_CHECKING:  # pragma: no cover - typing only
    from .catalog_mcp_servers import (
        MCP_SERVER_CATALOG as MCP_SERVER_CATALOG,
    )
    from .catalog_mcp_servers import (
        check_env_vars_available as check_env_vars_available,
    )
    from .catalog_mcp_servers import (
        get_catalog_server as get_catalog_server,
    )
    from .catalog_mcp_servers import (
        list_catalog_servers as list_catalog_servers,
    )
    from .client import (
        MCPClient as MCPClient,
    )
    from .client import (
        MCPToolManager as MCPToolManager,
    )
    from .config_mcp_servers import (
        create_mcp_servers_with_tools as create_mcp_servers_with_tools,
    )
    from .config_mcp_servers import (
        discover_mcp_server_tools as discover_mcp_server_tools,
    )
    from .config_mcp_servers import (
        expand_config_env_vars as expand_config_env_vars,
    )
    from .config_mcp_servers import (
        expand_env_vars as expand_env_vars,
    )
    from .config_mcp_servers import (
        get_config_mcp_servers as get_config_mcp_servers,
    )
    from .config_mcp_servers import (
        get_config_mcp_servers_sync as get_config_mcp_servers_sync,
    )
    from .config_mcp_servers import (
        get_mcp_config_path as get_mcp_config_path,
    )
    from .config_mcp_servers import (
        get_mcp_servers_from_config as get_mcp_servers_from_config,
    )
    from .config_mcp_servers import (
        initialize_config_mcp_servers as initialize_config_mcp_servers,
    )
    from .config_mcp_servers import (
        load_mcp_config as load_mcp_config,
    )
    from .hosted_client import (
        HostedMCPClient as HostedMCPClient,
    )
    from .hosted_client import (
        MCPConnectError as MCPConnectError,
    )
    from .hosted_client import (
        MCPToolError as MCPToolError,
    )
    from .hosted_client import (
        connect as connect,
    )
    from .lifecycle import (
        MCPLifecycleManager as MCPLifecycleManager,
    )
    from .lifecycle import (
        MCPServerInstance as MCPServerInstance,
    )
    from .lifecycle import (
        get_mcp_lifecycle_manager as get_mcp_lifecycle_manager,
    )
    from .lifecycle import (
        set_mcp_lifecycle_manager as set_mcp_lifecycle_manager,
    )
    from .manager import (
        MCPManager as MCPManager,
    )
    from .manager import (
        get_mcp_manager as get_mcp_manager,
    )
    from .manager import (
        set_mcp_manager as set_mcp_manager,
    )
    from .tasks import (
        TASKS_EXTENSION as TASKS_EXTENSION,
    )
    from .tasks import (
        TaskCancelled as TaskCancelled,
    )
    from .tasks import (
        TaskFailed as TaskFailed,
    )
    from .tasks import (
        TaskHandle as TaskHandle,
    )
    from .tasks import (
        TaskHeld as TaskHeld,
    )
    from .tasks import (
        TaskTimeout as TaskTimeout,
    )
    from .tasks import (
        TaskUnsupported as TaskUnsupported,
    )
    from .tasks import (
        TaskWatcher as TaskWatcher,
    )
    from .tasks import (
        await_task as await_task,
    )
    from .tasks import (
        call_tool_and_wait as call_tool_and_wait,
    )
    from .tasks import (
        call_tool_as_task as call_tool_as_task,
    )
    from .tasks import (
        cancel_task as cancel_task,
    )
    from .tasks import (
        client_extensions as client_extensions,
    )
    from .tasks import (
        durable_call_tool as durable_call_tool,
    )
    from .tasks import (
        get_task as get_task,
    )
    from .tasks import (
        list_tasks as list_tasks,
    )
    from .tasks import (
        task_result as task_result,
    )
    from .tools import (
        create_mcp_server as create_mcp_server,
    )
    from .tools import (
        extract_tool_names as extract_tool_names,
    )
    from .tools import (
        generate_name_from_id as generate_name_from_id,
    )
    from .tools import (
        get_available_tools as get_available_tools,
    )
    from .tools import (
        get_tools_from_mcp as get_tools_from_mcp,
    )
    from .tools import (
        tools_to_builtin_list as tools_to_builtin_list,
    )
    from .toolsets import (
        ensure_config_mcp_toolsets_event as ensure_config_mcp_toolsets_event,
    )
    from .toolsets import (
        get_config_mcp_toolsets as get_config_mcp_toolsets,
    )
    from .toolsets import (
        get_config_mcp_toolsets_info as get_config_mcp_toolsets_info,
    )
    from .toolsets import (
        get_config_mcp_toolsets_status as get_config_mcp_toolsets_status,
    )
    from .toolsets import (
        initialize_config_mcp_toolsets as initialize_config_mcp_toolsets,
    )
    from .toolsets import (
        is_config_mcp_toolsets_initialized as is_config_mcp_toolsets_initialized,
    )
    from .toolsets import (
        shutdown_config_mcp_toolsets as shutdown_config_mcp_toolsets,
    )
    from .toolsets import (
        wait_for_config_mcp_toolsets as wait_for_config_mcp_toolsets,
    )
