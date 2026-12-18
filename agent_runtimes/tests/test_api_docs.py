# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.
"""The server's API description is off unless ``AGENT_RUNTIMES_API_DOCS`` is on.

A server reachable by others does not publish the map of its routes:
``/docs``, ``/redoc`` and ``/openapi.json`` answer 404 by default. The
schema stays available in process through ``app.openapi()``.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.app import API_DOCS, ServerConfig, create_app, serves_api_docs

DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


@pytest.mark.parametrize("value", [None, "", "0", "false", "no", "off", "dev", "maybe"])
def test_the_api_docs_are_off_unless_asked(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(API_DOCS, raising=False)
    else:
        monkeypatch.setenv(API_DOCS, value)
    assert not serves_api_docs()
    config = ServerConfig()
    assert (config.docs_url, config.redoc_url, config.openapi_url) == (None, None, None)


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_the_api_docs_are_on_when_asked(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(API_DOCS, value)
    config = ServerConfig()
    assert (config.docs_url, config.redoc_url, config.openapi_url) == DOCS_PATHS


def test_a_server_without_the_setting_answers_404_on_its_description(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(API_DOCS, raising=False)
    app = create_app()
    client = TestClient(app)  # No lifespan: only the routes are read.
    for path in DOCS_PATHS:
        assert client.get(path).status_code == 404, path
    assert "docs" not in client.get("/").json()
    # In process, the schema is still there.
    assert app.openapi()["paths"]


def test_a_server_with_the_setting_serves_its_description(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(API_DOCS, "true")
    client = TestClient(create_app())
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200
