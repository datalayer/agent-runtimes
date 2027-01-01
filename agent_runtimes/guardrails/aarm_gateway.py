# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A hosted runtime's receipts, sent to the Datalayer MCP gateway, which keeps them.

A runtime writes each signed, chained receipt to its log (``receipts.jsonl``
under the Shield's home, :func:`agent_runtimes.guardrails.aarm.receipt_log`);
in a pod, that file ends with the runtime. On a managed (hosted) runtime the
receipts are also sent to the gateway, which keeps them, by
:class:`agent_shield.saas.receipts.ReceiptSender`: a worker thread, off the
action's path, which drops nothing (the log and a cursor beside it are the
record of what is unsent). Here is what is the runtime's: whether it is
managed, where its gateway is, and the process's one sender, stopped with a
bounded wait as the runtime stops (:func:`flush_receipts`).

A runtime IAM does not manage (a laptop, a test) sends nothing. A managed
runtime the gateway's address was not given (``DATALAYER_MCP_SERVER_URL``) is
refused at its agent's creation (``ReceiptGatewayUnconfigured``): the
hosted default of a terminal is not a pod's to assume.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from agent_shield.saas.receipts import (
    SHUTDOWN_SECONDS,
    ReceiptGatewayUnconfigured,
    ReceiptSender,
    gateway_base,
)

logger = logging.getLogger(__name__)

__all__ = [
    "GATEWAY_URL_VARIABLE",
    "flush_receipts",
    "forget_sender",
    "managed_gateway",
    "post_through",
    "receipt_sender",
    "send_receipts",
    "wake_sender",
]

#: The variable a runtime is given the gateway's address in (its MCP endpoint).
GATEWAY_URL_VARIABLE = "DATALAYER_MCP_SERVER_URL"


def post_through(transport: Any) -> Any:
    """One request through an httpx transport, in the network's place (a test's)."""

    def post(
        url: str, body: bytes, headers: Mapping[str, str], timeout: float
    ) -> Tuple[int, bytes]:
        import httpx

        try:
            with httpx.Client(transport=transport, timeout=timeout) as client:
                answer = client.post(url, content=body, headers=dict(headers))
        except httpx.HTTPError as error:
            raise RuntimeError(
                f"The gateway could not be reached at {url} ({error})."
            ) from None
        return answer.status_code, answer.content

    return post


_SENDER: Dict[str, Any] = {}


def _managed() -> bool:
    # The one test of "managed" the receipts' signer reads too.
    from agent_runtimes.guardrails import aarm

    return aarm.runtime_is_managed()


def managed_gateway() -> Optional[str]:
    """The gateway's base a managed runtime sends its receipts to; ``None`` on one IAM does not manage.

    Raises
    ------
    ReceiptGatewayUnconfigured
        A managed runtime that was not given the gateway's address.
    """
    if not _managed():
        return None
    endpoint = (os.environ.get(GATEWAY_URL_VARIABLE) or "").strip()
    if not endpoint:
        raise ReceiptGatewayUnconfigured(
            "This runtime is managed and was not given the Datalayer MCP gateway's address "
            f"({GATEWAY_URL_VARIABLE}): its receipts would reach nobody, so no agent is made."
        )
    return gateway_base(endpoint)


def receipt_sender() -> Optional[ReceiptSender]:
    """The process's sender, or ``None`` before an agent was made on a managed runtime."""
    return _SENDER.get("sender")


def send_receipts(
    credential: Callable[[], str], *, transport: Any = None
) -> Optional[ReceiptSender]:
    """At an agent's making: on a managed runtime, send this process's receipts to the gateway.

    The credential is the agent's runtime token, read at each request (the
    latest agent made gives it). A runtime IAM does not manage sends nothing
    (``None``).

    Raises
    ------
    ReceiptGatewayUnconfigured
        A managed runtime that was not given the gateway's address.
    """
    gateway = managed_gateway()
    if gateway is None:
        return None
    from agent_shield.aarm import default_receipts_path

    log_path = default_receipts_path()
    held: Optional[ReceiptSender] = _SENDER.get("sender")
    if held is None or held.log_path != log_path or held.gateway != gateway.rstrip("/"):
        if held is not None:
            held.stop()
        held = (
            ReceiptSender(log_path, gateway, credential)
            if transport is None
            else ReceiptSender(
                log_path, gateway, credential, post=post_through(transport)
            )
        )
        _SENDER["sender"] = held
    held.credential = credential
    held.start()
    return held


def wake_sender() -> None:
    """A receipt was written in this process: the sender, when there is one, sends it."""
    held: Optional[ReceiptSender] = _SENDER.get("sender")
    if held is not None:
        held.wake()


def flush_receipts(seconds: float = SHUTDOWN_SECONDS) -> Optional[bool]:
    """Send what waits as the runtime stops, a bounded wait; ``None`` when nothing sends here."""
    held: Optional[ReceiptSender] = _SENDER.get("sender")
    if held is None:
        return None
    held.stop()
    done = held.flush(seconds)
    if not done:
        logger.warning(
            "Receipts still unsent to the gateway as the runtime stops: they stay in %s "
            "and are sent by the next process of this log",
            held.log_path,
        )
    return done


def forget_sender() -> None:
    """Stop and forget the process's sender (a test's)."""
    held: Optional[ReceiptSender] = _SENDER.pop("sender", None)
    if held is not None:
        held.stop()
