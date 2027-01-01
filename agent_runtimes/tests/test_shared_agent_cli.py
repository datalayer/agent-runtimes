# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent shared with the caller is reached from the CLI where its owner runs it."""

from __future__ import annotations

from typing import Any, Dict, List

import httpx
import pytest

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions

AGENT = "01MB65S37PHA3NC43NW1HSFX04"
RUNTIME = "https://run1.test/runtime-1"


def _ai_agents(at: Dict[str, Any], asked: List[str]) -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path.endswith("/deployments/shared"):
            return httpx.Response(
                200,
                json={
                    "shared": [
                        {"uid": "dep-9", "agent_uid": "01OTHER", "slug": "other"},
                        {
                            "uid": "dep-1",
                            "agent_uid": AGENT.lower(),
                            "slug": "desk",
                            "agentspec_name": "Help Desk",
                        },
                    ]
                },
            )
        assert request.url.path.endswith("/deployments/at/desk")
        return httpx.Response(200, json=at)

    return httpx.MockTransport(answer)


@pytest.fixture
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "https://run1.test")
    monkeypatch.setattr(sessions, "_SHARED_DEPLOYMENTS", {})

    def use(at: Dict[str, Any]) -> List[str]:
        asked: List[str] = []
        monkeypatch.setattr(cloud_sessions, "_TRANSPORT", _ai_agents(at, asked))
        return asked

    return use


def test_a_shared_agent_is_reached_on_the_runtime_its_owner_runs_it_on(
    ai_agents: Any,
) -> None:
    asked = ai_agents({"session": {"opens": True}, "runtime": {"url": RUNTIME + "/"}})

    assert sessions.shared_agent_base("t", AGENT) == (RUNTIME, "desk")
    assert len(asked) == 2
    # A session opened there names the deployment, which the runtime tells its owner alone.
    place = sessions.runtime_place(RUNTIME, AGENT, "t")
    assert place.deployment_uid == "dep-1"


def test_an_agent_not_shared_with_the_caller_is_none_and_costs_one_read(
    ai_agents: Any,
) -> None:
    asked = ai_agents({})

    assert sessions.shared_agent_base("t", "01NOBODYS") == ("", "")
    assert len(asked) == 1


def test_a_shared_agent_that_cannot_be_talked_to_now_says_why(ai_agents: Any) -> None:
    ai_agents({"session": {"opens": False, "reason": "Help Desk is not running now."}})

    with pytest.raises(sessions.SessionsRefused, match="is not running now"):
        sessions.shared_agent_base("t", AGENT)
