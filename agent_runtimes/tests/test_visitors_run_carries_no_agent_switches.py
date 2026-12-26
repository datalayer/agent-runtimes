# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A visitor's run carries AG-UI's input, never the agent's switches.

A session's AG-UI run was the chat's body spread whole into the run: its
``skills`` reached `set_agent_turn_enabled_skills`, state of the agent every
conversation with it shares, so one visitor turned skills on or off for
everybody else (and ``builtinTools``, ``identities`` likewise).
"""

from __future__ import annotations

from typing import Any, Dict

import pytest

from agent_runtimes.agents.callers import Caller
from agent_runtimes.agents.sessions import VISITORS_RUN_KEYS, run_body_of

BODY: Dict[str, Any] = {
    "threadId": "T",
    "runId": "R",
    "state": None,
    "messages": [{"id": "m1", "role": "user", "content": "hi"}],
    "tools": [],
    "context": [],
    "forwardedProps": {"agent": {}},
    "model": "m",
    "skills": ["a-skill-for-everybody"],
    "builtinTools": ["web_search"],
    "identities": [{"provider": "github", "accessToken": "t"}],
}


@pytest.mark.parametrize(
    "poster",
    [
        Caller(kind="visitor", uid="v1", agentspec_uid="at:demo"),
        Caller(kind="embed", uid="u1", agentspec_uid="app", visit="v"),
        Caller(kind="host", uid="u1", deployment_uid="d1"),
        Caller(kind="channel", uid="channel:x", session="A:B"),
        Caller(kind="principal", uid="01P"),
    ],
)
def test_a_run_of_anybody_not_signed_in_keeps_ag_uis_input_only(
    poster: Caller,
) -> None:
    run = run_body_of(BODY, poster)
    assert set(run) == set(BODY) - {"skills", "builtinTools", "identities"}
    assert set(run) <= VISITORS_RUN_KEYS
    assert run["messages"] == BODY["messages"]


@pytest.mark.parametrize("kind", ["person", "local"])
def test_a_run_of_a_person_or_the_machine_is_whole(kind: str) -> None:
    assert run_body_of(BODY, Caller(kind=kind, uid="u1")) == BODY
