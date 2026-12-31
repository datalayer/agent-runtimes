# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
FastAPI routes for MCP Apps: what an app asks of its server, relayed.

An MCP App is a page of an MCP server, drawn by the chat in a sandboxed frame
(``agent_runtimes.mcp.apps``). The frame reaches nothing: its ``tools/call``
and ``resources/read`` come to the chat, and the chat posts them here with the
agent and the server of the tool call that drew the app. The runtime makes
them on that server, the agent's own, and on no other; a tool call is decided
as any tool call of the agent.

These are the routes of a runtime's own agents, addressed by their name and
answered to the runtime's owner (`agents.own_routes.route_class`). An app
drawn in a session of an agent is relayed by the session API's twins
(``/agents/{agent_uid}/sessions/{session_uid}/mcp-apps/…``,
``routes.agentspecs``), which decide the call in the session.
"""

import logging
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from agent_runtimes.mcp.apps import (
    AppRefused,
    app_resource_read,
    app_tool_call,
    apps_of_agent,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mcp/apps", tags=["mcp-apps"])


class AppToolCall(BaseModel):
    """A tool call an app makes (MCP ``tools/call`` params)."""

    name: str = Field(..., description="The tool, as its server names it")
    arguments: dict[str, Any] = Field(
        default_factory=dict, description="What the app sends it"
    )


class AppResourceRead(BaseModel):
    """A resource read for an app (MCP ``resources/read`` params)."""

    uri: str = Field(..., description="The resource: an app's page, or one it asks")


def _bearer(authorization: str | None) -> str:
    """The token of an ``Authorization: Bearer …`` header; ``""`` for none."""
    scheme, _, credentials = (authorization or "").partition(" ")
    return credentials.strip() if scheme.lower() == "bearer" else ""


async def relayed(asked: Any) -> dict[str, Any]:
    """
    What an app asked, answered: its refusal as an HTTP one, a server's
    failure as 502 in a sentence.

    Parameters
    ----------
    asked : Awaitable
        `mcp.apps.app_tool_call` or `mcp.apps.app_resource_read`, to await.

    Returns
    -------
    dict[str, Any]
        The MCP result in wire form.
    """
    try:
        return await asked  # type: ignore[no-any-return]
    except AppRefused as refused:
        raise HTTPException(status_code=refused.status, detail=refused.reason) from None
    except HTTPException:
        raise
    except Exception as failed:  # noqa: BLE001 - the server's failure, said to the app
        logger.warning("An MCP App's request failed: %s", failed)
        raise HTTPException(
            status_code=502, detail=f"The MCP server did not answer it: {failed}"
        ) from None


@router.get("/{agent_id}")
async def list_apps(
    agent_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """The apps the agent's MCP servers ship: each tool that has a page, by server."""
    from agent_runtimes.context.identities import set_request_user_jwt

    bearer = _bearer(authorization)
    set_request_user_jwt(bearer or None)
    return await relayed(_listed(agent_id, bearer))


async def _listed(agent_id: str, bearer: str) -> dict[str, Any]:
    return {"apps": await apps_of_agent(agent_id, bearer=bearer)}


@router.post("/{agent_id}/{server_id}/tools/call")
async def call_app_tool(
    agent_id: str,
    server_id: str,
    body: AppToolCall,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Relay an app's tool call to the server it came from, decided as the agent's."""
    from agent_runtimes.context.identities import set_request_user_jwt

    bearer = _bearer(authorization)
    set_request_user_jwt(bearer or None)
    return await relayed(
        app_tool_call(agent_id, server_id, body.name, body.arguments, bearer=bearer)
    )


@router.post("/{agent_id}/{server_id}/resources/read")
async def read_app_resource(
    agent_id: str,
    server_id: str,
    body: AppResourceRead,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Read an app's page, or a resource it asks for, from the server it came from."""
    from agent_runtimes.context.identities import set_request_user_jwt

    bearer = _bearer(authorization)
    set_request_user_jwt(bearer or None)
    return await relayed(
        app_resource_read(agent_id, server_id, body.uri, bearer=bearer)
    )
