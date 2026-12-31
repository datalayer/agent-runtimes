# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent attached key``: the key of an agent hosted outside the platform.

Its owner registers the public half (`key add`), reads its thumbprint
(`key show`) and forgets it (`key rm`), each one request to ai-agents with
their own sign-in. A private key is refused before anything is sent.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import attached

AGENT = "01JATTACHED000000000000000"
PUBLIC = {"kty": "OKP", "crv": "Ed25519", "x": "b7a3c12dc0c8c748ab07525b701122b8"}
KEPT = {
    "success": True,
    "agent_uid": AGENT,
    "client_id": f"hosted:{AGENT}",
    "client": "claude-code",
    "key": {"fingerprint": "SHA256:abc123", "label": "build box"},
    "invites": [],
}


class Asked(List[httpx.Request]):
    """The requests made of ai-agents, and what it answers each method."""

    answers: Dict[str, Any]


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> Iterator[Asked]:
    """Stand in for ai-agents: every request made of it, and what it answers.

    Yields
    ------
    Asked
        The requests made.
    """
    requests = Asked()
    answers: Dict[str, Any] = {
        "PUT": (200, KEPT),
        "GET": (200, KEPT),
        "DELETE": (200, {"success": True, "closed": ["01JAGENT:01JSESSION"]}),
    }

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        status, body = answers[request.method]
        return httpx.Response(status, json=body)

    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "https://ai-agents.test")
    monkeypatch.setattr(attached, "_TRANSPORT", httpx.MockTransport(answer))
    monkeypatch.setattr("agent_runtimes.commands.sessions._token", lambda: "tok")
    requests.answers = answers
    yield requests


def _run(*args: str) -> Any:
    return CliRunner().invoke(attached.app, ["key", *args])


def test_key_add_sends_the_public_half_once(asked: Asked, tmp_path: Path) -> None:
    file = tmp_path / "agent.jwk"
    file.write_text(json.dumps(PUBLIC))
    done = _run("add", AGENT.lower(), "--jwk", str(file), "--label", "build box")
    assert done.exit_code == 0, done.stderr
    [request] = asked
    assert request.method == "PUT"
    assert (
        str(request.url)
        == f"https://ai-agents.test/api/ai-agents/v1/machines/hosted/{AGENT}/key"
    )
    assert request.headers["authorization"] == "Bearer tok"
    assert json.loads(request.content) == {"jwk": PUBLIC, "label": "build box"}
    said = done.stdout.replace("\n", " ")
    assert "SHA256:abc123" in said and f"hosted:{AGENT}" in said


def test_a_private_key_is_refused_and_nothing_is_sent(
    asked: Asked, tmp_path: Path
) -> None:
    file = tmp_path / "agent.jwk"
    file.write_text(json.dumps({**PUBLIC, "d": "the-private-half"}))
    done = _run("add", AGENT, "--jwk", str(file))
    assert done.exit_code == 1
    assert "private key" in done.stderr and "the-private-half" not in done.output
    assert asked == []
    file.write_text("not json")
    assert _run("add", AGENT, "--jwk", str(file)).exit_code == 1
    assert _run("add", AGENT, "--jwk", str(tmp_path / "none.jwk")).exit_code == 1
    assert asked == []


def test_key_show_reads_the_thumbprint_once(asked: Asked) -> None:
    done = _run("show", AGENT)
    assert done.exit_code == 0, done.stderr
    assert [request.method for request in asked] == ["GET"]
    assert done.stdout.strip() == "SHA256:abc123  build box"
    as_json = _run("show", AGENT, "--json")
    assert json.loads(as_json.stdout)["key"]["fingerprint"] == "SHA256:abc123"


def test_key_rm_forgets_it_and_says_the_sessions_left(
    asked: Asked,
) -> None:
    done = _run("rm", AGENT)
    assert done.exit_code == 0, done.stderr
    assert [request.method for request in asked] == ["DELETE"]
    assert "01JAGENT:01JSESSION" in done.stdout


def test_a_refusal_is_ai_agents_own_sentence(asked: Asked) -> None:
    asked.answers["GET"] = (404, {"detail": "No such agent of yours."})
    done = _run("show", AGENT)
    assert done.exit_code == 1
    assert "No such agent of yours." in done.stderr
    assert len(asked) == 1
