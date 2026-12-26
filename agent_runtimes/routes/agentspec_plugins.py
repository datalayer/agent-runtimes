# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Which of an agent's plugins a runtime holds.

An agent is two Reactor plugins of one name, ``agent-app-<id>``: the
page's, which declares the runtime's as required (``requiredBackendPlugins``),
and the runtime's, registered when the runtime is configured with it. The page
follows the runtime's with Reactor's ``useBackendPluginStream``, which reads
``<base>/plugins/state`` and ``<base>/events/stream``; here the base is
``/api/v1/agents/<id>``:

- ``GET /api/v1/agents/<id>/plugins/state``: Reactor's snapshot — a revision,
  and the agent's own plugin when the runtime holds it;
- ``GET /api/v1/agents/<id>/events/stream``: the same snapshot as server-sent
  events, one whenever the revision moves;
- ``GET /api/v1/agents/<id>/plugins/frontend-extensions``: its page side when
  its package is installed here, as Reactor's route of that name
  answers — none, or the extension ``agent-app-<id>``;
- ``GET /api/v1/agents/<id>/reactor-extensions/agent-app-<id>/<path>``: a file
  of it, as Reactor's route of that name serves one.

Answered to anybody, as Reactor's are — a browser's ``EventSource`` sends no
token — and about one agent only, named by whoever asks: a runtime that
several agents share says nothing here of the others.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Dict, List

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from reactor import EXTENSION_CONTENT_TYPES

from agent_runtimes.agents.packaging import (
    app_extension_file,
    app_frontend_extensions,
)
from agent_runtimes.agents.plugins import app_plugins_state, revision_of

router = APIRouter(prefix="/agents", tags=["specs"])

#: The quickest and the slowest a stream looks at the revision, in seconds.
MIN_POLL_SECONDS = 0.1
MAX_POLL_SECONDS = 30.0


@router.get("/{app_id}/plugins/state")
async def plugins_state(app_id: str) -> Dict[str, Any]:
    """Which of the agent's plugins this runtime holds, and the revision."""
    return app_plugins_state(app_id)


@router.get("/{app_id}/plugins/frontend-extensions")
async def frontend_extensions(app_id: str) -> List[Dict[str, Any]]:
    """The agent's page side installed here, looked up now.

    Reactor's answer for one extension, the agent's: its entry is
    relative to ``/api/v1/agents/<id>``, where the page reads it from.
    """
    return app_frontend_extensions(app_id)


@router.get("/{app_id}/reactor-extensions/{extension}/{asset_path:path}")
async def extension_file(app_id: str, extension: str, asset_path: str) -> FileResponse:
    """A file of the agent's installed page side.

    Served as Reactor serves an extension's: from its directory alone, and
    only of the types a browser is handed from there; anything else is not
    found, as a file that is not there.
    """
    resolved = app_extension_file(app_id, extension, asset_path)
    media_type = (
        EXTENSION_CONTENT_TYPES.get(resolved.suffix.lower()) if resolved else None
    )
    if resolved is None or media_type is None:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(resolved, media_type=media_type)


@router.get("/{app_id}/events/stream")
async def plugins_stream(
    app_id: str,
    request: Request,
    poll_seconds: float = Query(0.5, ge=MIN_POLL_SECONDS, le=MAX_POLL_SECONDS),
    max_seconds: float = Query(0.0, ge=0.0),
) -> StreamingResponse:
    """The snapshot, sent first and again whenever the revision moves.

    ``max_seconds`` closes the stream after that long (``EventSource``
    reconnects by itself); zero keeps it until the browser goes.
    ``poll_seconds`` is held between `MIN_POLL_SECONDS` and
    `MAX_POLL_SECONDS` (422 outside): the route answers anybody, and a
    stream that polls without pause would spin the runtime's event loop.
    """

    async def events() -> AsyncIterator[str]:
        last = None
        quiet = 0.0
        elapsed = 0.0
        while not await request.is_disconnected():
            if max_seconds and elapsed >= max_seconds:
                break
            current = revision_of()
            if current != last:
                last = current
                quiet = 0.0
                yield f"data: {json.dumps(app_plugins_state(app_id))}\n\n"
            elif quiet >= 15.0:
                # A comment, so that a proxy does not close a quiet stream.
                quiet = 0.0
                yield ": keep-alive\n\n"
            await asyncio.sleep(poll_seconds)
            quiet += poll_seconds
            elapsed += poll_seconds

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"cache-control": "no-cache", "x-accel-buffering": "no"},
    )
