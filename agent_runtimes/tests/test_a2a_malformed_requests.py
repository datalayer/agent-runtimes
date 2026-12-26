# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An A2A request that does not hold is a 400 with the reason, never a 500.

A ``message/send`` without what the A2A schema requires reached fasta2a,
which raised on it: the runtime answered 500. Every agent's A2A mount is
served through `MalformedA2ARefused`: the request is read as the server
reads it, and one that does not hold is answered 400 with a JSON-RPC error
naming each field; one that holds reaches the server, its body intact.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

pytest.importorskip("fasta2a")

from agent_runtimes.routes.a2a import MalformedA2ARefused  # noqa: E402

MESSAGE = {
    "role": "user",
    "parts": [{"kind": "text", "text": "Explain README.md."}],
    "messageId": "m-1",
    "kind": "message",
}


def _client() -> tuple[TestClient, list[Any]]:
    reached: list[Any] = []

    async def server(request: Request) -> JSONResponse:
        reached.append(json.loads(await request.body()))
        return JSONResponse({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}})

    app = Starlette(routes=[Route("/", server, methods=["POST"])])
    return TestClient(MalformedA2ARefused(app)), reached


def _send(params: dict[str, Any], method: str = "message/send") -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}


def test_a_request_that_holds_reaches_the_server_untouched() -> None:
    client, reached = _client()
    body = _send(
        {
            "message": MESSAGE,
            "configuration": {"blocking": True, "acceptedOutputModes": ["text"]},
        }
    )
    answered = client.post("/", json=body)
    assert answered.status_code == 200, answered.text
    assert reached == [body]
    # A card read passes as it is.
    assert client.get("/").status_code == 405


def test_a_message_missing_is_a_400_naming_it() -> None:
    client, reached = _client()
    answered = client.post("/", json=_send({"configuration": {"blocking": True}}))
    assert answered.status_code == 400
    error = answered.json()["error"]
    assert answered.json()["id"] == 7 and error["code"] == -32602
    assert "params.message: Field required" in error["message"]
    assert {"loc": ["params", "message"], "msg": "Field required"} in error["data"]
    assert reached == []


def test_accepted_output_modes_missing_is_never_a_500() -> None:
    """What the A2A schema of the installed fasta2a requires: refused in a
    sentence naming it when it is required, passed on when it is not."""
    from fasta2a.schema import a2a_request_ta
    from pydantic import ValidationError

    body = _send({"message": MESSAGE, "configuration": {"blocking": True}})
    try:
        a2a_request_ta.validate_python(body)
        required = False
    except ValidationError:
        required = True
    client, reached = _client()
    answered = client.post("/", json=body)
    if required:
        assert answered.status_code == 400
        assert (
            "params.configuration.acceptedOutputModes: Field required"
            in answered.json()["error"]["message"]
        )
        assert reached == []
    else:
        assert answered.status_code == 200 and reached == [body]


def test_what_is_not_a_json_rpc_request_is_a_400() -> None:
    client, reached = _client()
    not_json = client.post(
        "/", content=b"{not json", headers={"content-type": "application/json"}
    )
    assert not_json.status_code == 400
    assert not_json.json()["error"]["code"] == -32700
    no_version = client.post("/", json={"id": 1, "method": "message/send"})
    assert no_version.status_code == 400
    assert no_version.json()["error"]["code"] == -32600
    unknown = client.post("/", json=_send({}, method="message/shout"))
    assert unknown.status_code == 400
    assert unknown.json()["error"] == {
        "code": -32601,
        "message": "An A2A agent answers no method 'message/shout'.",
    }
    assert reached == []


def test_an_a2a_1_0_request_is_read_as_the_method_it_names() -> None:
    client, reached = _client()
    body = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "SendStreamingMessage",
        "params": {
            "message": {
                "messageId": "m-2",
                "role": "ROLE_USER",
                "parts": [{"text": "Hello."}],
            },
            "configuration": {"acceptedOutputModes": ["text/plain"]},
        },
    }
    answered = client.post("/", json=body)
    assert answered.status_code == 200, answered.text
    # Passed on as sent: the server converts it itself.
    assert reached == [body]
