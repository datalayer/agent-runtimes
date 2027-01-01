# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A hosted runtime sends its receipts to the Datalayer MCP gateway, which keeps them.

Off the action's path (a worker, batches of up to 100, in the order of
their ``seq``), with the runtime's own token; the log stays the record while
a receipt is unsent, and a cursor beside it says what the gateway answered
for, so nothing is dropped — across an outage, a restart and a shutdown. A
refused receipt is counted with the gateway's sentence and not sent again.
A runtime IAM does not manage sends nothing; a managed one not given the
gateway's address makes no agent.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from agent_shield.aarm import LocalSigner, ReceiptLog, default_receipts_path
from agent_shield.saas.receipts import (
    RECEIPTS_PATH,
    ReceiptGatewayUnconfigured,
    ReceiptSender,
    cursor_path,
    gateway_state,
)
from typer.testing import CliRunner

from agent_runtimes.commands import aarm as aarm_command
from agent_runtimes.guardrails import aarm, aarm_gateway
from agent_runtimes.guardrails.aarm_gateway import (
    flush_receipts,
    post_through,
    send_receipts,
)

GATEWAY = "https://mcp.example"


class Gateway:
    """The gateway's route, as its contract says it: idempotent by receipt id."""

    def __init__(self, *, refuse: Dict[str, str] | None = None) -> None:
        self.kept: Dict[str, Dict[str, Any]] = {}
        self.requests: List[Dict[str, Any]] = []
        self.refuse = refuse or {}
        self.status = 200
        self.miscount = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(
            {
                "url": str(request.url),
                "authorization": request.headers.get("authorization"),
                **body,
            }
        )
        if self.status != 200:
            return httpx.Response(self.status, json={"detail": "the gateway is down"})
        stored = already = 0
        refused = []
        for receipt in body["receipts"]:
            if receipt["id"] in self.refuse:
                refused.append(
                    {"id": receipt["id"], "reason": self.refuse[receipt["id"]]}
                )
            elif receipt["id"] in self.kept:
                already += 1
            else:
                self.kept[receipt["id"]] = receipt
                stored += 1
        if self.miscount:
            stored -= 1
        return httpx.Response(
            200, json={"stored": stored, "already": already, "refused": refused}
        )


def write(count: int, log: ReceiptLog | None = None, start: int = 0) -> ReceiptLog:
    log = log or ReceiptLog(default_receipts_path())
    signer = LocalSigner()
    for number in range(start, start + count):
        log.append(
            {"id": f"receipt-{number:04d}", "decision": "allow", "reason": "a test"},
            signer,
        )
    return log


def sender(gateway: Gateway, token: str = "runtime-token") -> ReceiptSender:
    return ReceiptSender(
        default_receipts_path(),
        GATEWAY,
        lambda: token,
        post=post_through(httpx.MockTransport(gateway)),
    )


def drain(held: ReceiptSender) -> None:
    while held.send_once():
        pass


@pytest.fixture
def managed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aarm_gateway, "_managed", lambda: True)
    monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", f"{GATEWAY}/mcp")


class TestWhoSends:
    def test_a_local_agent_sends_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(aarm_gateway, "_managed", lambda: False)
        monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", f"{GATEWAY}/mcp")
        assert send_receipts(lambda: "t") is None
        write(3)
        assert not cursor_path(default_receipts_path()).exists()
        assert gateway_state(default_receipts_path()) is None

    def test_a_managed_runtime_without_the_gateway_s_address_makes_no_agent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(aarm_gateway, "_managed", lambda: True)
        monkeypatch.delenv("DATALAYER_MCP_SERVER_URL", raising=False)
        with pytest.raises(
            ReceiptGatewayUnconfigured, match="DATALAYER_MCP_SERVER_URL"
        ):
            send_receipts(lambda: "t")

    def test_a_managed_runtime_sends_to_the_gateway_of_its_address(
        self, managed: None
    ) -> None:
        held = send_receipts(lambda: "t")
        assert held is not None
        assert held.url == f"{GATEWAY}{RECEIPTS_PATH}"
        assert held.log_path == default_receipts_path()


class TestSending:
    def test_batches_of_a_hundred_in_order_with_the_runtime_s_token(self) -> None:
        gateway = Gateway()
        write(250)
        held = sender(gateway)
        drain(held)
        assert [len(item["receipts"]) for item in gateway.requests] == [100, 100, 50]
        seqs = [r["seq"] for item in gateway.requests for r in item["receipts"]]
        assert seqs == list(range(1, 251))
        assert {item["url"] for item in gateway.requests} == {GATEWAY + RECEIPTS_PATH}
        assert {item["authorization"] for item in gateway.requests} == {
            "Bearer runtime-token"
        }
        # One log, one opaque id, the same in every request.
        assert len({item["log"] for item in gateway.requests}) == 1
        # Each receipt exactly as the Shield wrote it.
        assert (
            gateway.kept["receipt-0000"]
            == ReceiptLog(default_receipts_path()).rows()[0]
        )
        state = gateway_state(default_receipts_path())
        assert state is not None
        assert (state["sent"], state["stored"], state["waiting"]) == (250, 250, 0)

    def test_nothing_is_dropped_by_an_outage_or_a_restart(self) -> None:
        gateway = Gateway()
        write(5)
        gateway.status = 503
        held = sender(gateway)
        with pytest.raises(RuntimeError, match="503"):
            held.send_once()
        held.drain()
        state = gateway_state(default_receipts_path())
        assert state is not None
        assert state["waiting"] == 5
        assert "503" in state["last_error"]
        # The process restarts: a new sender reads the cursor and the log.
        gateway.status = 200
        write(2, start=5)
        drain(sender(gateway))
        assert sorted(gateway.kept) == [f"receipt-{n:04d}" for n in range(7)]
        # Again: only what the gateway did not answer for is sent.
        sent_before = len(gateway.requests)
        write(1, start=7)
        drain(sender(gateway))
        assert [r["seq"] for r in gateway.requests[sent_before]["receipts"]] == [8]
        state = gateway_state(default_receipts_path())
        assert state is not None
        assert (state["waiting"], state["last_error"]) == (0, None)

    def test_a_refused_receipt_is_counted_with_its_sentence_and_not_sent_again(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        gateway = Gateway(
            refuse={"receipt-0001": "Its signature is not the agent's key."}
        )
        write(3)
        held = sender(gateway)
        drain(held)
        write(1, start=3)
        drain(held)
        sent = [r["id"] for item in gateway.requests for r in item["receipts"]]
        assert sent.count("receipt-0001") == 1
        state = gateway_state(default_receipts_path())
        assert state is not None
        assert (state["sent"], state["stored"], state["refused"]) == (4, 3, 1)
        assert state["refusals"] == [
            {
                "id": "receipt-0001",
                "seq": 2,
                "reason": "Its signature is not the agent's key.",
            }
        ]
        assert "Its signature is not the agent's key." in caplog.text

    def test_an_answer_that_does_not_account_for_the_batch_moves_nothing(self) -> None:
        gateway = Gateway()
        gateway.miscount = True
        write(2)
        held = sender(gateway)
        with pytest.raises(RuntimeError, match="answered for 1 of the 2"):
            held.send_once()
        assert held.state["acknowledged"] == 0

    def test_a_log_started_again_is_sent_from_its_first_receipt(self) -> None:
        gateway = Gateway()
        write(3)
        drain(sender(gateway))
        first_log = gateway.requests[-1]["log"]
        default_receipts_path().unlink()
        write(2, start=10)
        drain(sender(gateway))
        assert [r["seq"] for r in gateway.requests[-1]["receipts"]] == [1, 2]
        assert gateway.requests[-1]["log"] != first_log


class TestOffTheActionsPath:
    def test_a_receipt_written_wakes_the_worker(self, managed: None) -> None:
        gateway = Gateway()
        held = send_receipts(lambda: "t", transport=httpx.MockTransport(gateway))
        assert held is not None
        log = aarm.receipt_log()
        write(2, log=log)
        deadline = time.monotonic() + 5
        while len(gateway.kept) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert sorted(gateway.kept) == ["receipt-0000", "receipt-0001"]

    def test_an_append_never_waits_for_the_gateway(self, managed: None) -> None:
        def slow(request: httpx.Request) -> httpx.Response:
            time.sleep(1.0)
            return httpx.Response(503)

        send_receipts(lambda: "t", transport=httpx.MockTransport(slow))
        started = time.monotonic()
        write(3, log=aarm.receipt_log())
        assert time.monotonic() - started < 0.5

    def test_the_shutdown_waits_a_bounded_time_and_the_log_keeps_the_rest(
        self, managed: None
    ) -> None:
        def down(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        send_receipts(lambda: "t", transport=httpx.MockTransport(down))
        write(4)
        started = time.monotonic()
        assert flush_receipts(1.5) is False
        assert time.monotonic() - started < 4
        state = gateway_state(default_receipts_path())
        assert state is not None
        assert state["waiting"] == 4
        assert "could not be reached" in state["last_error"]

    def test_the_shutdown_sends_what_waits(self, managed: None) -> None:
        gateway = Gateway()
        held = send_receipts(lambda: "t", transport=httpx.MockTransport(gateway))
        assert held is not None
        held.stop()
        write(3)
        assert flush_receipts(5) is True
        assert len(gateway.kept) == 3

    def test_nothing_to_flush_on_a_local_runtime(self) -> None:
        assert flush_receipts(0.1) is None


class TestWhereItIsSeen:
    def _sent_with_a_refusal(self) -> None:
        gateway = Gateway(refuse={"receipt-0002": "The log names another agent."})
        write(3)
        held = sender(gateway)
        drain(held)
        write(2, start=3)
        gateway.status = 401
        held.drain()

    def test_status_says_what_reached_the_gateway(self) -> None:
        self._sent_with_a_refusal()
        result = CliRunner().invoke(aarm_command.app, ["status"])
        assert result.exit_code == 0, result.output
        assert (
            f"Gateway        to the gateway {GATEWAY}{RECEIPTS_PATH}: 3 sent "
            "(2 stored, 0 already there), 2 waiting, 1 refused"
        ) in result.output
        assert "not sent yet: The gateway answered 401" in result.output
        assert "The log names another agent." in result.output
        found = json.loads(
            CliRunner().invoke(aarm_command.app, ["status", "--json"]).output
        )
        assert found["receipts"] == 5
        assert (found["gateway"]["waiting"], found["gateway"]["refused"]) == (2, 1)

    def test_status_of_a_machine_that_sends_nothing(self) -> None:
        result = CliRunner().invoke(aarm_command.app, ["status"])
        assert result.exit_code == 0, result.output
        assert "nothing sent from this machine: it is not managed" in result.output

    def test_components_list_the_gateway_among_the_telemetry_s_destinations(
        self,
    ) -> None:
        self._sent_with_a_refusal()
        result = CliRunner().invoke(aarm_command.app, ["components", "--no-tests"])
        assert result.exit_code == 0, result.output
        assert (
            f"· to the gateway {GATEWAY}{RECEIPTS_PATH}: 3 sent (2 stored, 0 already there), "
            "2 waiting, 1 refused"
        ) in result.output
        found = json.loads(
            CliRunner()
            .invoke(aarm_command.app, ["components", "--no-tests", "--json"])
            .output
        )
        telemetry = next(row for row in found["components"] if row["id"] == "telemetry")
        gateway = [
            item
            for item in telemetry["state"]["exporters"]
            if item["kind"] == "gateway"
        ]
        assert gateway[0]["refused"] == 1


def test_the_cursor_is_beside_the_log(tmp_path: Path) -> None:
    assert (
        cursor_path(tmp_path / "receipts.jsonl") == tmp_path / "receipts.gateway.json"
    )
