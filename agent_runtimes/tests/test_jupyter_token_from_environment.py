# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The pod's Jupyter token is ``JUPYTER_TOKEN`` (the runtime's Secret), never a
URL's (WHAT_RUNS 2.4): no address handed to agent-runtimes carries it, and a
token one still carries is not believed. A Jupyter server named with no token
known is refused in a sentence.
"""

from __future__ import annotations

from typing import Any, Dict, List

import pytest

from agent_runtimes.mcp import jupyter_host
from agent_runtimes.services.code_sandbox_manager import (
    CodeSandboxManager,
    JupyterTokenMissing,
)

POD = "http://127.0.0.1:2300/jupyter/server/pool/01rt"


def test_the_token_is_jupyter_tokens_never_the_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JUPYTER_TOKEN", "from-the-secret")
    manager = CodeSandboxManager()
    manager.configure(variant="jupyter-server", jupyter_url=f"{POD}?token=from-the-url")
    assert manager.config.jupyter_url == POD
    assert manager.config.jupyter_token == "from-the-secret"


def test_a_token_given_is_the_one_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JUPYTER_TOKEN", raising=False)
    manager = CodeSandboxManager()
    manager.configure(variant="jupyter-server", jupyter_url=POD, jupyter_token="given")
    assert manager.config.jupyter_token == "given"


def test_no_token_known_is_a_sentence_even_with_one_in_the_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("JUPYTER_TOKEN", raising=False)
    with pytest.raises(JupyterTokenMissing) as refused:
        CodeSandboxManager().configure_from_url(f"{POD}?token=from-the-url")
    said = str(refused.value)
    assert "JUPYTER_TOKEN is not set" in said and "never from its URL" in said
    assert "from-the-url" not in said


def test_no_url_asks_no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JUPYTER_TOKEN", raising=False)
    manager = CodeSandboxManager()
    manager.configure(variant="jupyter-server")
    assert manager.config.jupyter_token is None


def test_the_jupyter_container_is_reached_with_the_secrets_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: List[Dict[str, Any]] = []

    class Execution:
        code_error = None
        execution_ok = True

        class logs:
            stdout_text = "said"

    class Sandbox:
        def start(self) -> None:
            pass

        def run_code(self, code: str, timeout: float) -> Any:
            return Execution()

        def stop(self) -> None:
            pass

    class Client:
        @staticmethod
        def create(**options: Any) -> Any:
            created.append(options)
            return type("Made", (), {"sandbox": Sandbox()})()

    import code_sandboxes

    monkeypatch.setattr(code_sandboxes, "CodeSandboxClient", Client)
    # An address from an older platform still carrying a token: dropped.
    monkeypatch.setenv(jupyter_host.JUPYTER_SANDBOX_ENV, f"{POD}?token=from-the-url")
    monkeypatch.setenv("JUPYTER_TOKEN", "from-the-secret")
    assert jupyter_host.jupyter_url() == POD
    assert jupyter_host._run("print(1)", 5) == "said"
    assert created[0]["server_url"] == POD
    assert created[0]["token"] == "from-the-secret"

    monkeypatch.delenv("JUPYTER_TOKEN")
    with pytest.raises(
        jupyter_host.JupyterHostFailed, match="JUPYTER_TOKEN is not set"
    ):
        jupyter_host._run("print(1)", 5)


def test_the_mcp_start_refuses_the_pods_jupyter_without_its_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from types import SimpleNamespace

    from fastapi import HTTPException

    from agent_runtimes.routes import agents
    from agent_runtimes.services import code_sandbox_manager

    monkeypatch.delenv("JUPYTER_TOKEN", raising=False)
    manager = CodeSandboxManager()
    monkeypatch.setattr(
        code_sandbox_manager, "get_code_sandbox_manager", lambda: manager
    )
    body = agents.StartAgentMcpServersRequest(jupyter_sandbox=POD)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    with pytest.raises(HTTPException) as refused:
        asyncio.run(agents._setup_env_and_sandbox(body, request, declared=None))
    assert refused.value.status_code == 503
    assert "JUPYTER_TOKEN is not set" in str(refused.value.detail)
