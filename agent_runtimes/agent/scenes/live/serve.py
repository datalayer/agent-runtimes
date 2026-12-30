# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Serve a scene as a live stage: ``python -m agent_runtimes.agent.scenes.live.serve <scene> --port 8765 --spend-limit 100``.

The stage plays in this process (`StageRunner`) and its live routes are the
only ones served on the public port: ``/live/snapshot``, ``/live/events``,
``/live/memory/<id>`` and ``/health``. The actors' A2A endpoints and the
mock worlds stay on loopback.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from typing import Any, AsyncIterator

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from agent_runtimes.agent.scenes.live.plan import stage_plan_of
from agent_runtimes.agent.scenes.live.runner import StageRunner
from agent_runtimes.agent.scenes.live.spend import SpendMeter
from agent_runtimes.agent.scenes.live.stream import live_routes


def stage_app(runner: StageRunner) -> Starlette:
    """The public app of a stage: its live routes, read-only, and its health; the play runs in its lifespan."""

    async def health(request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "stage": runner.plan.scene_id,
                "episode": runner.stream.episode,
                "seq": runner.stream.seq,
            }
        )

    def read_memory(item_id: str) -> Any:
        return runner.memory.read(item_id) if runner.memory is not None else None

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        stop = asyncio.Event()
        playing = asyncio.create_task(runner.run(stop))
        try:
            yield
        finally:
            stop.set()
            await playing

    return Starlette(
        routes=[*live_routes(runner.stream, read_memory), Route("/health", health)],
        lifespan=lifespan,
    )


def scene_of(scene_id: str) -> Any:
    """The scene a stage plays, as agentspecs' catalogue reads it: its cast resolved, each member in its agent's colour."""
    from agentspecs.scenes import get_scene

    scene = get_scene(scene_id)
    if scene is None:
        raise SystemExit(f"No scene {scene_id} in the catalogue.")
    return scene


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Serve a scene as a live stage.")
    parser.add_argument("scene", help="The scene, by id")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument(
        "--spend-limit", type=float, required=True, help="Credits a day"
    )
    said = parser.parse_args()
    runner = StageRunner(
        stage_plan_of(scene_of(said.scene)),
        meter=SpendMeter(limit_per_day=said.spend_limit),
    )
    uvicorn.run(
        stage_app(runner),
        host="0.0.0.0",  # nosec B104 - the stage serves its pod's port
        port=said.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
