# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's spec is the ceiling of what a request can make it do (`agents.ceiling`).

The one check every transport makes before a turn: a native tool only when
the spec's permissions give it and the Shield's documents do not deny its
class, tools of the request's own only when the spec declares frontend
tools, an MCP selection intersected with the spec's. And the check of a
create request made for the platform's instance of a named spec: it may only
narrow that spec.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
import yaml
from agent_shield.policy import Policy, Rule
from agent_shield.saas import PolicyUnavailable

from agent_runtimes.agents import ceiling
from agent_runtimes.agents.ceiling import (
    Ceiling,
    RequestRefused,
    create_refusal,
    made_for_the_platform,
    narrow_request,
    native_refusal,
    policy_refusal,
)
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.guardrails import aarm
from agent_runtimes.streams import pubsub

CATALOGUE = Path(pytest.importorskip("agentspecs.agents").__file__).parent


def shared_accounting() -> Any:
    """The shared accounting agent: five gateway tools, nothing on its computer."""
    return load_agent(
        yaml.safe_load((CATALOGUE / "shared-accounting.yaml").read_text())
    )


def with_computer(**on: bool) -> Any:
    """The same agent with some of its computer turned on."""
    spec = yaml.safe_load((CATALOGUE / "shared-accounting.yaml").read_text())
    spec["permissions"] = {"computer": {**spec["permissions"]["computer"], **on}}
    return load_agent(spec)


@pytest.fixture(autouse=True)
def no_documents(monkeypatch: pytest.MonkeyPatch) -> Iterator[List[Policy]]:
    """No Shield document in force unless a test puts one."""
    documents: List[Policy] = []
    monkeypatch.setattr(aarm, "managed_documents", lambda: list(documents))
    yield documents


def _given(monkeypatch: pytest.MonkeyPatch, found: Ceiling | None) -> None:
    monkeypatch.setattr(ceiling, "ceiling_of", lambda agent_id: found)


# --- native tools ------------------------------------------------------------------


def test_an_agent_with_nothing_on_its_computer_is_given_no_native_tool() -> None:
    spec = ceiling.ceiling_of_spec("shared-accounting", shared_accounting())
    assert spec.computer == frozenset()
    for kind in ("code_execution", "web_fetch", "web_search", "x_search", "computer"):
        assert native_refusal(spec, kind) is not None, kind
    assert native_refusal(spec, "code_execution") == (
        "The agent shared-accounting is not given code execution: its spec leaves "
        "permissions.computer.shell off, so a request cannot add it. Nothing ran."
    )
    assert native_refusal(spec, "web_fetch") == (
        "The agent shared-accounting is not given web fetch: its spec leaves "
        "permissions.computer.browse off, so a request cannot add it. Nothing ran."
    )


def test_each_native_tool_is_given_by_its_permission() -> None:
    shell = ceiling.ceiling_of_spec("a", with_computer(shell=True))
    assert native_refusal(shell, "code_execution") is None
    assert native_refusal(shell, "web_fetch") is not None
    browse = ceiling.ceiling_of_spec("a", with_computer(browse=True))
    assert native_refusal(browse, "web_fetch") is None
    assert native_refusal(browse, "web_search") is None
    assert native_refusal(browse, "code_execution") is not None
    # Computer use is the whole computer.
    assert native_refusal(browse, "computer") is not None
    everything = ceiling.ceiling_of_spec(
        "a", with_computer(browse=True, files=True, shell=True)
    )
    assert native_refusal(everything, "computer") is None


def test_a_native_tool_no_permission_gives_is_never_given_to_an_agent_with_a_spec() -> (
    None
):
    everything = ceiling.ceiling_of_spec(
        "a", with_computer(browse=True, files=True, shell=True)
    )
    for kind in ("mcp_server", "image_generation", "memory", "file_search"):
        refused = native_refusal(everything, kind)
        assert refused is not None and "no permission of an agent spec" in refused


def test_an_agent_without_a_spec_has_no_ceiling_but_the_shields() -> None:
    assert native_refusal(None, "code_execution") is None
    assert native_refusal(None, "mcp_server") is None


def test_a_document_that_denies_a_class_refuses_its_native_tools(
    no_documents: List[Policy],
) -> None:
    assert policy_refusal("code_execution") is None
    no_documents.append(
        Policy(
            scope="organization",
            rules=[Rule(name="no code", decision="deny", classes=["execute"])],
        )
    )
    refused = policy_refusal("code_execution")
    assert refused is not None and refused.startswith("Code execution is not offered:")
    assert "no code" in refused
    # Reading is not executing.
    assert policy_refusal("web_search") is None


def test_a_policy_that_cannot_be_read_refuses_a_native_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unreadable() -> List[Policy]:
        raise PolicyUnavailable("IAM cannot be reached")

    monkeypatch.setattr(aarm, "managed_documents", unreadable)
    assert policy_refusal("web_fetch") == (
        "Web fetch is not offered: IAM cannot be reached. Nothing ran."
    )


def test_a_request_naming_a_native_tool_its_spec_does_not_give_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _given(monkeypatch, ceiling.ceiling_of_spec("s", shared_accounting()))
    with pytest.raises(RequestRefused) as refused:
        narrow_request("s", builtin_tools=["odoo_list_companies", "code_execution"])
    assert refused.value.status == 400
    assert "code execution" in refused.value.sentence


def test_a_native_tool_its_spec_gives_is_offered_unless_the_shield_denies_it(
    monkeypatch: pytest.MonkeyPatch, no_documents: List[Policy]
) -> None:
    _given(monkeypatch, ceiling.ceiling_of_spec("s", with_computer(shell=True)))
    assert narrow_request("s", builtin_tools=["code_execution"]).native == (
        "code_execution",
    )
    no_documents.append(
        Policy(
            scope="team",
            rules=[Rule(name="no code", decision="deny", classes=["execute"])],
        )
    )
    with pytest.raises(RequestRefused):
        narrow_request("s", builtin_tools=["code_execution"])


def test_a_known_mcp_tool_that_shares_a_native_tools_name_is_the_mcp_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _given(monkeypatch, ceiling.ceiling_of_spec("s", shared_accounting()))
    monkeypatch.setattr(pubsub, "get_known_mcp_tool_names", lambda: {"web_search"})
    monkeypatch.setattr(
        pubsub, "_build_all_mcp_tools_by_server", lambda: {"search": {"web_search"}}
    )
    narrowed = narrow_request("s", builtin_tools=["web_search"])
    assert narrowed.native == ()
    # A server the spec does not connect to: not turned on.
    assert narrowed.mcp_selection == []


# --- tools the request brings ------------------------------------------------------


def test_tools_of_its_own_are_left_out_when_the_spec_declares_none(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _given(monkeypatch, ceiling.ceiling_of_spec("s", shared_accounting()))
    monkeypatch.setattr(ceiling, "_LEFT_OUT", {})
    with caplog.at_level("INFO", logger=ceiling.__name__):
        for _turn in range(3):
            sent = [{"name": "fetch_url"}, {"name": "insertCell"}, {"no": "name"}, "x"]
            assert narrow_request("s", frontend_tools=sent).frontend_tools == []
    # Said once, not at every turn the page sends them with.
    (said,) = [r.getMessage() for r in caplog.records if "page tools" in r.getMessage()]
    assert said.endswith("left out of its turns: ?, fetch_url, insertCell")
    assert narrow_request("s", frontend_tools=[]).frontend_tools == []
    assert narrow_request("s") == ceiling.Narrowed()


def test_tools_of_its_own_are_taken_when_the_spec_declares_frontend_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _given(monkeypatch, Ceiling(agent="page", any_page_tool=True))
    mine = [{"name": "fetch_url"}]
    assert narrow_request("page", frontend_tools=mine).frontend_tools == mine
    # An embedded agent's host page's own tools, and none other.
    _given(monkeypatch, Ceiling(agent="host", page_tools=frozenset({"host_cart"})))
    both = [{"name": "host_cart"}, {"name": "x"}]
    assert narrow_request("host", frontend_tools=both).frontend_tools == both[:1]


def test_a_spec_declares_its_sets_tools_by_name_and_its_ui_plugins() -> None:
    spec = yaml.safe_load((CATALOGUE / "shared-accounting.yaml").read_text())
    none = ceiling.ceiling_of_spec("s", load_agent(spec))
    assert (none.any_page_tool, none.page_tools) == (False, frozenset())
    notices = ceiling.ceiling_of_spec(
        "s", load_agent({**spec, "frontend_tools": ["notices:0.0.1"]})
    )
    assert (notices.any_page_tool, notices.page_tools) == (
        False,
        frozenset({"noticeShow"}),
    )
    deck = ceiling.ceiling_of_spec(
        "s", load_agent({**spec, "ui": [*spec["ui"], {"plugin": "page-deck"}]})
    )
    assert "deckCreate" in deck.page_tools and not deck.any_page_tool
    # A set that grants all of its page's tools names none: any is taken.
    for said in (
        {"frontend_tools": ["jupyter-notebook:0.0.1"]},
        {"ui": [{"plugin": "chat"}, {"plugin": "page-notebook"}]},
    ):
        assert ceiling.ceiling_of_spec("s", load_agent({**spec, **said})).any_page_tool


def test_without_a_spec_a_request_brings_what_it_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _given(monkeypatch, None)
    narrowed = narrow_request(
        None, builtin_tools=["code_execution", "lookup"], frontend_tools=[{"name": "x"}]
    )
    assert narrowed.native == ("code_execution",)
    assert narrowed.mcp_selection == ["lookup"]


# --- a file attached by its address --------------------------------------------------

REMOTE = "https://files.example.com/invoice.pdf?signature=s3cret"


@pytest.mark.parametrize(
    "part",
    [
        {"type": "file", "mediaType": "application/pdf", "url": REMOTE},
        {"type": "file", "mediaType": "image/png", "url": "HTTP://files.example.com/a"},
        {"type": "binary", "mimeType": "image/png", "url": REMOTE},
        {"type": "image", "source": {"type": "url", "value": REMOTE}},
        {"type": "document", "source": {"type": "url", "value": REMOTE}},
        # A result put in the history a client sends, read back as a URL part.
        {"type": "tool-look", "output": [{"kind": "image-url", "url": REMOTE}]},
    ],
)
def test_a_file_attached_by_its_address_is_refused_with_browse_off(
    part: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _given(monkeypatch, ceiling.ceiling_of_spec("s", shared_accounting()))
    for key in ("parts", "content"):
        with pytest.raises(RequestRefused) as refused:
            narrow_request("s", messages=[{"role": "user", key: [part]}])
        assert refused.value.sentence == (
            "The agent shared-accounting cannot open the file attached from "
            "files.example.com: its spec leaves permissions.computer.browse off. "
            "Attach the file itself, not its address. Nothing ran."
        )
    # An agent that browses, or that has no spec, takes it.
    for found in (ceiling.ceiling_of_spec("b", with_computer(browse=True)), None):
        _given(monkeypatch, found)
        narrow_request("b", messages=[{"role": "user", "parts": [part]}])


def test_a_file_sent_with_the_message_and_an_address_in_its_text_are_taken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _given(monkeypatch, ceiling.ceiling_of_spec("s", shared_accounting()))
    data = "data:image/png;base64,iVBORw0KGgo="
    narrow_request(
        "s",
        messages=[
            {"role": "user", "content": f"What is on {REMOTE}?"},
            {"role": "user", "parts": [{"type": "text", "text": REMOTE}]},
            {"role": "user", "parts": [{"type": "file", "url": data}]},
            {"role": "user", "content": [{"type": "binary", "url": data}]},
            {"role": "user", "content": [{"type": "binary", "data": "iVBORw0KGgo="}]},
            {
                "role": "user",
                "content": [{"type": "image", "source": {"type": "data"}}],
            },
            # What a tool answered: an address in its result is not a file to open.
            {
                "parts": [
                    {"type": "tool-list", "output": {"type": "file", "url": REMOTE}}
                ]
            },
            "not a message",
        ],
    )


# --- a server's tools, the catalogue's or not ----------------------------------------


def _rules(spec: Any) -> Any:
    from agent_runtimes.agents.enforcement import AgentRulesCapability

    return AgentRulesCapability(app=spec, known_mcp_tools=set, documents=list)


def _listed(name: str, server: str | None) -> Any:
    from pydantic_ai.tools import ToolDefinition

    return ToolDefinition(name=name, toolset_id=server)


@pytest.mark.asyncio
async def test_a_tool_the_catalogue_does_not_know_is_its_servers_not_the_runtimes() -> (
    None
):
    rules = _rules(shared_accounting())
    offered = [
        _listed("odoo_list_companies", "odoo"),
        _listed("odoo_export_ledger", "odoo"),
        # Named as one of the runtime's own, or as another server's: still odoo's.
        _listed("execute_code", "odoo"),
        _listed("load_skill", "odoo"),
        _listed("odoo_accounting_list_invoices", "odoo"),
        # Of a server of the catalogue, or of the gateway, it does not connect to.
        _listed("anything", "github"),
        _listed("anything_else", "datalayer"),
        # The runtime's own.
        _listed("load_skill", "skills"),
        _listed("say", None),
    ]
    kept = await rules.prepare_tools(None, offered)
    assert [(tool.name, tool.toolset_id) for tool in kept] == [
        ("odoo_list_companies", "odoo"),
        ("load_skill", "skills"),
        ("say", None),
    ]


@pytest.mark.asyncio
async def test_a_call_of_a_servers_unnamed_tool_is_refused_and_never_asked() -> None:
    from pydantic_ai.messages import ToolCallPart

    from agent_runtimes.agents.enforcement import AgentRuleBlockedError

    rules = _rules(shared_accounting())

    async def ask(*_asked: Any) -> None:
        raise AssertionError("Nobody is asked about a tool it does not reach.")

    rules.ask = ask
    for name in ("odoo_export_ledger", "load_skill"):
        with pytest.raises(AgentRuleBlockedError) as blocked:
            await rules.before_tool_execute(
                None,
                call=ToolCallPart(name, {}),
                tool_def=_listed(name, "odoo"),
                args={},
            )
        assert blocked.value.decision.tool == f"odoo.{name}"
        assert blocked.value.decision.because == "left_out"


@pytest.mark.asyncio
async def test_with_no_only_a_connection_gives_an_unknown_tool_at_its_level() -> None:
    spec = yaml.safe_load((CATALOGUE / "shared-accounting.yaml").read_text())
    for access, given in (("read", []), ("write", ["odoo_export_ledger"])):
        app = load_agent(
            {**spec, "mcp_servers": [{"server": "odoo:0.0.1", "access": access}]}
        )
        kept = await _rules(app).prepare_tools(
            None, [_listed("odoo_export_ledger", "odoo")]
        )
        # What nobody classed is taken to write: a connection that reads has it not.
        assert [tool.name for tool in kept] == given, access


# --- the MCP tools turned on --------------------------------------------------------

RUNNING: Dict[str, set[str]] = {
    "odoo": {"odoo_list_companies", "odoo_get_context", "odoo_set_company"},
    "odoo-accounting": {
        "odoo_accounting_list_invoices",
        "odoo_accounting_delete_draft",
    },
    "github": {"get_me"},
}


def test_a_selection_is_intersected_with_the_spec_on_agent_v1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _given(monkeypatch, ceiling.ceiling_of_spec("s", shared_accounting()))
    monkeypatch.setattr(pubsub, "_build_all_mcp_tools_by_server", lambda: RUNNING)
    narrowed = narrow_request(
        "s",
        builtin_tools=[
            "odoo_list_companies",
            "odoo_set_company",
            "odoo-accounting__odoo_accounting_list_invoices",
            "odoo_accounting_delete_draft",
            "get_me",
            "show_invoices",
        ],
    )
    # Outside `only:`, of a server it does not connect to: not turned on. A
    # name no running server has (its own card's tool) turns nothing on.
    assert narrowed.mcp_selection == [
        "odoo_list_companies",
        "odoo-accounting__odoo_accounting_list_invoices",
        "show_invoices",
    ]


def test_a_selection_is_intersected_with_what_a_library_agent_was_made_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _given(
        monkeypatch,
        Ceiling(
            agent="lib",
            servers=frozenset({"odoo"}),
            disabled={"odoo": frozenset({"odoo_set_company"})},
        ),
    )
    monkeypatch.setattr(pubsub, "_build_all_mcp_tools_by_server", lambda: RUNNING)
    assert ceiling.narrowed_mcp_selection(
        "lib", ["odoo_list_companies", "odoo_set_company", "get_me"]
    ) == ["odoo_list_companies"]


def test_the_ceiling_of_an_agent_is_read_from_its_creation_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.routes import agents

    spec = yaml.safe_load((CATALOGUE / "shared-accounting.yaml").read_text())
    monkeypatch.setitem(agents._agentspecs, "ceiling-a", {"agentspec": spec})
    found = ceiling.ceiling_of("ceiling-a")
    assert found is not None and found.agent == "shared-accounting"
    assert found.servers == frozenset({"odoo", "odoo-accounting"})
    monkeypatch.setitem(
        agents._agentspecs,
        "ceiling-b",
        {
            "agent_spec_id": "shared-accounting",
            "selected_mcp_servers": [{"id": "odoo"}],
        },
    )
    library = ceiling.ceiling_of("ceiling-b")
    assert library is not None and library.computer == frozenset()
    assert library.servers == frozenset({"odoo"})
    # Nothing it was made from: no ceiling but the Shield's.
    monkeypatch.setitem(agents._agentspecs, "ceiling-c", {"name": "free"})
    assert ceiling.ceiling_of("ceiling-c") is None
    assert ceiling.ceiling_of("never-made") is None


# --- a create request --------------------------------------------------------------


def test_the_platforms_instance_of_a_named_spec_is_told_by_its_instance() -> None:
    assert made_for_the_platform({"agentspec_uid": "01J"})
    assert made_for_the_platform({"deployment_uid": "d-1"})
    assert made_for_the_platform({"purpose": "test", "launch_uid": "l"})
    assert made_for_the_platform({"visitor_app": "shop"})
    assert not made_for_the_platform(None)
    assert not made_for_the_platform({})
    assert not made_for_the_platform({"agentspec_uid": "", "version": 0})


def test_an_agent_v1_spec_is_made_with_nothing_it_does_not_name() -> None:
    app = shared_accounting()
    assert create_refusal({}, app=app) is None
    assert (
        create_refusal(
            {
                "enable_codemode": False,
                "backend_tools": ["show-invoices"],
                "selected_mcp_servers": [{"id": "odoo"}],
            },
            app=app,
        )
        is None
    )
    assert create_refusal(
        {
            "enable_codemode": True,
            "sandbox_variant": "eval",
            "skills": ["crawl:0.0.1"],
            "backend_tools": ["show-invoices:0.0.1", "runtime-echo:0.0.1"],
            "selected_mcp_servers": [{"id": "github"}],
        },
        app=app,
    ) == (
        "The agent is made from the spec shared-accounting, which does not declare "
        "codemode; the sandbox eval; skills crawl; backend tools runtime-echo; "
        "MCP servers github: a request cannot add to its spec. Nothing was made."
    )
    # Its shell gives codemode and a sandbox.
    assert (
        create_refusal(
            {"enable_codemode": True, "sandbox_variant": "jupyter-server"},
            app=with_computer(shell=True),
        )
        is None
    )


def test_a_library_spec_is_made_with_nothing_it_does_not_name() -> None:
    from agent_runtimes.types import Agentspec

    library = Agentspec(
        id="lib", name="Lib", skills=["crawl:0.0.1"], sandbox_variant="jupyter-server"
    )
    made = {"skills": ["crawl"], "sandbox_variant": "jupyter-server"}
    assert create_refusal(made, library=library) is None
    refused = create_refusal(
        {"enable_codemode": True, "sandbox_variant": "eval"}, library=library
    )
    assert refused is not None
    assert "codemode; the sandbox eval" in refused
    coding = Agentspec(id="code", name="Code", codemode={"enabled": True})
    assert create_refusal({"enable_codemode": True}, library=coding) is None
    # No spec: nothing to narrow.
    assert create_refusal({"enable_codemode": True}) is None
