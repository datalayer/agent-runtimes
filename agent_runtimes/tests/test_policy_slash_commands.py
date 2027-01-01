# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The chat's ``/collaborators``, ``/channels`` and ``/policy``: registered,
read on Datalayer with the person's sign-in for the session this conversation
is, and every refusal a sentence. Nothing is called: Datalayer is stubs.
"""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from rich.console import Console

from agent_runtimes.chat.commands import (
    _BUILTIN_GROUPS,
    build_registry,
    channels,
    collaborators,
    policy,
)
from agent_runtimes.chat.tux import RUNS_WITHOUT_RUNTIME
from agent_runtimes.commands import policy_changes, policy_view
from agent_runtimes.commands.policy_view import PolicyRefused
from agent_runtimes.tests.test_policy_view import (
    AGENT,
    KEPT,
    PEOPLE,
    SESSION,
    stubs,
)

#: What the runtime answers of a session's rules.
RULES_IN_FORCE: Dict[str, Any] = {
    "uid": "01SESSION",
    "policies": [
        {
            "scope": "organization",
            "rules": [{"name": "No purchases", "decision": "deny", "classes": ["buy"]}],
        }
    ],
    "session_rules": [
        {"name": "deny delete", "decision": "deny", "classes": ["delete"]}
    ],
    "unavailable": None,
}


class _Chat:
    """What a command reads of the chat: its consoles, its session, where it runs."""

    def __init__(self, session_uid: str = "01SESSION", cloud: bool = True) -> None:
        self.console = Console(file=io.StringIO(), force_terminal=False, width=200)
        self.status_console = self.console
        self.failed: List[str] = []
        self.cloud_runtime = "runtime-1" if cloud else None
        self.server_url = "http://127.0.0.1:1"
        self.agent_id = "default"
        self.session = SimpleNamespace(
            session_uid=session_uid, agent_uid_known=lambda: AGENT, token=None
        )

    def _failed(self, problem: str) -> None:
        self.failed.append(problem)

    @property
    def said(self) -> str:
        return str(self.console.file.getvalue())


def Chat(session_uid: str = "01SESSION", cloud: bool = True) -> Any:
    """A chat stand-in, typed loosely: a command takes it for the real one."""
    return _Chat(session_uid, cloud)


@pytest.fixture
def datalayer(monkeypatch: pytest.MonkeyPatch) -> List[Any]:
    asked: List[Any] = []
    monkeypatch.setattr(
        "agent_runtimes.agent.launch.make_client", lambda: (object(), "token")
    )
    monkeypatch.setattr(policy_view, "readers", lambda: stubs())

    def rules(tux: Any, method: str, path: str, **kwargs: Any) -> Any:
        asked.append(("rules", method, path))
        return SimpleNamespace(json=lambda: RULES_IN_FORCE)

    monkeypatch.setattr("agent_runtimes.chat.commands.sessions_shared.ask", rules)

    def read_collaborators(token: str, address: str) -> Dict[str, Any]:
        asked.append(("collaborators", token, address))
        return policy_view.collaborators_of(KEPT, PEOPLE, address)

    def read_channels(token: str, address: str) -> Dict[str, Any]:
        asked.append(("channels", token, address))
        return {"channels": [], "may_change": True}

    monkeypatch.setattr(policy_view, "read_collaborators", read_collaborators)
    monkeypatch.setattr(policy_view, "read_channels", read_channels)
    return asked


def test_the_three_are_commands_of_the_chat_and_run_without_the_runtime() -> None:
    registry = build_registry(Chat(), discover=False)
    commands = registry.as_mapping()
    groups = dict(
        (member, group) for group, members in _BUILTIN_GROUPS for member in members
    )
    for name, group in (
        ("collaborators", "Sessions"),
        ("channels", "Sessions"),
        ("policy", "Agents"),
    ):
        assert commands[name].handler is not None
        assert commands[name].group == group == groups[name.replace("-", "_")]
        # Read at ai-agents and IAM: a runtime that does not answer refuses none.
        assert name in RUNS_WITHOUT_RUNTIME


def test_policy_draws_what_governs_the_agent_of_this_session(
    datalayer: List[Any],
) -> None:
    chat = Chat()
    asyncio.run(policy.execute(chat, ""))
    assert chat.failed == []
    assert f"Policy of Accountant  {AGENT}" in chat.said
    assert f"Session {SESSION}" in chat.said
    assert "Policy in force  Who decided" in chat.said
    # At a glance: the runtime is not asked for the session's rules.
    assert datalayer == []
    narrowed = Chat()
    asyncio.run(policy.execute(narrowed, "tools odoo"))
    assert "Tools matching “odoo”: 2" in narrowed.said


def test_policy_all_leaves_nothing_out(datalayer: List[Any]) -> None:
    chat = Chat()
    asyncio.run(policy.execute(chat, "tools"))
    assert "odoo_delete_records" not in chat.said
    assert "1 tool not offered: /policy all tools lists it." in chat.said
    everything = Chat()
    asyncio.run(policy.execute(everything, "all"))
    assert everything.failed == []
    assert "odoo_delete_records" in everything.said
    assert "This session's rules (1)" in everything.said
    assert "to show more details" not in everything.said
    wrong = Chat()
    asyncio.run(policy.execute(wrong, "all everything"))
    assert "A policy's parts are" in wrong.failed[0]


def test_policy_before_the_first_message_is_the_agents(datalayer: List[Any]) -> None:
    chat = Chat(session_uid="")
    asyncio.run(policy.execute(chat, "levels"))
    assert chat.failed == []
    assert "Session " not in chat.said
    assert "What each level says, exactly (2)" in chat.said


def test_policy_help_and_its_completion_name_every_change(datalayer: List[Any]) -> None:
    chat = Chat()
    asyncio.run(policy.execute(chat, "help"))
    choices = policy.ARGS[0].resolve_choices()
    for verb in policy_changes.VERBS:
        assert f"/policy {verb} " in chat.said and verb in choices
    assert set(policy_view.PARTS) < set(choices)
    assert f"/studio/agents/{AGENT}?tab=govern&part=policy" in chat.said


class _Saved:
    """A change worked out, and how many times it was saved."""

    def __init__(self) -> None:
        self.times = 0

    def planned(self, agent: str, words: Any) -> Any:
        assert (agent, tuple(words)) == (AGENT, ("tool", "send_gmail", "deny"))
        return policy_changes.Change(
            "Accountant",
            "send_gmail: Ask first → Not offered",
            "In force at once.",
            self.save,
        )

    def save(self) -> str:
        self.times += 1
        return policy_changes.SAVED


def test_a_change_is_shown_then_asked_and_no_is_the_answer(
    datalayer: List[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = _Saved()
    monkeypatch.setattr(policy_changes, "planned", saved.planned)
    asked: List[Any] = []

    def confirm(question: str, default: bool) -> Any:
        asked.append((question, default))

        async def answer() -> bool:
            return len(asked) > 1

        return SimpleNamespace(ask_async=answer)

    monkeypatch.setattr("questionary.confirm", confirm)
    monkeypatch.setattr("agent_runtimes.agent.launch.interactive", lambda: True)
    declined = Chat()
    asyncio.run(policy.execute(declined, "tool send_gmail deny"))
    assert asked == [("Change the policy of Accountant?", False)]
    assert declined.said.splitlines() == [
        "send_gmail: Ask first → Not offered",
        "In force at once.",
        "Nothing was changed.",
    ]
    assert saved.times == 0
    accepted = Chat()
    asyncio.run(policy.execute(accepted, "tool send_gmail deny"))
    assert saved.times == 1 and policy_changes.SAVED in accepted.said


def test_a_change_with_nobody_to_ask_needs_yes(
    datalayer: List[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = _Saved()
    monkeypatch.setattr(policy_changes, "planned", saved.planned)
    monkeypatch.setattr("agent_runtimes.agent.launch.interactive", lambda: False)
    chat = Chat()
    asyncio.run(policy.execute(chat, "tool send_gmail deny"))
    assert saved.times == 0
    assert "`/policy tool send_gmail deny --yes` says it" in chat.said
    asyncio.run(policy.execute(chat, "tool send_gmail deny --yes"))
    assert saved.times == 1


def test_policy_refused_is_a_sentence_and_a_local_agent_is_told_what_applies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refused() -> Any:
        raise PolicyRefused("No agent 01AGENT of yours.")

    monkeypatch.setattr(policy_view, "readers", refused)
    local = Chat(cloud=False)
    asyncio.run(policy.execute(local, ""))
    assert local.failed == ["No agent 01AGENT of yours."]
    assert "agent permissions show" in local.said
    cloud = Chat()
    asyncio.run(policy.execute(cloud, "everything"))
    assert "A policy's parts are" in cloud.failed[0]
    assert cloud.said == ""


def test_collaborators_and_channels_are_read_for_this_session(
    datalayer: List[Any],
) -> None:
    chat = Chat()
    asyncio.run(collaborators.execute(chat))
    asyncio.run(channels.execute(chat))
    assert datalayer == [
        ("collaborators", "token", SESSION),
        # Who is connected now, read on the session's runtime.
        ("rules", "GET", "/01SESSION/presence"),
        ("channels", "token", SESSION),
    ]
    assert "Members of the agent (4)" in chat.said
    assert "Connected now: nobody." in chat.said
    assert f"Session {SESSION} is part of no channel." in chat.said
    assert f"agent sessions channels add|rm {SESSION}" in chat.said


def test_before_the_first_message_there_is_no_session_to_read(
    datalayer: List[Any],
) -> None:
    chat = Chat(session_uid="")
    asyncio.run(collaborators.execute(chat))
    asyncio.run(channels.execute(chat))
    assert datalayer == []
    assert "not a session yet" in chat.failed[0] and "agent get" in chat.failed[0]
    assert "agent sessions channels <address>" in chat.failed[1]


def test_a_refusal_of_ai_agents_and_signed_out_are_sentences(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agent.launch import NotSignedIn

    monkeypatch.setattr(
        "agent_runtimes.agent.launch.make_client", lambda: (object(), "token")
    )

    def refused(token: str, address: str) -> Any:
        raise PolicyRefused("No session is at that address.")

    monkeypatch.setattr(policy_view, "read_collaborators", refused)
    chat = Chat()
    asyncio.run(collaborators.execute(chat))
    assert chat.failed == ["No session is at that address."]

    def signed_out() -> Any:
        raise NotSignedIn("No Datalayer credentials were found.")

    monkeypatch.setattr("agent_runtimes.agent.launch.make_client", signed_out)
    asyncio.run(channels.execute(chat))
    assert "datalayer sign in" in chat.failed[1]


def test_policy_rules_adds_the_rules_of_this_session(datalayer: List[Any]) -> None:
    chat = Chat()
    asyncio.run(policy.execute(chat, "rules"))
    assert ("rules", "GET", "/01SESSION/rules") in datalayer
    assert "Every rule, as it is written (1)" in chat.said
    assert "This session's rules (1)" in chat.said and "deny delete" in chat.said
    assert "No purchases" in chat.said and "may only tighten" in chat.said
    tools = Chat()
    asyncio.run(policy.execute(tools, "tools"))
    assert "This session's rules" not in tools.said


def test_a_session_whose_rules_the_runtime_refuses_says_why(
    datalayer: List[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("This session is not yours.")

    monkeypatch.setattr("agent_runtimes.chat.commands.sessions_shared.ask", refused)
    chat = Chat()
    asyncio.run(policy.execute(chat, "rules"))
    assert "Every rule, as it is written (1)" in chat.said
    assert "This session's rules: not read (This session is not yours.)" in chat.said
    assert chat.failed == []
