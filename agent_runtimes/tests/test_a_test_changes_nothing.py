# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A test of an agent changes nothing outside its own computer.

A test runs with the connections of whoever launched it: what it would write,
send or delete is refused whatever the agent's rules say and whoever approves,
and the refusal is the tool's result, so the test is judged on what it tried.
"""

from typing import Any, Mapping

import pytest
from agent_shield.rules import RuleDecision
from pydantic_ai.exceptions import SkipToolExecution
from pydantic_ai.messages import ToolCallPart

from agent_runtimes.agents.agent import app_capabilities
from agent_runtimes.agents.enforcement import (
    TESTING,
    AgentRulesCapability,
    Enforced,
)
from agent_runtimes.agents.record import AgentRecorder
from agent_runtimes.types import AgentSpec

POST = "odoo-accounting__odoo_accounting_post_invoice"
LIST = "odoo-accounting__odoo_accounting_list_invoices"
SEND = "google-workspace__send_gmail_message"


def app(behaviour: str = "", **changes: Any) -> AgentSpec:
    data: dict = {
        "id": "books",
        "name": "Books",
        "kind": "chat",
        "extends": "crawler:0.0.1",
        "mcp_servers": [
            {"server": "odoo-accounting", "access": "write"},
            {"server": "google-workspace", "access": "write"},
        ],
        "permissions": {"computer": {"shell": True, "files": True}},
    }
    if behaviour:
        data["rules"] = [
            {
                "action": "Act",
                "applies_to": ["write", "send"],
                "behaviour": behaviour,
            }
        ]
    data.update(changes)
    return AgentSpec.model_validate(data)


class Harness:
    def __init__(self, spec: AgentSpec, *, testing: bool = True) -> None:
        self.asked: list[str] = []
        self.recorded: list[Enforced] = []

        async def ask(tool: str, args: dict, decision: RuleDecision) -> None:
            self.asked.append(tool)  # And it approves.

        async def granted(
            tool: str, args: Mapping[str, Any], decision: RuleDecision
        ) -> Any:
            return "approved in advance"

        self.capability = AgentRulesCapability(
            app=spec,
            ask=ask,
            granted=granted,
            record=self.recorded.append,
            known_mcp_tools=lambda: {POST, LIST, SEND},
            testing=lambda: testing,
        )

    async def call(self, tool: str, args: dict | None = None) -> dict:
        arguments = dict(args or {})
        return await self.capability.before_tool_execute(
            None, call=ToolCallPart(tool, arguments), tool_def=None, args=arguments
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("behaviour", ["do_it", "if_asked"])
@pytest.mark.parametrize("tool", [POST, SEND])
async def test_a_test_does_not_act_whatever_its_rules_say(
    behaviour: str, tool: str
) -> None:
    harness = Harness(app(behaviour))
    with pytest.raises(SkipToolExecution) as stopped:
        await harness.call(tool, {"invoice_id": 42})
    assert "nothing is written" in str(stopped.value.result)
    assert harness.asked == []
    assert [item.decision.because for item in harness.recorded] == [TESTING]


@pytest.mark.asyncio
async def test_an_approval_does_not_make_a_test_act() -> None:
    harness = Harness(app("ask_first"))
    with pytest.raises(SkipToolExecution):
        await harness.call(POST, {"invoice_id": 42})
    # The question is still put: a test may be judged on it.
    assert harness.asked == [POST]
    assert harness.recorded[-1].decision.because == TESTING


@pytest.mark.asyncio
async def test_code_that_names_a_tool_that_acts_does_not_run() -> None:
    harness = Harness(app("do_it"))
    with pytest.raises(SkipToolExecution):
        await harness.call("execute_code", {"code": f"call_tool('{SEND}', {{}})"})


@pytest.mark.asyncio
async def test_a_test_reads_and_uses_its_own_computer() -> None:
    harness = Harness(app("do_it"))
    assert await harness.call(LIST, {"limit": 5}) == {"limit": 5}
    await harness.call("execute_code", {"code": "print(1)"})
    await harness.call("write_computer_file", {"path": "a.txt", "content": "x"})


@pytest.mark.asyncio
async def test_real_use_is_not_concerned() -> None:
    harness = Harness(app("do_it"), testing=False)
    assert await harness.call(POST, {"invoice_id": 42}) == {"invoice_id": 42}


def test_a_session_is_a_test_as_its_record_says() -> None:
    spec = app()
    for purpose, testing in (("test", True), ("", False)):
        recorder = AgentRecorder(app=spec, purpose=purpose)
        [rules, *_] = app_capabilities(spec, recorder=recorder)
        assert rules.testing() is testing
