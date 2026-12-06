# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Agent Runtimes Chat assistant package for code analysis and data science.

This package provides:
- CLI interface for AI-powered code assistance
- ACP (Agent Communication Protocol) client for remote agent connections
- Interactive chat mode with local and remote agents
- Terminal UX (TUX)
"""

__all__ = [
    "agent",
    "main",
    "CliTux",
    "run_tux",
    "ACPClient",
    "ACPClientError",
    "connect_acp",
    # SDK types
    "InitializeRequest",
    "InitializeResponse",
    "NewSessionRequest",
    "NewSessionResponse",
    "PromptRequest",
    "PromptResponse",
    "SessionNotification",
    "AgentCapabilities",
    "ClientCapabilities",
    "Implementation",
]

#: Re-exported from the ACP client (the transports, over a second to import),
#: loaded when asked for: `agent` draws its first line before any of it.
_ACP_CLIENT = frozenset({"ACPClient", "ACPClientError", "connect_acp"})
_ACP_SCHEMA = frozenset({"AgentCapabilities", "ClientCapabilities", "Implementation"})
_ACP_TYPES = frozenset(
    {
        "InitializeRequest",
        "InitializeResponse",
        "NewSessionRequest",
        "NewSessionResponse",
        "PromptRequest",
        "PromptResponse",
        "SessionNotification",
    }
)


def __getattr__(name: str) -> object:
    """Lazily import heavy modules to avoid side effects at package import time."""
    if name in {"agent", "main"}:
        from agent_runtimes.chat.cli import agent, main

        return {"agent": agent, "main": main}[name]
    if name in {"CliTux", "run_tux"}:
        from agent_runtimes.chat.tux import CliTux, run_tux

        return {"CliTux": CliTux, "run_tux": run_tux}[name]
    if name in _ACP_CLIENT:
        from agent_runtimes.transports import clients

        return getattr(clients, name)
    if name in _ACP_SCHEMA:
        import acp.schema

        return getattr(acp.schema, name)
    if name in _ACP_TYPES:
        import acp

        return getattr(acp, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
