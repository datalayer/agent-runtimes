# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Shared runtime lifecycle helpers.

Every stop is a pause: an invoker done with its runtime pauses it, as
``agent runtimes pause`` does, its conversations kept and resumable on the
same uid (:func:`pause_runtime`). Deleting an agent with its runtime is the
only end (:func:`stop_runtime_prefer_core`).
"""

from __future__ import annotations

import asyncio
import logging
import traceback
from typing import Any

import httpx

logger = logging.getLogger(__name__)


def _client_for(runtime_base_url: str, token: str) -> Any:
    """An ``AgentClient`` on the plane ``runtime_base_url``, as ``token``."""
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.client import AgentClient

    urls = DatalayerURLs.from_environment(
        runtimes_url=runtime_base_url,
        iam_url=runtime_base_url,
    )
    return AgentClient(urls=urls, api_key=token)


def _stop_runtime_with_core(
    runtime_id: str,
    runtime_base_url: str,
    token: str,
) -> bool:
    """Stop a cloud runtime via datalayer-core primitives."""
    return bool(_client_for(runtime_base_url, token).stop_runtime(runtime_id))


async def pause_runtime(
    runtime_id: str,
    runtime_base_url: str,
    token: str | None,
) -> None:
    """Pause a cloud runtime, as ``agent runtimes pause`` does.

    Its conversations are kept and it is resumed by the same uid. There is no
    fallback: a pause that cannot be asked for, or that the platform does not
    accept, raises.

    Parameters
    ----------
    runtime_id : str
        The runtime's uid.
    runtime_base_url : str
        The plane the Runtimes service is reached under.
    token : str | None
        The Datalayer token to ask with.

    Raises
    ------
    RuntimeError
        When there is no uid or no token, or the pause was not accepted.
    """
    from agent_runtimes.utils.agent_utils import pause_cloud_agent_runtime

    if not (runtime_id or "").strip():
        raise RuntimeError("Cannot pause the runtime: its uid is missing.")
    if not token:
        raise RuntimeError(
            f"Cannot pause the runtime {runtime_id}: no Datalayer token to ask with."
        )
    client = _client_for(runtime_base_url, token)
    await asyncio.to_thread(
        pause_cloud_agent_runtime, client, runtime_id.strip(), raise_on_error=True
    )
    logger.info("Paused runtime %s: its conversations are kept", runtime_id)


async def stop_runtime_prefer_core(
    runtime_id: str,
    runtime_base_url: str,
    token: str | None,
) -> bool:
    """Stop a runtime, preferring datalayer-core then the API fallback.

    Returns True when a stop request was issued successfully.
    """
    stopped_with_core = False
    if token:
        try:
            stopped_with_core = await asyncio.to_thread(
                _stop_runtime_with_core,
                runtime_id,
                runtime_base_url,
                token,
            )
            logger.info(
                "Platform runtime stop via datalayer-core for %s: %s",
                runtime_id,
                stopped_with_core,
            )
        except Exception:
            logger.warning(
                "datalayer-core runtime stop failed for %s: %s",
                runtime_id,
                traceback.format_exc(),
            )

    if stopped_with_core:
        return True

    runtime_url = (
        f"{runtime_base_url.rstrip('/')}/api/runtimes/v1/runtimes/{runtime_id}"
    )
    logger.info("Fallback runtime stop via platform API: DELETE %s", runtime_url)
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.delete(runtime_url, headers=headers, timeout=30)
            logger.info(
                "Fallback platform runtime stop for %s: %s %s",
                runtime_id,
                resp.status_code,
                resp.text[:200],
            )
            return 200 <= resp.status_code < 300
    except Exception:
        logger.warning(
            "Failed to stop runtime via fallback platform API for %s: %s",
            runtime_id,
            traceback.format_exc(),
        )
        return False
