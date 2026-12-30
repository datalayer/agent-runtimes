# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The bridge as a Claude Code channel: declared, and each mention pushed.

The server speaks the handshake Claude Code's channels need, declares the
``claude/channel`` capability, and pushes each mention as
``notifications/claude/channel`` once the client is initialized, its meta
keys identifiers only.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Dict, List

from agent_teams.mentions.attach_tools import (
    CHANNEL,
    PROTOCOL_VERSIONS,
    AttachServer,
)

from agent_runtimes.tests.test_team_attach import Runtime, _bridge, _mention


def _served() -> Any:
    """Served."""
    written: List[Dict[str, Any]] = []

    async def write(line: str) -> None:
        """Write."""
        written.append(json.loads(line))

    bridge = _bridge([], Runtime())
    return bridge, AttachServer(bridge, write), written


def test_the_server_declares_a_channel_on_the_legacy_handshake() -> None:
    """The server declares a channel on the legacy handshake."""

    async def run() -> List[Dict[str, Any]]:
        bridge, server, written = _served()
        await server.handle(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05"},
                }
            )
        )
        await server.handle(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "initialize",
                    "params": {"protocolVersion": "2026-07-28"},
                }
            )
        )
        await server.handle(json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping"}))
        await server.handle(
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
        )
        return written

    written = asyncio.run(run())
    first = written[0]["result"]
    assert first["protocolVersion"] == "2024-11-05"
    assert first["capabilities"]["experimental"] == {CHANNEL: {}}
    assert "tools" in first["capabilities"]
    assert "session_wait" in first["instructions"] and "Ann" in first["instructions"]
    # A revision it does not speak: the newest of the handshake's.
    assert written[1]["result"]["protocolVersion"] == PROTOCOL_VERSIONS[0]
    assert written[2]["result"] == {}
    assert written[3]["error"]["code"] == -32601


def test_each_mention_is_pushed_once_initialized() -> None:
    """Each mention is pushed once initialized."""

    async def run() -> List[Dict[str, Any]]:
        bridge, server, written = _served()
        # Before the client is initialized, nothing is pushed.
        bridge.heard(_mention("early"))
        await asyncio.sleep(0)
        assert written == []
        await server.handle(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )
        bridge.heard(_mention("m1"))
        bridge.heard(_mention("m1"))
        await asyncio.sleep(0.01)
        return written

    written = asyncio.run(run())
    assert len(written) == 1
    pushed = written[0]
    assert pushed["method"] == "notifications/claude/channel"
    assert "id" not in pushed
    params = pushed["params"]
    assert params["content"].endswith("look at the failing test")
    assert params["meta"]["mention_uid"] == "m1"
    assert all(re.fullmatch(r"[A-Za-z0-9_]+", key) for key in params["meta"])
    assert all(isinstance(value, str) for value in params["meta"].values())
