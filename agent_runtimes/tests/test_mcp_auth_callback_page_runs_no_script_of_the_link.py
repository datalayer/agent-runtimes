# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The MCP login callback's page says what its link said as text, never as markup.

``GET /api/v1/mcp/auth/callback`` answers anybody (its proof is the ``state``
the owner's start minted), and its page says the link's ``error`` back. Put
into the page as it came, a link to any runtime ran its script on the
runtime's origin; escaped, it is only words.
"""

from __future__ import annotations

from fastapi import FastAPI
from starlette.testclient import TestClient

from agent_runtimes.routes.mcp_auth import router

SCRIPT = "<script>alert(document.domain)</script>"


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    return TestClient(app)


def test_the_links_error_is_said_as_text() -> None:
    answer = _client().get("/api/v1/mcp/auth/callback", params={"error": SCRIPT})

    assert answer.status_code == 400
    assert SCRIPT not in answer.text
    assert "<script" not in answer.text
    assert "&lt;script&gt;alert(document.domain)&lt;/script&gt;" in answer.text


def test_an_unknown_state_is_answered_the_same_page_without_the_link() -> None:
    answer = _client().get(
        "/api/v1/mcp/auth/callback", params={"state": SCRIPT, "code": SCRIPT}
    )

    assert answer.status_code == 400
    assert "<script" not in answer.text
