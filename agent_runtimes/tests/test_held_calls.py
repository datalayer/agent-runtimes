# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A call the Datalayer MCP gateway holds: read as held, remembered, resumed once.

A fake only at the network edge: the gateway's HTTP answer, ai-agents' holds
listing (`held_calls.use_status`), and the gateway toolset a resumed call is
made with.
"""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any, Dict, List, Optional, Sequence

import httpx
import pytest
from fastmcp.client.client import CallToolResult
from fastmcp.exceptions import ToolError
from mcp.client.session import _CallToolResultAdapter
from mcp.types import TextContent
from mcp_types.methods import validate_server_result
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.mcp import datalayer_gateway, held_calls
from agent_runtimes.mcp.displays import DisplayMCPToolset
from agent_runtimes.mcp.held_calls import (
    HELD_META_KEY,
    SESSION_HEADER,
    HeldAnswers,
    HeldCall,
    held_of,
)

DRAFT = "odoo_accounting_create_draft_journal_entry"
ARGS = {"memo": "Accrual Dec", "lines": [{"account": "6000", "debit": 100}]}


def _token(subject: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode()).decode()
    return f"h.{body.rstrip('=')}.s"


LEO = _token("leo")
SARAH = _token("sarah")

#: What the gateway answers a held `tools/call` with (`handles._task_answer`), as it is on the wire.
HELD_WIRE = {
    "jsonrpc": "2.0",
    "id": 7,
    "result": {
        "task": {
            "taskId": "tsk_1",
            "status": "working",
            "createdAt": "2026-12-19T00:00:00Z",
            "lastUpdatedAt": "2026-12-19T00:00:00Z",
            "ttl": 86400000,
            "pollInterval": 1000,
        },
        "resultType": "task",
    },
}


@pytest.fixture(autouse=True)
def forget() -> Any:
    held_calls.forget_held()
    yield
    held_calls.forget_held()
    held_calls.use_status(None)


class Gateway(httpx.AsyncBaseTransport):
    """The gateway's HTTP answer: one body, JSON."""

    def __init__(
        self, body: Dict[str, Any], content_type: str = "application/json"
    ) -> None:
        self.body = body
        self.content_type = content_type

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": self.content_type}, json=self.body
        )


async def _post(
    transport: httpx.AsyncBaseTransport, method: str, bearer: str = ""
) -> Dict[str, Any]:
    headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
    async with httpx.AsyncClient(transport=transport, headers=headers) as client:
        answer = await client.post(
            "https://gateway.test/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 7,
                "method": method,
                "params": {"name": DRAFT, "arguments": ARGS},
            },
        )
    return answer.json()


# --- the held answer, read as one ---------------------------------------------------


def test_a_held_call_answered_with_a_task_becomes_a_held_result_the_sdk_reads() -> None:
    answer = asyncio.run(_post(HeldAnswers(Gateway(HELD_WIRE)), "tools/call"))
    # Read by the MCP SDK as an ordinary result, not refused as a shape it does not know.
    result = _CallToolResultAdapter.validate_python(answer["result"], by_name=False)
    assert result.is_error is True
    assert result.meta == {HELD_META_KEY: {"taskId": "tsk_1"}}
    text = result.content[0].text
    # Whose it is was not read (nobody's token): nobody is named who may not be the one.
    assert f"'{DRAFT}' was not run" in text and "Whoever its rules name" in text
    # As the gateway answers it, the SDK refuses it.
    with pytest.raises(Exception, match="content"):
        _CallToolResultAdapter.validate_python(HELD_WIRE["result"], by_name=False)


@pytest.mark.parametrize("version", ["2025-11-25", "2026-07-28"])
def test_a_held_result_is_whole_at_each_revision(version: str) -> None:
    """What the SDK checks of an answer before anything reads it."""
    answer = asyncio.run(_post(HeldAnswers(Gateway(HELD_WIRE)), "tools/call"))
    validate_server_result("tools/call", version, answer["result"])
    assert answer["result"]["resultType"] == "complete"


def test_what_is_held_is_told_from_any_other_answer() -> None:
    facts = {"taskId": "tsk_2", "approval_url": "https://datalayer.ai/x"}
    shown = {
        "content": [{"type": "text", "text": "It waits."}],
        "isError": True,
        "_meta": {HELD_META_KEY: facts},
    }
    assert held_of(HELD_WIRE["result"]) == {"taskId": "tsk_1"}
    assert held_of(shown) == {**facts, "text": "It waits."}
    # A call that runs as a task, a tool's own error, and a result.
    assert held_of({"resultType": "task", "taskId": "t", "status": "working"}) is None
    assert held_of({**shown, "_meta": None}) is None
    assert held_of({**shown, "isError": False}) is None


@pytest.mark.parametrize(
    "whose,said,unsaid",
    [
        (
            held_calls.ORGANIZATION,
            "the person who asked cannot approve it themselves",
            "own to approve",
        ),
        (
            held_calls.OWN,
            "It is the person's own to approve: the tool changed",
            "cannot approve it themselves",
        ),
    ],
)
def test_the_model_is_told_who_settles_a_held_call(
    whose: str, said: str, unsaid: str
) -> None:
    asked: List[tuple[str, str]] = []

    async def reader(bearer: str, task_id: str) -> str:
        asked.append((bearer, task_id))
        return whose

    held_calls.use_whose(reader)
    answer = asyncio.run(_post(HeldAnswers(Gateway(HELD_WIRE)), "tools/call", LEO))

    text = answer["result"]["content"][0]["text"]
    # Read with the asker's own token, for the task the gateway answered.
    assert asked == [(LEO, "tsk_1")]
    assert said in text and unsaid not in text
    assert "do not call it again" in text


def test_whose_a_held_call_is_reads_the_askers_own_lists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.commands import tool_approvals

    def answer(request: httpx.Request) -> httpx.Response:
        level = request.url.params.get("level")
        task = {"asked": "tsk_org", "personal": "tsk_own"}[str(level)]
        return httpx.Response(200, json={"items": [{"id": "h", "taskId": task}]})

    real = tool_approvals.ApprovalsClient.__init__

    def init(self: Any, base_url: str, token: str, **kw: Any) -> None:
        real(self, base_url, token, transport=httpx.MockTransport(answer))

    monkeypatch.setattr(tool_approvals.ApprovalsClient, "__init__", init)
    monkeypatch.setattr(
        tool_approvals, "_resolve_base_url", lambda url: "https://ai-agents.test"
    )

    async def read(task: str) -> str:
        return await held_calls._whose_at_ai_agents(LEO, task)

    assert asyncio.run(read("tsk_org")) == held_calls.ORGANIZATION
    assert asyncio.run(read("tsk_own")) == held_calls.OWN
    assert asyncio.run(read("tsk_unknown")) == ""


@pytest.mark.parametrize(
    "body,method,content_type",
    [
        (
            {"jsonrpc": "2.0", "id": 7, "result": {"content": [], "isError": False}},
            "tools/call",
            "application/json",
        ),
        (HELD_WIRE, "tasks/get", "application/json"),
        (HELD_WIRE, "tools/call", "application/x-other"),
    ],
)
def test_any_other_answer_passes_as_it_came(
    body: Dict[str, Any], method: str, content_type: str
) -> None:
    assert asyncio.run(_post(HeldAnswers(Gateway(body, content_type)), method)) == body


def _toolset(
    monkeypatch: pytest.MonkeyPatch, result: CallToolResult, seen: List[Any]
) -> DisplayMCPToolset:
    from fastmcp.client import Client

    async def call_tool(self: Any, *a: Any, **kw: Any) -> CallToolResult:
        assert kw["raise_on_error"] is False
        return result

    monkeypatch.setattr(Client, "call_tool", call_tool)
    return DisplayMCPToolset(
        "https://gateway.test/mcp",
        id="odoo-accounting",
        on_held=lambda *held: seen.append(held),
    )


def test_the_toolset_gives_the_held_result_to_the_model_and_tells_whose_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: List[Any] = []
    held = CallToolResult(
        content=[TextContent(type="text", text=held_calls.held_sentence(DRAFT))],
        structured_content=None,
        meta={HELD_META_KEY: {"taskId": "tsk_1"}},
        data=None,
        is_error=True,
    )
    toolset = _toolset(monkeypatch, held, seen)
    result = asyncio.run(
        toolset.client.call_tool(name=DRAFT, arguments=ARGS, raise_on_error=True)
    )
    assert result.is_error is False
    assert seen == [(DRAFT, ARGS, "tsk_1")]


def test_a_tools_own_error_is_raised_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: List[Any] = []
    failed = CallToolResult(
        content=[TextContent(type="text", text="no such account")],
        structured_content=None,
        meta=None,
        data=None,
        is_error=True,
    )
    toolset = _toolset(monkeypatch, failed, seen)
    with pytest.raises(ToolError, match="no such account"):
        asyncio.run(
            toolset.client.call_tool(name=DRAFT, arguments=ARGS, raise_on_error=True)
        )
    unraised = asyncio.run(
        toolset.client.call_tool(name=DRAFT, arguments=ARGS, raise_on_error=False)
    )
    assert unraised.is_error is True and seen == []


# --- the conversation's session, and what is remembered ----------------------------


def test_every_gateway_request_says_the_conversation_and_reads_held_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made: List[Dict[str, Any]] = []

    def client(**kwargs: Any) -> httpx.AsyncClient:
        made.append(kwargs)
        return httpx.AsyncClient(headers=kwargs.get("headers"))

    monkeypatch.setattr(datalayer_gateway, "tracing_client", client)
    monkeypatch.setattr(
        datalayer_gateway,
        "gateway_query",
        lambda server: {"odoo-accounting": "only=odoo-accounting", "datalayer": ""}.get(
            server
        ),
    )

    from fastmcp.client import Client

    async def held(self: Any, *a: Any, **kw: Any) -> CallToolResult:
        return CallToolResult(
            content=[TextContent(type="text", text="held")],
            structured_content=None,
            meta={HELD_META_KEY: {"taskId": f"tsk_{kw['name']}"}},
            data=None,
            is_error=True,
        )

    monkeypatch.setattr(Client, "call_tool", held)

    class Server:
        def __init__(self, id: str) -> None:
            self.id = id

    toolsets = datalayer_gateway.toolsets_for_the_run(
        [Server("odoo-accounting"), Server("datalayer")],
        "principal-token",
        in_users_name=frozenset({"odoo-accounting"}),
        users_token=LEO,
        conversation="ctx-leo-1",
        asker=LEO,
    )
    assert [kwargs["headers"][SESSION_HEADER] for kwargs in made] == ["ctx-leo-1"] * 2
    assert [kwargs["headers"]["Authorization"] for kwargs in made] == [
        f"Bearer {LEO}",
        "Bearer principal-token",
    ]
    assert all(isinstance(kwargs["transport"], HeldAnswers) for kwargs in made)
    books, owners = toolsets
    asyncio.run(books.client.call_tool(name=DRAFT, arguments=ARGS))
    asyncio.run(owners.client.call_tool(name="spaces_write", arguments={}))
    # Held on a server reached in Leo's name: remembered for him, in that conversation;
    # one reached as the agent's principal is not his to resume.
    assert held_calls.remembered(LEO, "ctx-leo-1") == [
        HeldCall("odoo-accounting", DRAFT, ARGS, f"tsk_{DRAFT}")
    ]


def test_no_conversation_says_no_session() -> None:
    held_calls.remember(LEO, "", HeldCall("odoo-accounting", DRAFT, ARGS, "tsk_1"))
    assert held_calls.remembered(LEO, "") == []


# --- resumed at the next turn ---------------------------------------------------------


class Books:
    """The gateway's toolset of the books, as a turn reaches it: each call counted."""

    id = "odoo-accounting"

    def __init__(self) -> None:
        self.calls: List[tuple[str, Dict[str, Any]]] = []

    async def __aenter__(self) -> "Books":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    async def direct_call_tool(self, name: str, args: Dict[str, Any]) -> str:
        await asyncio.sleep(0.01)
        self.calls.append((name, args))
        return "Draft entry 42 created."


def _status(states: Dict[str, str], asked: Optional[List[str]] = None) -> Any:
    async def read(bearer: str, tasks: Sequence[str]) -> Dict[str, str]:
        if asked is not None:
            asked.append(bearer)
        return {task: state for task, state in states.items() if task in tasks}

    return read


def _hold(conversation: str = "ctx-leo-1") -> None:
    held_calls.remember(
        LEO, conversation, HeldCall("odoo-accounting", DRAFT, ARGS, "tsk_1")
    )


def test_an_approved_call_is_made_once_with_its_exact_arguments_and_told_to_the_model() -> (
    None
):
    _hold()
    asked: List[str] = []
    held_calls.use_status(_status({"tsk_1": held_calls.APPROVED}, asked))
    books = Books()

    async def turn() -> tuple[str, str]:
        said = await held_calls.resume(LEO, "ctx-leo-1", [books])
        return said, held_calls.held_calls_instruction()

    said, instruction = asyncio.run(turn())
    assert books.calls == [(DRAFT, ARGS)]
    assert asked == [LEO]
    assert (
        "was approved and has now run once" in said
        and "Draft entry 42 created." in said
    )
    assert said in instruction
    assert held_calls.remembered(LEO, "ctx-leo-1") == []
    # The next turn finds nothing left to make.
    assert asyncio.run(held_calls.resume(LEO, "ctx-leo-1", [books])) == ""
    assert len(books.calls) == 1


def test_an_approved_call_is_made_again_on_a_connection_that_offers_only_some_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A connection declared with `only` is a filtered toolset: the approved call is made on it too.

    Live, a shared agent whose books connection names its tools (`only`) told
    the person the approved draft had failed: the filter had no call of its
    server's own (`direct_call_tool`), so the call never left the runtime.
    """
    monkeypatch.setattr(
        datalayer_gateway,
        "gateway_query",
        lambda server: {"odoo-accounting": "only=odoo-accounting"}.get(server),
    )
    calls: List[tuple[str, Dict[str, Any]]] = []

    async def entered(self: Any) -> Any:
        return self

    async def left(self: Any, *exc: Any) -> None:
        return None

    async def call(self: Any, name: str, args: Dict[str, Any]) -> str:
        calls.append((name, args))
        return "Draft entry 42 created."

    monkeypatch.setattr(DisplayMCPToolset, "__aenter__", entered)
    monkeypatch.setattr(DisplayMCPToolset, "__aexit__", left)
    monkeypatch.setattr(DisplayMCPToolset, "direct_call_tool", call)

    class Server:
        id = "odoo-accounting"

    (books,) = datalayer_gateway.toolsets_for_the_run(
        [Server()],
        "principal-token",
        in_users_name=frozenset({"odoo-accounting"}),
        tools_in_users_name={"odoo-accounting": (DRAFT, "odoo_accounting_get_*")},
        users_token=LEO,
        conversation="ctx-leo-1",
        asker=LEO,
    )
    assert not isinstance(books, DisplayMCPToolset) and books.id == "odoo-accounting"
    _hold()
    held_calls.use_status(_status({"tsk_1": held_calls.APPROVED}))
    said = asyncio.run(held_calls.resume(LEO, "ctx-leo-1", [books]))
    assert calls == [(DRAFT, ARGS)]
    assert "was approved and has now run once" in said and "failed" not in said

    # A tool the connection does not offer is never made through it, approved or not.
    POST = "odoo_accounting_post_journal_entry"
    held_calls.remember(
        LEO, "ctx-leo-1", HeldCall("odoo-accounting", POST, {"entry_id": 42}, "tsk_2")
    )
    held_calls.use_status(_status({"tsk_2": held_calls.APPROVED}))
    said = asyncio.run(held_calls.resume(LEO, "ctx-leo-1", [books]))
    assert len(calls) == 1
    assert "when made again it failed" in said and "not a tool this connection" in said


def test_two_turns_starting_together_make_the_approved_call_once() -> None:
    _hold()
    held_calls.use_status(_status({"tsk_1": held_calls.APPROVED}))
    books = Books()

    async def both() -> None:
        await asyncio.gather(
            held_calls.resume(LEO, "ctx-leo-1", [books]),
            held_calls.resume(LEO, "ctx-leo-1", [books]),
        )

    asyncio.run(both())
    assert books.calls == [(DRAFT, ARGS)]


@pytest.mark.parametrize(
    "state,said,kept",
    [
        (held_calls.DECLINED, "was declined: it did not run", False),
        (held_calls.PENDING, "still waits for an approval", True),
        (held_calls.ACTED, "already acted on by another call", False),
    ],
)
def test_a_call_not_approved_is_not_made_and_the_model_is_told(
    state: str, said: str, kept: bool
) -> None:
    _hold()
    held_calls.use_status(_status({"tsk_1": state}))
    books = Books()
    told = asyncio.run(held_calls.resume(LEO, "ctx-leo-1", [books]))
    assert said in told
    assert books.calls == []
    assert bool(held_calls.remembered(LEO, "ctx-leo-1")) is kept


def test_another_persons_turn_or_conversation_resumes_nothing() -> None:
    _hold()
    asked: List[str] = []
    held_calls.use_status(_status({"tsk_1": held_calls.APPROVED}, asked))
    books = Books()
    assert asyncio.run(held_calls.resume(SARAH, "ctx-leo-1", [books])) == ""
    assert asyncio.run(held_calls.resume(LEO, "ctx-leo-2", [books])) == ""
    assert books.calls == [] and asked == []


def test_holds_that_cannot_be_read_stay_remembered_and_nothing_is_told() -> None:
    _hold()

    async def down(bearer: str, tasks: Sequence[str]) -> Dict[str, str]:
        raise httpx.ConnectError("ai-agents did not answer")

    held_calls.use_status(down)
    assert asyncio.run(held_calls.resume(LEO, "ctx-leo-1", [Books()])) == ""
    assert len(held_calls.remembered(LEO, "ctx-leo-1")) == 1


def test_the_model_reads_what_became_of_the_held_calls_in_its_instructions() -> None:
    seen: List[str] = []

    def model(messages: list, info: AgentInfo) -> ModelResponse:
        seen.append(str(info.instructions or ""))
        return ModelResponse(parts=[TextPart("ok")])

    agent = Agent(
        FunctionModel(model),
        instructions=["You keep the books.", held_calls.held_calls_instruction],
    )
    _hold()
    held_calls.use_status(_status({"tsk_1": held_calls.DECLINED}))

    async def turns() -> None:
        await held_calls.resume(LEO, "ctx-leo-1", [Books()])
        await agent.run("What happened to my draft?")
        await held_calls.resume(LEO, "ctx-leo-1", [Books()])
        await agent.run("Thanks.")

    asyncio.run(turns())
    assert "was declined" in seen[0]
    assert seen[1].strip() == "You keep the books."


def test_ai_agents_holds_read_by_task(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_runtimes.commands import tool_approvals

    listed: List[Dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        listed.append(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "items": [
                    {"id": "h1", "taskId": "tsk_1", "status": "pending"},
                    {
                        "id": "h2",
                        "taskId": "tsk_2",
                        "status": "resolved",
                        "resolution": {"outcome": "allow"},
                    },
                    {
                        "id": "h3",
                        "taskId": "tsk_3",
                        "status": "resolved",
                        "resolution": {"outcome": "deny"},
                    },
                    {
                        "id": "h4",
                        "taskId": "tsk_4",
                        "status": "consumed",
                        "resolution": {"outcome": "allow"},
                    },
                    {"id": "h5", "taskId": "tsk_other", "status": "pending"},
                ]
            },
        )

    real = tool_approvals.ApprovalsClient.__init__

    def init(self: Any, base_url: str, token: str, **kw: Any) -> None:
        real(self, base_url, token, transport=httpx.MockTransport(answer))

    monkeypatch.setattr(tool_approvals.ApprovalsClient, "__init__", init)
    monkeypatch.setattr(
        tool_approvals, "_resolve_base_url", lambda url: "https://ai-agents.test"
    )
    states = asyncio.run(
        held_calls._ask_ai_agents(LEO, ["tsk_1", "tsk_2", "tsk_3", "tsk_4"])
    )
    assert states == {
        "tsk_1": held_calls.PENDING,
        "tsk_2": held_calls.APPROVED,
        "tsk_3": held_calls.DECLINED,
        "tsk_4": held_calls.ACTED,
    }
    # The person's own holds, their calls an organization holds, and — one of
    # their own still pending — the approvals that may have answered it.
    assert listed == [
        {"level": "personal", "limit": "200"},
        {"level": "asked", "limit": "200"},
        {"limit": "200"},
    ]


def test_a_step_up_the_person_answered_is_read_off_its_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A person's own step-up (a changed tool) keeps a pending hold until the
    call is made again: what they answered is its tool approval's status."""
    from agent_runtimes.commands import tool_approvals

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tool-approvals"):
            return httpx.Response(
                200,
                json={
                    "approvals": [
                        {"uid": "a1", "task_id": "tsk_1", "status": "approved"},
                        {"uid": "a2", "task_id": "tsk_2", "status": "rejected"},
                        {"id": "a3", "task_id": "tsk_3", "status": "pending"},
                    ]
                },
            )
        if request.url.params.get("level") == "asked":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(
            200,
            json={
                "items": [
                    {"id": f"h{n}", "taskId": f"tsk_{n}", "status": "pending"}
                    for n in (1, 2, 3)
                ]
            },
        )

    real = tool_approvals.ApprovalsClient.__init__

    def init(self: Any, base_url: str, token: str, **kw: Any) -> None:
        real(self, base_url, token, transport=httpx.MockTransport(answer))

    monkeypatch.setattr(tool_approvals.ApprovalsClient, "__init__", init)
    monkeypatch.setattr(
        tool_approvals, "_resolve_base_url", lambda url: "https://ai-agents.test"
    )
    states = asyncio.run(held_calls._ask_ai_agents(LEO, ["tsk_1", "tsk_2", "tsk_3"]))
    assert states == {
        "tsk_1": held_calls.APPROVED,
        "tsk_2": held_calls.DECLINED,
        "tsk_3": held_calls.PENDING,
    }
