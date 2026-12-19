# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A runtime in a platform pod serves nothing until it holds the pod's secret.

In a runtime pod the companion gives this process the pod's secret over HTTP
once the process answers (``PUT /api/v1/agents/pod-secret``,
`principal.give_pod_secret`): from then on the pod is told from the sandbox and
from a harness, which share its loopback, by that secret
(`callers.is_the_pod`). A process that holds none trusts every call of the
loopback. A process restarted in place in its container starts with none, and
holds no agent, no proof and no principal either.

So a process that starts in a platform runtime pod (``DATALAYER_RUNTIME_ID`` is
set as it starts, :func:`in_a_platform_pod`) answers, until it holds the
secret, its health routes and the route the secret is given at, and nothing
else: every other request answers 503 in a sentence, over HTTP and on a
websocket's handshake (:class:`PodSecretAwaited`), and the agent's address
servers answer 503 too. When no secret is given within
:data:`PATIENCE_SECONDS` of it answering, it says so in one line of its log and
stops (:func:`stop_unless_given`), and ``agent-runtimes serve`` exits non-zero:
nothing answers until the runtime is launched again.

Anywhere else (a laptop, tests, a runtime given its identity in its environment
rather than by a companion) the process serves as before.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

__all__ = [
    "GIVEN_AT",
    "NOT_GIVEN",
    "PATIENCE_SECONDS",
    "PodSecretAwaited",
    "answered_while_awaited",
    "await_from_start",
    "in_a_platform_pod",
    "refused_for_want_of_a_secret",
    "secret_awaited",
    "stop_awaiting",
    "stop_unless_given",
]

#: The variable a platform runtime pod names its runtime by, set as it starts.
RUNTIME_ID_VARIABLE = "DATALAYER_RUNTIME_ID"

#: Where the companion gives the pod's secret (`routes.agentspecs.pod_secret`).
GIVEN_AT = "/api/v1/agents/pod-secret"

#: How long a process that answers waits for the pod's secret, in seconds. The
#: companion asks its health route every few seconds and gives it at once.
PATIENCE_SECONDS = 300.0

#: What every other request is answered while the secret is awaited.
NOT_GIVEN = (
    "This runtime has not been given its pod's secret: it answers nothing "
    "until its companion gives it, or until it is launched again."
)

_STATE: dict[str, bool] = {"awaited": False, "refused": False}


def in_a_platform_pod() -> bool:
    """Whether this process runs in a platform runtime pod, as it says now."""
    return bool((os.environ.get(RUNTIME_ID_VARIABLE) or "").strip())


def await_from_start() -> bool:
    """Await the pod's secret as the process starts, when it runs in a platform
    runtime pod and holds none. Whether it is now awaited.
    """
    from agent_runtimes.agents.principal import holds_a_pod_secret

    _STATE["refused"] = False
    _STATE["awaited"] = in_a_platform_pod() and not holds_a_pod_secret()
    return _STATE["awaited"]


def stop_awaiting() -> None:
    """Await it no more: the process stops, or a test is over."""
    _STATE["awaited"] = False


def secret_awaited() -> bool:
    """Whether this process still awaits the pod's secret (answering only
    :func:`answered_while_awaited`).
    """
    if not _STATE["awaited"]:
        return False
    from agent_runtimes.agents.principal import holds_a_pod_secret

    if holds_a_pod_secret():
        _STATE["awaited"] = False
        return False
    return True


def refused_for_want_of_a_secret() -> bool:
    """Whether the process stopped because no pod secret was given in time."""
    return _STATE["refused"]


def answered_while_awaited(method: str, path: str) -> bool:
    """What a process awaiting the pod's secret answers: health, and the giving of it."""
    path = path.rstrip("/") or "/"
    if path == GIVEN_AT:
        return method == "PUT"
    return method in ("GET", "HEAD") and (
        path == "/health" or path.startswith("/health/")
    )


class PodSecretAwaited:
    """ASGI: while the pod's secret is awaited, 503 on all but :func:`answered_while_awaited`."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if (
            scope["type"] not in ("http", "websocket")
            or not secret_awaited()
            or answered_while_awaited(scope.get("method") or "GET", scope["path"])
        ):
            await self.app(scope, receive, send)
            return
        from starlette.responses import JSONResponse

        refused = JSONResponse({"detail": NOT_GIVEN}, status_code=503)
        if scope["type"] == "websocket":
            from starlette.websockets import WebSocket

            await WebSocket(scope, receive, send).send_denial_response(refused)
            return
        await refused(scope, receive, send)


def _stop_this_process() -> None:
    """Stop the server as a termination would: its shutdown runs."""
    os.kill(os.getpid(), signal.SIGTERM)


async def stop_unless_given(
    patience: float = PATIENCE_SECONDS,
    poll: float = 1.0,
    stop: Callable[[], None] = _stop_this_process,
) -> bool:
    """Wait for the pod's secret while it is awaited; stop the process when it is
    not given within ``patience`` seconds.

    Returns
    -------
    bool
        True once it is given (or no longer awaited), False when the process
        was stopped.
    """
    deadline = time.monotonic() + patience
    while secret_awaited():
        if time.monotonic() >= deadline:
            _STATE["refused"] = True
            logger.error(
                "No pod secret was given within %.0f s of this runtime answering: "
                "it stops, and answers nothing until it is launched again.",
                patience,
            )
            stop()
            return False
        await asyncio.sleep(poll)
    return True
