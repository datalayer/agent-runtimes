# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""/datalayer registers its server where the runtime keeps them.

It posted to /api/v1/mcp, which no route answers: every /datalayer said
"Could not connect to Datalayer: 404 Not Found".
"""

from __future__ import annotations

from fastapi import FastAPI

from agent_runtimes.chat.commands.datalayer import SERVERS_PATH
from agent_runtimes.routes.mcp import router


def test_the_command_posts_and_puts_where_the_runtime_answers() -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    paths = app.openapi()["paths"]
    assert "post" in paths[SERVERS_PATH]
    assert "put" in paths[f"{SERVERS_PATH}/{{server_id}}"]


def test_the_command_uses_that_path() -> None:
    from pathlib import Path

    from agent_runtimes.chat.commands import datalayer

    assert 'f"{tux.server_url}{SERVERS_PATH}"' in Path(datalayer.__file__).read_text()


def test_it_says_the_mark_and_datalayer_and_points_to_mcp() -> None:
    from pathlib import Path

    from agent_runtimes.chat.commands import datalayer

    source = Path(datalayer.__file__).read_text()
    assert '"name": "Datalayer",' in source and "🪐" not in source
    assert "run /mcp to see" in source and "/mcp-servers" not in source


def test_browser_s_button_says_open_browser() -> None:
    from agent_runtimes.chat.commands import browser

    assert browser.BUTTON_WORDS["chat"] == "Browser"
    assert set(browser.BUTTON_WORDS) == set(browser.VIEWS)
