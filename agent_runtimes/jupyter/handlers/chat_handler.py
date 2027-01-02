# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Tornado handlers for chat API compatible with Vercel AI SDK."""

import json
import logging
from typing import TYPE_CHECKING, Any

from jupyter_server.base.handlers import APIHandler
from pydantic_ai import UsageLimits
from pydantic_ai.capabilities import NativeTool
from pydantic_ai.native_tools import NATIVE_TOOL_TYPES
from starlette.requests import Request
from tornado.web import authenticated

if TYPE_CHECKING:
    from agent_runtimes.transports.vercel_displays import (
        DisplayVercelAIAdapter as VercelAIAdapter,
    )
else:
    try:
        from agent_runtimes.transports.vercel_displays import (
            DisplayVercelAIAdapter as VercelAIAdapter,
        )
    except (ImportError, ModuleNotFoundError):
        VercelAIAdapter = None  # type: ignore[assignment,misc]

from agent_runtimes.mcp import create_mcp_server

logger = logging.getLogger(__name__)


class TornadoRequestAdapter(Request):
    """Adapter to make Tornado request compatible with Starlette Request interface."""

    def __init__(self, handler: APIHandler) -> None:
        """
        Initialize the adapter with a Tornado handler.

        Args:
            handler: The Tornado RequestHandler instance
        """
        self.handler = handler
        self._body_cache = None

        # Create a minimal scope for Starlette Request
        scope = {
            "type": "http",
            "method": handler.request.method,
            "path": handler.request.path,
            "query_string": handler.request.query.encode("utf-8"),
            "headers": [
                (k.lower().encode(), v.encode())
                for k, v in handler.request.headers.items()
            ],
            "server": (
                handler.request.host.split(":")[0],
                int(handler.request.host.split(":")[1])
                if ":" in handler.request.host
                else 80,
            ),
        }

        # Initialize the parent Starlette Request
        # We need to provide a receive callable
        async def receive() -> dict[str, Any]:
            return {
                "type": "http.request",
                "body": handler.request.body,
                "more_body": False,
            }

        super().__init__(scope, receive)

    async def body(self) -> bytes:
        """Get request body as bytes."""
        if self._body_cache is None:
            self._body_cache = self.handler.request.body
        return self._body_cache if self._body_cache is not None else b""


class VercelAIChatHandler(APIHandler):
    """
    Handler for /api/chat endpoint.

    This handler implements the Vercel AI protocol for streaming chat responses.
    It receives chat messages and streams back AI responses with support for:
    - Text responses
    - Tool calls
    - Reasoning steps
    - Source citations
    """

    @authenticated
    async def post(self) -> None:
        """Handle chat POST request with streaming: for a signed-in user of this
        Jupyter server only (403 otherwise), as every route of the extension.
        """
        try:
            # Check if VercelAIAdapter is available
            if VercelAIAdapter is None:
                self.set_status(503)
                self.finish(
                    json.dumps(
                        {
                            "error": "VercelAIAdapter not available",
                            "message": "The Vercel AI adapter is not available. This may be due to an incompatible pydantic-ai version.",
                        }
                    )
                )
                return

            # Get agent from agent settings
            agent = self.settings.get("chat_agent")
            if not agent:
                self.set_status(503)
                self.finish(
                    json.dumps(
                        {
                            "error": "Chat agent not available",
                            "message": "The chat service is currently unavailable. Please check that required API keys (e.g., ANTHROPIC_API_KEY, OPENAI_API_KEY) are configured.",
                        }
                    )
                )
                return

            # Lazily create the MCP server connection for this request
            base_url = self.settings.get("chat_base_url")
            token = self.settings.get("chat_token")
            mcp_server = create_mcp_server(base_url, token)

            async with mcp_server:
                # Create request adapter (Starlette-compatible)
                tornado_request = TornadoRequestAdapter(self)

                # Parse request body to extract model and builtinTools if specified
                model = None
                builtin_tools: list[str] = []
                try:
                    body = await tornado_request.json()
                    if isinstance(body, dict):
                        model = body.get("model")
                        # Extract builtinTools from request - these are the MCP tools
                        # the frontend wants to enable for this request
                        request_builtin_tools = body.get("builtinTools")
                        if request_builtin_tools and isinstance(
                            request_builtin_tools, list
                        ):
                            builtin_tools = request_builtin_tools
                            self.log.info(
                                f"Using builtinTools from request: {builtin_tools}"
                            )
                except Exception:
                    pass

                # Create usage limits for the agent. The output-token ceiling
                # is derived from the selected model spec's ``tokens_limit`` so
                # it matches the model's real capability instead of a fixed cap.
                from ...capabilities import apply_model_output_tokens_limit

                usage_limits = UsageLimits(
                    tool_calls_limit=5,
                    total_tokens_limit=100000,
                )
                usage_limits = apply_model_output_tokens_limit(usage_limits, model)

                # The native tools the request names, as every transport
                # narrows them (`agents.ceiling`): this chat's agent has no
                # spec, so the Shield's documents decide; one they deny is
                # refused in a sentence.
                from ...agents.ceiling import RequestRefused, narrow_request

                try:
                    narrowed = narrow_request(None, builtin_tools=builtin_tools)
                except RequestRefused as refused:
                    self.set_status(refused.status)
                    self.finish(json.dumps({"detail": refused.sentence}))
                    return
                native_capabilities = [
                    NativeTool(NATIVE_TOOL_TYPES[kind]()) for kind in narrowed.native
                ]

                # Use VercelAITransport.dispatch_request (new API)
                response = await VercelAIAdapter.dispatch_request(
                    tornado_request,
                    agent=agent,
                    model=model,
                    usage_limits=usage_limits,
                    toolsets=[mcp_server],
                    capabilities=native_capabilities,
                )

                # Set headers from FastAPI response
                for key, value in response.headers.items():
                    self.set_header(key, value)

                # Stream the response body
                if hasattr(response, "body_iterator"):
                    try:
                        async for chunk in response.body_iterator:
                            if isinstance(chunk, bytes):
                                self.write(chunk)
                            else:
                                self.write(
                                    chunk.encode("utf-8")
                                    if isinstance(chunk, str)
                                    else chunk
                                )
                            await self.flush()
                    except Exception as stream_error:
                        self.log.debug(
                            f"Stream iteration completed with: {stream_error}"
                        )
                else:
                    body = response.body
                    if isinstance(body, bytes):
                        self.write(body)
                    else:
                        self.write(
                            body.encode("utf-8") if isinstance(body, str) else body
                        )

                # Finish the response while MCP context is active
                self.finish()

        except Exception as e:
            self.log.error(f"Error in chat handler: {e}", exc_info=True)
            if not self._finished:
                self.set_status(500)
                self.finish(json.dumps({"error": str(e)}))
