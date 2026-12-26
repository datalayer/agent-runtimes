# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's `custom_ui`: the UI its builder defines in the Studio, data only.

The runtime refuses what the page would refuse (`validateCustomUi`), each problem
a sentence naming the definition, on the spec (`AgentSpec`) and on its run view
(`Agentspec`, `customUi`).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from agent_runtimes.types import AgentSpec, Agentspec
from agent_runtimes.types.custom_ui import (
    CUSTOM_UI_ICONS,
    custom_ui_problems,
    is_custom_ui_path,
)

CARD = {
    "id": "invoice-card",
    "kind": "message",
    "name": "Invoice",
    "tool": "get_invoice",
    "fields": [
        {"label": "Number", "path": "invoice.number"},
        {"label": "Amount", "path": "invoice.amount", "format": "money"},
    ],
    "actions": [{"label": "Approve", "send": "Approve invoice {{invoice.number}}"}],
}
BUTTON = {
    "id": "open-invoices",
    "kind": "button",
    "name": "Open invoices",
    "icon": "file",
    "send": "Show me the open invoices.",
}
INDICATOR = {
    "id": "total-due",
    "kind": "indicator",
    "name": "Due",
    "tool": "list_invoices",
    "path": "total",
    "format": "money",
    "icon": "credit-card",
}


def problems_of(base: dict, **change: object) -> list:
    return custom_ui_problems([{**base, **change}])


def test_a_card_a_button_and_an_indicator_pass() -> None:
    assert custom_ui_problems([CARD, BUTTON, INDICATOR]) == []
    assert custom_ui_problems(None) == []


def test_what_is_not_a_list_or_more_than_twelve() -> None:
    assert custom_ui_problems({}) == ["`custom_ui` lists custom UIs: it is not a list."]
    many = [{**BUTTON, "id": f"button-{n}"} for n in range(13)]
    assert custom_ui_problems(many) == [
        "An agent has at most 12 custom UIs: this one has 13."
    ]
    assert custom_ui_problems(["open-invoices"]) == [
        'The custom UI #1 is not a definition: "open-invoices".'
    ]


@pytest.mark.parametrize("bad", ["Invoice", "1card", "a", "a_b", "x" * 49, ""])
def test_a_bad_id(bad: str) -> None:
    assert "has no valid id" in problems_of(BUTTON, id=bad)[0]


def test_a_repeated_id_and_an_unknown_kind() -> None:
    assert custom_ui_problems([BUTTON, BUTTON]) == [
        "The custom UI 'open-invoices' is defined twice."
    ]
    assert problems_of(BUTTON, kind="script") == [
        "The custom UI 'open-invoices' is of no kind: message, button or indicator, not \"script\"."
    ]


def test_a_key_its_kind_does_not_take() -> None:
    assert problems_of(BUTTON, onClick="alert(1)") == [
        "The custom UI 'open-invoices' says `onClick`, which a button does not take: "
        "id, kind, name, icon, send, placement."
    ]
    assert problems_of(CARD, fields=[{"label": "A", "path": "a", "href": "x"}]) == [
        "The custom UI 'invoice-card''s field #1 says `href`, which a field does not take: "
        "label, path, format."
    ]
    assert problems_of(CARD, actions=[{"label": "A", "send": "Go", "tool": "x"}]) == [
        "The custom UI 'invoice-card''s action #1 says `tool`, which an action does not take: "
        "label, send."
    ]


@pytest.mark.parametrize(
    ("name", "holds"),
    [
        ("<b>Open</b>", "HTML"),
        ("[Open](https://x.io)", "a Markdown link"),
        ("See www.evil.io", "an address"),
        ("javascript:alert(1)", "an address"),
    ],
)
def test_words_hold_no_html_link_or_address(name: str, holds: str) -> None:
    assert problems_of(BUTTON, name=name) == [
        f"The custom UI 'open-invoices''s name holds {holds}: plain words only."
    ]


def test_a_name_empty_or_too_long() -> None:
    assert problems_of(BUTTON, name=" ") == [
        "The custom UI 'open-invoices' has no name."
    ]
    assert problems_of(BUTTON, name="x" * 61) == [
        "The custom UI 'open-invoices''s name is 61 characters long: at most 60."
    ]


def test_a_tool_a_path_and_a_turn_where_the_kind_needs_them() -> None:
    assert problems_of(CARD, tool=None) == [
        "The custom UI 'invoice-card' names no tool whose result it reads: "
        "a tool's name, as the agent calls it."
    ]
    assert problems_of(INDICATOR, path=None) == [
        "The custom UI 'total-due' names no valid path to the value it shows: a dotted path "
        "into the result, such as total, invoice.amount or items.0.name."
    ]
    assert problems_of(BUTTON, send=None) == [
        "The custom UI 'open-invoices' sends no turn."
    ]
    assert problems_of(BUTTON, send="x" * 2001) == [
        "The custom UI 'open-invoices''s turn is 2001 characters long: at most 2000."
    ]


def test_a_button_fills_nothing_and_an_action_fills_paths_only() -> None:
    assert problems_of(BUTTON, send="Approve {{invoice.number}}") == [
        "The custom UI 'open-invoices' is a button: its turn is filled from nothing, "
        "and says no {{path}}."
    ]
    assert problems_of(
        CARD, actions=[{"label": "Go", "send": "Go {{ total * 2 }}"}]
    ) == [
        "The custom UI 'invoice-card''s action #1's turn fills {{total * 2}}, "
        "which is not a dotted path into the result."
    ]
    assert problems_of(CARD, actions=[{"label": "Go", "send": "Go {{total"}]) == [
        "The custom UI 'invoice-card''s action #1's turn has a {{ or a }} that opens "
        "or closes no {{path}}."
    ]


@pytest.mark.parametrize(
    "path", ["", "a..b", "items[0]", "a.__proto__", "constructor", "total + 1", "01"]
)
def test_a_path_is_a_dotted_one(path: str) -> None:
    assert not is_custom_ui_path(path)


def test_an_icon_a_format_and_a_placement_from_their_lists() -> None:
    assert is_custom_ui_path("items.0.name")
    assert problems_of(BUTTON, icon="skull") == [
        f"The custom UI 'open-invoices' shows the icon \"skull\", which is not one of "
        f"{', '.join(CUSTOM_UI_ICONS)}."
    ]
    assert problems_of(INDICATOR, format="html") == [
        "The custom UI 'total-due' shows a value as \"html\": as text, number, money, percent, date."
    ]
    assert problems_of(BUTTON, placement="banner") == [
        "The custom UI 'open-invoices' goes in the chat's header, toolbar or footer, not \"banner\"."
    ]


def test_twelve_fields_three_actions_one_card_per_tool() -> None:
    fields = [{"label": f"F{n}", "path": f"f{n}"} for n in range(13)]
    actions = [{"label": f"A{n}", "send": f"Do {n}"} for n in range(4)]
    assert problems_of(CARD, fields=fields, actions=actions) == [
        "The custom UI 'invoice-card' shows 13 fields: at most 12.",
        "The custom UI 'invoice-card' offers 4 actions: at most 3.",
    ]
    assert custom_ui_problems([CARD, {**CARD, "id": "other-card"}]) == [
        "The custom UI 'other-card' draws the result of get_invoice, which the custom UI "
        "'invoice-card' draws already: one message card per tool."
    ]


def test_the_spec_and_its_run_view_hold_them_and_refuse_a_bad_one() -> None:
    spec = AgentSpec(id="books", name="Books", custom_ui=[CARD, BUTTON, INDICATOR])
    assert [ui.kind for ui in spec.custom_ui] == ["message", "button", "indicator"]
    run = Agentspec(id="books", name="Books", customUi=[BUTTON])
    assert run.model_dump(by_alias=True, exclude_none=True)["customUi"] == [BUTTON]
    with pytest.raises(ValidationError, match="its turn is filled from nothing"):
        AgentSpec(id="books", name="Books", custom_ui=[{**BUTTON, "send": "Go {{x}}"}])
    with pytest.raises(ValidationError, match="says `onClick`"):
        Agentspec(id="books", name="Books", customUi=[{**BUTTON, "onClick": "x"}])
