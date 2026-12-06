# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`/skills` says why a skill is not active: green active, yellow on its way or yours to set up, red cannot load."""

from __future__ import annotations

from agent_runtimes.chat.commands.skills import _state_of


def test_an_active_skill_is_green_with_no_reason() -> None:
    marker, state, reason = _state_of(
        {"id": "events", "active": True}, on=True, running=True
    )
    assert "green" in marker and "active" in state and reason == ""


def test_a_skill_off_in_this_agent_says_how_to_enable_it() -> None:
    _, state, reason = _state_of({"id": "jokes"}, on=False, running=True)
    assert state == ""
    assert "yellow" in reason and "/skills enable jokes" in reason


def test_a_missing_required_key_is_red_even_when_off() -> None:
    _, _, reason = _state_of(
        {"id": "github", "missing_env_vars": ["GITHUB_TOKEN"]}, on=False, running=True
    )
    assert "red" in reason and "missing GITHUB_TOKEN" in reason


def test_a_choice_of_keys_is_yellow() -> None:
    _, _, reason = _state_of(
        {"id": "image-stock", "any_of_env_vars": ["A", "B"], "ready": False},
        on=False,
        running=True,
    )
    assert "yellow" in reason and "needs one of A, B" in reason


def test_an_enabled_skill_without_a_sandbox_waits_in_yellow() -> None:
    marker, state, reason = _state_of({"id": "jokes"}, on=True, running=False)
    assert "yellow" in marker and "enabled" in state and "sandbox starts" in reason


def test_an_enabled_skill_the_sandbox_did_not_load_is_red() -> None:
    marker, state, reason = _state_of(
        {"id": "jokes", "active": False}, on=True, running=True
    )
    assert "red" in marker and "not loaded" in state and "/skills info jokes" in reason


def test_enabling_names_the_library_agentspec_and_this_agent() -> None:
    from agent_runtimes.chat.commands.skills import configure_body

    spec = {"agent_spec_id": "assistant", "skills": ["events:0.0.1", "jokes:0.0.1"]}
    body = configure_body(spec, "assistant", "default")
    assert body["agent_spec_id"] == "assistant"
    assert body["agent_spec"]["skills"] == ["events:0.0.1", "jokes:0.0.1"]
    assert body["agent_id"] == "default"
    assert "agent_id" not in configure_body(spec, "assistant", "")
