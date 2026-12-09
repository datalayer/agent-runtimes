# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A hosted runtime's receipts, sent to the Datalayer MCP gateway, which keeps them.

A runtime writes each signed, chained receipt to its log (``receipts.jsonl``
under the Shield's home, :func:`agent_runtimes.guardrails.aarm.receipt_log`);
in a pod, that file ends with the runtime. On a managed (hosted) runtime the
receipts are also sent to the gateway, which keeps them:

- ``POST {gateway}/api/mcp/v1/aarm/receipts`` with ``{"log": <this log's id>,
  "receipts": [...]}``, 1 to 100 receipts in the order of their ``seq``,
  exactly as the Shield wrote them, with the runtime's own token (the
  credential IAM signs its receipts for);
- answered ``200 {"stored", "already", "refused": [{"id", "reason"}]}``; the
  route is idempotent by receipt id.

**Off the action's path.** A worker thread sends, in batches of up to 100;
an action never waits for the gateway. **Nothing is dropped**: the log is the
record while a receipt is unsent; a small cursor beside it
(``receipts.gateway.json``) holds the last ``seq`` the gateway answered for, so
what it has not answered is sent again from the log — after an outage, after
the process restarts, and at shutdown (:func:`flush_receipts`, a bounded
wait). **A refused receipt** is counted and logged with the gateway's
sentence, and not sent again. The cursor also holds what was sent, refused
and the last error, which ``agent conformance aarm status`` and
``components`` read (:func:`gateway_state`), so a person sees that receipts
reach the gateway.

A runtime IAM does not manage (a laptop, a test) sends nothing. A managed
runtime the gateway's address was not given (``DATALAYER_MCP_SERVER_URL``) is
refused at its agent's creation (:class:`ReceiptGatewayUnconfigured`): the
hosted default of a terminal is not a pod's to assume.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

__all__ = [
    "BATCH",
    "CURSOR_NAME",
    "GATEWAY_URL_VARIABLE",
    "RECEIPTS_PATH",
    "ReceiptGatewayUnconfigured",
    "ReceiptSender",
    "cursor_path",
    "flush_receipts",
    "forget_sender",
    "gateway_state",
    "managed_gateway",
    "receipt_sender",
    "send_receipts",
    "wake_sender",
]

#: The gateway's route that keeps a runtime's receipts.
RECEIPTS_PATH = "/api/mcp/v1/aarm/receipts"
#: The variable a runtime is given the gateway's address in (its MCP endpoint).
GATEWAY_URL_VARIABLE = "DATALAYER_MCP_SERVER_URL"
#: The most receipts one request carries.
BATCH = 100
#: The cursor's name, beside the log.
CURSOR_NAME = "receipts.gateway.json"
#: How long the worker waits for a new receipt before reading the log again
#: (another process of the pod — a harness's proxy — appends to the same log).
POLL_SECONDS = 30.0
#: The longest pause after a failed request.
RETRY_MOST_SECONDS = 60.0
#: How long a runtime that stops waits for its receipts to reach the gateway.
SHUTDOWN_SECONDS = 10.0
#: How many refusals the cursor keeps, the latest last.
REFUSALS_KEPT = 20


class ReceiptGatewayUnconfigured(RuntimeError):
    """A managed runtime that was not given the gateway's address: its receipts would reach nobody."""


def cursor_path(log_path: Path) -> Path:
    """Where the cursor of a log is: beside it."""
    return log_path.with_name(CURSOR_NAME)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _base_of(endpoint: str) -> str:
    """The gateway's base from its MCP endpoint (``…/mcp``), as the CLI's calls derive it."""
    return endpoint.split("?", 1)[0].rstrip("/").removesuffix("/mcp")


def _fresh_state(gateway: str) -> Dict[str, Any]:
    return {
        "gateway": gateway,
        "log": None,
        "first": None,
        "acknowledged": 0,
        "offset": 0,
        "sent": 0,
        "stored": 0,
        "already": 0,
        "refused": 0,
        "refusals": [],
        "last_error": None,
        "last_sent_at": None,
        "updated": None,
    }


def _read_state(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _first_line(log_path: Path) -> Optional[Dict[str, Any]]:
    with log_path.open("rb") as handle:
        for raw in handle:
            if raw.strip():
                if not raw.endswith(b"\n"):
                    return None
                return json.loads(raw)
    return None


def log_id_of(first: Dict[str, Any]) -> str:
    """A log's id for the gateway: opaque, and stable for the log — from its first receipt's hash."""
    return "log-" + hashlib.sha256(str(first["hash"]).encode("ascii")).hexdigest()[:32]


class ReceiptSender:
    """Send one log's receipts to the gateway, from a cursor kept beside it (see the module).

    Parameters
    ----------
    log_path : Path
        The log, as the Shield writes it.
    gateway : str
        The gateway's base URL (no ``/mcp``).
    credential : callable
        The runtime's token, read at each request.
    transport : httpx transport, optional
        A test's, in the network's place.
    """

    def __init__(
        self,
        log_path: Path,
        gateway: str,
        credential: Callable[[], str],
        *,
        transport: Any = None,
        timeout: float = 10.0,
    ) -> None:
        gateway = gateway.strip().rstrip("/")
        if not gateway.startswith(("https://", "http://")):
            raise ReceiptGatewayUnconfigured(
                f"The receipts cannot be sent: the gateway's address is http(s), not {gateway!r}."
            )
        self.log_path = log_path
        self.cursor = cursor_path(log_path)
        self.gateway = gateway
        self.url = gateway + RECEIPTS_PATH
        self.credential = credential
        self.transport = transport
        self.timeout = timeout
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._worker: Optional[threading.Thread] = None
        self._pause = 0.0
        state = _read_state(self.cursor)
        self.state: Dict[str, Any] = state or _fresh_state(gateway)
        self.state["gateway"] = gateway

    # -- the cursor ----------------------------------------------------------------------

    def _save(self) -> None:
        self.state["updated"] = _now()
        self.cursor.parent.mkdir(parents=True, exist_ok=True)
        written = self.cursor.with_name(self.cursor.name + ".tmp")
        written.write_text(json.dumps(self.state, indent=2) + "\n", encoding="utf-8")
        os.replace(written, self.cursor)

    def _same_log(self) -> bool:
        """Whether the log is still the one the cursor counts; a log started again starts it again."""
        if not self.log_path.is_file():
            return self.state["first"] is None
        first = _first_line(self.log_path)
        if first is None:
            return self.state["first"] is None
        if self.state["first"] is None:
            self.state["first"] = str(first["hash"])
            self.state["log"] = log_id_of(first)
            return True
        return self.state["first"] == str(first["hash"]) and (
            self.log_path.stat().st_size >= int(self.state["offset"])
        )

    def pending(self, most: int = BATCH) -> Tuple[List[Dict[str, Any]], int]:
        """The next receipts the gateway has not answered for, in order, and the offset after them."""
        if not self._same_log():
            logger.warning(
                "The receipt log %s was started again: its receipts are sent from its first",
                self.log_path,
            )
            gateway = self.state["gateway"]
            self.state = _fresh_state(gateway)
            self._same_log()
        if not self.log_path.is_file():
            return [], int(self.state["offset"])
        rows: List[Dict[str, Any]] = []
        offset = int(self.state["offset"])
        acknowledged = int(self.state["acknowledged"])
        with self.log_path.open("rb") as handle:
            handle.seek(offset)
            for raw in handle:
                if not raw.endswith(b"\n"):
                    # A line still being written: read at the next pass.
                    break
                end = offset + len(raw)
                if raw.strip():
                    row = json.loads(raw)
                    if int(row.get("seq", 0)) > acknowledged:
                        if len(rows) == most:
                            break
                        rows.append(row)
                offset = end
        return rows, offset

    # -- one request ---------------------------------------------------------------------

    def send_once(self) -> int:
        """Send the next batch; how many receipts the gateway answered for (0: nothing waits).

        Raises
        ------
        RuntimeError
            The gateway could not be reached or did not answer 200 for the
            batch, in a sentence; the cursor did not move.
        """
        import httpx

        with self._lock:
            rows, offset = self.pending()
            if not rows:
                return 0
            token = self.credential()
            if not token:
                raise RuntimeError(
                    "The runtime holds no credential to send its receipts with."
                )
            try:
                with httpx.Client(
                    transport=self.transport, timeout=self.timeout
                ) as client:
                    answer = client.post(
                        self.url,
                        json={"log": self.state["log"], "receipts": rows},
                        headers={"Authorization": f"Bearer {token}"},
                    )
            except httpx.HTTPError as error:
                raise RuntimeError(
                    f"The gateway could not be reached at {self.url} ({error})."
                ) from None
            if answer.status_code != 200:
                detail = ""
                try:
                    found = answer.json()
                    detail = (
                        str(found.get("detail") or "")
                        if isinstance(found, dict)
                        else ""
                    )
                except ValueError:
                    pass
                raise RuntimeError(
                    f"The gateway answered {answer.status_code}"
                    + (f": {detail}" if detail else ".")
                )
            said = answer.json()
            stored = int(said.get("stored") or 0)
            already = int(said.get("already") or 0)
            refused = [
                item for item in said.get("refused") or [] if isinstance(item, dict)
            ]
            if stored + already + len(refused) != len(rows):
                raise RuntimeError(
                    f"The gateway answered for {stored + already + len(refused)} of the "
                    f"{len(rows)} receipts sent: they are sent again."
                )
            seq_of = {str(row.get("id")): row.get("seq") for row in rows}
            for item in refused:
                reason = str(item.get("reason") or "no reason said")
                logger.error(
                    "The gateway refused the receipt %s (seq %s): %s",
                    item.get("id"),
                    seq_of.get(str(item.get("id"))),
                    reason,
                )
                self.state["refusals"].append(
                    {
                        "id": str(item.get("id")),
                        "seq": seq_of.get(str(item.get("id"))),
                        "reason": reason,
                    }
                )
            self.state["refusals"] = self.state["refusals"][-REFUSALS_KEPT:]
            self.state["acknowledged"] = int(rows[-1]["seq"])
            self.state["offset"] = offset
            self.state["sent"] += len(rows)
            self.state["stored"] += stored
            self.state["already"] += already
            self.state["refused"] += len(refused)
            self.state["last_error"] = None
            self.state["last_sent_at"] = _now()
            self._save()
            return len(rows)

    def _failed(self, error: BaseException) -> None:
        with self._lock:
            sentence = str(error)[:300]
            if sentence != self.state.get("last_error"):
                logger.warning("Receipts not sent to the gateway yet: %s", sentence)
            self.state["last_error"] = sentence
            self._save()

    def drain(self) -> None:
        """Send until nothing waits; a failure is kept in the cursor and paused on."""
        while not self._stop.is_set():
            try:
                if self.send_once() == 0:
                    self._pause = 0.0
                    return
            except Exception as error:  # noqa: BLE001 - kept, said, sent again
                self._failed(error)
                self._pause = min(max(self._pause * 2, 1.0), RETRY_MOST_SECONDS)
                return

    # -- the worker ----------------------------------------------------------------------

    def wake(self) -> None:
        """A receipt was written: the worker sends it (never in the caller's thread)."""
        self._wake.set()

    def start(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._stop.clear()
        self._worker = threading.Thread(
            target=self._run, name="aarm-receipts-gateway", daemon=True
        )
        self._worker.start()
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(self._pause or POLL_SECONDS)
            self._wake.clear()
            if self._stop.is_set():
                return
            self.drain()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def flush(self, seconds: float = SHUTDOWN_SECONDS) -> bool:
        """Send what waits, for at most ``seconds``; whether nothing waits after.

        What is still unsent is in the log, and the next process of this
        log sends it.
        """
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.timeout = max(0.5, min(self.timeout, deadline - time.monotonic()))
            try:
                if self.send_once() == 0:
                    return True
            except Exception as error:  # noqa: BLE001 - kept, said; the log keeps them
                self._failed(error)
                time.sleep(max(0.0, min(1.0, deadline - time.monotonic())))
        return not self.pending(1)[0]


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
    return _base_of(endpoint)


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
        held = ReceiptSender(log_path, gateway, credential, transport=transport)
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
    """As the runtime stops: send what waits, a bounded wait; ``None`` when nothing sends here."""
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


def gateway_state(log_path: Path) -> Optional[Dict[str, Any]]:
    """What reached the gateway from a log: ``None`` when nothing of this machine sends.

    Read from the cursor, which the sending process writes: sent, already
    there, refused (the latest refusals with their sentence), waiting (in
    the log past the cursor) and the last error.
    """
    state = _read_state(cursor_path(log_path))
    if state is None:
        return None
    waiting = 0
    if log_path.is_file():
        acknowledged = int(state.get("acknowledged") or 0)
        first = _first_line(log_path)
        same = first is not None and state.get("first") == str(first.get("hash"))
        from agent_shield.aarm import ReceiptLog

        waiting = sum(
            1
            for row in ReceiptLog(log_path).rows()
            if not same or int(row.get("seq", 0)) > acknowledged
        )
    return {
        "kind": "gateway",
        "destination": str(state.get("gateway") or "") + RECEIPTS_PATH,
        "log": state.get("log"),
        "sent": int(state.get("sent") or 0),
        "stored": int(state.get("stored") or 0),
        "already": int(state.get("already") or 0),
        "refused": int(state.get("refused") or 0),
        "refusals": list(state.get("refusals") or []),
        "waiting": waiting,
        "acknowledged": int(state.get("acknowledged") or 0),
        "last_error": state.get("last_error"),
        "last_sent_at": state.get("last_sent_at"),
    }
